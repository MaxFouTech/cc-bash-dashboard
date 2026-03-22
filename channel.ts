#!/usr/bin/env bun
/**
 * Claude Code Channel Server for Grafana integration.
 *
 * Two-way MCP channel that bridges Grafana's "Ask Claude Code" panel menu
 * with a Claude Code session. Receives questions via HTTP POST from the
 * Grafana plugin, forwards them to Claude Code, and returns Claude's answer.
 */
import { Server } from "@modelcontextprotocol/sdk/server/index.js";
import { StdioServerTransport } from "@modelcontextprotocol/sdk/server/stdio.js";
import {
  ListToolsRequestSchema,
  CallToolRequestSchema,
} from "@modelcontextprotocol/sdk/types.js";

// Pending responses — keyed by request_id
const pending = new Map<string, (answer: string) => void>();
let nextId = 1;

const DB_PATH = new URL("./claude_bash.db", import.meta.url).pathname;

const mcp = new Server(
  { name: "grafana-assistant", version: "0.1.0" },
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

Use your tools to investigate the question (query the database, read files, etc.) then ALWAYS call the "reply" tool with the request_id from the tag.
CRITICAL: The user is waiting in a web UI modal. They will NOT see your answer unless you call the reply tool. Never skip calling reply.`,
  }
);

// Tool discovery
mcp.setRequestHandler(ListToolsRequestSchema, async () => ({
  tools: [
    {
      name: "reply",
      description:
        "Send an answer back to the Grafana dashboard user. You MUST call this after investigating.",
      inputSchema: {
        type: "object" as const,
        properties: {
          request_id: {
            type: "string",
            description: "The request_id from the channel tag",
          },
          text: {
            type: "string",
            description: "The answer to display to the user",
          },
        },
        required: ["request_id", "text"],
      },
    },
  ],
}));

// Tool execution
mcp.setRequestHandler(CallToolRequestSchema, async (req) => {
  if (req.params.name === "reply") {
    const { request_id, text } = req.params.arguments as {
      request_id: string;
      text: string;
    };
    const resolve = pending.get(request_id);
    if (resolve) {
      resolve(text);
      pending.delete(request_id);
    }
    return { content: [{ type: "text" as const, text: "sent" }] };
  }
  throw new Error(`unknown tool: ${req.params.name}`);
});

// Connect to Claude Code over stdio
await mcp.connect(new StdioServerTransport());

// HTTP server — receives questions from the Grafana plugin
Bun.serve({
  port: 8788,
  hostname: "127.0.0.1",
  async fetch(req) {
    const url = new URL(req.url);
    const corsHeaders = {
      "Access-Control-Allow-Origin": "*",
      "Access-Control-Allow-Methods": "POST, OPTIONS",
      "Access-Control-Allow-Headers": "Content-Type",
    };

    if (req.method === "OPTIONS") {
      return new Response(null, { status: 204, headers: corsHeaders });
    }

    if (url.pathname === "/ask" && req.method === "POST") {
      const body = (await req.json()) as Record<string, any>;
      const question = body.question as string;
      const request_id = String(nextId++);

      // Build meta — only string values, safe keys (letters/digits/underscores)
      const meta: Record<string, string> = { request_id };
      if (body.panelId) meta.panel_id = String(body.panelId);
      if (body.pluginId) meta.plugin_id = String(body.pluginId);
      if (body.panelTitle) meta.panel_title = String(body.panelTitle).replace(/[^a-zA-Z0-9_ ]/g, '');

      // Build content: question + panel data for context
      let content = question;
      if (body.panelData) {
        content += "\n\nPanel data:\n" + JSON.stringify(body.panelData).substring(0, 4000);
      }

      // Forward to Claude Code
      await mcp.notification({
        method: "notifications/claude/channel",
        params: { content, meta },
      });

      // Wait for Claude's reply (120s timeout)
      const answer = await new Promise<string>((resolve) => {
        pending.set(request_id, resolve);
        setTimeout(() => {
          if (pending.has(request_id)) {
            pending.delete(request_id);
            resolve("(Timed out waiting for Claude Code to respond)");
          }
        }, 120_000);
      });

      return Response.json({ request_id, answer }, { headers: corsHeaders });
    }

    return new Response("not found", { status: 404, headers: corsHeaders });
  },
});
