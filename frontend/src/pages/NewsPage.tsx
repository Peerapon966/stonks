import React, { useEffect, useMemo, useState } from 'react';
import { ExternalLink, Loader2, Newspaper, RefreshCw, Search, X } from 'lucide-react';
import {
  formatDateTimeInTz,
  getSentimentBadgeClass,
  getTradingViewChartUrl,
  HoldingItem,
  isSafeHttpUrl,
  isValidStrategyTag,
  matchesTickerQuery,
  NewsFeedResponse,
  NewsReference,
  SchedulerStatus,
  STRATEGY_TAG_LIST,
  STRATEGY_TAG_META,
  StrategyTag,
} from '../api';
import { LoadingSpinner } from '../components/LoadingSpinner';
import { renderInline } from '../components/MarkdownRenderer';
import { PaginationBar } from '../components/PaginationBar';

const NEWS_PAGE_SIZE = 6;
type SentimentFilter = 'ALL' | 'BULLISH' | 'BEARISH' | 'NEUTRAL';

const STOP_WORDS = new Set([
  'the', 'and', 'for', 'with', 'from', 'that', 'this', 'into', 'over',
  'after', 'amid', 'while', 'its', 'are', 'was', 'were', 'has', 'have',
  'had', 'will', 'new', 'more', 'stock', 'stocks', 'shares',
]);

function tokenizeForMatch(text: string, ticker: string): Set<string> {
  const lowSym = ticker.toLowerCase();
  const matches = (text || '').toLowerCase().match(/[a-z0-9]+/g) || [];
  const out = new Set<string>();
  for (const tok of matches) {
    if (tok.length >= 2 && tok !== lowSym && !STOP_WORDS.has(tok)) {
      out.add(tok);
    }
  }
  return out;
}

function pairBulletsWithRefs(
  bullets: string[],
  refs: NewsReference[],
  ticker: string
): Array<{ bullet: string; ref: NewsReference | null }> {
  if (!refs || refs.length === 0) {
    return bullets.map((bullet) => ({ bullet, ref: null }));
  }

  const bulletTokens = bullets.map((b) => tokenizeForMatch(b, ticker));
  const refTokens = refs.map((r) => tokenizeForMatch(r.title || '', ticker));

  const paired: Array<NewsReference | null> = new Array(bullets.length).fill(null);
  const usedRefs = new Set<number>();

  const candidates: Array<{ score: number; bIdx: number; rIdx: number }> = [];
  for (let bIdx = 0; bIdx < bullets.length; bIdx++) {
    for (let rIdx = 0; rIdx < refs.length; rIdx++) {
      let score = 0;
      for (const tok of bulletTokens[bIdx]) {
        if (refTokens[rIdx].has(tok)) score += 1;
      }
      if (score > 0) {
        candidates.push({ score, bIdx, rIdx });
      }
    }
  }
  candidates.sort((a, b) => b.score - a.score || a.bIdx - b.bIdx || a.rIdx - b.rIdx);

  for (const c of candidates) {
    if (paired[c.bIdx] === null && !usedRefs.has(c.rIdx)) {
      paired[c.bIdx] = refs[c.rIdx];
      usedRefs.add(c.rIdx);
    }
  }

  let nextUnusedIdx = 0;
  for (let bIdx = 0; bIdx < bullets.length; bIdx++) {
    if (paired[bIdx] !== null) continue;
    while (nextUnusedIdx < refs.length && usedRefs.has(nextUnusedIdx)) {
      nextUnusedIdx += 1;
    }
    if (nextUnusedIdx < refs.length) {
      paired[bIdx] = refs[nextUnusedIdx];
      usedRefs.add(nextUnusedIdx);
    }
  }

  return bullets.map((bullet, idx) => ({ bullet, ref: paired[idx] }));
}

interface NewsPageProps {
  userTimezone: string;
  holdings: HoldingItem[];
  newsFeed: NewsFeedResponse;
  scheduler: SchedulerStatus | null;
  isLoadingNews: boolean;
  isRefreshingNews: boolean;
  isBriefingRefreshingNews: boolean;
  onRefreshNews: () => Promise<void>;
}

