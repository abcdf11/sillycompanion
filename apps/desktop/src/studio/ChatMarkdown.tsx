import { useState, type ReactNode } from 'react';

const INLINE_RE = /(`[^`\n]+`|\*\*[^*\n]+\*\*|~~[^~\n]+~~|__[^_\n]+__|\*[^*\n]+\*|"[^"\n]+")/g;

function renderInline(text: string, keyPrefix: string): ReactNode[] {
  const out: ReactNode[] = [];
  let cursor = 0;
  let partIdx = 0;
  INLINE_RE.lastIndex = 0;
  let match: RegExpExecArray | null;
  while ((match = INLINE_RE.exec(text)) !== null) {
    if (match.index > cursor) {
      out.push(text.slice(cursor, match.index));
    }
    const token = match[0];
    const key = `${keyPrefix}-${partIdx++}`;
    if (token.startsWith('`')) {
      out.push(<code key={key}>{token.slice(1, -1)}</code>);
    } else if (token.startsWith('**')) {
      out.push(<strong key={key}>{token.slice(2, -2)}</strong>);
    } else if (token.startsWith('~~')) {
      out.push(<del key={key}>{token.slice(2, -2)}</del>);
    } else if (token.startsWith('__')) {
      out.push(<u key={key} className="rp-underline">{token.slice(2, -2)}</u>);
    } else if (token.startsWith('*')) {
      out.push(<em key={key} className="rp-action">{token.slice(1, -1)}</em>);
    } else if (token.startsWith('"')) {
      out.push(<span key={key} className="rp-quote">{token}</span>);
    } else {
      out.push(token);
    }
    cursor = match.index + token.length;
  }
  if (cursor < text.length) {
    out.push(text.slice(cursor));
  }
  return out;
}

function CodeBlock({ lang, code }: { lang: string; code: string }) {
  const [copied, setCopied] = useState(false);
  function copy() {
    void navigator.clipboard?.writeText(code).then(() => {
      setCopied(true);
      setTimeout(() => setCopied(false), 1400);
    }).catch(() => {});
  }
  return (
    <div className="md-code">
      <div className="md-code-head">
        <span>{lang || 'code'}</span>
        <button type="button" onClick={copy}>{copied ? 'Copied' : 'Copy'}</button>
      </div>
      <pre><code>{code}</code></pre>
    </div>
  );
}

/** Safe React Markdown + roleplay (*action* and "dialogue") formatter with zero HTML evaluation. */
export function ChatMarkdown({ text }: { text: string }) {
  const lines = (text || '').replace(/\r\n?/g, '\n').split('\n');
  const blocks: ReactNode[] = [];
  let i = 0;
  let blockIdx = 0;

  while (i < lines.length) {
    const line = lines[i];
    const trimmed = line.trim();

    if (!trimmed) {
      i += 1;
      continue;
    }

    if (trimmed.startsWith('```')) {
      const lang = trimmed.slice(3).trim();
      const codeLines: string[] = [];
      i += 1;
      while (i < lines.length && !lines[i].trim().startsWith('```')) {
        codeLines.push(lines[i]);
        i += 1;
      }
      if (i < lines.length) i += 1;
      blocks.push(<CodeBlock key={`b-${blockIdx++}`} lang={lang} code={codeLines.join('\n')}/>);
      continue;
    }

    if (/^(-{3,}|\*{3,}|_{3,})$/.test(trimmed)) {
      blocks.push(<hr key={`b-${blockIdx++}`} className="md-hr"/>);
      i += 1;
      continue;
    }

    const heading = trimmed.match(/^(#{1,3})\s+(.+)$/);
    if (heading) {
      const level = heading[1].length;
      const key = `b-${blockIdx++}`;
      const body = renderInline(heading[2], key);
      if (level === 1) blocks.push(<h3 key={key} className="md-h">{body}</h3>);
      else if (level === 2) blocks.push(<h4 key={key} className="md-h">{body}</h4>);
      else blocks.push(<h5 key={key} className="md-h">{body}</h5>);
      i += 1;
      continue;
    }

    if (trimmed.startsWith('>')) {
      const quoteLines: string[] = [];
      while (i < lines.length && lines[i].trim().startsWith('>')) {
        quoteLines.push(lines[i].trim().replace(/^>\s?/, ''));
        i += 1;
      }
      const key = `b-${blockIdx++}`;
      blocks.push(
        <blockquote key={key} className="md-quote">
          {quoteLines.map((qLine, qi) => (
            <p key={`${key}-${qi}`}>{renderInline(qLine, `${key}-${qi}`)}</p>
          ))}
        </blockquote>,
      );
      continue;
    }

    if (/^[-*+]\s+/.test(trimmed)) {
      const items: string[] = [];
      while (i < lines.length && /^[-*+]\s+/.test(lines[i].trim())) {
        items.push(lines[i].trim().replace(/^[-*+]\s+/, ''));
        i += 1;
      }
      const key = `b-${blockIdx++}`;
      blocks.push(
        <ul key={key} className="md-list">
          {items.map((item, idx) => <li key={`${key}-${idx}`}>{renderInline(item, `${key}-${idx}`)}</li>)}
        </ul>,
      );
      continue;
    }

    if (/^\d+\.\s+/.test(trimmed)) {
      const items: string[] = [];
      while (i < lines.length && /^\d+\.\s+/.test(lines[i].trim())) {
        items.push(lines[i].trim().replace(/^\d+\.\s+/, ''));
        i += 1;
      }
      const key = `b-${blockIdx++}`;
      blocks.push(
        <ol key={key} className="md-list">
          {items.map((item, idx) => <li key={`${key}-${idx}`}>{renderInline(item, `${key}-${idx}`)}</li>)}
        </ol>,
      );
      continue;
    }

    const paraLines: string[] = [];
    while (
      i < lines.length &&
      lines[i].trim() &&
      !lines[i].trim().startsWith('```') &&
      !lines[i].trim().startsWith('>') &&
      !/^#{1,3}\s+/.test(lines[i].trim()) &&
      !/^[-*+]\s+/.test(lines[i].trim()) &&
      !/^\d+\.\s+/.test(lines[i].trim()) &&
      !/^(-{3,}|\*{3,}|_{3,})$/.test(lines[i].trim())
    ) {
      paraLines.push(lines[i]);
      i += 1;
    }
    const key = `b-${blockIdx++}`;
    blocks.push(
      <p key={key} className="md-p">
        {paraLines.map((pLine, pi) => (
          <span key={`${key}-${pi}`}>
            {pi > 0 && <br/>}
            {renderInline(pLine, `${key}-${pi}`)}
          </span>
        ))}
      </p>,
    );
  }

  return <div className="md-body mes_text">{blocks}</div>;
}
