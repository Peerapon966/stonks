import React from 'react';
import { getTradingViewChartUrl } from '../utils/format';

function normalizeMarkdownLinkHref(rawUrl: string): string {
  const tvSymMatch = rawUrl.match(
    /^https?:\/\/(?:www\.)?tradingview\.com\/symbols\/([A-Za-z0-9._-]+)\/?$/i
  );
  if (tvSymMatch) {
    const rawSym = tvSymMatch[1];
    const dashParts = rawSym.split('-');
    if (
      dashParts.length === 2 &&
      /^(NASDAQ|NYSE|AMEX|OTC)$/i.test(dashParts[0])
    ) {
      return getTradingViewChartUrl(dashParts[1], dashParts[0]);
    }
    return getTradingViewChartUrl(rawSym);
  }
  return rawUrl;
}

interface MarkdownRendererProps {
  content: string;
  className?: string;
}

type ColumnAlign = 'left' | 'center' | 'right';

export function renderInline(text: string): React.ReactNode[] {
  // Parse **bold**, *italic*, `code`, and [link](url)
  const tokenRegex =
    /(\*\*[^*\n]+\*\*|\*[^*\s](?:[^*\n]*?[^*\s])?\*|`[^`]+`|\[[^\]]+\]\(https?:\/\/[^\s)]+\))/g;
  const parts = text.split(tokenRegex);
  return parts.map((part, idx) => {
    if (part.startsWith('**') && part.endsWith('**') && part.length > 4) {
      return (
        <strong key={idx} className="font-semibold text-slate-100">
          {part.slice(2, -2)}
        </strong>
      );
    }
    if (part.startsWith('*') && part.endsWith('*') && part.length > 2 && !part.startsWith('**')) {
      return (
        <em key={idx} className="italic text-slate-200">
          {part.slice(1, -1)}
        </em>
      );
    }
    if (part.startsWith('`') && part.endsWith('`') && part.length > 2) {
      return (
        <code
          key={idx}
          className="rounded bg-slate-800/90 px-1.5 py-0.5 font-mono text-xs text-emerald-300 border border-slate-700/60"
        >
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
    return <React.Fragment key={idx}>{part}</React.Fragment>;
  });
}

function splitTableRow(line: string): string[] {
  const trimmed = line.trim().replace(/^\|/, '').replace(/\|$/, '');
  return trimmed.split('|').map((cell) => cell.trim());
}

function isTableSeparatorLine(line: string): boolean {
  const trimmed = line.trim();
  if (!trimmed.includes('-')) return false;
  const cells = splitTableRow(trimmed);
  if (cells.length === 0) return false;
  if (cells.length === 1 && !trimmed.includes('|')) return false;
  return cells.every((cell) => /^:?-{2,}:?$/.test(cell));
}

function parseTableAlignments(separatorLine: string): ColumnAlign[] {
  return splitTableRow(separatorLine).map((cell) => {
    const starts = cell.startsWith(':');
    const ends = cell.endsWith(':');
    if (starts && ends) return 'center';
    if (ends) return 'right';
    return 'left';
  });
}

function alignClass(align: ColumnAlign | undefined): string {
  if (align === 'right') return 'text-right';
  if (align === 'center') return 'text-center';
  return 'text-left';
}

export const MarkdownRenderer: React.FC<MarkdownRendererProps> = React.memo(({ content, className = '' }) => {
  if (!content) return null;
  const lines = content.split('\n');
  const elements: React.ReactNode[] = [];

  for (let i = 0; i < lines.length; i += 1) {
    const line = lines[i].trim();

    if (!line) {
      elements.push(<div key={`sp-${i}`} className="h-1" />);
      continue;
    }

    // Lightweight Markdown Pipe Table fallback renderer (zero external deps)
    if (
      line.includes('|') &&
      i + 1 < lines.length &&
      isTableSeparatorLine(lines[i + 1])
    ) {
      const headers = splitTableRow(line);
      const alignments = parseTableAlignments(lines[i + 1]);
      const rows: string[][] = [];
      let j = i + 2;
      while (j < lines.length) {
        const nextLine = lines[j].trim();
        if (!nextLine || !nextLine.includes('|') || isTableSeparatorLine(nextLine)) {
          break;
        }
        rows.push(splitTableRow(nextLine));
        j += 1;
      }

      elements.push(
        <div
          key={`tbl-${i}`}
          className="my-2 overflow-x-auto rounded-xl border border-slate-800 bg-slate-950/75"
        >
          <table className="w-full border-collapse text-xs">
            <thead>
              <tr className="border-b border-slate-800 bg-slate-900/90 text-[11px] font-semibold uppercase tracking-wider text-slate-300">
                {headers.map((header, ci) => (
                  <th
                    key={ci}
                    className={`whitespace-nowrap px-3 py-2 ${alignClass(alignments[ci])}`}
                  >
                    {renderInline(header)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70 text-slate-200">
              {rows.map((row, ri) => (
                <tr key={ri} className="hover:bg-slate-900/40">
                  {headers.map((_, ci) => (
                    <td
                      key={ci}
                      className={`px-3 py-2 align-top ${alignClass(alignments[ci])}`}
                    >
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

    if (line.startsWith('#### ')) {
      elements.push(
        <h4 key={`h4-${i}`} className="mt-2.5 mb-0.5 text-xs font-bold text-slate-200">
          {renderInline(line.slice(5))}
        </h4>
      );
      continue;
    }
    if (line.startsWith('### ')) {
      elements.push(
        <h3
          key={`h3-${i}`}
          className="mt-3 mb-1 text-sm font-bold tracking-wide text-emerald-300 uppercase border-b border-slate-800 pb-1"
        >
          {renderInline(line.slice(4))}
        </h3>
      );
      continue;
    }
    if (line.startsWith('## ')) {
      elements.push(
        <h2 key={`h2-${i}`} className="mt-3 mb-1 text-base font-bold text-slate-100">
          {renderInline(line.slice(3))}
        </h2>
      );
      continue;
    }
    if (line.startsWith('# ')) {
      elements.push(
        <h1 key={`h1-${i}`} className="mt-3 mb-1 text-lg font-bold text-white">
          {renderInline(line.slice(2))}
        </h1>
      );
      continue;
    }

    if (line.startsWith('> ')) {
      elements.push(
        <blockquote
          key={`bq-${i}`}
          className="border-l-2 border-emerald-500/50 pl-3 text-slate-300/90 italic"
        >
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
});
