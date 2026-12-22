import { useMemo, useState } from 'preact/hooks';
import { ExternalLink, Loader2, Newspaper, RefreshCw } from '../components/icons';
import {
  formatDateTimeInTz, getSentimentBadgeClass, getTradingViewChartUrl, HoldingItem,
  isSafeHttpUrl, isValidStrategyTag, matchesTickerQuery, NewsFeedResponse, NewsReference,
  SchedulerStatus, STRATEGY_TAG_META, StrategyTag,
} from '../api';
import { EmptyFilterState, SearchInput, StrategyFilterPills } from '../components/FilterControls';
import { usePaginatedList } from '../hooks/useCommon';
import { LoadingSpinner } from '../components/LoadingSpinner';
import { renderInline } from '../components/MarkdownRenderer';
import { PaginationBar } from '../components/PaginationBar';

const NEWS_PAGE_SIZE = 6;
type SentimentFilter = 'ALL' | 'BULLISH' | 'BEARISH' | 'NEUTRAL';
const STOP_WORDS = new Set(['the', 'and', 'for', 'with', 'from', 'that', 'this', 'into', 'over', 'after', 'amid', 'while', 'its', 'are', 'was', 'were', 'has', 'have', 'had', 'will', 'new', 'more', 'stock', 'stocks', 'shares']);

function tokSet(text: string, ticker: string) {
  const low = ticker.toLowerCase(), out = new Set<string>();
  for (const t of (text || '').toLowerCase().match(/[a-z0-9]+/g) || []) if (t.length >= 2 && t !== low && !STOP_WORDS.has(t)) out.add(t);
  return out;
}

function pairBulletsWithRefs(bullets: string[], refs: NewsReference[], ticker: string) {
  if (!refs?.length) return bullets.map((bullet) => ({ bullet, ref: null as NewsReference | null }));
  const bt = bullets.map((b) => tokSet(b, ticker)), rt = refs.map((r) => tokSet(r.title || '', ticker));
  const paired: Array<NewsReference | null> = new Array(bullets.length).fill(null);
  const used = new Set<number>();
  const cands: Array<{ score: number; bi: number; ri: number }> = [];
  bt.forEach((b, bi) => rt.forEach((r, ri) => {
    let score = 0; for (const tok of b) if (r.has(tok)) score++;
    if (score > 0) cands.push({ score, bi, ri });
  }));
  cands.sort((a, b) => b.score - a.score || a.bi - b.bi || a.ri - b.ri);
  for (const c of cands) if (paired[c.bi] === null && !used.has(c.ri)) { paired[c.bi] = refs[c.ri]; used.add(c.ri); }
  let next = 0;
  for (let i = 0; i < bullets.length; i++) {
    if (paired[i] !== null) continue;
    while (next < refs.length && used.has(next)) next++;
    if (next < refs.length) { paired[i] = refs[next]; used.add(next); }
  }
  return bullets.map((bullet, i) => ({ bullet, ref: paired[i] }));
}

interface NewsPageProps {
  userTimezone: string; holdings: HoldingItem[]; newsFeed: NewsFeedResponse;
  scheduler: SchedulerStatus | null; isLoadingNews: boolean; isRefreshingNews: boolean;
  isBriefingRefreshingNews: boolean; onRefreshNews: () => Promise<void>;
}