export const NewsPage: React.FC<NewsPageProps> = ({
  userTimezone,
  holdings,
  newsFeed,
  scheduler,
  isLoadingNews,
  isRefreshingNews,
  isBriefingRefreshingNews,
  onRefreshNews,
}) => {
  const [tickerQuery, setTickerQuery] = useState('');
  const [sentimentFilter, setSentimentFilter] = useState<SentimentFilter>('ALL');
  const [tagFilter, setTagFilter] = useState<'all' | StrategyTag>('all');
  const [page, setPage] = useState(1);

  const newsBusy = isRefreshingNews || isBriefingRefreshingNews;
  const items = newsFeed.items || [];

  const holdingTagByTicker = useMemo(() => {
    const map = new Map<string, StrategyTag>();
    for (const h of holdings) {
      if (isValidStrategyTag(h.strategy_tag)) {
        map.set(h.ticker.toUpperCase(), h.strategy_tag);
      }
    }
    return map;
  }, [holdings]);

  const holdingExchangeByTicker = useMemo(() => {
    const map = new Map<string, string>();
    for (const h of holdings) {
      if (h.quant?.tv_exchange) {
        map.set(h.ticker.toUpperCase(), h.quant.tv_exchange);
      }
    }
    return map;
  }, [holdings]);

  const filteredItems = useMemo(() => {
    return items.filter((item) => {
      if (!matchesTickerQuery(item.ticker, tickerQuery)) return false;
      if (sentimentFilter !== 'ALL') {
        const s = (item.sentiment || 'NEUTRAL').toUpperCase();
        if (sentimentFilter === 'BULLISH' && !s.includes('BULL')) return false;
        if (sentimentFilter === 'BEARISH' && !s.includes('BEAR')) return false;
        if (sentimentFilter === 'NEUTRAL' && (s.includes('BULL') || s.includes('BEAR'))) {
          return false;
        }
      }
      if (tagFilter !== 'all') {
        const tag = holdingTagByTicker.get(item.ticker.toUpperCase());
        if (tag !== tagFilter) return false;
      }
      return true;
    });
  }, [items, tickerQuery, sentimentFilter, tagFilter, holdingTagByTicker]);

  useEffect(() => {
    setPage(1);
  }, [tickerQuery, sentimentFilter, tagFilter]);

  useEffect(() => {
    const maxPage = Math.max(1, Math.ceil(filteredItems.length / NEWS_PAGE_SIZE));
    setPage((prev) => Math.min(prev, maxPage));
  }, [filteredItems.length]);

  const paginatedWithPairs = useMemo(() => {
    const slice = filteredItems.slice(
      (page - 1) * NEWS_PAGE_SIZE,
      page * NEWS_PAGE_SIZE
    );
    return slice.map((item) => ({
      item,
      bulletPairs: pairBulletsWithRefs(
        item.summary_bullets || [],
        item.references || [],
        item.ticker
      ),
    }));
  }, [filteredItems, page]);

  return (
    <div className="mx-auto w-full max-w-6xl px-3.5 py-5 sm:px-6 pb-16 space-y-4">
      <div className="rounded-2xl border border-slate-800/90 bg-slate-900/75 p-4 sm:p-5 shadow-lg">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-base sm:text-lg font-bold text-white flex items-center gap-2">
              <Newspaper className="h-5 w-5 text-emerald-400" />
              Targeted Stock News
            </h1>
            <p className="mt-0.5 text-xs text-slate-400">
              {newsFeed.updated_at
                ? `Last updated: ${formatDateTimeInTz(newsFeed.updated_at, userTimezone)}`
                : scheduler?.next_run_iso
                ? `Next auto-run: ${formatDateTimeInTz(scheduler.next_run_iso, userTimezone)}`
                : 'Click "Refresh News" to fetch & summarize headlines for your holdings'}
            </p>
          </div>

          <button
            type="button"
            onClick={onRefreshNews}
            disabled={newsBusy || holdings.length === 0}
            className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-500/20 border border-emerald-500/40 px-3.5 py-2 text-xs font-bold text-emerald-300 hover:bg-emerald-500/30 disabled:opacity-45 transition"
          >
            {newsBusy ? (
              <>
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
                Refreshing...
              </>
            ) : (
              <>
                <RefreshCw className="h-3.5 w-3.5" />
                Refresh News
              </>
            )}
          </button>
        </div>

        {items.length > 0 && (
          <div className="mt-4 flex flex-col gap-2.5 sm:flex-row sm:items-center sm:justify-between">
            <div className="flex flex-wrap items-center gap-1.5">
              {(['ALL', 'BULLISH', 'BEARISH', 'NEUTRAL'] as SentimentFilter[]).map((sf) => (
                <button
                  key={sf}
                  type="button"
                  onClick={() => setSentimentFilter(sf)}
                  className={`rounded-lg border px-2.5 py-1 text-[11px] font-semibold transition ${
                    sentimentFilter === sf
                      ? 'border-emerald-500/60 bg-emerald-500/15 text-emerald-200'
                      : 'border-slate-800 bg-slate-950/80 text-slate-400 hover:border-slate-700 hover:text-slate-200'
                  }`}
                >
                  {sf === 'ALL'
                    ? `All (${items.length})`
                    : sf.charAt(0) + sf.slice(1).toLowerCase()}
                </button>
              ))}

              <span className="mx-1 hidden sm:inline text-slate-700">|</span>

              {STRATEGY_TAG_LIST.map((tagId) => {
                const meta = STRATEGY_TAG_META[tagId];
                const active = tagFilter === tagId;
                return (
                  <button
                    key={tagId}
                    type="button"
                    onClick={() => setTagFilter((prev) => (prev === tagId ? 'all' : tagId))}
                    className={`rounded-lg border px-2.5 py-1 text-[11px] font-semibold transition ${
                      active
                        ? meta.activeClass
                        : 'border-slate-800 bg-slate-950/80 text-slate-400 hover:border-slate-700 hover:text-slate-200'
                    }`}
                  >
                    {meta.label}
                  </button>
                );
              })}
            </div>

            <div className="relative w-full sm:w-64">
              <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-slate-500" />
              <input
                type="text"
                value={tickerQuery}
                onChange={(e) => setTickerQuery(e.target.value)}
                placeholder="Filter by ticker (e.g. AMZN)..."
                className="w-full rounded-lg border border-slate-800 bg-slate-950/90 pl-8 pr-8 py-1.5 text-xs text-slate-200 placeholder-slate-500 focus:border-emerald-500/60 focus:outline-none"
              />
              {tickerQuery && (
                <button
                  type="button"
                  onClick={() => setTickerQuery('')}
                  aria-label="Clear search"
                  className="absolute right-2 top-1.5 text-slate-500 hover:text-slate-200"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              )}
            </div>
          </div>
        )}
      </div>

      {newsBusy ? (
        <div className="rounded-2xl border border-slate-800/80 bg-slate-900/60 py-14">
          <LoadingSpinner
            label="Fetching & summarizing latest headlines..."
            sublabel="Updates news only — does not alter your daily briefing or chat"
          />
        </div>
      ) : isLoadingNews ? (
        <div className="rounded-2xl border border-slate-800/80 bg-slate-900/60 py-14">
          <LoadingSpinner label="Loading news..." />
        </div>
      ) : items.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-slate-800 bg-slate-900/50 p-10 text-center">
          <p className="text-sm font-medium text-slate-300">No news fetched yet.</p>
          <p className="mt-1 text-xs text-slate-400">
            Click <strong>Refresh News</strong> above to fetch and summarize the latest headlines for your holdings.
          </p>
        </div>
      ) : filteredItems.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-slate-800 bg-slate-900/50 p-8 text-center text-xs text-slate-400">
          No news matched your filter.{' '}
          <button
            type="button"
            onClick={() => {
              setTickerQuery('');
              setSentimentFilter('ALL');
              setTagFilter('all');
            }}
            className="text-emerald-400 underline hover:text-emerald-300"
          >
            Reset filters
          </button>
        </div>
      ) : (
        <>
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            {paginatedWithPairs.map(({ item, bulletPairs }) => {
              const newsTag = holdingTagByTicker.get(item.ticker.toUpperCase());

              return (
                <div
                  key={item.ticker}
                  className="rounded-2xl border border-slate-800 bg-slate-900/75 p-4 transition hover:border-slate-700"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <a
                        href={getTradingViewChartUrl(
                          item.ticker,
                          holdingExchangeByTicker.get(item.ticker.toUpperCase())
                        )}
                        target="_blank"
                        rel="noopener noreferrer"
                        title={`Open ${item.ticker} on TradingView`}
                        className="rounded-lg bg-slate-800 px-2.5 py-1 text-sm font-extrabold text-white hover:text-emerald-300 transition"
                      >
                        {item.ticker}
                      </a>
                      {newsTag && (
                        <span
                          className={`inline-flex items-center gap-1.5 text-[11px] font-semibold ${STRATEGY_TAG_META[newsTag].textClass}`}
                        >
                          <span
                            className={`h-1.5 w-1.5 rounded-full ${STRATEGY_TAG_META[newsTag].dotClass}`}
                          />
                          {STRATEGY_TAG_META[newsTag].label}
                        </span>
                      )}
                    </div>

                    <span
                      className={`rounded-md border px-2 py-0.5 text-[11px] font-bold uppercase tracking-wide ${getSentimentBadgeClass(
                        item.sentiment
                      )}`}
                    >
                      {item.sentiment || 'NEUTRAL'}
                    </span>
                  </div>

                  {item.key_takeaway && (
                    <p className="select-text mt-2 text-xs font-medium text-emerald-300/90 leading-snug">
                      {renderInline(item.key_takeaway)}
                    </p>
                  )}

                  <ul className="select-text mt-2.5 space-y-2 text-xs text-slate-300">
                    {bulletPairs.map(({ bullet, ref }, bIdx) => (
                      <li key={bIdx} className="flex items-start gap-2">
                        <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-emerald-400" />
                        <span className="flex-1 leading-relaxed">
                          <span>{renderInline(bullet)}</span>
                          {ref && isSafeHttpUrl(ref.url) && (
                            <a
                              href={ref.url}
                              target="_blank"
                              rel="noopener noreferrer"
                              title={ref.title ? `${ref.source}: ${ref.title}` : ref.source}
                              className="ml-1.5 inline-flex items-center gap-1 rounded border border-slate-700/80 bg-slate-950/90 px-1.5 py-0.2 align-baseline text-[10px] font-semibold text-emerald-400 hover:border-emerald-500/60 hover:text-emerald-300 transition"
                            >
                              <span>{ref.source || 'Source'}</span>
                              <ExternalLink className="h-2.5 w-2.5 shrink-0 opacity-80" />
                            </a>
                          )}
                        </span>
                      </li>
                    ))}
                  </ul>
                </div>
              );
            })}
          </div>

          <PaginationBar
            page={page}
            totalItems={filteredItems.length}
            pageSize={NEWS_PAGE_SIZE}
            onPageChange={setPage}
            itemLabel="stocks"
          />
        </>
      )}
    </div>
  );
};
