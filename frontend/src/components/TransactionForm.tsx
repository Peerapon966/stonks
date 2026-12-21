import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  ArrowDownToLine,
  ArrowUpFromLine,
  Check,
  ChevronDown,
  Coins,
  Loader2,
  Plus,
  Search,
} from 'lucide-react';
import {
  api,
  Currency,
  formatMoney,
  formatSignedMoney,
  HoldingItem,
  isValidStrategyTag,
  STRATEGY_TAG_LIST,
  STRATEGY_TAG_META,
  StrategyTag,
  TickerSearchResult,
  TransactionModalPreset,
  TransactionPreview,
} from '../api';
import {
  getClientValidationError,
  validateCashEventForm,
  validateStockOrderForm,
} from '../utils/transactionValidation';

interface TransactionFormProps {
  currency: Currency;
  fxRate: number;
  holdings?: HoldingItem[];
  preset?: TransactionModalPreset | null;
  onSuccess: () => Promise<void>;
  onPendingInputChange?: (hasPending: boolean) => void;
}

export const TransactionForm: React.FC<TransactionFormProps> = ({
  currency,
  fxRate,
  holdings = [],
  preset = null,
  onSuccess,
  onPendingInputChange,
}) => {
  const [formMode, setFormMode] = useState<'stock' | 'cash'>(preset?.mode || 'stock');
  const [stockSide, setStockSide] = useState<'BUY' | 'SELL'>(
    preset?.side === 'SELL' ? 'SELL' : 'BUY'
  );
  const [cashEvent, setCashEvent] = useState<'DEPOSIT' | 'WITHDRAW' | 'DIVIDEND'>(
    preset?.side === 'WITHDRAW' || preset?.side === 'DIVIDEND' ? preset.side : 'DEPOSIT'
  );

  const [txTicker, setTxTicker] = useState(preset?.ticker || '');
  const [txShares, setTxShares] = useState('');
  const [txPrice, setTxPrice] = useState('');
  const [txFee, setTxFee] = useState('');
  const [cashAmount, setCashAmount] = useState(
    preset?.amountUsd && preset.amountUsd > 0 ? String(preset.amountUsd) : ''
  );
  const [txStrategyTag, setTxStrategyTag] = useState<StrategyTag | ''>('');
  const [txNotes, setTxNotes] = useState(preset?.notes || '');
  const lastSyncedTickerRef = useRef<string>('');

  const ownedHoldings = useMemo(
    () => holdings.filter((h) => h.shares > 1e-8),
    [holdings]
  );

  useEffect(() => {
    if (!preset) return;
    setFormMode(preset.mode);
    if (preset.side === 'BUY' || preset.side === 'SELL') {
      setStockSide(preset.side);
    } else if (
      preset.side === 'DEPOSIT' ||
      preset.side === 'WITHDRAW' ||
      preset.side === 'DIVIDEND'
    ) {
      setCashEvent(preset.side);
    }
    if (preset.ticker !== undefined) setTxTicker(preset.ticker);
    if (preset.amountUsd !== undefined && preset.amountUsd > 0) {
      setCashAmount(String(preset.amountUsd));
    }
    if (preset.notes !== undefined) setTxNotes(preset.notes);
  }, [preset]);

  const matchedHolding = useMemo(() => {
    const clean = txTicker.trim().toUpperCase();
    if (!clean) return null;
    return ownedHoldings.find((h) => h.ticker.toUpperCase() === clean) || null;
  }, [ownedHoldings, txTicker]);

  // When switching to SELL, clear ticker if it is not one of the user's owned holdings
  const handleSwitchStockSide = (nextSide: 'BUY' | 'SELL') => {
    setStockSide(nextSide);
    setTxPreview(null);
    setTxPreviewError(null);
    if (nextSide === 'SELL') {
      const clean = txTicker.trim().toUpperCase();
      const ownsIt = clean && ownedHoldings.some((h) => h.ticker.toUpperCase() === clean);
      if (!ownsIt) {
        setTxTicker('');
        setTxShares('');
      }
    }
  };

  useEffect(() => {
    if (formMode !== 'stock') return;
    const clean = txTicker.trim().toUpperCase();
    if (clean === lastSyncedTickerRef.current) return;
    lastSyncedTickerRef.current = clean;
    if (matchedHolding && isValidStrategyTag(matchedHolding.strategy_tag)) {
      setTxStrategyTag(matchedHolding.strategy_tag);
    } else {
      setTxStrategyTag('');
    }
  }, [txTicker, matchedHolding, formMode]);

  const [tickerSuggestions, setTickerSuggestions] = useState<TickerSearchResult[]>([]);
  const [showSuggestions, setShowSuggestions] = useState(false);
  const [isSearchingTicker, setIsSearchingTicker] = useState(false);
  const tickerDropdownRef = useRef<HTMLDivElement>(null);

  const [txPreview, setTxPreview] = useState<TransactionPreview | null>(null);
  const [txPreviewError, setTxPreviewError] = useState<string | null>(null);
  const [isSubmittingTx, setIsSubmittingTx] = useState(false);
  const [txFeedback, setTxFeedback] = useState<string | null>(null);

  // Filtered owned holdings for SELL dropdown (instant local filter — never shows unowned tickers!)
  const filteredOwnedForSell = useMemo(() => {
    const q = txTicker.trim().toUpperCase();
    if (!q) return ownedHoldings;
    return ownedHoldings.filter((h) => h.ticker.toUpperCase().includes(q));
  }, [ownedHoldings, txTicker]);

  // Immediate client-side guardrails for invalid non-empty inputs
  const clientValidationError = useMemo(
    () =>
      getClientValidationError({
        formMode,
        cashEvent,
        cashAmount,
        stockSide,
        txTicker,
        matchedHolding,
        txShares,
        txPrice,
        txFee,
      }),
    [formMode, cashEvent, cashAmount, stockSide, txTicker, matchedHolding, txShares, txPrice, txFee]
  );

  // Strategy tag is ONLY required on BUY (never force tag selection on SELL)
  const requiresStrategyTag = formMode === 'stock' && stockSide === 'BUY';
  const missingRequiredTag = requiresStrategyTag && !txStrategyTag;
  const activeError = clientValidationError || txPreviewError;

  const { isValid: isStockFormValid, disabledReason: stockDisabledReason } = useMemo(
    () =>
      validateStockOrderForm({
        txTicker,
        stockSide,
        matchedHolding,
        txShares,
        txPrice,
        txFee,
        txStrategyTag,
        activeError,
      }),
    [txTicker, stockSide, matchedHolding, txShares, txPrice, txFee, txStrategyTag, activeError]
  );

  const { isValid: isCashFormValid, disabledReason: cashDisabledReason } = useMemo(
    () =>
      validateCashEventForm({
        cashAmount,
        cashEvent,
        txTicker,
        activeError,
      }),
    [cashAmount, cashEvent, txTicker, activeError]
  );

  useEffect(() => {
    const hasPending =
      formMode === 'stock'
        ? txTicker.trim() !== '' || txShares.trim() !== '' || txPrice.trim() !== ''
        : cashAmount.trim() !== '';
    onPendingInputChange?.(hasPending);
  }, [formMode, txTicker, txShares, txPrice, cashAmount, onPendingInputChange]);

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

  // External ticker search runs ONLY for BUY (SELL strictly uses ownedHoldings locally)
  useEffect(() => {
    if (!showSuggestions || formMode !== 'stock' || stockSide !== 'BUY') {
      setIsSearchingTicker(false);
      return;
    }
    let cancelled = false;
    const timer = setTimeout(async () => {
      setIsSearchingTicker(true);
      try {
        const res = await api.searchTickers(txTicker.trim());
        if (!cancelled) setTickerSuggestions(res.results || []);
      } catch {
        if (!cancelled) setTickerSuggestions([]);
      } finally {
        if (!cancelled) setIsSearchingTicker(false);
      }
    }, 220);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [txTicker, showSuggestions, formMode, stockSide]);

  // Debounced live ledger calculation preview
  useEffect(() => {
    if (clientValidationError) {
      setTxPreview(null);
      setTxPreviewError(null);
      return;
    }

    if (formMode === 'cash') {
      const amt = Number(cashAmount);
      if (cashAmount.trim() === '' || !Number.isFinite(amt) || amt <= 0) {
        setTxPreview(null);
        setTxPreviewError(null);
        return;
      }
      setTxPreviewError(null);
      const timer = setTimeout(async () => {
        try {
          const prev = await api.previewTransaction({
            side: cashEvent,
            ticker: cashEvent === 'DIVIDEND' ? txTicker.trim().toUpperCase() : '',
            amount_usd: amt,
          });
          setTxPreview(prev);
          setTxPreviewError(null);
        } catch (err: unknown) {
          setTxPreview(null);
          setTxPreviewError(err instanceof Error ? err.message : 'Invalid cash entry');
        }
      }, 160);
      return () => clearTimeout(timer);
    }

    const cleanTicker = txTicker.trim().toUpperCase();
    const numShares = Number(txShares);
    const numPrice = Number(txPrice);
    const numFee = txFee.trim() ? Number(txFee) : 0;
    if (
      !cleanTicker ||
      txShares.trim() === '' ||
      !Number.isFinite(numShares) ||
      numShares <= 0 ||
      txPrice.trim() === '' ||
      !Number.isFinite(numPrice) ||
      numPrice <= 0 ||
      !Number.isFinite(numFee) ||
      numFee < 0
    ) {
      setTxPreview(null);
      setTxPreviewError(null);
      return;
    }

    setTxPreviewError(null);
    const timer = setTimeout(async () => {
      try {
        const prev = await api.previewTransaction({
          ticker: cleanTicker,
          side: stockSide,
          shares: numShares,
          price_usd: numPrice,
          fee_usd: numFee,
          strategy_tag: stockSide === 'BUY' ? txStrategyTag || undefined : undefined,
        });
        setTxPreview(prev);
        setTxPreviewError(null);
      } catch (err: unknown) {
        setTxPreview(null);
        setTxPreviewError(err instanceof Error ? err.message : 'Invalid transaction');
      }
    }, 180);

    return () => clearTimeout(timer);
  }, [
    formMode,
    cashEvent,
    cashAmount,
    txTicker,
    stockSide,
    txShares,
    txPrice,
    txFee,
    txStrategyTag,
    clientValidationError,
  ]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (formMode === 'cash' ? !isCashFormValid : !isStockFormValid) return;
    setIsSubmittingTx(true);
    setTxFeedback(null);
    try {
      if (formMode === 'cash') {
        const amt = Number(cashAmount);
        if (!Number.isFinite(amt) || amt <= 0) return;
        const res = await api.submitTransaction({
          side: cashEvent,
          ticker: cashEvent === 'DIVIDEND' ? txTicker.trim().toUpperCase() : '',
          amount_usd: amt,
          notes: txNotes.trim() || undefined,
        });
        setCashAmount('');
        setTxNotes('');
        if (cashEvent === 'DIVIDEND') setTxTicker('');
        setTxPreview(null);
        setTxFeedback(
          `Recorded ${cashEvent} $${res.transaction_result.amount_usd.toLocaleString(undefined, {
            minimumFractionDigits: 2,
            maximumFractionDigits: 2,
          })} → Cash is now $${res.transaction_result.new_cash_usd.toLocaleString(undefined, {
            minimumFractionDigits: 2,
            maximumFractionDigits: 2,
          })}`
        );
      } else {
        const cleanTicker = txTicker.trim().toUpperCase();
        const numShares = Number(txShares);
        const numPrice = Number(txPrice);
        const numFee = txFee.trim() ? Number(txFee) : 0;
        if (!cleanTicker || !Number.isFinite(numShares) || numShares <= 0 || !Number.isFinite(numPrice) || numPrice <= 0) {
          return;
        }
        if (stockSide === 'BUY' && !txStrategyTag) {
          setTxPreviewError(
            'Please choose a Strategy Tag (Core, Satellite, or Trade) before buying.'
          );
          return;
        }
        const res = await api.submitTransaction({
          ticker: cleanTicker,
          side: stockSide,
          shares: numShares,
          price_usd: numPrice,
          fee_usd: !Number.isFinite(numFee) ? 0 : numFee,
          strategy_tag: stockSide === 'BUY' ? txStrategyTag || undefined : undefined,
          notes: txNotes.trim() || undefined,
        });
        const r = res.transaction_result;
        lastSyncedTickerRef.current = '';
        setTxTicker('');
        setTxShares('');
        setTxPrice('');
        setTxFee('');
        setTxStrategyTag('');
        setTxNotes('');
        setTxPreview(null);
        const pnlTxt =
          r.event_type === 'SELL'
            ? ` • Realized P&L: ${r.realized_pnl_usd >= 0 ? '+' : ''}$${r.realized_pnl_usd.toFixed(2)}`
            : '';
        setTxFeedback(
          `Applied ${stockSide} ${numShares} ${cleanTicker} @ $${numPrice.toFixed(2)}${pnlTxt} • Cash: $${r.new_cash_usd.toLocaleString(
            undefined,
            { minimumFractionDigits: 2, maximumFractionDigits: 2 }
          )}`
        );
      }
      await onSuccess();
    } catch (err: unknown) {
      setTxPreviewError(err instanceof Error ? err.message : 'Failed to record transaction');
    } finally {
      setIsSubmittingTx(false);
    }
  };

  return (
    <form
      onSubmit={handleSubmit}
      className="rounded-xl border border-slate-800 bg-slate-950/85 p-4 space-y-4"
    >
      {/* Top Mode Switcher: Stock Order vs Cash & Dividend */}
      <div className="flex rounded-xl border border-slate-800 bg-slate-900 p-1">
        <button
          type="button"
          onClick={() => {
            setFormMode('stock');
            setTxPreview(null);
            setTxPreviewError(null);
          }}
          className={`flex-1 rounded-lg py-1.5 text-xs font-bold transition ${
            formMode === 'stock'
              ? 'bg-emerald-500 text-slate-950 shadow-sm'
              : 'text-slate-400 hover:text-white'
          }`}
        >
          Stock Order (BUY / SELL)
        </button>
        <button
          type="button"
          onClick={() => {
            setFormMode('cash');
            setTxPreview(null);
            setTxPreviewError(null);
          }}
          className={`flex-1 rounded-lg py-1.5 text-xs font-bold transition ${
            formMode === 'cash'
              ? 'bg-sky-500 text-slate-950 shadow-sm'
              : 'text-slate-400 hover:text-white'
          }`}
        >
          Cash &amp; Dividend
        </button>
      </div>

      {formMode === 'cash' ? (
        <div className="space-y-3.5">
          <div className="grid grid-cols-3 gap-2">
            {(
              [
                {
                  id: 'DEPOSIT',
                  label: 'Deposit',
                  icon: ArrowDownToLine,
                  active: 'border-emerald-500/70 bg-emerald-500/20 text-emerald-200',
                },
                {
                  id: 'WITHDRAW',
                  label: 'Withdraw',
                  icon: ArrowUpFromLine,
                  active: 'border-rose-500/70 bg-rose-500/20 text-rose-200',
                },
                {
                  id: 'DIVIDEND',
                  label: 'Dividend',
                  icon: Coins,
                  active: 'border-amber-500/70 bg-amber-500/20 text-amber-200',
                },
              ] as const
            ).map((ev) => {
              const Icon = ev.icon;
              const selected = cashEvent === ev.id;
              return (
                <button
                  key={ev.id}
                  type="button"
                  onClick={() => setCashEvent(ev.id)}
                  className={`flex items-center justify-center gap-1.5 rounded-xl border px-2.5 py-2 text-xs font-bold transition ${
                    selected
                      ? ev.active
                      : 'border-slate-800 bg-slate-900 text-slate-400 hover:border-slate-700 hover:text-slate-200'
                  }`}
                >
                  <Icon className="h-3.5 w-3.5 shrink-0" />
                  <span>{ev.label}</span>
                </button>
              );
            })}
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-12 sm:items-end">
            <div className={cashEvent === 'DIVIDEND' ? 'sm:col-span-5' : 'sm:col-span-6'}>
              <label className="block text-[11px] font-semibold uppercase tracking-wider text-slate-400 mb-1.5">
                Amount (USD)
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
                  value={cashAmount}
                  onWheel={(e) => e.currentTarget.blur()}
                  onChange={(e) => setCashAmount(e.target.value)}
                  placeholder="1000.00"
                  className="h-10 w-full rounded-xl border border-slate-700/90 bg-slate-900 pl-7 pr-3 font-mono text-xs sm:text-sm text-white placeholder-slate-500 focus:border-sky-500 focus:outline-none"
                />
              </div>
            </div>

            {cashEvent === 'DIVIDEND' && (
              <div className="sm:col-span-3">
                <label className="block text-[11px] font-semibold uppercase tracking-wider text-slate-400 mb-1.5">
                  Ticker (Optional)
                </label>
                <input
                  type="text"
                  value={txTicker}
                  onChange={(e) => setTxTicker(e.target.value.toUpperCase())}
                  placeholder="e.g. VOO"
                  maxLength={15}
                  className="h-10 w-full rounded-xl border border-slate-700/90 bg-slate-900 px-3 font-mono text-xs sm:text-sm font-bold uppercase text-white placeholder:font-normal placeholder:normal-case placeholder-slate-500 focus:border-sky-500 focus:outline-none"
                />
              </div>
            )}

            <div className={cashEvent === 'DIVIDEND' ? 'sm:col-span-4' : 'sm:col-span-6'}>
              <label className="block text-[11px] font-semibold uppercase tracking-wider text-slate-400 mb-1.5">
                Note (Optional)
              </label>
              <input
                type="text"
                value={txNotes}
                onChange={(e) => setTxNotes(e.target.value)}
                placeholder={
                  cashEvent === 'DEPOSIT'
                    ? 'e.g. Monthly brokerage transfer'
                    : cashEvent === 'WITHDRAW'
                    ? 'e.g. Transfer back to bank'
                    : 'e.g. Quarterly cash dividend'
                }
                className="h-10 w-full rounded-xl border border-slate-700/90 bg-slate-900 px-3 text-xs sm:text-sm text-white placeholder-slate-500 focus:border-sky-500 focus:outline-none"
              />
            </div>
          </div>

          <div className="flex justify-end">
            <button
              type="submit"
              disabled={isSubmittingTx || !isCashFormValid}
              title={!isCashFormValid ? cashDisabledReason : undefined}
              className={`inline-flex h-10 items-center justify-center gap-1.5 rounded-xl px-5 text-xs sm:text-sm font-bold transition ${
                isSubmittingTx || !isCashFormValid
                  ? 'cursor-not-allowed border border-slate-800 bg-slate-900/90 text-slate-500 shadow-none'
                  : 'bg-sky-500 text-slate-950 shadow-md hover:bg-sky-400'
              }`}
            >
              {isSubmittingTx ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <Plus className="h-4 w-4 stroke-[2.5]" />
              )}
              <span>Record {cashEvent.charAt(0) + cashEvent.slice(1).toLowerCase()}</span>
            </button>
          </div>
        </div>
      ) : (
        <>
          {/* ROW 1: Action (BUY / SELL) + Spacious Ticker / Owned Stock Selector */}
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-12 sm:items-end">
            <div className="sm:col-span-5">
              <label className="block text-[11px] font-semibold uppercase tracking-wider text-slate-400 mb-1.5">
                Action
              </label>
              <div className="flex h-10 items-center rounded-xl border border-slate-700/90 bg-slate-900 p-1">
                <button
                  type="button"
                  onClick={() => handleSwitchStockSide('BUY')}
                  className={`flex-1 h-full rounded-lg text-xs font-bold transition ${
                    stockSide === 'BUY'
                      ? 'bg-emerald-500 text-slate-950 shadow-sm'
                      : 'text-slate-400 hover:text-white'
                  }`}
                >
                  BUY
                </button>
                <button
                  type="button"
                  onClick={() => handleSwitchStockSide('SELL')}
                  className={`flex-1 h-full rounded-lg text-xs font-bold transition ${
                    stockSide === 'SELL'
                      ? 'bg-rose-500 text-white shadow-sm'
                      : 'text-slate-400 hover:text-white'
                  }`}
                >
                  SELL
                </button>
              </div>
            </div>

            {/* Ticker Input: Global Search on BUY, Strictly Owned Holdings Dropdown on SELL */}
            <div className="sm:col-span-7 relative" ref={tickerDropdownRef}>
              <label className="block text-[11px] font-semibold uppercase tracking-wider text-slate-400 mb-1.5">
                {stockSide === 'SELL' ? `Owned Stock (${ownedHoldings.length})` : 'Ticker'}
              </label>
              <div className="relative">
                <input
                  type="text"
                  required
                  disabled={stockSide === 'SELL' && ownedHoldings.length === 0}
                  value={txTicker}
                  onFocus={() => setShowSuggestions(true)}
                  onChange={(e) => {
                    setTxTicker(e.target.value.toUpperCase());
                    setShowSuggestions(true);
                  }}
                  placeholder={
                    stockSide === 'SELL'
                      ? ownedHoldings.length > 0
                        ? 'Select from your holdings...'
                        : 'No holdings to sell'
                      : 'Search US ticker (e.g. NVDA, MELI)'
                  }
                  className="h-10 w-full rounded-xl border border-slate-700/90 bg-slate-900 pl-3 pr-8 text-xs sm:text-sm font-bold uppercase text-white placeholder:font-normal placeholder:normal-case placeholder-slate-500 focus:border-emerald-500 focus:outline-none disabled:opacity-50"
                />
                {stockSide === 'SELL' ? (
                  <ChevronDown className="pointer-events-none absolute right-2.5 top-3 h-4 w-4 text-slate-400" />
                ) : isSearchingTicker ? (
                  <Loader2 className="pointer-events-none absolute right-2.5 top-3 h-4 w-4 animate-spin text-emerald-400" />
                ) : (
                  <Search className="pointer-events-none absolute right-2.5 top-3 h-4 w-4 text-slate-500" />
                )}
              </div>

              {/* SELL Dropdown: ONLY stocks the user currently holds */}
              {showSuggestions && stockSide === 'SELL' && ownedHoldings.length > 0 && (
                <div className="absolute left-0 right-0 top-full z-40 mt-1.5 max-h-60 overflow-y-auto rounded-xl border border-slate-700 bg-slate-900 p-1.5 shadow-2xl">
                  {filteredOwnedForSell.length === 0 ? (
                    <div className="px-2.5 py-3 text-center text-xs text-slate-400">
                      Not in your holdings
                    </div>
                  ) : (
                    filteredOwnedForSell.map((h) => {
                      const tagMeta = isValidStrategyTag(h.strategy_tag)
                        ? STRATEGY_TAG_META[h.strategy_tag]
                        : null;
                      return (
                        <button
                          key={h.ticker}
                          type="button"
                          onClick={() => {
                            setTxTicker(h.ticker);
                            setShowSuggestions(false);
                            const currShares = parseFloat(txShares);
                            if (!isNaN(currShares) && currShares > h.shares) {
                              setTxShares(String(h.shares));
                            }
                          }}
                          className="flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-left text-xs hover:bg-slate-800 transition"
                        >
                          <div className="flex items-center gap-2 min-w-0">
                            <span className="font-mono font-bold text-white">
                              {h.ticker}
                            </span>
                            {tagMeta && (
                              <span className={`text-[10px] font-semibold ${tagMeta.textClass}`}>
                                {tagMeta.label}
                              </span>
                            )}
                          </div>
                          <div className="shrink-0 text-right font-mono text-[11px]">
                            <div className="text-slate-200 font-semibold">{h.shares} sh</div>
                            <div className="text-[10px] text-slate-400">
                              Now ${h.current_price_usd.toFixed(2)}
                            </div>
                          </div>
                        </button>
                      );
                    })
                  )}
                </div>
              )}

              {/* BUY Dropdown: Global US Stock Search */}
              {showSuggestions && stockSide === 'BUY' && tickerSuggestions.length > 0 && (
                <div className="absolute left-0 right-0 top-full z-40 mt-1.5 max-h-60 overflow-y-auto rounded-xl border border-slate-700 bg-slate-900 p-1.5 shadow-2xl">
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
                        <div className="font-mono font-bold text-emerald-300">{item.symbol}</div>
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
          </div>

          {/* ROW 2: Spacious 3-Column Numeric Inputs (Shares | Price | Fee — never squished!) */}
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3 sm:items-end">
            <div>
              <div className="mb-1.5 flex items-center justify-between gap-2">
                <label className="whitespace-nowrap text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                  Shares
                </label>
                {stockSide === 'SELL' && matchedHolding && (
                  <button
                    type="button"
                    onClick={() => setTxShares(String(matchedHolding.shares))}
                    title={`Sell all ${matchedHolding.shares} shares of ${matchedHolding.ticker}`}
                    className="whitespace-nowrap rounded bg-rose-500/15 border border-rose-500/35 px-2 py-0.5 font-mono text-[10px] font-bold text-rose-300 hover:bg-rose-500/25 transition"
                  >
                    Max {matchedHolding.shares}
                  </button>
                )}
              </div>
              <input
                type="number"
                step="any"
                min="0"
                max={stockSide === 'SELL' && matchedHolding ? matchedHolding.shares : undefined}
                required
                value={txShares}
                onWheel={(e) => e.currentTarget.blur()}
                onChange={(e) => setTxShares(e.target.value)}
                placeholder={
                  stockSide === 'SELL' && matchedHolding
                    ? `Max ${matchedHolding.shares}`
                    : 'e.g. 2 or 0.75'
                }
                className={`h-10 w-full rounded-xl border bg-slate-900 px-3 text-xs sm:text-sm font-mono text-white placeholder-slate-500 focus:outline-none ${
                  txShares.trim() !== '' &&
                  (!Number.isFinite(Number(txShares)) ||
                    Number(txShares) < 0 ||
                    (stockSide === 'SELL' &&
                      !!matchedHolding &&
                      Number(txShares) > matchedHolding.shares + 1e-8))
                    ? 'border-rose-500/80 focus:border-rose-400'
                    : 'border-slate-700/90 focus:border-emerald-500'
                }`}
              />
            </div>

            <div>
              <div className="mb-1.5 flex items-center justify-between gap-2">
                <label className="whitespace-nowrap text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                  Price (USD)
                </label>
                {matchedHolding && matchedHolding.current_price_usd > 0 && (
                  <button
                    type="button"
                    onClick={() => setTxPrice(matchedHolding.current_price_usd.toFixed(2))}
                    title="Click to fill current market price"
                    className="whitespace-nowrap rounded bg-slate-800/90 border border-slate-700/80 px-1.5 py-0.5 font-mono text-[10px] text-slate-300 hover:border-emerald-500/50 hover:text-emerald-300 transition"
                  >
                    Now ${matchedHolding.current_price_usd.toFixed(2)}
                  </button>
                )}
              </div>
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
                  onWheel={(e) => e.currentTarget.blur()}
                  onChange={(e) => setTxPrice(e.target.value)}
                  placeholder="210.00"
                  className="h-10 w-full rounded-xl border border-slate-700/90 bg-slate-900 pl-7 pr-3 text-xs sm:text-sm font-mono text-white placeholder-slate-500 focus:border-emerald-500 focus:outline-none"
                />
              </div>
            </div>

            <div>
              <label className="block whitespace-nowrap text-[11px] font-semibold uppercase tracking-wider text-slate-400 mb-1.5">
                Fee (USD)
              </label>
              <div className="relative">
                <span className="pointer-events-none absolute left-3 top-2.5 font-mono text-xs sm:text-sm text-slate-500">
                  $
                </span>
                <input
                  type="number"
                  step="any"
                  min="0"
                  value={txFee}
                  onWheel={(e) => e.currentTarget.blur()}
                  onChange={(e) => setTxFee(e.target.value)}
                  placeholder="0.00"
                  className="h-10 w-full rounded-xl border border-slate-700/90 bg-slate-900 pl-7 pr-3 text-xs sm:text-sm font-mono text-white placeholder-slate-500 focus:border-emerald-500 focus:outline-none"
                />
              </div>
            </div>
          </div>

          {/* ROW 2: Strategy Bucket Picker — Shown ONLY on BUY (never forced on SELL!) */}
          {stockSide === 'BUY' && (
            <div>
              <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2">
                <label className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                  Holding Strategy Tag <span className="text-rose-400">*</span>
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
          )}

          {/* ROW 3: Note + Submit */}
          <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-12 sm:items-end">
            <div className="sm:col-span-9">
              <label className="block truncate text-[11px] font-semibold uppercase tracking-wider text-slate-400 mb-1.5">
                {stockSide === 'SELL'
                  ? 'Exit Reason / Lesson Note (Optional)'
                  : 'Strategy Note for AI Advisor (Optional)'}
              </label>
              <input
                type="text"
                value={txNotes}
                onChange={(e) => setTxNotes(e.target.value)}
                placeholder={
                  stockSide === 'SELL'
                    ? 'e.g. Hit profit target, trimmed before earnings, cut stop-loss'
                    : 'e.g. Accumulate below $195, trim above $240, exit before earnings'
                }
                className="h-10 w-full rounded-xl border border-slate-700/90 bg-slate-900 px-3 text-xs sm:text-sm text-white placeholder-slate-500 focus:border-emerald-500 focus:outline-none"
              />
            </div>

            <div className="sm:col-span-3">
              <button
                type="submit"
                disabled={isSubmittingTx || !isStockFormValid}
                title={!isStockFormValid ? stockDisabledReason : undefined}
                className={`flex h-10 w-full items-center justify-center gap-1.5 rounded-xl px-4 text-xs sm:text-sm font-bold transition ${
                  isSubmittingTx || !isStockFormValid
                    ? 'cursor-not-allowed border border-slate-800 bg-slate-900/90 text-slate-500 shadow-none'
                    : stockSide === 'SELL'
                    ? 'bg-rose-500 text-white shadow-md hover:bg-rose-400'
                    : 'bg-emerald-500 text-slate-950 shadow-md hover:bg-emerald-400'
                }`}
              >
                {isSubmittingTx ? (
                  <Loader2 className="h-4 w-4 animate-spin" />
                ) : (
                  <Plus className="h-4 w-4 stroke-[2.5]" />
                )}
                <span>Apply {stockSide}</span>
              </button>
            </div>
          </div>
        </>
      )}

      {/* Live Asset & Cash Ledger Preview Banner */}
      {txPreview && (
        <div
          className={`rounded-xl border p-3 text-xs space-y-1.5 ${
            txPreview.is_cash_negative
              ? 'border-amber-500/45 bg-amber-500/10'
              : 'border-emerald-500/30 bg-emerald-500/10'
          }`}
        >
          {txPreview.event_type === 'BUY' || txPreview.event_type === 'SELL' ? (
            <div className="flex flex-wrap items-center justify-between gap-2 text-slate-200">
              <div>
                <span className="font-bold text-emerald-300">
                  Holding ({txPreview.ticker}):
                </span>{' '}
                <span className="font-mono text-slate-300">{txPreview.old_shares} sh</span>
                {' → '}
                <span className="font-mono font-bold text-white">
                  {txPreview.new_shares <= 1e-8
                    ? 'Closed (0 sh)'
                    : `${txPreview.new_shares} sh @ $${txPreview.new_avg_cost_usd.toFixed(4)}`}
                </span>
              </div>
              {txPreview.event_type === 'SELL' && (
                <div className="font-mono font-bold">
                  Realized P&amp;L:{' '}
                  <span
                    className={
                      txPreview.realized_pnl_usd >= 0 ? 'text-emerald-400' : 'text-rose-400'
                    }
                  >
                    {formatSignedMoney(txPreview.realized_pnl_usd, currency, fxRate)}
                  </span>
                </div>
              )}
            </div>
          ) : null}

          <div className="flex flex-wrap items-center justify-between gap-2 text-slate-300">
            <div>
              <span className="font-semibold text-slate-200">Auto Cash Impact:</span>{' '}
              <span className="font-mono">
                {formatMoney(txPreview.old_cash_usd, currency, fxRate)}
              </span>{' '}
              <span
                className={`font-mono font-semibold ${
                  txPreview.cash_delta_usd >= 0 ? 'text-emerald-300' : 'text-rose-300'
                }`}
              >
                ({formatSignedMoney(txPreview.cash_delta_usd, currency, fxRate)})
              </span>
              {' → '}
              <span
                className={`font-mono font-bold ${
                  txPreview.is_cash_negative ? 'text-amber-300' : 'text-white'
                }`}
              >
                {formatMoney(txPreview.new_cash_usd, currency, fxRate)}
              </span>
            </div>
          </div>

          {txPreview.is_cash_negative && (
            <div className="flex items-center gap-1.5 text-[11px] font-medium text-amber-200 pt-0.5">
              <AlertTriangle className="h-3.5 w-3.5 text-amber-400 shrink-0" />
              <span>
                Cash will become negative ({formatMoney(txPreview.new_cash_usd, currency, fxRate)}). Allowed if you haven&apos;t registered your deposit yet — an alert will remind you to reconcile.
              </span>
            </div>
          )}
        </div>
      )}

      {activeError && (
        <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 p-2.5 text-xs text-rose-300">
          {activeError}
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
