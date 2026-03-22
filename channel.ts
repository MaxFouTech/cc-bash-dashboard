#!/usr/bin/env bun
/**
 * Claude Code Channel Server for Grafana integration.
 *
 * Two-way MCP channel that bridges Grafana's "Ask Claude Code" panel menu
 * with a Claude Code session. Receives questions via HTTP POST, streams
 * progress updates via SSE, and returns Claude's final answer.
 */
import { Server } from "@modelcontextprotocol/sdk/server/index.js";
import { StdioServerTransport } from "@modelcontextprotocol/sdk/server/stdio.js";
import {
  ListToolsRequestSchema,
  CallToolRequestSchema,
} from "@modelcontextprotocol/sdk/types.js";

// Per-request state: SSE writer + final answer resolver
interface RequestState {
  sseWriter: WritableStreamDefaultWriter | null;
  resolve: ((answer: string) => void) | null;
}

const requests = new Map<string, RequestState>();
let nextId = 1;

const DB_PATH = new URL("./claude_bash.db", import.meta.url).pathname;

const mcp = new Server(
  { name: "grafana-assistant", version: "0.2.0" },
  {
    capabilities: {
      experimental: { "claude/channel": {} },
      tools: {},
    },
    instructions: `You are receiving questions from a Grafana dashboard user via the grafana-assistant channel.
Questions arrive as <channel source="grafana-assistant" request_id="..." ...>.

The user is viewing a Grafana dashboard that analyzes bash commands from Claude Code sessions.
The tag attributes include context about the selected panel (panel_title, plugin_id, panel_id).
The tag body contains the user's question, optionally followed by panel data (column names and values).

The SQLite database is at: ${DB_PATH}
To check the schema, run: sqlite3 ${DB_PATH} ".schema"
Key tables: bash_commands (the main table with all extracted commands).
Key views: v_sessions, v_kill_restart.

WORKFLOW: Before each step, call the "progress" tool with the request_id and a short status message (e.g. "Querying database...", "Analyzing 67 records..."). The user sees these in real-time. After investigating, call "reply" with the final answer.

CRITICAL: The user is waiting in a web UI modal. Always call progress during work and reply at the end. Never skip calling reply.`,
  }
);

// Tool discovery
mcp.setRequestHandler(ListToolsRequestSchema, async () => ({
  tools: [
    {
      name: "progress",
      description:
        "Send a short progress update to the user while you work. Call this before each step.",
      inputSchema: {
        type: "object" as const,
        properties: {
          request_id: {
            type: "string",
            description: "The request_id from the channel tag",
          },
          status: {
            type: "string",
            description:
              "Short status message, e.g. 'Querying database...', 'Found 42 records, analyzing...'",
          },
        },
        required: ["request_id", "status"],
      },
    },
    {
      name: "reply",
      description:
        "Send the final answer to the user. Call this once after all investigation is done.",
      inputSchema: {
        type: "object" as const,
        properties: {
          request_id: {
            type: "string",
            description: "The request_id from the channel tag",
          },
          text: {
            type: "string",
            description: "The final answer (supports markdown)",
          },
        },
        required: ["request_id", "text"],
      },
    },
  ],
}));

// Tool execution
mcp.setRequestHandler(CallToolRequestSchema, async (req) => {
  const { name } = req.params;
  const args = req.params.arguments as Record<string, string>;

  if (name === "progress") {
    const state = requests.get(args.request_id);
    if (state?.sseWriter) {
      const data = JSON.stringify({ type: "progress", status: args.status });
      await state.sseWriter.write(`data: ${data}\n\n`);
    }
    return { content: [{ type: "text" as const, text: "sent" }] };
  }

  if (name === "reply") {
    const state = requests.get(args.request_id);
    if (state) {
      // Send final answer via SSE
      if (state.sseWriter) {
        const data = JSON.stringify({ type: "answer", text: args.text });
        await state.sseWriter.write(`data: ${data}\n\n`);
        await state.sseWriter.close();
      }
      // Also resolve the promise (for non-SSE clients)
      if (state.resolve) {
        state.resolve(args.text);
      }
      requests.delete(args.request_id);
    }
    return { content: [{ type: "text" as const, text: "sent" }] };
  }

  throw new Error(`unknown tool: ${name}`);
});

// Connect to Claude Code over stdio
await mcp.connect(new StdioServerTransport());

// HTTP server
Bun.serve({
  port: 8788,
  hostname: "127.0.0.1",
  async fetch(req) {
    const url = new URL(req.url);
    const corsHeaders = {
      "Access-Control-Allow-Origin": "*",
      "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
      "Access-Control-Allow-Headers": "Content-Type",
    };

    if (req.method === "OPTIONS") {
      return new Response(null, { status: 204, headers: corsHeaders });
    }

    // POST /ask — submit a question, get back a request_id
    if (url.pathname === "/ask" && req.method === "POST") {
      const body = (await req.json()) as Record<string, any>;
      const question = body.question as string;
      const request_id = String(nextId++);

      // Create request state
      requests.set(request_id, { sseWriter: null, resolve: null });

      // Build meta
      const meta: Record<string, string> = { request_id };
      if (body.panelId) meta.panel_id = String(body.panelId);
      if (body.pluginId) meta.plugin_id = String(body.pluginId);
      if (body.panelTitle)
        meta.panel_title = String(body.panelTitle).replace(
          /[^a-zA-Z0-9_ ]/g,
          ""
        );

      // Build content
      let content = question;
      if (body.panelData) {
        content +=
          "\n\nPanel data:\n" +
          JSON.stringify(body.panelData).substring(0, 4000);
      }

      // Forward to Claude Code
      await mcp.notification({
        method: "notifications/claude/channel",
        params: { content, meta },
      });

      // Return request_id — client will connect to SSE stream
      return Response.json({ request_id }, { headers: corsHeaders });
    }

    // GET /ask/stream/:id — SSE stream for progress + final answer
    if (
      url.pathname.startsWith("/ask/stream/") &&
      req.method === "GET"
    ) {
      const request_id = url.pathname.split("/").pop()!;
      const state = requests.get(request_id);

      if (!state) {
        return Response.json(
          { error: "Unknown request_id" },
          { status: 404, headers: corsHeaders }
        );
      }

      const { readable, writable } = new TransformStream();
      const writer = writable.getWriter();
      const encoder = new TextEncoder();

      // Wrap writer to handle string encoding
      const sseWriter = {
        write: async (chunk: string) => {
          await writer.write(encoder.encode(chunk));
        },
        close: async () => {
          await writer.close();
        },
      } as unknown as WritableStreamDefaultWriter;

      state.sseWriter = sseWriter;

      // Timeout: close stream after 120s
      setTimeout(async () => {
        if (requests.has(request_id)) {
          const data = JSON.stringify({
            type: "answer",
            text: "(Timed out waiting for Claude Code to respond)",
          });
          try {
            await sseWriter.write(`data: ${data}\n\n`);
            await sseWriter.close();
          } catch {}
          requests.delete(request_id);
        }
      }, 120_000);

      return new Response(readable, {
        headers: {
          ...corsHeaders,
          "Content-Type": "text/event-stream",
          "Cache-Control": "no-cache",
          Connection: "keep-alive",
        },
      });
    }

    return new Response("not found", { status: 404, headers: corsHeaders });
  },
});
