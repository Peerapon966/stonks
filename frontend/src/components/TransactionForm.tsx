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
} from './icons';
import {
  api,
  Currency,
  formatMoney,
  formatNativeCurrency,
  formatSignedMoney,
  HoldingItem,
  isValidStrategyTag,
  LedgerTransactionInput,
  pnlTextClass,
  STRATEGY_TAG_LIST,
  STRATEGY_TAG_META,
  StrategyTag,
  TransactionModalPreset,
  TransactionPreview,
} from '../api';
import { validateTransactionForm } from '../utils/transactionValidation';
import { TickerAutocompleteInput } from './TickerAutocompleteInput';
import { useDismiss } from '../hooks/useCommon';

interface TransactionFormProps {
  currency: Currency;
  fxRate: number;
  holdings?: HoldingItem[];
  preset?: TransactionModalPreset | null;
  onSuccess: () => Promise<void>;
}

const LBL = 'block text-[11px] font-semibold uppercase tracking-wider text-slate-400 mb-1.5';
const INPUT_BASE =
  'h-10 w-full rounded-xl border border-slate-700/90 bg-slate-900 px-3 text-xs sm:text-sm text-white placeholder-slate-500 focus:outline-none';

const CASH_EVENTS = [
  {
    id: 'DEPOSIT',
    label: 'Deposit',
    icon: ArrowDownToLine,
    active: 'border-emerald-500/70 bg-emerald-500/20 text-emerald-200',
    notePlaceholder: 'e.g. Monthly brokerage transfer',
  },
  {
    id: 'WITHDRAW',
    label: 'Withdraw',
    icon: ArrowUpFromLine,
    active: 'border-rose-500/70 bg-rose-500/20 text-rose-200',
    notePlaceholder: 'e.g. Transfer back to bank',
  },
  {
    id: 'DIVIDEND',
    label: 'Dividend',
    icon: Coins,
    active: 'border-amber-500/70 bg-amber-500/20 text-amber-200',
    notePlaceholder: 'e.g. Quarterly cash dividend',
  },
] as const;

const NumericInput: React.FC<{
  value: string;
  onChange: (value: string) => void;
  placeholder: string;
  prefix?: string;
  required?: boolean;
  max?: number;
  accent?: 'emerald' | 'sky';
  invalid?: boolean;
}> = ({ value, onChange, placeholder, prefix, required, max, accent = 'emerald', invalid }) => (
  <div className="relative">
    {prefix && (
      <span className="pointer-events-none absolute left-3 top-2.5 font-mono text-xs sm:text-sm text-slate-500">
        {prefix}
      </span>
    )}
    <input
      type="number"
      step="any"
      min="0"
      max={max}
      required={required}
      value={value}
      onWheel={(e) => e.currentTarget.blur()}
      onChange={(e) => onChange(e.target.value)}
      placeholder={placeholder}
      className={`h-10 w-full rounded-xl border bg-slate-900 ${
        prefix ? 'pl-7 pr-3' : 'px-3'
      } font-mono text-xs sm:text-sm text-white placeholder-slate-500 focus:outline-none ${
        invalid
          ? 'border-rose-500/80 focus:border-rose-400'
          : accent === 'sky'
          ? 'border-slate-700/90 focus:border-sky-500'
          : 'border-slate-700/90 focus:border-emerald-500'
      }`}
    />
  </div>
);

