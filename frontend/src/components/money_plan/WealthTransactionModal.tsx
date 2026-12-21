import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  ArrowDownLeft,
  ArrowUpRight,
  ChevronDown,
  Coins,
  Plus,
  RefreshCw,
  Sparkles,
  X,
} from 'lucide-react';
import {
  Currency,
  formatNativeCurrency,
  ManualWealthBucketId,
  WealthAccount,
  WealthAssetType,
  WealthTxEventType,
} from '../../api';

export interface WealthTxModalPreset {
  accountId?: number;
  bucket?: ManualWealthBucketId;
  assetType?: WealthAssetType;
  eventType?: Exclude<WealthTxEventType, 'INIT'>;
  createNew?: boolean;
}

interface WealthTransactionModalProps {
  open: boolean;
  accounts: WealthAccount[];
  preset?: WealthTxModalPreset | null;
  isSaving: boolean;
  onClose: () => void;
  onCreateAccount: (payload: {
    bucket: ManualWealthBucketId;
    asset_type: WealthAssetType;
    name: string;
    currency: Currency;
    balance: number;
    notes?: string;
    initial_event_type: 'INIT' | 'BUY';
    tx_date?: string;
  }) => Promise<unknown>;
  onSubmitTransaction: (payload: {
    account_id: number;
    event_type: Exclude<WealthTxEventType, 'INIT'>;
    amount: number;
    remaining_balance?: number;
    tx_date?: string;
    notes?: string;
  }) => Promise<unknown>;
}

const BUCKET_ASSET_OPTIONS: Record<
  ManualWealthBucketId,
  Array<{ value: WealthAssetType; label: string }>
> = {
  cash_emergency: [{ value: 'CASH', label: 'Bank Savings / FCD (CASH)' }],
  thai_retirement: [
    { value: 'THAI_ESG', label: 'Thai ESG Fund (Auto Tax Deduction)' },
    { value: 'RMF', label: 'RMF Fund (Auto Tax Deduction)' },
    { value: 'PVD', label: 'Company PVD Fund' },
    { value: 'SSF', label: 'SSF Fund' },
  ],
  gold_crypto: [
    { value: 'GOLD', label: 'Gold (Bar / Digital Gold)' },
    { value: 'CRYPTO', label: 'Crypto (BTC / ETH / Stable)' },
    { value: 'OTHER', label: 'Other Alternative Asset' },
  ],
};

function todayIsoDate(): string {
  const d = new Date();
  const yyyy = d.getFullYear();
  const mm = String(d.getMonth() + 1).padStart(2, '0');
  const dd = String(d.getDate()).padStart(2, '0');
  return `${yyyy}-${mm}-${dd}`;
}

