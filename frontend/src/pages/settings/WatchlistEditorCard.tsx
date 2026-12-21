import React, { useEffect, useRef, useState } from 'react';
import { Compass, ExternalLink, Loader2, Plus, Search, X } from 'lucide-react';
import { api, getTradingViewChartUrl, TickerSearchResult, WatchlistItem } from '../../api';

interface WatchlistEditorCardProps {
  watchlistProp?: WatchlistItem[];
  onPortfolioChanged: () => Promise<void>;
}

export const WatchlistEditorCard: React.FC<WatchlistEditorCardProps> = ({
  watchlistProp,
  onPortfolioChanged,
}) => {
  const [watchlist, setWatchlist] = useState<WatchlistItem[]>(() => watchlistProp || []);
  const [watchTickerInput, setWatchTickerInput] = useState('');
  const [watchNoteInput, setWatchNoteInput] = useState('');
  const [isSavingWatch, setIsSavingWatch] = useState(false);
  const [watchError, setWatchError] = useState<string | null>(null);
  const [watchSuggestions, setWatchSuggestions] = useState<TickerSearchResult[]>([]);
  const [showWatchSuggestions, setShowWatchSuggestions] = useState(false);
  const [isSearchingWatchTicker, setIsSearchingWatchTicker] = useState(false);
  const watchDropdownRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (watchlistProp) {
      setWatchlist(watchlistProp);
    }
  }, [watchlistProp]);

  useEffect(() => {
    if (watchlistProp) return;
    let active = true;
    api
      .getWatchlist()
      .then((res) => {
        if (active) setWatchlist(res.items || []);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [watchlistProp]);

  useEffect(() => {
    const handleClickOutside = (e: MouseEvent) => {
      if (
        watchDropdownRef.current &&
        !watchDropdownRef.current.contains(e.target as Node)
      ) {
        setShowWatchSuggestions(false);
      }
    };
    document.addEventListener('mousedown', handleClickOutside);
    return () => document.removeEventListener('mousedown', handleClickOutside);
  }, []);

  useEffect(() => {
    if (!showWatchSuggestions) return;
    let cancelled = false;
    const timer = setTimeout(async () => {
      setIsSearchingWatchTicker(true);
      try {
        const res = await api.searchTickers(watchTickerInput.trim());
        if (!cancelled) setWatchSuggestions(res.results || []);
      } catch {
        if (!cancelled) setWatchSuggestions([]);
      } finally {
        if (!cancelled) setIsSearchingWatchTicker(false);
      }
    }, 220);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [watchTickerInput, showWatchSuggestions]);

  const handleAddWatchlistItem = async (e: React.FormEvent) => {
    e.preventDefault();
    const sym = watchTickerInput.trim().toUpperCase();
    if (!sym) return;
    setIsSavingWatch(true);
    setWatchError(null);
    setShowWatchSuggestions(false);
    try {
      const res = await api.addWatchlistItem(sym, watchNoteInput.trim());
      setWatchlist(res.items || []);
      setWatchTickerInput('');
      setWatchNoteInput('');
      await onPortfolioChanged();
    } catch (err: unknown) {
      setWatchError(
        err instanceof Error ? err.message : 'Failed to add ticker to watchlist.'
      );
    } finally {
      setIsSavingWatch(false);
    }
  };

  const handleRemoveWatchlistItem = async (ticker: string) => {
    setWatchError(null);
    try {
      const res = await api.deleteWatchlistItem(ticker);
      setWatchlist(res.items || []);
      await onPortfolioChanged();
    } catch (err: unknown) {
      setWatchError(err instanceof Error ? err.message : 'Failed to remove ticker.');
    }
  };

  return (
    <div className="rounded-xl border border-slate-800 bg-slate-950/75 p-4 space-y-3">
      <div>
        <div className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-300">
          <Compass className="h-3.5 w-3.5 text-sky-400" />
          Watchlist / Opportunity Radar ({watchlist.length}/20)
        </div>
        <p className="mt-0.5 text-[11px] text-slate-500">
          Tickers you&apos;re keeping an eye on. Checked alongside the market scanner whenever you click <strong>Scout Ideas</strong> in AI Chat.
        </p>
      </div>

      <form
        onSubmit={handleAddWatchlistItem}
        className="flex flex-col gap-2 sm:flex-row sm:items-center"
      >
        <div className="relative w-full sm:w-44" ref={watchDropdownRef}>
          <input
            type="text"
            value={watchTickerInput}
            onFocus={() => setShowWatchSuggestions(true)}
            onChange={(e) => {
              setWatchTickerInput(e.target.value.toUpperCase());
              setShowWatchSuggestions(true);
              setWatchError(null);
            }}
            placeholder="Search ticker (e.g. NVDA)"
            maxLength={15}
            className="h-9 w-full rounded-lg border border-slate-700/90 bg-slate-900 pl-3 pr-8 font-mono text-xs font-bold uppercase text-white placeholder:font-normal placeholder:normal-case placeholder-slate-500 focus:border-sky-500 focus:outline-none"
          />
          {isSearchingWatchTicker ? (
            <Loader2 className="pointer-events-none absolute right-2.5 top-2.5 h-4 w-4 animate-spin text-sky-400" />
          ) : (
            <Search className="pointer-events-none absolute right-2.5 top-2.5 h-3.5 w-3.5 text-slate-500" />
          )}

          {showWatchSuggestions && watchSuggestions.length > 0 && (
            <div className="absolute left-0 top-full z-40 mt-1.5 w-72 max-h-60 overflow-y-auto rounded-xl border border-slate-700 bg-slate-900 p-1.5 shadow-2xl">
              {watchSuggestions.map((item) => (
                <button
                  key={`${item.symbol}-${item.exchange}`}
                  type="button"
                  onClick={() => {
                    setWatchTickerInput(item.symbol);
                    setShowWatchSuggestions(false);
                    setWatchError(null);
                  }}
                  className="flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-left text-xs hover:bg-slate-800 transition"
                >
                  <div className="min-w-0">
                    <div className="font-mono font-bold text-sky-300">{item.symbol}</div>
                    <div className="truncate text-[11px] text-slate-300">{item.name}</div>
                  </div>
                  <span className="shrink-0 rounded bg-slate-800 px-1.5 py-0.5 text-[10px] font-mono text-slate-400">
                    {item.exchange}
                  </span>
                </button>
              ))}
            </div>
          )}
        </div>

        <input
          type="text"
          value={watchNoteInput}
          onChange={(e) => setWatchNoteInput(e.target.value)}
          placeholder="Optional note (e.g. wait for pullback under $130)"
          maxLength={300}
          className="h-9 flex-1 rounded-lg border border-slate-700/90 bg-slate-900 px-3 text-xs text-white placeholder-slate-500 focus:border-sky-500 focus:outline-none"
        />

        <button
          type="submit"
          disabled={isSavingWatch || !watchTickerInput.trim()}
          className="inline-flex h-9 shrink-0 items-center justify-center gap-1.5 rounded-lg border border-sky-500/40 bg-sky-500/15 px-3.5 text-xs font-bold text-sky-300 hover:bg-sky-500/25 disabled:opacity-40 transition"
        >
          {isSavingWatch ? (
            <Loader2 className="h-3.5 w-3.5 animate-spin" />
          ) : (
            <Plus className="h-3.5 w-3.5" />
          )}
          <span>Add</span>
        </button>
      </form>

      {watchError && (
        <div className="text-[11px] font-medium text-rose-400">{watchError}</div>
      )}

      {watchlist.length === 0 ? (
        <div className="rounded-lg border border-dashed border-slate-800/90 px-3 py-2.5 text-[11px] text-slate-500">
          No watchlist tickers yet — Scout Ideas will still scan liquid US leaders automatically, or add your own names above.
        </div>
      ) : (
        <div className="flex flex-wrap gap-2">
          {watchlist.map((w) => (
            <div
              key={w.ticker}
              className="inline-flex items-center gap-2 rounded-lg border border-slate-800 bg-slate-900/90 px-2.5 py-1.5 text-xs"
            >
              <a
                href={getTradingViewChartUrl(w.ticker, w.tv_exchange)}
                target="_blank"
                rel="noopener noreferrer"
                title={`Open ${w.ticker} chart on TradingView`}
                className="inline-flex items-center gap-1 font-mono font-bold text-sky-300 hover:text-sky-200 transition"
              >
                {w.ticker}
                <ExternalLink className="h-2.5 w-2.5 opacity-70" />
              </a>
              {w.notes && (
                <span className="max-w-[200px] truncate text-[11px] text-slate-400">
                  {w.notes}
                </span>
              )}
              <button
                type="button"
                onClick={() => handleRemoveWatchlistItem(w.ticker)}
                title={`Remove ${w.ticker}`}
                className="text-slate-500 hover:text-rose-400 transition"
              >
                <X className="h-3 w-3" />
              </button>
            </div>
          ))}
        </div>
      )}
    </div>
  );
};