export const TransactionForm: React.FC<TransactionFormProps> = ({
  currency,
  fxRate,
  holdings = [],
  preset = null,
  onSuccess,
}) => {
  const [formMode, setFormMode] = useState<'stock' | 'cash'>(preset?.mode || 'stock');
  const [stockSide, setStockSide] = useState<'BUY' | 'SELL'>(
    preset?.side === 'SELL' ? 'SELL' : 'BUY'
  );
  const [cashEvent, setCashEvent] = useState<'DEPOSIT' | 'WITHDRAW' | 'DIVIDEND'>(
    preset?.side === 'WITHDRAW' || preset?.side === 'DIVIDEND' ? preset.side : 'DEPOSIT'
  );
  const [f, setF] = useState({
    ticker: preset?.ticker || '',
    shares: '',
    price: '',
    fee: '',
    cashAmount: preset?.amountUsd && preset.amountUsd > 0 ? String(preset.amountUsd) : '',
    strategyTag: '' as StrategyTag | '',
    notes: preset?.notes || '',
  });
  const [showSellList, setShowSellList] = useState(false);
  const [txPreview, setTxPreview] = useState<TransactionPreview | null>(null);
  const [txPreviewError, setTxPreviewError] = useState<string | null>(null);
  const [isSubmittingTx, setIsSubmittingTx] = useState(false);
  const [txFeedback, setTxFeedback] = useState<string | null>(null);

  const lastSyncedTickerRef = useRef('');
  const sellDropdownRef = useRef<HTMLDivElement>(null);

  const patch = (p: Partial<typeof f>) => setF((prev) => ({ ...prev, ...p }));
  const clearPreview = () => {
    setTxPreview(null);
    setTxPreviewError(null);
  };

  const ownedHoldings = useMemo(() => holdings.filter((h) => h.shares > 1e-8), [holdings]);

  useEffect(() => {
    if (!preset) return;
    setFormMode(preset.mode);
    if (preset.side === 'BUY' || preset.side === 'SELL') setStockSide(preset.side);
    else if (preset.side === 'DEPOSIT' || preset.side === 'WITHDRAW' || preset.side === 'DIVIDEND') {
      setCashEvent(preset.side);
    }
    setF((prev) => ({
      ...prev,
      ...(preset.ticker !== undefined ? { ticker: preset.ticker } : {}),
      ...(preset.amountUsd && preset.amountUsd > 0 ? { cashAmount: String(preset.amountUsd) } : {}),
      ...(preset.notes !== undefined ? { notes: preset.notes } : {}),
    }));
  }, [preset]);

  const matchedHolding = useMemo(() => {
    const clean = f.ticker.trim().toUpperCase();
    return clean ? ownedHoldings.find((h) => h.ticker.toUpperCase() === clean) || null : null;
  }, [ownedHoldings, f.ticker]);

  useEffect(() => {
    if (formMode !== 'stock') return;
    const clean = f.ticker.trim().toUpperCase();
    if (clean === lastSyncedTickerRef.current) return;
    lastSyncedTickerRef.current = clean;
    patch({
      strategyTag:
        matchedHolding && isValidStrategyTag(matchedHolding.strategy_tag)
          ? matchedHolding.strategy_tag
          : '',
    });
  }, [f.ticker, matchedHolding, formMode]);

  useDismiss(showSellList, () => setShowSellList(false), [sellDropdownRef]);

  const filteredOwnedForSell = useMemo(() => {
    const q = f.ticker.trim().toUpperCase();
    return q ? ownedHoldings.filter((h) => h.ticker.toUpperCase().includes(q)) : ownedHoldings;
  }, [ownedHoldings, f.ticker]);

  const { inlineError, isValid, disabledReason } = useMemo(
    () =>
      validateTransactionForm({
        formMode,
        cashEvent,
        cashAmount: f.cashAmount,
        stockSide,
        txTicker: f.ticker,
        matchedHolding,
        txShares: f.shares,
        txPrice: f.price,
        txFee: f.fee,
        txStrategyTag: f.strategyTag,
        serverError: txPreviewError,
      }),
    [formMode, cashEvent, stockSide, f, matchedHolding, txPreviewError]
  );

  const activeError = inlineError || txPreviewError;
  const missingRequiredTag = formMode === 'stock' && stockSide === 'BUY' && !f.strategyTag;

  const buildPayload = (includeNotes: boolean): LedgerTransactionInput | null => {
    const notes = includeNotes ? f.notes.trim() || undefined : undefined;
    if (formMode === 'cash') {
      const amt = Number(f.cashAmount);
      if (f.cashAmount.trim() === '' || !Number.isFinite(amt) || amt <= 0) return null;
      return {
        side: cashEvent,
        ticker: cashEvent === 'DIVIDEND' ? f.ticker.trim().toUpperCase() : '',
        amount_usd: amt,
        ...(notes ? { notes } : {}),
      };
    }
    const cleanTicker = f.ticker.trim().toUpperCase();
    const numShares = Number(f.shares);
    const numPrice = Number(f.price);
    const numFee = f.fee.trim() ? Number(f.fee) : 0;
    if (
      !cleanTicker ||
      !f.shares.trim() ||
      !Number.isFinite(numShares) ||
      numShares <= 0 ||
      !f.price.trim() ||
      !Number.isFinite(numPrice) ||
      numPrice <= 0 ||
      !Number.isFinite(numFee) ||
      numFee < 0
    ) {
      return null;
    }
    return {
      ticker: cleanTicker,
      side: stockSide,
      shares: numShares,
      price_usd: numPrice,
      fee_usd: numFee,
      strategy_tag: stockSide === 'BUY' ? f.strategyTag || undefined : undefined,
      ...(notes ? { notes } : {}),
    };
  };

  useEffect(() => {
    const payload = inlineError ? null : buildPayload(false);
    if (!payload) {
      clearPreview();
      return;
    }
    setTxPreviewError(null);
    let cancelled = false;
    const timer = setTimeout(async () => {
      try {
        const prev = await api.previewTransaction(payload);
        if (!cancelled) {
          setTxPreview(prev);
          setTxPreviewError(null);
        }
      } catch (err: unknown) {
        if (!cancelled) {
          setTxPreview(null);
          setTxPreviewError(
            err instanceof Error
              ? err.message
              : formMode === 'cash'
              ? 'Invalid cash entry'
              : 'Invalid transaction'
          );
        }
      }
    }, 170);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [formMode, cashEvent, stockSide, f.cashAmount, f.ticker, f.shares, f.price, f.fee, f.strategyTag, inlineError]);

  const handleSwitchStockSide = (nextSide: 'BUY' | 'SELL') => {
    setStockSide(nextSide);
    clearPreview();
    if (nextSide === 'SELL') {
      const clean = f.ticker.trim().toUpperCase();
      if (!clean || !ownedHoldings.some((h) => h.ticker.toUpperCase() === clean)) {
        patch({ ticker: '', shares: '' });
      }
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const payload = isValid ? buildPayload(true) : null;
    if (!payload) return;
    setIsSubmittingTx(true);
    setTxFeedback(null);
    try {
      const res = await api.submitTransaction(payload);
      const r = res.transaction_result;
      setTxPreview(null);
      if (formMode === 'cash') {
        patch({ cashAmount: '', notes: '', ...(cashEvent === 'DIVIDEND' ? { ticker: '' } : {}) });
        setTxFeedback(
          `Recorded ${cashEvent} ${formatNativeCurrency(r.amount_usd, 'USD')} → Cash is now ${formatNativeCurrency(r.new_cash_usd, 'USD')}`
        );
      } else {
        lastSyncedTickerRef.current = '';
        patch({ ticker: '', shares: '', price: '', fee: '', strategyTag: '', notes: '' });
        const pnlTxt =
          r.event_type === 'SELL'
            ? ` • Realized P&L: ${r.realized_pnl_usd >= 0 ? '+' : ''}${formatNativeCurrency(r.realized_pnl_usd, 'USD')}`
            : '';
        setTxFeedback(
          `Applied ${stockSide} ${payload.shares} ${payload.ticker} @ $${payload.price_usd!.toFixed(2)}${pnlTxt} • Cash: ${formatNativeCurrency(r.new_cash_usd, 'USD')}`
        );
      }
      await onSuccess();
    } catch (err: unknown) {
      setTxPreviewError(err instanceof Error ? err.message : 'Failed to record transaction');
    } finally {
      setIsSubmittingTx(false);
    }
  };

  const sharesInvalid =
    f.shares.trim() !== '' &&
    (!Number.isFinite(Number(f.shares)) ||
      Number(f.shares) < 0 ||
      (stockSide === 'SELL' && !!matchedHolding && Number(f.shares) > matchedHolding.shares + 1e-8));
  const activeCashMeta = CASH_EVENTS.find((ev) => ev.id === cashEvent)!;

  const renderSubmitBtn = (label: string, activeCls: string, extraCls = '') => (
    <button
      type="submit"
      disabled={isSubmittingTx || !isValid}
      title={!isValid ? disabledReason : undefined}
      className={`inline-flex h-10 items-center justify-center gap-1.5 rounded-xl text-xs sm:text-sm font-bold transition ${extraCls} ${
        isSubmittingTx || !isValid
          ? 'cursor-not-allowed border border-slate-800 bg-slate-900/90 text-slate-500 shadow-none'
          : `${activeCls} shadow-md`
      }`}
    >
      {isSubmittingTx ? <Loader2 className="h-4 w-4 animate-spin" /> : <Plus className="h-4 w-4 stroke-[2.5]" />}
      <span>{label}</span>
    </button>
  );

  return (
    <form
      onSubmit={handleSubmit}
      className="box bg-slate-950/85 p-4 space-y-4"
    >
      <div className="flex box bg-slate-900 p-1">
        {(
          [
            { id: 'stock', label: 'Stock Order (BUY / SELL)', activeCls: 'bg-emerald-500 text-slate-950 shadow-sm' },
            { id: 'cash', label: 'Cash & Dividend', activeCls: 'bg-sky-500 text-slate-950 shadow-sm' },
          ] as const
        ).map((m) => (
          <button
            key={m.id}
            type="button"
            onClick={() => {
              setFormMode(m.id);
              clearPreview();
            }}
            className={`flex-1 rounded-lg py-1.5 text-xs font-bold transition ${
              formMode === m.id ? m.activeCls : 'text-slate-400 hover:text-white'
            }`}
          >
            {m.label}
          </button>
        ))}
      </div>

      {formMode === 'cash' ? (
        <div className="space-y-3.5">
          <div className="grid grid-cols-3 gap-2">
            {CASH_EVENTS.map(({ id, label, icon: Icon, active }) => (
              <button
                key={id}
                type="button"
                onClick={() => setCashEvent(id)}
                className={`flex items-center justify-center gap-1.5 rounded-xl border px-2.5 py-2 text-xs font-bold transition ${
                  cashEvent === id
                    ? active
                    : 'border-slate-800 bg-slate-900 text-slate-400 hover:border-slate-700 hover:text-slate-200'
                }`}
              >
                <Icon className="ico-sm shrink-0" />
                <span>{label}</span>
              </button>
            ))}
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-12 sm:items-end">
            <div className={cashEvent === 'DIVIDEND' ? 'sm:col-span-5' : 'sm:col-span-6'}>
              <label className={LBL}>Amount (USD)</label>
              <NumericInput
                value={f.cashAmount}
                onChange={(cashAmount) => patch({ cashAmount })}
                placeholder="1000.00"
                prefix="$"
                required
                accent="sky"
              />
            </div>

            {cashEvent === 'DIVIDEND' && (
              <div className="sm:col-span-3">
                <label className={LBL}>Ticker (Optional)</label>
                <input
                  type="text"
                  value={f.ticker}
                  onChange={(e) => patch({ ticker: e.target.value.toUpperCase() })}
                  placeholder="e.g. VOO"
                  maxLength={15}
                  className={`${INPUT_BASE} font-mono font-bold uppercase placeholder:font-normal placeholder:normal-case focus:border-sky-500`}
                />
              </div>
            )}

            <div className={cashEvent === 'DIVIDEND' ? 'sm:col-span-4' : 'sm:col-span-6'}>
              <label className={LBL}>Note (Optional)</label>
              <input
                type="text"
                value={f.notes}
                onChange={(e) => patch({ notes: e.target.value })}
                placeholder={activeCashMeta.notePlaceholder}
                className={`${INPUT_BASE} focus:border-sky-500`}
              />
            </div>
          </div>

          <div className="flex justify-end">
            {renderSubmitBtn(`Record ${activeCashMeta.label}`, 'bg-sky-500 text-slate-950 hover:bg-sky-400', 'px-5')}
          </div>
        </div>
      ) : (
        <>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-12 sm:items-end">
            <div className="sm:col-span-5">
              <label className={LBL}>Action</label>
              <div className="flex h-10 items-center rounded-xl border border-slate-700/90 bg-slate-900 p-1">
                {(['BUY', 'SELL'] as const).map((side) => (
                  <button
                    key={side}
                    type="button"
                    onClick={() => handleSwitchStockSide(side)}
                    className={`flex-1 h-full rounded-lg text-xs font-bold transition ${
                      stockSide === side
                        ? side === 'BUY'
                          ? 'bg-emerald-500 text-slate-950 shadow-sm'
                          : 'bg-rose-500 text-white shadow-sm'
                        : 'text-slate-400 hover:text-white'
                    }`}
                  >
                    {side}
                  </button>
                ))}
              </div>
            </div>

            <div className="sm:col-span-7">
              <label className={LBL}>
                {stockSide === 'SELL' ? `Owned Stock (${ownedHoldings.length})` : 'Ticker'}
              </label>
              {stockSide === 'BUY' ? (
                <TickerAutocompleteInput
                  value={f.ticker}
                  onChange={(ticker) => patch({ ticker })}
                  onSelect={(item) => patch({ ticker: item.symbol })}
                  accent="emerald"
                  required
                  placeholder="Search US ticker (e.g. NVDA, MELI)"
                  inputClassName={`${INPUT_BASE} pl-3 pr-8 font-bold uppercase placeholder:font-normal placeholder:normal-case focus:border-emerald-500`}
                  dropdownClassName="right-0 max-h-60"
                />
              ) : (
                <div className="relative" ref={sellDropdownRef}>
                  <input
                    type="text"
                    required
                    disabled={ownedHoldings.length === 0}
                    value={f.ticker}
                    onFocus={() => setShowSellList(true)}
                    onChange={(e) => {
                      patch({ ticker: e.target.value.toUpperCase() });
                      setShowSellList(true);
                    }}
                    placeholder={
                      ownedHoldings.length > 0 ? 'Select from your holdings...' : 'No holdings to sell'
                    }
                    className={`${INPUT_BASE} pl-3 pr-8 font-bold uppercase placeholder:font-normal placeholder:normal-case focus:border-emerald-500 disabled:opacity-50`}
                  />
                  <ChevronDown className="pointer-events-none absolute right-2.5 top-3 h-4 w-4 text-slate-400" />
                  {showSellList && ownedHoldings.length > 0 && (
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
                                const curr = parseFloat(f.shares);
                                patch({
                                  ticker: h.ticker,
                                  ...(!isNaN(curr) && curr > h.shares ? { shares: String(h.shares) } : {}),
                                });
                                setShowSellList(false);
                              }}
                              className="flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-left text-xs hover:bg-slate-800 transition"
                            >
                              <div className="row min-w-0">
                                <span className="font-mono font-bold text-white">{h.ticker}</span>
                                {tagMeta && (
                                  <span className={`t10 font-semibold ${tagMeta.textClass}`}>
                                    {tagMeta.label}
                                  </span>
                                )}
                              </div>
                              <div className="shrink-0 text-right font-mono t11">
                                <div className="text-slate-200 font-semibold">{h.shares} sh</div>
                                <div className="t10 text-slate-400">
                                  Now ${h.current_price_usd.toFixed(2)}
                                </div>
                              </div>
                            </button>
                          );
                        })
                      )}
                    </div>
                  )}
                </div>
              )}
            </div>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3 sm:items-end">
            <div>
              <div className="mb-1.5 row-b">
                <label className="whitespace-nowrap t11 font-semibold kicker">
                  Shares
                </label>
                {stockSide === 'SELL' && matchedHolding && (
                  <button
                    type="button"
                    onClick={() => patch({ shares: String(matchedHolding.shares) })}
                    title={`Sell all ${matchedHolding.shares} shares of ${matchedHolding.ticker}`}
                    className="whitespace-nowrap rounded bg-rose-500/15 border border-rose-500/35 px-2 py-0.5 font-mono t10 font-bold text-rose-300 hover:bg-rose-500/25 transition"
                  >
                    Max {matchedHolding.shares}
                  </button>
                )}
              </div>
              <NumericInput
                value={f.shares}
                onChange={(shares) => patch({ shares })}
                required
                max={stockSide === 'SELL' && matchedHolding ? matchedHolding.shares : undefined}
                invalid={sharesInvalid}
                placeholder={
                  stockSide === 'SELL' && matchedHolding
                    ? `Max ${matchedHolding.shares}`
                    : 'e.g. 2 or 0.75'
                }
              />
            </div>

            <div>
              <div className="mb-1.5 row-b">
                <label className="whitespace-nowrap t11 font-semibold kicker">
                  Price (USD)
                </label>
                {matchedHolding && matchedHolding.current_price_usd > 0 && (
                  <button
                    type="button"
                    onClick={() => patch({ price: matchedHolding.current_price_usd.toFixed(2) })}
                    title="Click to fill current market price"
                    className="whitespace-nowrap rounded bg-slate-800/90 border border-slate-700/80 px-1.5 py-0.5 font-mono t10 text-slate-300 hover:border-emerald-500/50 hover:text-emerald-300 transition"
                  >
                    Now ${matchedHolding.current_price_usd.toFixed(2)}
                  </button>
                )}
              </div>
              <NumericInput value={f.price} onChange={(price) => patch({ price })} prefix="$" required placeholder="210.00" />
            </div>

            <div>
              <label className={`${LBL} whitespace-nowrap`}>Fee (USD)</label>
              <NumericInput value={f.fee} onChange={(fee) => patch({ fee })} prefix="$" placeholder="0.00" />
            </div>
          </div>

          {stockSide === 'BUY' && (
            <div>
              <div className="mb-1.5 row-bw">
                <label className="t11 font-semibold kicker">
                  Holding Strategy Tag <span className="text-rose-400">*</span>
                </label>
                <span className={`t11 ${missingRequiredTag ? 'text-amber-300/90' : 'text-slate-500'}`}>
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
                  return (
                    <button
                      key={tagId}
                      type="button"
                      onClick={() => {
                        patch({ strategyTag: tagId });
                        if (txPreviewError?.toLowerCase().includes('strategy')) setTxPreviewError(null);
                      }}
                      className={`flex flex-col items-center justify-center rounded-xl border px-2.5 py-2 text-center transition ${
                        f.strategyTag === tagId
                          ? meta.activeClass
                          : 'border-slate-800 bg-slate-900/90 text-slate-400 hover:border-slate-700 hover:text-slate-200'
                      }`}
                    >
                      <span className="text-xs font-bold leading-tight">{meta.label}</span>
                      <span className="mt-0.5 t10 opacity-80 leading-tight">{meta.horizon}</span>
                    </button>
                  );
                })}
              </div>
            </div>
          )}

          <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-12 sm:items-end">
            <div className="sm:col-span-9">
              <label className={`${LBL} truncate`}>
                {stockSide === 'SELL'
                  ? 'Exit Reason / Lesson Note (Optional)'
                  : 'Strategy Note for AI Advisor (Optional)'}
              </label>
              <input
                type="text"
                value={f.notes}
                onChange={(e) => patch({ notes: e.target.value })}
                placeholder={
                  stockSide === 'SELL'
                    ? 'e.g. Hit profit target, trimmed before earnings, cut stop-loss'
                    : 'e.g. Accumulate below $195, trim above $240, exit before earnings'
                }
                className={`${INPUT_BASE} focus:border-emerald-500`}
              />
            </div>
            <div className="sm:col-span-3">
              {renderSubmitBtn(
                `Apply ${stockSide}`,
                stockSide === 'SELL'
                  ? 'bg-rose-500 text-white hover:bg-rose-400'
                  : 'bg-emerald-500 text-slate-950 hover:bg-emerald-400',
                'w-full px-4'
              )}
            </div>
          </div>
        </>
      )}

      {txPreview && (
        <div
          className={`rounded-xl border p-3 text-xs space-y-1.5 ${
            txPreview.is_cash_negative
              ? 'border-amber-500/45 bg-amber-500/10'
              : 'border-emerald-500/30 bg-emerald-500/10'
          }`}
        >
          {(txPreview.event_type === 'BUY' || txPreview.event_type === 'SELL') && (
            <div className="row-bw text-slate-200">
              <div>
                <span className="font-bold text-emerald-300">Holding ({txPreview.ticker}):</span>{' '}
                <span className="font-mono text-slate-300">{txPreview.old_shares} sh</span> →{' '}
                <span className="font-mono font-bold text-white">
                  {txPreview.new_shares <= 1e-8
                    ? 'Closed (0 sh)'
                    : `${txPreview.new_shares} sh @ $${txPreview.new_avg_cost_usd.toFixed(4)}`}
                </span>
              </div>
              {txPreview.event_type === 'SELL' && (
                <div className="font-mono font-bold">
                  Realized P&amp;L:{' '}
                  <span className={pnlTextClass(txPreview.realized_pnl_usd)}>
                    {formatSignedMoney(txPreview.realized_pnl_usd, currency, fxRate)}
                  </span>
                </div>
              )}
            </div>
          )}

          <div className="text-slate-300">
            <span className="font-semibold text-slate-200">Auto Cash Impact:</span>{' '}
            <span className="font-mono">{formatMoney(txPreview.old_cash_usd, currency, fxRate)}</span>{' '}
            <span className={`font-mono font-semibold ${pnlTextClass(txPreview.cash_delta_usd, 'text-emerald-300', 'text-rose-300')}`}>
              ({formatSignedMoney(txPreview.cash_delta_usd, currency, fxRate)})
            </span>{' '}
            →{' '}
            <span className={`font-mono font-bold ${txPreview.is_cash_negative ? 'text-amber-300' : 'text-white'}`}>
              {formatMoney(txPreview.new_cash_usd, currency, fxRate)}
            </span>
          </div>

          {txPreview.is_cash_negative && (
            <div className="flex items-center gap-1.5 t11 font-medium text-amber-200 pt-0.5">
              <AlertTriangle className="ico-sm text-amber-400 shrink-0" />
              <span>
                Cash will become negative ({formatMoney(txPreview.new_cash_usd, currency, fxRate)}).
                Allowed if you haven&apos;t registered your deposit yet — an alert will remind you to
                reconcile.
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
