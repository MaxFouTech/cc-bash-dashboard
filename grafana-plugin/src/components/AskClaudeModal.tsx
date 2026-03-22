import React, { useState, useEffect } from 'react';

interface Props {
  context: Record<string, any>;
  onDismiss: () => void;
}

const CHANNEL_URL = 'http://localhost:8788/ask';

function renderMarkdown(md: string): string {
  let html = md
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;');

  // Code blocks
  html = html.replace(/```(\w*)\n([\s\S]*?)```/g,
    '<pre style="background:#0d1117;padding:8px;border-radius:4px;overflow-x:auto;font-size:12px"><code>$2</code></pre>');

  // Inline code
  html = html.replace(/`([^`]+)`/g,
    '<code style="background:#0d1117;padding:1px 4px;border-radius:3px;font-size:12px">$1</code>');

  // Tables: detect lines with | separators
  html = html.replace(/((?:^\|.+\|$\n?)+)/gm, (tableBlock) => {
    const rows = tableBlock.trim().split('\n');
    const isSeparator = (row: string) => /^\|[\s\-:|]+\|$/.test(row);
    let table = '<table style="width:100%;border-collapse:collapse;font-size:12px;margin:6px 0">';
    let inHead = true;
    for (const row of rows) {
      if (isSeparator(row)) { inHead = false; continue; }
      const cells = row.split('|').slice(1, -1).map(c => c.trim());
      const tag = inHead ? 'th' : 'td';
      const cellStyle = 'padding:4px 8px;border:1px solid #333;text-align:left' + (inHead ? ';color:#c4a7ff;font-weight:600' : '');
      table += '<tr>' + cells.map(c => `<${tag} style="${cellStyle}">${c}</${tag}>`).join('') + '</tr>';
    }
    table += '</table>';
    return table;
  });

  // Horizontal rules
  html = html.replace(/^---+$/gm, '<hr style="border:none;border-top:1px solid #333;margin:8px 0">');

  // Headers
  html = html.replace(/^### (.+)$/gm, '<div style="font-weight:600;font-size:14px;margin:8px 0 4px;color:#c4a7ff">$1</div>');
  html = html.replace(/^## (.+)$/gm, '<div style="font-weight:600;font-size:15px;margin:8px 0 4px;color:#c4a7ff">$1</div>');
  html = html.replace(/^# (.+)$/gm, '<div style="font-weight:600;font-size:16px;margin:8px 0 4px;color:#c4a7ff">$1</div>');

  // Bold and italic
  html = html.replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>');
  html = html.replace(/\*(.+?)\*/g, '<em>$1</em>');

  // Unordered lists
  html = html.replace(/^- (.+)$/gm, '<div style="padding-left:16px">• $1</div>');

  // Ordered lists
  html = html.replace(/^\d+\. (.+)$/gm, '<div style="padding-left:16px">$1</div>');

  // Line breaks
  html = html.replace(/\n\n/g, '<div style="height:8px"></div>');
  html = html.replace(/\n/g, '<br>');

  return html;
}

export function AskClaudeModal({ context, onDismiss }: Props) {
  const [question, setQuestion] = useState('');
  const [answer, setAnswer] = useState('');
  const [progress, setProgress] = useState('');
  const [loading, setLoading] = useState(false);
  const [connected, setConnected] = useState<boolean | null>(null);

  // Check if channel server is reachable
  useEffect(() => {
    fetch(CHANNEL_URL, { method: 'OPTIONS' })
      .then(() => setConnected(true))
      .catch(() => setConnected(false));
  }, []);

  const panelId = context?.panelId;
  const pluginId = context?.pluginId;
  const panelTitle = context?.title || `Panel ${panelId}`;
  const timeRange = context?.timeRange;
  const targets = context?.targets;
  const data = context?.data;

  const handleAsk = async () => {
    if (!question.trim()) return;
    setLoading(true);
    setAnswer('');
    setProgress('Sending to Claude Code...');

    try {
      let panelData: any = null;
      if (data?.series) {
        panelData = data.series.map((frame: any) => ({
          name: frame.name || frame.refId,
          fields: frame.fields?.map((f: any) => ({
            name: f.name,
            type: f.type,
            values: f.values?.slice(0, 50),
          })),
        }));
      }

      // Step 1: Submit question, get request_id
      const res = await fetch(CHANNEL_URL, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          question: question.trim(),
          panelId,
          pluginId,
          panelTitle,
          panelData,
          timeRange: timeRange
            ? { from: timeRange.from?.valueOf(), to: timeRange.to?.valueOf() }
            : undefined,
        }),
      });

      const { request_id } = await res.json();

      // Step 2: Connect to SSE stream for progress + answer
      const streamUrl = CHANNEL_URL.replace('/ask', `/ask/stream/${request_id}`);
      const eventSource = new EventSource(streamUrl);

      eventSource.onmessage = (event) => {
        try {
          const data = JSON.parse(event.data);
          if (data.type === 'progress') {
            setProgress(data.status);
          } else if (data.type === 'answer') {
            setAnswer(data.text || 'No answer received');
            setProgress('');
            setLoading(false);
            eventSource.close();
          }
        } catch {}
      };

      eventSource.onerror = () => {
        setAnswer('Connection to Claude Code lost');
        setProgress('');
        setLoading(false);
        eventSource.close();
      };
    } catch (err: any) {
      setAnswer(`Error: ${err.message}`);
      setProgress('');
      setLoading(false);
    }
  };

  // Build solo panel iframe URL from the current dashboard URL
  const dashboardMatch = window.location.pathname.match(/\/d\/([^/]+)/);
  const dashboardUid = dashboardMatch?.[1] || '';
  const soloUrl = dashboardUid && panelId
    ? `${window.location.origin}/d-solo/${dashboardUid}/?panelId=${panelId}&kiosk`
    : '';

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
      {/* Connection warning */}
      {connected === false && (
        <div
          style={{
            background: '#3d1f1f',
            border: '1px solid #ff5555',
            borderRadius: '6px',
            padding: '10px 12px',
            fontSize: '13px',
            color: '#ff8888',
          }}
        >
          Claude Code is not running. Start it with:
          <code style={{ display: 'block', marginTop: '6px', color: '#e0e0e0', fontFamily: 'monospace', fontSize: '12px' }}>
            claude --dangerously-load-development-channels server:grafana-assistant
          </code>
        </div>
      )}

      {/* Panel preview */}
      {soloUrl && (
        <div
          style={{
            border: '1px solid #333',
            borderRadius: '6px',
            overflow: 'hidden',
            height: '200px',
          }}
        >
          <iframe
            src={soloUrl}
            style={{ width: '100%', height: '100%', border: 'none' }}
          />
        </div>
      )}

      {/* Context info */}
      <div
        style={{
          background: '#1a1a2e',
          border: '1px solid #333',
          borderRadius: '6px',
          padding: '10px',
          fontSize: '13px',
        }}
      >
        <div style={{ color: '#c4a7ff', fontSize: '11px', textTransform: 'uppercase', marginBottom: '6px' }}>
          Panel Context
        </div>
        <div style={{ display: 'flex', gap: '20px', flexWrap: 'wrap' }}>
          <span>
            <span style={{ color: '#888' }}>Panel: </span>
            <span style={{ color: '#8be9fd' }}>{panelTitle}</span>
          </span>
          <span>
            <span style={{ color: '#888' }}>Type: </span>
            <span style={{ color: '#8be9fd' }}>{pluginId || 'unknown'}</span>
          </span>
        </div>
        {targets && targets.length > 0 && (
          <div style={{ marginTop: '6px' }}>
            <span style={{ color: '#888' }}>Query: </span>
            <span style={{ color: '#8be9fd', fontFamily: 'monospace', fontSize: '12px' }}>
              {targets[0]?.rawQueryText || targets[0]?.queryText || JSON.stringify(targets[0]).substring(0, 100)}
            </span>
          </div>
        )}
      </div>

      <div>
        <label style={{ display: 'block', marginBottom: '4px', fontSize: '13px', color: '#888' }}>
          Your question
        </label>
        <textarea
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey) {
              e.preventDefault();
              handleAsk();
            }
          }}
          placeholder="e.g. Why are some commands flagged as tool misuse?"
          style={{
            width: '100%',
            minHeight: '60px',
            padding: '8px',
            border: '1px solid #333',
            borderRadius: '6px',
            background: '#16213e',
            color: '#e0e0e0',
            fontSize: '14px',
            resize: 'vertical',
          }}
        />
      </div>

      <div style={{ display: 'flex', gap: '8px', justifyContent: 'flex-end' }}>
        <button
          onClick={onDismiss}
          style={{
            padding: '8px 16px',
            border: '1px solid #555',
            borderRadius: '6px',
            background: 'transparent',
            color: '#e0e0e0',
            cursor: 'pointer',
          }}
        >
          Cancel
        </button>
        <button
          onClick={handleAsk}
          disabled={loading || !question.trim() || connected === false}
          style={{
            padding: '8px 16px',
            border: 'none',
            borderRadius: '6px',
            background: loading ? '#666' : '#c4a7ff',
            color: '#1a1a2e',
            fontWeight: 600,
            cursor: loading ? 'not-allowed' : 'pointer',
          }}
        >
          {loading ? 'Waiting for Claude...' : 'Ask Claude Code'}
        </button>
      </div>

      {/* Progress indicator */}
      {progress && (
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            gap: '8px',
            padding: '8px 12px',
            background: '#1a1a2e',
            border: '1px solid #333',
            borderRadius: '6px',
            fontSize: '13px',
            color: '#c4a7ff',
          }}
        >
          <span style={{
            display: 'inline-block',
            width: '10px',
            height: '10px',
            borderRadius: '50%',
            border: '2px solid #c4a7ff',
            borderTopColor: 'transparent',
            animation: 'spin 0.8s linear infinite',
          }} />
          {progress}
          <style>{`@keyframes spin { to { transform: rotate(360deg); } }`}</style>
        </div>
      )}

      {answer && (
        <div
          style={{
            background: '#1a1a2e',
            border: '1px solid #333',
            borderRadius: '6px',
            padding: '12px',
            fontSize: '13px',
            lineHeight: 1.5,
            maxHeight: '300px',
            overflowY: 'auto',
          }}
          dangerouslySetInnerHTML={{ __html: renderMarkdown(answer) }}
        />
      )}
    </div>
  );
}