export const WealthTransactionModal: React.FC<WealthTransactionModalProps> = ({
  open,
  accounts,
  preset,
  isSaving,
  onClose,
  onCreateAccount,
  onSubmitTransaction,
}) => {
  const [isNewAccountMode, setIsNewAccountMode] = useState(false);
  const [selectedAccountId, setSelectedAccountId] = useState<number>(0);
  const [eventType, setEventType] = useState<Exclude<WealthTxEventType, 'INIT'>>('BUY');

  // New-account fields (when logging first buy into a brand-new RMF / Thai ESG / Gold account)
  const [newBucket, setNewBucket] = useState<ManualWealthBucketId>('thai_retirement');
  const [newAssetType, setNewAssetType] = useState<WealthAssetType>('THAI_ESG');
  const [newName, setNewName] = useState('');
  const [newCurrency, setNewCurrency] = useState<Currency>('THB');
  const [newIsPriorBalance, setNewIsPriorBalance] = useState(false);

  // Transaction fields
  const [amountStr, setAmountStr] = useState('');
  const [remainingStr, setRemainingStr] = useState('');
  const [remainingTouched, setRemainingTouched] = useState(false);
  const [txDate, setTxDate] = useState(todayIsoDate);
  const [notes, setNotes] = useState('');
  const [error, setError] = useState<string | null>(null);
  const prevOpenRef = useRef(false);

  useEffect(() => {
    const justOpened = open && !prevOpenRef.current;
    prevOpenRef.current = open;
    if (!justOpened) return;
    setError(null);
    setAmountStr('');
    setRemainingStr('');
    setRemainingTouched(false);
    setTxDate(todayIsoDate());
    setNotes('');
    setNewName('');
    setNewCurrency('THB');
    setNewIsPriorBalance(false);

    if (preset?.accountId) {
      setIsNewAccountMode(false);
      setSelectedAccountId(preset.accountId);
      setEventType(preset.eventType || 'BUY');
      return;
    }

    const matchingAccounts = accounts.filter((a) => {
      if (preset?.assetType && a.asset_type !== preset.assetType) return false;
      if (preset?.bucket && a.bucket !== preset.bucket) return false;
      return true;
    });

    if (preset?.createNew || accounts.length === 0 || (preset?.assetType && matchingAccounts.length === 0)) {
      const b = preset?.bucket || 'thai_retirement';
      setIsNewAccountMode(true);
      setNewBucket(b);
      setNewAssetType(preset?.assetType || BUCKET_ASSET_OPTIONS[b][0].value);
      setEventType('BUY');
    } else {
      setIsNewAccountMode(false);
      const target = matchingAccounts[0] || accounts[0];
      setSelectedAccountId(target.id);
      setEventType(preset?.eventType || 'BUY');
    }
  }, [open, preset, accounts]);

  const activeAccount = useMemo(
    () => accounts.find((a) => a.id === selectedAccountId) || null,
    [accounts, selectedAccountId]
  );

  // Auto-prefill remaining balance on SELL unless user manually edited it
  useEffect(() => {
    if (!activeAccount || eventType !== 'SELL' || remainingTouched) return;
    const amt = Number(amountStr);
    if (!Number.isFinite(amt) || amt <= 0) {
      setRemainingStr(String(activeAccount.balance));
    } else {
      setRemainingStr(String(Math.max(0, Number((activeAccount.balance - amt).toFixed(2)))));
    }
  }, [amountStr, eventType, activeAccount, remainingTouched]);

  const activeCurrency: Currency = isNewAccountMode
    ? newCurrency
    : activeAccount?.currency || 'THB';
  const activeAssetType: WealthAssetType = isNewAccountMode
    ? newAssetType
    : activeAccount?.asset_type || 'CASH';

  const sellPreview = useMemo(() => {
    if (isNewAccountMode || !activeAccount || eventType !== 'SELL') return null;
    const amt = Number(amountStr);
    const rem = Number(remainingStr);
    if (!Number.isFinite(amt) || amt <= 0 || !Number.isFinite(rem) || rem < 0) return null;
    const impliedTotal = amt + rem;
    const frac = impliedTotal > 0 ? amt / impliedTotal : 1;
    const costSold = (activeAccount.cost_basis || 0) * frac;
    const realizedPnl = amt - costSold;
    const pct = costSold > 0 ? (realizedPnl / costSold) * 100 : 0;
    return { realizedPnl, costSold, pct, newBalance: rem };
  }, [isNewAccountMode, activeAccount, eventType, amountStr, remainingStr]);

  const valuationPreview = useMemo(() => {
    if (isNewAccountMode || !activeAccount || eventType !== 'VALUATION') return null;
    const newVal = Number(amountStr);
    if (!Number.isFinite(newVal) || newVal < 0) return null;
    const delta = newVal - activeAccount.balance;
    const unrealized = newVal - (activeAccount.cost_basis || 0);
    return { delta, unrealized };
  }, [isNewAccountMode, activeAccount, eventType, amountStr]);

  if (!open) return null;

  const isTaxDeductibleBuy =
    (isNewAccountMode ? !newIsPriorBalance : eventType === 'BUY') &&
    (activeAssetType === 'RMF' || activeAssetType === 'THAI_ESG');

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    const amt = Number(amountStr);
    if (!Number.isFinite(amt) || (eventType === 'VALUATION' ? amt < 0 : amt <= 0)) {
      setError(
        eventType === 'VALUATION'
          ? 'Market value must be 0 or greater.'
          : 'Amount must be greater than 0.'
      );
      return;
    }

    try {
      if (isNewAccountMode) {
        if (!newName.trim()) {
          setError('Please enter an account or asset name (e.g. KAsset Thai ESG, Hua Seng Heng).');
          return;
        }
        await onCreateAccount({
          bucket: newBucket,
          asset_type: newAssetType,
          name: newName.trim(),
          currency: newCurrency,
          balance: amt,
          notes: notes.trim(),
          initial_event_type: newIsPriorBalance ? 'INIT' : 'BUY',
          tx_date: txDate,
        });
      } else {
        if (!activeAccount) {
          setError('Please select an account.');
          return;
        }
        let remBal: number | undefined;
        if (eventType === 'SELL') {
          const parsedRem = Number(remainingStr);
          if (!Number.isFinite(parsedRem) || parsedRem < 0) {
            setError('Remaining account value must be 0 or greater.');
            return;
          }
          remBal = parsedRem;
        }
        await onSubmitTransaction({
          account_id: activeAccount.id,
          event_type: eventType,
          amount: amt,
          remaining_balance: remBal,
          tx_date: txDate,
          notes: notes.trim(),
        });
      }
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to record transaction');
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/80 p-4 backdrop-blur-sm">
      <div className="w-full max-w-lg rounded-2xl border border-slate-800 bg-slate-900 shadow-2xl overflow-hidden">
        <div className="flex items-center justify-between border-b border-slate-800 px-5 py-4">
          <div className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-xl bg-emerald-500/15 text-emerald-400">
              <Coins className="h-4 w-4" />
            </div>
            <div>
              <h2 className="text-base font-bold text-white">Log Auditable Wealth Transaction</h2>
              <p className="text-xs text-slate-400">
                Every buy, sell, interest &amp; value update is tracked for P&amp;L and Thai tax
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-800 hover:text-white"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="max-h-[80vh] overflow-y-auto p-5 space-y-4 text-xs">
          {/* Mode Toggle: Existing Account vs Create New Account */}
          {accounts.length > 0 && (
            <div className="grid grid-cols-2 rounded-xl border border-slate-800 bg-slate-950 p-1 font-bold">
              <button
                type="button"
                onClick={() => setIsNewAccountMode(false)}
                className={`rounded-lg py-1.5 transition ${
                  !isNewAccountMode ? 'bg-slate-800 text-white' : 'text-slate-400 hover:text-slate-200'
                }`}
              >
                Existing Account
              </button>
              <button
                type="button"
                onClick={() => {
                  setIsNewAccountMode(true);
                  setEventType('BUY');
                }}
                className={`inline-flex items-center justify-center gap-1 rounded-lg py-1.5 transition ${
                  isNewAccountMode
                    ? 'bg-emerald-500/20 text-emerald-300'
                    : 'text-slate-400 hover:text-slate-200'
                }`}
              >
                <Plus className="h-3.5 w-3.5" />
                <span>New Account / Asset</span>
              </button>
            </div>
          )}

          {isNewAccountMode ? (
            <div className="space-y-3 rounded-xl border border-slate-800 bg-slate-950/70 p-3.5">
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <label className="block">
                  <span className="text-slate-400">Wealth Bucket</span>
                  <div className="relative mt-1">
                    <select
                      value={newBucket}
                      onChange={(e) => {
                        const b = e.target.value as ManualWealthBucketId;
                        setNewBucket(b);
                        setNewAssetType(BUCKET_ASSET_OPTIONS[b][0].value);
                      }}
                      className="appearance-none h-9 w-full rounded-lg border border-slate-700 bg-slate-900 pl-2.5 pr-7 text-white"
                    >
                      <option value="thai_retirement">PVD / RMF / Thai ESG</option>
                      <option value="gold_crypto">Gold &amp; Crypto</option>
                      <option value="cash_emergency">Cash &amp; Emergency</option>
                    </select>
                    <ChevronDown className="pointer-events-none absolute right-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
                  </div>
                </label>

                <label className="block">
                  <span className="text-slate-400">Asset Type</span>
                  <div className="relative mt-1">
                    <select
                      value={newAssetType}
                      onChange={(e) => setNewAssetType(e.target.value as WealthAssetType)}
                      className="appearance-none h-9 w-full rounded-lg border border-slate-700 bg-slate-900 pl-2.5 pr-7 text-white"
                    >
                      {BUCKET_ASSET_OPTIONS[newBucket].map((opt) => (
                        <option key={opt.value} value={opt.value}>
                          {opt.label}
                        </option>
                      ))}
                    </select>
                    <ChevronDown className="pointer-events-none absolute right-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
                  </div>
                </label>
              </div>

              <div className="grid grid-cols-3 gap-2.5">
                <label className="col-span-2 block">
                  <span className="text-slate-400">Account / Fund Name</span>
                  <input
                    type="text"
                    placeholder="e.g. KKP Thai ESG, Hua Seng Heng"
                    value={newName}
                    onChange={(e) => setNewName(e.target.value)}
                    className="mt-1 h-9 w-full rounded-lg border border-slate-700 bg-slate-900 px-2.5 text-white placeholder-slate-500"
                  />
                </label>
                <label className="block">
                  <span className="text-slate-400">Currency</span>
                  <div className="relative mt-1">
                    <select
                      value={newCurrency}
                      onChange={(e) => setNewCurrency(e.target.value as Currency)}
                      className="appearance-none h-9 w-full rounded-lg border border-slate-700 bg-slate-900 pl-2.5 pr-7 text-white"
                    >
                      <option value="THB">THB (฿)</option>
                      <option value="USD">USD ($)</option>
                    </select>
                    <ChevronDown className="pointer-events-none absolute right-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
                  </div>
                </label>
              </div>

              <label className="flex items-center gap-2 pt-0.5 text-[11px] text-slate-300 cursor-pointer">
                <input
                  type="checkbox"
                  checked={newIsPriorBalance}
                  onChange={(e) => setNewIsPriorBalance(e.target.checked)}
                  className="h-3.5 w-3.5 accent-emerald-500"
                />
                <span>
                  This is an existing balance from prior years (don&apos;t count as a new {txDate.slice(0, 4)} buy)
                </span>
              </label>
            </div>
          ) : (
            <>
              {/* Account Selector */}
              <label className="block">
                <span className="text-slate-400">Select Account</span>
                <div className="relative mt-1">
                  <select
                    value={selectedAccountId}
                    onChange={(e) => {
                      setSelectedAccountId(Number(e.target.value));
                      setRemainingTouched(false);
                    }}
                    className="appearance-none h-9 w-full rounded-lg border border-slate-700 bg-slate-950 pl-3 pr-8 font-semibold text-white"
                  >
                    {accounts.map((acc) => (
                      <option key={acc.id} value={acc.id}>
                        [{acc.asset_type}] {acc.name} — {formatNativeCurrency(acc.balance, acc.currency)} (Cost{' '}
                        {formatNativeCurrency(acc.cost_basis ?? acc.balance, acc.currency)})
                      </option>
                    ))}
                  </select>
                  <ChevronDown className="pointer-events-none absolute right-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
                </div>
              </label>

              {/* 4 Event Type Pills */}
              <div className="grid grid-cols-2 gap-1.5 sm:grid-cols-4 font-bold">
                <button
                  type="button"
                  onClick={() => setEventType('BUY')}
                  className={`inline-flex items-center justify-center gap-1 rounded-xl border py-2 px-2 transition ${
                    eventType === 'BUY'
                      ? 'border-emerald-500/60 bg-emerald-500/15 text-emerald-300'
                      : 'border-slate-800 bg-slate-950 text-slate-400 hover:text-slate-200'
                  }`}
                >
                  <ArrowDownLeft className="h-3.5 w-3.5" />
                  <span>Buy / Add</span>
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setEventType('SELL');
                    setRemainingTouched(false);
                  }}
                  className={`inline-flex items-center justify-center gap-1 rounded-xl border py-2 px-2 transition ${
                    eventType === 'SELL'
                      ? 'border-rose-500/60 bg-rose-500/15 text-rose-300'
                      : 'border-slate-800 bg-slate-950 text-slate-400 hover:text-slate-200'
                  }`}
                >
                  <ArrowUpRight className="h-3.5 w-3.5" />
                  <span>Sell / Pull</span>
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setEventType('VALUATION');
                    if (activeAccount) setAmountStr(String(activeAccount.balance));
                  }}
                  className={`inline-flex items-center justify-center gap-1 rounded-xl border py-2 px-2 transition ${
                    eventType === 'VALUATION'
                      ? 'border-sky-500/60 bg-sky-500/15 text-sky-300'
                      : 'border-slate-800 bg-slate-950 text-slate-400 hover:text-slate-200'
                  }`}
                >
                  <RefreshCw className="h-3.5 w-3.5" />
                  <span>Update Value</span>
                </button>
                <button
                  type="button"
                  onClick={() => setEventType('YIELD')}
                  className={`inline-flex items-center justify-center gap-1 rounded-xl border py-2 px-2 transition ${
                    eventType === 'YIELD'
                      ? 'border-amber-500/60 bg-amber-500/15 text-amber-300'
                      : 'border-slate-800 bg-slate-950 text-slate-400 hover:text-slate-200'
                  }`}
                >
                  <Sparkles className="h-3.5 w-3.5" />
                  <span>Interest / Div</span>
                </button>
              </div>
            </>
          )}

          {/* Auto Thai Tax Badge for RMF / Thai ESG Buys */}
          {isTaxDeductibleBuy && (
            <div className="flex items-center gap-2 rounded-xl border border-emerald-500/35 bg-emerald-500/10 px-3 py-2 text-[11px] text-emerald-200">
              <Sparkles className="h-3.5 w-3.5 text-emerald-400 shrink-0" />
              <span>
                <strong>Auto Tax Deduction:</strong> This {activeAssetType === 'THAI_ESG' ? 'Thai ESG' : 'RMF'} purchase will automatically deduct from your{' '}
                <strong>{txDate.slice(0, 4)}</strong> Thai taxable income.
              </span>
            </div>
          )}

          {/* Amount + Date Inputs */}
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <label className="block">
              <span className="text-slate-400">
                {isNewAccountMode
                  ? newIsPriorBalance
                    ? `Current Opening Balance (${activeCurrency})`
                    : `Initial Purchase Amount (${activeCurrency})`
                  : eventType === 'BUY'
                  ? `Amount Bought / Added (${activeCurrency})`
                  : eventType === 'SELL'
                  ? `Cash Received / Withdrawn (${activeCurrency})`
                  : eventType === 'VALUATION'
                  ? `New Current Market Value (${activeCurrency})`
                  : `Interest / Dividend Earned (${activeCurrency})`}
              </span>
              <input
                type="number"
                min="0"
                step="any"
                placeholder="0.00"
                value={amountStr}
                onChange={(e) => setAmountStr(e.target.value)}
                className="mt-1 h-9 w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 font-mono text-sm font-bold text-white focus:border-emerald-500 focus:outline-none"
              />
            </label>

            <label className="block">
              <span className="text-slate-400">Transaction Date</span>
              <input
                type="date"
                value={txDate}
                onChange={(e) => setTxDate(e.target.value)}
                className="mt-1 h-9 w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 font-mono text-white focus:border-emerald-500 focus:outline-none"
              />
            </label>
          </div>

          {/* Remaining Balance + Realized Win/Loss Preview on SELL */}
          {!isNewAccountMode && eventType === 'SELL' && activeAccount && (
            <div className="rounded-xl border border-slate-800 bg-slate-950/80 p-3 space-y-2.5">
              <div className="flex items-center justify-between gap-2">
                <span className="text-slate-300 font-semibold">
                  Remaining Value in {activeAccount.name} After Sale ({activeCurrency})
                </span>
                <button
                  type="button"
                  onClick={() => {
                    setRemainingStr('0');
                    setRemainingTouched(true);
                  }}
                  className="rounded-md border border-slate-700 bg-slate-800 px-2 py-0.5 text-[10px] font-bold text-slate-200 hover:bg-slate-700"
                >
                  Sold All (0 left)
                </button>
              </div>
              <input
                type="number"
                min="0"
                step="any"
                value={remainingStr}
                onChange={(e) => {
                  setRemainingStr(e.target.value);
                  setRemainingTouched(true);
                }}
                className="h-9 w-full rounded-lg border border-slate-700 bg-slate-900 px-2.5 font-mono text-white"
              />
              {sellPreview && (
                <div className="flex items-center justify-between border-t border-slate-800 pt-2 text-[11px]">
                  <span className="text-slate-400">
                    Cost basis sold: {formatNativeCurrency(sellPreview.costSold, activeCurrency)}
                  </span>
                  <span
                    className={`font-mono font-bold ${
                      sellPreview.realizedPnl >= 0 ? 'text-emerald-400' : 'text-rose-400'
                    }`}
                  >
                    Realized P&amp;L: {sellPreview.realizedPnl >= 0 ? '+' : ''}
                    {formatNativeCurrency(sellPreview.realizedPnl, activeCurrency)} (
                    {sellPreview.pct >= 0 ? '+' : ''}
                    {sellPreview.pct.toFixed(1)}%)
                  </span>
                </div>
              )}
            </div>
          )}

          {/* Mark-to-Market Unrealized Preview on VALUATION */}
          {!isNewAccountMode && eventType === 'VALUATION' && valuationPreview && (
            <div className="flex items-center justify-between rounded-xl border border-slate-800 bg-slate-950/80 px-3 py-2.5 text-[11px]">
              <span className="text-slate-400">
                Value change: {valuationPreview.delta >= 0 ? '+' : ''}
                {formatNativeCurrency(valuationPreview.delta, activeCurrency)}
              </span>
              <span
                className={`font-mono font-bold ${
                  valuationPreview.unrealized >= 0 ? 'text-emerald-400' : 'text-rose-400'
                }`}
              >
                Open P&amp;L vs Cost: {valuationPreview.unrealized >= 0 ? '+' : ''}
                {formatNativeCurrency(valuationPreview.unrealized, activeCurrency)}
              </span>
            </div>
          )}

          {/* Optional Note */}
          <label className="block">
            <span className="text-slate-400">Note (optional)</span>
            <input
              type="text"
              placeholder="e.g. Year-end Thai ESG tax shield, bought 0.5 baht gold dip..."
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
              className="mt-1 h-9 w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 text-white placeholder-slate-500"
            />
          </label>

          {error && <p className="text-rose-400 font-semibold">{error}</p>}

          <div className="flex justify-end gap-2 border-t border-slate-800 pt-3.5">
            <button
              type="button"
              onClick={onClose}
              className="rounded-xl border border-slate-700 px-4 py-2 font-semibold text-slate-300 hover:bg-slate-800"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={isSaving}
              className="rounded-xl bg-emerald-500 px-4 py-2 font-bold text-slate-950 hover:bg-emerald-400 disabled:opacity-50"
            >
              {isSaving ? 'Recording...' : 'Record Transaction'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};