export const NewsPage = ({
  userTimezone, holdings, newsFeed, scheduler, isLoadingNews,
  isRefreshingNews, isBriefingRefreshingNews, onRefreshNews,
}: NewsPageProps) => {
  const [tickerQuery, setTickerQuery] = useState('');
  const [sentimentFilter, setSentimentFilter] = useState<SentimentFilter>('ALL');
  const [tagFilter, setTagFilter] = useState<'all' | StrategyTag>('all');
  const newsBusy = isRefreshingNews || isBriefingRefreshingNews;
  const items = newsFeed.items || [];

  const metaByTicker = useMemo(() => new Map(holdings.map((h) => [
    h.ticker.toUpperCase(),
    { tag: isValidStrategyTag(h.strategy_tag) ? h.strategy_tag : undefined, exchange: h.quant?.tv_exchange || undefined },
  ])), [holdings]);

  const filtered = useMemo(() => items.filter((item) => {
    if (!matchesTickerQuery(item.ticker, tickerQuery)) return false;
    if (sentimentFilter !== 'ALL') {
      const s = (item.sentiment || 'NEUTRAL').toUpperCase();
      if (sentimentFilter === 'BULLISH' && !s.includes('BULL')) return false;
      if (sentimentFilter === 'BEARISH' && !s.includes('BEAR')) return false;
      if (sentimentFilter === 'NEUTRAL' && (s.includes('BULL') || s.includes('BEAR'))) return false;
    }
    return tagFilter === 'all' || metaByTicker.get(item.ticker.toUpperCase())?.tag === tagFilter;
  }), [items, tickerQuery, sentimentFilter, tagFilter, metaByTicker]);

  const { page, setPage, pageItems } = usePaginatedList(filtered, NEWS_PAGE_SIZE, [tickerQuery, sentimentFilter, tagFilter]);
  const pairedItems = useMemo(() => pageItems.map((item) => ({ item, bulletPairs: pairBulletsWithRefs(item.summary_bullets || [], item.references || [], item.ticker) })), [pageItems]);

  return (
    <div className="mx-auto w-full max-w-6xl px-3.5 py-5 sm:px-6 pb-16 space-y-4">
      <div className="card p-4 sm:p-5 shadow-lg">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-base sm:text-lg font-bold text-white row"><Newspaper className="h-5 w-5 text-emerald-400" />Targeted Stock News</h1>
            <p className="mt-0.5 text-xs text-slate-400">
              {newsFeed.updated_at ? `Last updated: ${formatDateTimeInTz(newsFeed.updated_at, userTimezone)}`
                : scheduler?.next_run_iso ? `Next auto-run: ${formatDateTimeInTz(scheduler.next_run_iso, userTimezone)}`
                : 'Click "Refresh News" to fetch & summarize headlines for your holdings'}
            </p>
          </div>
          <button type="button" onClick={onRefreshNews} disabled={newsBusy || holdings.length === 0} className="iflex rounded-xl bg-emerald-500/20 border border-emerald-500/40 px-3.5 py-2 text-xs font-bold text-emerald-300 hover:bg-emerald-500/30 disabled:opacity-45 transition">
            {newsBusy ? <Loader2 className="ico-sm animate-spin" /> : <RefreshCw className="ico-sm" />}
            {newsBusy ? 'Refreshing...' : 'Refresh News'}
          </button>
        </div>

        {items.length > 0 && (
          <div className="mt-4 flex flex-col gap-2.5 sm:flex-row sm:items-center sm:justify-between">
            <div className="flex flex-wrap items-center gap-1.5">
              {(['ALL', 'BULLISH', 'BEARISH', 'NEUTRAL'] as SentimentFilter[]).map((sf) => (
                <button key={sf} type="button" onClick={() => setSentimentFilter(sf)} className={`rounded-lg border px-2.5 py-1 t11 font-semibold transition ${sentimentFilter === sf ? 'border-emerald-500/60 bg-emerald-500/15 text-emerald-200' : 'border-slate-800 bg-slate-950/80 text-slate-400 hover:border-slate-700 hover:text-slate-200'}`}>
                  {sf === 'ALL' ? `All (${items.length})` : sf[0] + sf.slice(1).toLowerCase()}
                </button>
              ))}
              <span className="mx-1 hidden sm:inline text-slate-700">|</span>
              <StrategyFilterPills value={tagFilter} onChange={(t) => setTagFilter((p) => (t !== 'all' && p === t ? 'all' : t))} className="flex flex-wrap items-center gap-1.5" buttonClassName="rounded-lg px-2.5 py-1" />
            </div>
            <SearchInput value={tickerQuery} onChange={setTickerQuery} placeholder="Filter by ticker (e.g. AMZN)..." className="relative w-full sm:w-64" inputClassName="w-full rounded-lg border border-slate-800 bg-slate-950/80 pl-8 pr-8 py-1.5 text-xs text-slate-200 placeholder-slate-500 focus:border-emerald-500/60 focus:outline-none" />
          </div>
        )}
      </div>

      {newsBusy ? (
        <div className="card py-14"><LoadingSpinner label="Fetching & summarizing latest headlines..." sublabel="Updates news only — does not alter your daily briefing or chat" /></div>
      ) : isLoadingNews ? (
        <div className="card py-14"><LoadingSpinner label="Loading news..." /></div>
      ) : items.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-slate-800 bg-slate-900/50 p-10 text-center">
          <p className="text-sm font-medium text-slate-300">No news fetched yet.</p>
          <p className="mt-1 text-xs text-slate-400">Click <strong>Refresh News</strong> above to fetch and summarize the latest headlines for your holdings.</p>
        </div>
      ) : filtered.length === 0 ? (
        <EmptyFilterState message="No news matched your filter." resetLabel="Reset filters" className="rounded-2xl border border-dashed border-slate-800 bg-slate-900/50 p-8 text-center text-xs text-slate-400" onReset={() => { setTickerQuery(''); setSentimentFilter('ALL'); setTagFilter('all'); }} />
      ) : (
        <>
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            {pairedItems.map(({ item, bulletPairs }) => {
              const meta = metaByTicker.get(item.ticker.toUpperCase());
              const tagMeta = meta?.tag ? STRATEGY_TAG_META[meta.tag] : null;
              return (
                <div key={item.ticker} className="card p-4 transition hover:border-slate-700">
                  <div className="row-bw">
                    <div className="row-w">
                      <a href={getTradingViewChartUrl(item.ticker, meta?.exchange)} target="_blank" rel="noopener noreferrer" title={`Open ${item.ticker} on TradingView`} className="rounded-lg bg-slate-800 px-2.5 py-1 text-sm font-extrabold text-white hover:text-emerald-300 transition">{item.ticker}</a>
                      {tagMeta && <span className={`iflex t11 font-semibold ${tagMeta.textClass}`}><span className={`h-1.5 w-1.5 rounded-full ${tagMeta.dotClass}`} />{tagMeta.label}</span>}
                    </div>
                    <span className={`rounded-md border px-2 py-0.5 t11 font-bold uppercase tracking-wide ${getSentimentBadgeClass(item.sentiment)}`}>{item.sentiment || 'NEUTRAL'}</span>
                  </div>
                  {item.key_takeaway && <p className="select-text mt-2 text-xs font-medium text-emerald-300/90 leading-snug">{renderInline(item.key_takeaway)}</p>}
                  <ul className="select-text mt-2.5 space-y-2 text-xs text-slate-300">
                    {bulletPairs.map(({ bullet, ref }, bIdx) => (
                      <li key={bIdx} className="flex items-start gap-2">
                        <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-emerald-400" />
                        <span className="flex-1 leading-relaxed">
                          <span>{renderInline(bullet)}</span>
                          {ref && isSafeHttpUrl(ref.url) && (
                            <a href={ref.url} target="_blank" rel="noopener noreferrer" title={ref.title ? `${ref.source}: ${ref.title}` : ref.source} className="ml-1.5 iflex-sm rounded border border-slate-700 bg-slate-950/80 px-1.5 py-0.2 align-baseline t10 font-semibold text-emerald-400 hover:border-emerald-500/60 hover:text-emerald-300 transition">
                              <span>{ref.source || 'Source'}</span><ExternalLink className="h-2.5 w-2.5 shrink-0 opacity-80" />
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
          <PaginationBar page={page} totalItems={filtered.length} pageSize={NEWS_PAGE_SIZE} onPageChange={setPage} itemLabel="stocks" />
        </>
      )}
    </div>
  );
};
