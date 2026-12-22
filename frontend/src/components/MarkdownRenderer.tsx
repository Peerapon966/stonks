import { Fragment, type ComponentChildren, type FunctionComponent } from 'preact';
import { getTradingViewChartUrl } from '../utils/format';

function normalizeMarkdownLinkHref(rawUrl: string): string {
  const m = rawUrl.match(/^https?:\/\/(?:www\.)?tradingview\.com\/symbols\/([A-Za-z0-9._-]+)\/?$/i);
  if (!m) return rawUrl;
  const parts = m[1].split('-');
  return parts.length === 2 && /^(NASDAQ|NYSE|AMEX|OTC)$/i.test(parts[0])
    ? getTradingViewChartUrl(parts[1], parts[0])
    : getTradingViewChartUrl(m[1]);
}

type ColumnAlign = 'left' | 'center' | 'right';
const ALIGN_CLS: Record<ColumnAlign, string> = { left: 'text-left', center: 'text-center', right: 'text-right' };

const HEADINGS: Array<{ prefix: string; tag: 'h4' | 'h3' | 'h2' | 'h1'; cls: string }> = [
  { prefix: '#### ', tag: 'h4', cls: 'mt-2.5 mb-0.5 text-xs font-bold text-slate-200' },
  { prefix: '### ', tag: 'h3', cls: 'mt-3 mb-1 text-sm font-bold tracking-wide text-emerald-300 uppercase border-b border-slate-800 pb-1' },
  { prefix: '## ', tag: 'h2', cls: 'mt-3 mb-1 text-base font-bold text-slate-100' },
  { prefix: '# ', tag: 'h1', cls: 'mt-3 mb-1 text-lg font-bold text-white' },
];

const INLINE_TOKEN_RE =
  /(\*\*[^*\n]+\*\*|\*[^*\s](?:[^*\n]*?[^*\s])?\*|`[^`]+`|\[[^\]]+\]\(https?:\/\/[^\s)]+\))/g;

export function renderInline(text: string): ComponentChildren[] {
  return text.split(INLINE_TOKEN_RE).map((part, idx) => {
    if (part.startsWith('**') && part.endsWith('**') && part.length > 4) {
      return <strong key={idx} className="font-semibold text-slate-100">{part.slice(2, -2)}</strong>;
    }
    if (part.startsWith('*') && part.endsWith('*') && part.length > 2 && !part.startsWith('**')) {
      return <em key={idx} className="italic text-slate-200">{part.slice(1, -1)}</em>;
    }
    if (part.startsWith('`') && part.endsWith('`') && part.length > 2) {
      return (
        <code key={idx} className="rounded bg-slate-800/80 px-1.5 py-0.5 font-mono text-xs text-emerald-300 border border-slate-700/60">
          {part.slice(1, -1)}
        </code>
      );
    }
    const linkMatch = part.match(/^\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)$/);
    if (linkMatch) {
      return (
        <a
          key={idx}
          href={normalizeMarkdownLinkHref(linkMatch[2])}
          target="_blank"
          rel="noopener noreferrer"
          className="text-emerald-400 underline decoration-emerald-500/40 underline-offset-2 hover:text-emerald-300"
        >
          {linkMatch[1]} ↗
        </a>
      );
    }
    return <Fragment key={idx}>{part}</Fragment>;
  });
}

const splitTableRow = (line: string) =>
  line.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map((c) => c.trim());

const isTableSeparatorLine = (line: string) => {
  const trimmed = line.trim();
  if (!trimmed.includes('-')) return false;
  const cells = splitTableRow(trimmed);
  return cells.length > 0 && (cells.length > 1 || trimmed.includes('|')) && cells.every((c) => /^:?-{2,}:?$/.test(c));
};

export const MarkdownRenderer: FunctionComponent<{ content: string; className?: string }> = 
  ({ content, className = '' }) => {
    if (!content) return null;
    const lines = content.split('\n');
    const elements: ComponentChildren[] = [];

    for (let i = 0; i < lines.length; i += 1) {
      const line = lines[i].trim();
      if (!line) {
        elements.push(<div key={`sp-${i}`} className="h-1" />);
        continue;
      }

      if (line.includes('|') && i + 1 < lines.length && isTableSeparatorLine(lines[i + 1])) {
        const headers = splitTableRow(line);
        const alignments: ColumnAlign[] = splitTableRow(lines[i + 1]).map((c) =>
          c.startsWith(':') && c.endsWith(':') ? 'center' : c.endsWith(':') ? 'right' : 'left'
        );
        const rows: string[][] = [];
        let j = i + 2;
        while (j < lines.length) {
          const next = lines[j].trim();
          if (!next || !next.includes('|') || isTableSeparatorLine(next)) break;
          rows.push(splitTableRow(next));
          j += 1;
        }
        elements.push(
          <div key={`tbl-${i}`} className="my-2 overflow-x-auto box bg-slate-950/70">
            <table className="w-full border-collapse text-xs">
              <thead>
                <tr className="border-b border-slate-800 bg-slate-900/90 t11 font-semibold uppercase tracking-wider text-slate-300">
                  {headers.map((h, ci) => (
                    <th key={ci} className={`whitespace-nowrap px-3 py-2 ${ALIGN_CLS[alignments[ci] || 'left']}`}>
                      {renderInline(h)}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70 text-slate-200">
                {rows.map((row, ri) => (
                  <tr key={ri} className="hover:bg-slate-900/40">
                    {headers.map((_, ci) => (
                      <td key={ci} className={`px-3 py-2 align-top ${ALIGN_CLS[alignments[ci] || 'left']}`}>
                        {renderInline(row[ci] ?? '')}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        );
        i = j - 1;
        continue;
      }

      if (/^(-{3,}|\*{3,}|_{3,})$/.test(line)) {
        elements.push(<hr key={`hr-${i}`} className="my-2 border-slate-800" />);
        continue;
      }

      const heading = HEADINGS.find((h) => line.startsWith(h.prefix));
      if (heading) {
        const Tag = heading.tag;
        elements.push(
          <Tag key={`${heading.tag}-${i}`} className={heading.cls}>
            {renderInline(line.slice(heading.prefix.length))}
          </Tag>
        );
        continue;
      }

      if (line.startsWith('> ')) {
        elements.push(
          <blockquote key={`bq-${i}`} className="border-l-2 border-emerald-500/50 pl-3 text-slate-300/90 italic">
            {renderInline(line.slice(2))}
          </blockquote>
        );
        continue;
      }

      if (line.startsWith('- ') || line.startsWith('* ') || line.startsWith('• ')) {
        elements.push(
          <div key={`li-${i}`} className="flex items-start gap-2 pl-1">
            <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-emerald-400" />
            <div className="flex-1">{renderInline(line.slice(2))}</div>
          </div>
        );
        continue;
      }

      const orderedMatch = line.match(/^(\d+)\.\s+(.*)$/);
      if (orderedMatch) {
        elements.push(
          <div key={`ol-${i}`} className="flex items-start gap-2 pl-1">
            <span className="shrink-0 font-mono text-xs font-bold text-emerald-400 mt-0.5">
              {orderedMatch[1]}.
            </span>
            <div className="flex-1">{renderInline(orderedMatch[2])}</div>
          </div>
        );
        continue;
      }

      elements.push(<p key={`p-${i}`}>{renderInline(line)}</p>);
    }

    return (
      <div className={`min-w-0 select-text space-y-2 text-sm leading-relaxed text-slate-300 ${className}`}>
        {elements}
      </div>
    );
  }
;
