import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Check, Loader2, Plus, Search } from 'lucide-react';
import {
  api,
  HoldingItem,
  isValidStrategyTag,
  STRATEGY_TAG_LIST,
  STRATEGY_TAG_META,
  StrategyTag,
  TickerSearchResult,
  TransactionPreview,
} from '../api';

interface TransactionFormProps {
  fxRate: number;
  holdings?: HoldingItem[];
  onSuccess: () => Promise<void>;
  onPendingInputChange?: (hasPending: boolean) => void;
}

export const TransactionForm: React.FC<TransactionFormProps> = ({
  fxRate,
  holdings = [],
  onSuccess,
  onPendingInputChange,
}) => {
  const [txTicker, setTxTicker] = useState('');
  const [txSide, setTxSide] = useState<'BUY' | 'SELL'>('BUY');
  const [txShares, setTxShares] = useState('');
  const [txPrice, setTxPrice] = useState('');
  const [txStrategyTag, setTxStrategyTag] = useState<StrategyTag | ''>('');
  const [txNotes, setTxNotes] = useState('');
  const lastSyncedTickerRef = useRef<string>('');

  const matchedHolding = useMemo(() => {
    const clean = txTicker.trim().toUpperCase();
    if (!clean) return null;
    return holdings.find((h) => h.ticker.toUpperCase() === clean) || null;
  }, [holdings, txTicker]);

  // Auto-fill existing holding's tag when typing an already-owned ticker;
  // ALWAYS clear to unselected ('') for brand-new tickers so user explicitly plans before investing.
  useEffect(() => {
    const clean = txTicker.trim().toUpperCase();
    if (clean === lastSyncedTickerRef.current) return;
    lastSyncedTickerRef.current = clean;
    if (matchedHolding && isValidStrategyTag(matchedHolding.strategy_tag)) {
      setTxStrategyTag(matchedHolding.strategy_tag);
    } else {
      setTxStrategyTag('');
    }
  }, [txTicker, matchedHolding]);

  // Searchable Ticker Autocomplete state
  const [tickerSuggestions, setTickerSuggestions] = useState<TickerSearchResult[]>([]);
  const [showSuggestions, setShowSuggestions] = useState(false);
  const [isSearchingTicker, setIsSearchingTicker] = useState(false);
  const tickerDropdownRef = useRef<HTMLDivElement>(null);

  // Calculation preview state
  const [txPreview, setTxPreview] = useState<TransactionPreview | null>(null);
  const [txPreviewError, setTxPreviewError] = useState<string | null>(null);
  const [isSubmittingTx, setIsSubmittingTx] = useState(false);
  const [txFeedback, setTxFeedback] = useState<string | null>(null);

  // Require an explicit strategy tag whenever the resulting position stays open (> 0 shares)
  const requiresStrategyTag = useMemo(() => {
    if (txSide === 'BUY') return true;
    // Partial SELL still keeps shares open; full SELL closes position so no tag needed
    if (txPreview && txPreview.new_shares <= 1e-8) return false;
    return !matchedHolding || !isValidStrategyTag(matchedHolding.strategy_tag);
  }, [txSide, txPreview, matchedHolding]);

  const missingRequiredTag = requiresStrategyTag && !txStrategyTag;

  useEffect(() => {
    const hasPending =
      txTicker.trim() !== '' || txShares.trim() !== '' || txPrice.trim() !== '';
    onPendingInputChange?.(hasPending);
  }, [txTicker, txShares, txPrice, onPendingInputChange]);

  // Close suggestions dropdown on outside click
  useEffect(() => {
    const handleClickOutside = (e: MouseEvent) => {
      if (
        tickerDropdownRef.current &&
        !tickerDropdownRef.current.contains(e.target as Node)
      ) {
        setShowSuggestions(false);
      }
    };
    document.addEventListener('mousedown', handleClickOutside);
    return () => document.removeEventListener('mousedown', handleClickOutside);
  }, []);

  // Debounced ticker search
  useEffect(() => {
    if (!showSuggestions) return;
    const timer = setTimeout(async () => {
      setIsSearchingTicker(true);
      try {
        const res = await api.searchTickers(txTicker.trim());
        setTickerSuggestions(res.results || []);
      } catch {
        setTickerSuggestions([]);
      } finally {
        setIsSearchingTicker(false);
      }
    }, 220);

    return () => clearTimeout(timer);
  }, [txTicker, showSuggestions]);

  // Debounced transaction calculation preview
  useEffect(() => {
    const cleanTicker = txTicker.trim().toUpperCase();
    const numShares = parseFloat(txShares);
    const numPrice = parseFloat(txPrice);
    if (!cleanTicker || isNaN(numShares) || numShares <= 0 || isNaN(numPrice) || numPrice < 0) {
      setTxPreview(null);
      setTxPreviewError(null);
      return;
    }

    const timer = setTimeout(async () => {
      try {
        const prev = await api.previewTransaction({
          ticker: cleanTicker,
          side: txSide,
          shares: numShares,
          price_usd: numPrice,
        });
        setTxPreview(prev);
        setTxPreviewError(null);
      } catch (err: unknown) {
        setTxPreview(null);
        setTxPreviewError(err instanceof Error ? err.message : 'Invalid transaction');
      }
    }, 180);

    return () => clearTimeout(timer);
  }, [txTicker, txSide, txShares, txPrice]);

  const handleApplyTransaction = async (e: React.FormEvent) => {
    e.preventDefault();
    const cleanTicker = txTicker.trim().toUpperCase();
    const numShares = parseFloat(txShares);
    const numPrice = parseFloat(txPrice);
    if (!cleanTicker || isNaN(numShares) || numShares <= 0 || isNaN(numPrice) || numPrice < 0) {
      return;
    }
    if (missingRequiredTag) {
      setTxPreviewError(
        'Pick a strategy tag (Core, Satellite, or Trade) before investing — no default bucket.'
      );
      return;
    }

    setIsSubmittingTx(true);
    setTxFeedback(null);
    try {
      const res = await api.submitTransaction({
        ticker: cleanTicker,
        side: txSide,
        shares: numShares,
        price_usd: numPrice,
        strategy_tag: txStrategyTag || undefined,
        notes: txNotes.trim() ? txNotes.trim() : undefined,
      });
      setTxFeedback(
        `Saved ${res.transaction_result.side} ${numShares} ${cleanTicker} @ $${numPrice.toFixed(
          2
        )} → Net: ${res.transaction_result.new_shares} shares @ $${res.transaction_result.new_avg_cost_usd.toFixed(
          2
        )} avg ($${res.transaction_result.new_net_cost_usd.toFixed(2)})`
      );
      setTxTicker('');
      setTxShares('');
      setTxPrice('');
      setTxStrategyTag('');
      lastSyncedTickerRef.current = '';
      setTxNotes('');
      setTxPreview(null);
      await onSuccess();
    } catch (err: unknown) {
      setTxPreviewError(err instanceof Error ? err.message : 'Transaction failed');
    } finally {
      setIsSubmittingTx(false);
    }
  };

  return (
    <form
      onSubmit={handleApplyTransaction}
      className="rounded-xl border border-slate-800 bg-slate-950/80 p-4 sm:p-5 space-y-4"
    >
      {/* ROW 1: Side | Ticker Search | Shares | Price (USD) — All uniform h-10 & baseline-aligned */}
      <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-12">
        {/* Side (BUY / SELL) */}
        <div className="sm:col-span-3">
          <label className="block truncate text-[11px] font-semibold uppercase tracking-wider text-slate-400 mb-1.5">
            Action
          </label>
          <div className="grid h-10 grid-cols-2 rounded-xl border border-slate-700/90 bg-slate-900 p-1">
            <button
              type="button"
              onClick={() => setTxSide('BUY')}
              className={`rounded-lg text-xs font-bold transition ${
                txSide === 'BUY'
                  ? 'bg-emerald-500 text-slate-950 shadow-sm'
                  : 'text-slate-400 hover:text-white'
              }`}
            >
              BUY
            </button>
            <button
              type="button"
              onClick={() => setTxSide('SELL')}
              className={`rounded-lg text-xs font-bold transition ${
                txSide === 'SELL'
                  ? 'bg-rose-500 text-white shadow-sm'
                  : 'text-slate-400 hover:text-white'
              }`}
            >
              SELL
            </button>
          </div>
        </div>

        {/* Searchable Ticker Input + Autocomplete Dropdown */}
        <div className="sm:col-span-3 relative" ref={tickerDropdownRef}>
          <label className="block truncate text-[11px] font-semibold uppercase tracking-wider text-slate-400 mb-1.5">
            Ticker
          </label>
          <div className="relative">
            <input
              type="text"
              required
              value={txTicker}
              onFocus={() => setShowSuggestions(true)}
              onChange={(e) => {
                setTxTicker(e.target.value.toUpperCase());
                setShowSuggestions(true);
              }}
              placeholder="e.g. NVDA, MELI"
              className="h-10 w-full rounded-xl border border-slate-700/90 bg-slate-900 pl-3 pr-8 text-xs sm:text-sm font-bold uppercase text-white placeholder:font-normal placeholder:normal-case placeholder-slate-500 focus:border-emerald-500 focus:outline-none"
            />
            {isSearchingTicker ? (
              <Loader2 className="pointer-events-none absolute right-2.5 top-3 h-4 w-4 animate-spin text-emerald-400" />
            ) : (
              <Search className="pointer-events-none absolute right-2.5 top-3 h-4 w-4 text-slate-500" />
            )}
          </div>

          {showSuggestions && tickerSuggestions.length > 0 && (
            <div className="absolute left-0 top-full z-40 mt-1.5 w-72 max-h-60 overflow-y-auto rounded-xl border border-slate-700 bg-slate-900 p-1.5 shadow-2xl">
              {tickerSuggestions.map((item) => (
                <button
                  key={`${item.symbol}-${item.exchange}`}
                  type="button"
                  onClick={() => {
                    setTxTicker(item.symbol);
                    setShowSuggestions(false);
                  }}
                  className="flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-left text-xs hover:bg-slate-800 transition"
                >
                  <div className="min-w-0">
                    <div className="font-mono font-bold text-emerald-300">
                      {item.symbol}
                    </div>
                    <div className="truncate text-[11px] text-slate-300">
                      {item.name}
                    </div>
                  </div>
                  <span className="shrink-0 rounded bg-slate-800 px-1.5 py-0.5 text-[10px] font-mono text-slate-400">
                    {item.exchange}
                  </span>
                </button>
              ))}
            </div>
          )}
        </div>

        {/* Shares */}
        <div className="sm:col-span-3">
          <label className="block truncate text-[11px] font-semibold uppercase tracking-wider text-slate-400 mb-1.5">
            Shares
          </label>
          <input
            type="number"
            step="any"
            min="0.000001"
            required
            value={txShares}
            onChange={(e) => setTxShares(e.target.value)}
            placeholder="e.g. 0.75"
            className="h-10 w-full rounded-xl border border-slate-700/90 bg-slate-900 px-3 text-xs sm:text-sm font-mono text-white placeholder-slate-500 focus:border-emerald-500 focus:outline-none"
          />
        </div>

        {/* Price / Share */}
        <div className="sm:col-span-3">
          <label className="block truncate text-[11px] font-semibold uppercase tracking-wider text-slate-400 mb-1.5">
            Price / Share (USD)
          </label>
          <div className="relative">
            <span className="pointer-events-none absolute left-3 top-2.5 font-mono text-xs sm:text-sm text-slate-500">
              $
            </span>
            <input
              type="number"
              step="any"
              min="0"
              required
              value={txPrice}
              onChange={(e) => setTxPrice(e.target.value)}
              placeholder="2010.00"
              className="h-10 w-full rounded-xl border border-slate-700/90 bg-slate-900 pl-7 pr-3 text-xs sm:text-sm font-mono text-white placeholder-slate-500 focus:border-emerald-500 focus:outline-none"
            />
          </div>
        </div>
      </div>

      {/* ROW 2: Required Strategy Bucket Picker (No default — must explicitly choose) */}
      <div>
        <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2">
          <label className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
            Holding Strategy Tag{' '}
            {requiresStrategyTag && <span className="text-rose-400">*</span>}
          </label>
          <span
            className={`text-[11px] ${
              missingRequiredTag ? 'text-amber-300/90' : 'text-slate-500'
            }`}
          >
            {matchedHolding && isValidStrategyTag(matchedHolding.strategy_tag)
              ? `Current bucket: ${STRATEGY_TAG_META[matchedHolding.strategy_tag].label} — switch if your plan changed`
              : missingRequiredTag
              ? 'Required: choose your holding horizon before investing'
              : 'Selected strategy bucket'}
          </span>
        </div>
        <div className="grid grid-cols-3 gap-2">
          {STRATEGY_TAG_LIST.map((tagId) => {
            const meta = STRATEGY_TAG_META[tagId];
            const isSelected = txStrategyTag === tagId;
            return (
              <button
                key={tagId}
                type="button"
                onClick={() => {
                  setTxStrategyTag(tagId);
                  if (txPreviewError && txPreviewError.toLowerCase().includes('strategy')) {
                    setTxPreviewError(null);
                  }
                }}
                className={`flex flex-col items-center justify-center rounded-xl border px-2.5 py-2 text-center transition ${
                  isSelected
                    ? meta.activeClass
                    : 'border-slate-800 bg-slate-900/90 text-slate-400 hover:border-slate-700 hover:text-slate-200'
                }`}
              >
                <span className="text-xs font-bold leading-tight">{meta.label}</span>
                <span className="mt-0.5 text-[10px] opacity-80 leading-tight">
                  {meta.horizon}
                </span>
              </button>
            );
          })}
        </div>
      </div>

      {/* ROW 3: Strategy Note + Submit Button (Strictly contained within 12-col grid) */}
      <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-12 sm:items-end">
        <div className="sm:col-span-9">
          <label className="block truncate text-[11px] font-semibold uppercase tracking-wider text-slate-400 mb-1.5">
            Strategy Note for AI Advisor (Optional)
          </label>
          <input
            type="text"
            value={txNotes}
            onChange={(e) => setTxNotes(e.target.value)}
            placeholder="e.g. Accumulate below $1,950, trim above $2,150, exit before earnings"
            className="h-10 w-full rounded-xl border border-slate-700/90 bg-slate-900 px-3 text-xs sm:text-sm text-white placeholder-slate-500 focus:border-emerald-500 focus:outline-none"
          />
        </div>

        <div className="sm:col-span-3">
          <button
            type="submit"
            disabled={isSubmittingTx || !!txPreviewError || missingRequiredTag}
            title={
              missingRequiredTag
                ? 'Select a Strategy Tag (Core, Satellite, or Trade) first'
                : undefined
            }
            className="flex h-10 w-full items-center justify-center gap-1.5 rounded-xl bg-emerald-500 px-4 text-xs sm:text-sm font-bold text-slate-950 shadow-md shadow-emerald-500/10 hover:bg-emerald-400 disabled:opacity-40 transition"
          >
            {isSubmittingTx ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <Plus className="h-4 w-4 stroke-[2.5]" />
            )}
            <span>Apply Trade</span>
          </button>
        </div>
      </div>

      {/* Live Calculation Preview Banner */}
      {txPreview && (
        <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 p-3 text-xs flex flex-wrap items-center justify-between gap-2">
          <div className="text-slate-300">
            <span className="font-bold text-emerald-300">
              Auto-Calculation Preview ({txPreview.ticker}):
            </span>{' '}
            Old:{' '}
            <span className="font-mono">
              {txPreview.old_shares} sh @ ${txPreview.old_avg_cost_usd.toFixed(2)} ($
              {txPreview.old_net_cost_usd.toFixed(2)})
            </span>
            {'  →  '}
            New Net Holding:{' '}
            <span className="font-mono font-bold text-white">
              {txPreview.new_shares} shares @ ${txPreview.new_avg_cost_usd.toFixed(4)}/sh
            </span>
          </div>
          <div className="font-mono font-bold text-emerald-300">
            New Net Cost: ${txPreview.new_net_cost_usd.toFixed(2)} (฿
            {(txPreview.new_net_cost_usd * fxRate).toLocaleString(undefined, {
              maximumFractionDigits: 0,
            })}
            )
          </div>
        </div>
      )}

      {txPreviewError && (
        <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 p-2.5 text-xs text-rose-300">
          {txPreviewError}
        </div>
      )}

      {txFeedback && (
        <div className="rounded-xl border border-emerald-500/40 bg-emerald-500/10 p-2.5 text-xs text-emerald-300 flex items-center gap-1.5">
          <Check className="h-4 w-4 shrink-0" />
          <span>{txFeedback}</span>
        </div>
      )}
    </form>
  );
};
