import React, { useEffect, useMemo, useState } from 'react';
import { ArrowDownLeft, ArrowUpRight, Coins, Plus, RefreshCw, Sparkles } from '../icons';
import {
  CreateWealthAccountPayload,
  CreateWealthTransactionPayload,
  Currency,
  formatNativeCurrency,
  formatSignedPct,
  ManualWealthBucketId,
  pnlTextClass,
  WealthAccount,
  WealthAssetType,
  WealthTxEventType,
} from '../../api';
import { ModalActions, ModalShell } from '../ModalShell';
import { StyledSelect } from '../StyledSelect';
import { WEALTH_BUCKET_ASSET_OPTIONS } from '../ui';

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
  onCreateAccount: (payload: CreateWealthAccountPayload) => Promise<unknown>;
  onSubmitTransaction: (payload: CreateWealthTransactionPayload) => Promise<unknown>;
}

type EventKind = Exclude<WealthTxEventType, 'INIT'>;

const EVENT_PILLS: Array<{
  id: EventKind;
  label: string;
  Icon: React.ComponentType<{ className?: string }>;
  activeCls: string;
}> = [
  { id: 'BUY', label: 'Buy / Add', Icon: ArrowDownLeft, activeCls: 'border-emerald-500/60 bg-emerald-500/15 text-emerald-300' },
  { id: 'SELL', label: 'Sell / Pull', Icon: ArrowUpRight, activeCls: 'border-rose-500/60 bg-rose-500/15 text-rose-300' },
  { id: 'VALUATION', label: 'Update Value', Icon: RefreshCw, activeCls: 'border-sky-500/60 bg-sky-500/15 text-sky-300' },
  { id: 'YIELD', label: 'Interest / Div', Icon: Sparkles, activeCls: 'border-amber-500/60 bg-amber-500/15 text-amber-300' },
];

const EVENT_AMOUNT_LABELS: Record<EventKind, string> = {
  BUY: 'Amount Bought / Added',
  SELL: 'Cash Received / Withdrawn',
  VALUATION: 'New Current Market Value',
  YIELD: 'Interest / Dividend Earned',
};

const todayIsoDate = () => {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
};

function getInitialSelection(accounts: WealthAccount[], preset?: WealthTxModalPreset | null) {
  const matching = accounts.filter(
    (a) => (!preset?.assetType || a.asset_type === preset.assetType) && (!preset?.bucket || a.bucket === preset.bucket)
  );
  const isNew =
    !preset?.accountId &&
    (Boolean(preset?.createNew) || accounts.length === 0 || (Boolean(preset?.assetType) && matching.length === 0));
  const bucket: ManualWealthBucketId = preset?.bucket || 'thai_retirement';
  return {
    isNew,
    accountId: preset?.accountId ?? (matching[0] || accounts[0])?.id ?? 0,
    eventType: (isNew ? 'BUY' : preset?.eventType || 'BUY') as EventKind,
    bucket,
    assetType: preset?.assetType || WEALTH_BUCKET_ASSET_OPTIONS[bucket][0].value,
  };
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
  const init = useMemo(() => getInitialSelection(accounts, preset), []);
  const [isNewAccountMode, setIsNewAccountMode] = useState(init.isNew);
  const [selectedAccountId, setSelectedAccountId] = useState(init.accountId);
  const [eventType, setEventType] = useState<EventKind>(init.eventType);
  const [newAcc, setNewAcc] = useState({
    bucket: init.bucket,
    assetType: init.assetType,
    name: '',
    currency: 'THB' as Currency,
    isPriorBalance: false,
  });
  const [amountStr, setAmountStr] = useState('');
  const [remainingStr, setRemainingStr] = useState('');
  const [remainingTouched, setRemainingTouched] = useState(false);
  const [txDate, setTxDate] = useState(todayIsoDate);
  const [notes, setNotes] = useState('');
  const [error, setError] = useState<string | null>(null);

  const activeAccount = useMemo(
    () => accounts.find((a) => a.id === selectedAccountId) || null,
    [accounts, selectedAccountId]
  );

  useEffect(() => {
    if (!activeAccount || eventType !== 'SELL' || remainingTouched) return;
    const amt = Number(amountStr);
    setRemainingStr(
      !Number.isFinite(amt) || amt <= 0
        ? String(activeAccount.balance)
        : String(Math.max(0, Number((activeAccount.balance - amt).toFixed(2))))
    );
  }, [amountStr, eventType, activeAccount, remainingTouched]);

  const activeCurrency: Currency = isNewAccountMode ? newAcc.currency : activeAccount?.currency || 'THB';
  const activeAssetType: WealthAssetType = isNewAccountMode ? newAcc.assetType : activeAccount?.asset_type || 'CASH';

  const sellPreview = useMemo(() => {
    if (isNewAccountMode || !activeAccount || eventType !== 'SELL') return null;
    const amt = Number(amountStr);
    const rem = Number(remainingStr);
    if (!Number.isFinite(amt) || amt <= 0 || !Number.isFinite(rem) || rem < 0) return null;
    const costSold = (activeAccount.cost_basis || 0) * (amt + rem > 0 ? amt / (amt + rem) : 1);
    const realizedPnl = amt - costSold;
    return { realizedPnl, costSold, pct: costSold > 0 ? (realizedPnl / costSold) * 100 : 0 };
  }, [isNewAccountMode, activeAccount, eventType, amountStr, remainingStr]);

  const valuationPreview = useMemo(() => {
    if (isNewAccountMode || !activeAccount || eventType !== 'VALUATION') return null;
    const newVal = Number(amountStr);
    if (!Number.isFinite(newVal) || newVal < 0) return null;
    return { delta: newVal - activeAccount.balance, unrealized: newVal - (activeAccount.cost_basis || 0) };
  }, [isNewAccountMode, activeAccount, eventType, amountStr]);

  const isTaxDeductibleBuy =
    (isNewAccountMode ? !newAcc.isPriorBalance : eventType === 'BUY') &&
    (activeAssetType === 'RMF' || activeAssetType === 'THAI_ESG');

  const amountLabel = isNewAccountMode
    ? newAcc.isPriorBalance
      ? 'Current Opening Balance'
      : 'Initial Purchase Amount'
    : EVENT_AMOUNT_LABELS[eventType];

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    const amt = Number(amountStr);
    if (!Number.isFinite(amt) || (eventType === 'VALUATION' ? amt < 0 : amt <= 0)) {
      return setError(eventType === 'VALUATION' ? 'Market value must be 0 or greater.' : 'Amount must be greater than 0.');
    }
    try {
      if (isNewAccountMode) {
        if (!newAcc.name.trim()) {
          return setError('Please enter an account or asset name (e.g. KAsset Thai ESG, Hua Seng Heng).');
        }
        await onCreateAccount({
          bucket: newAcc.bucket,
          asset_type: newAcc.assetType,
          name: newAcc.name.trim(),
          currency: newAcc.currency,
          balance: amt,
          notes: notes.trim(),
          initial_event_type: newAcc.isPriorBalance ? 'INIT' : 'BUY',
          tx_date: txDate,
        });
      } else {
        if (!activeAccount) return setError('Please select an account.');
        let remBal: number | undefined;
        if (eventType === 'SELL') {
          const parsedRem = Number(remainingStr);
          if (!Number.isFinite(parsedRem) || parsedRem < 0) {
            return setError('Remaining account value must be 0 or greater.');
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
    <ModalShell
      open={open}
      onClose={onClose}
      maxWidthClass="max-w-lg"
      icon={<Coins className="h-4 w-4" />}
      iconBoxClass="bg-emerald-500/15 text-emerald-400"
      title="Log Auditable Wealth Transaction"
      subtitle="Every buy, sell, interest & value update is tracked for P&L and Thai tax"
    >
      <form onSubmit={handleSubmit} className="max-h-[80vh] overflow-y-auto p-5 space-y-4 text-xs">
        {accounts.length > 0 && (
          <div className="grid grid-cols-2 box bg-slate-950 p-1 font-bold">
            <button
              type="button"
              onClick={() => setIsNewAccountMode(false)}
              className={`rounded-lg py-1.5 transition ${!isNewAccountMode ? 'bg-slate-800 text-white' : 'text-slate-400 hover:text-slate-200'}`}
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
                isNewAccountMode ? 'bg-emerald-500/20 text-emerald-300' : 'text-slate-400 hover:text-slate-200'
              }`}
            >
              <Plus className="ico-sm" />
              <span>New Account / Asset</span>
            </button>
          </div>
        )}

        {isNewAccountMode ? (
          <div className="space-y-3 subcard p-3.5">
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <label className="block">
                <span className="text-slate-400">Wealth Bucket</span>
                <StyledSelect
                  wrapperClassName="relative mt-1"
                  chevronClassName="right-2 h-3.5 w-3.5 text-slate-400"
                  value={newAcc.bucket}
                  onChange={(e) => {
                    const b = e.target.value as ManualWealthBucketId;
                    setNewAcc((p) => ({ ...p, bucket: b, assetType: WEALTH_BUCKET_ASSET_OPTIONS[b][0].value }));
                  }}
                  className="h-9 w-full btn-dark pl-2.5 pr-7 text-white"
                >
                  <option value="thai_retirement">PVD / RMF / Thai ESG</option>
                  <option value="gold_crypto">Gold &amp; Crypto</option>
                  <option value="cash_emergency">Cash &amp; Emergency</option>
                </StyledSelect>
              </label>

              <label className="block">
                <span className="text-slate-400">Asset Type</span>
                <StyledSelect
                  wrapperClassName="relative mt-1"
                  chevronClassName="right-2 h-3.5 w-3.5 text-slate-400"
                  value={newAcc.assetType}
                  onChange={(e) => setNewAcc((p) => ({ ...p, assetType: e.target.value as WealthAssetType }))}
                  className="h-9 w-full btn-dark pl-2.5 pr-7 text-white"
                >
                  {WEALTH_BUCKET_ASSET_OPTIONS[newAcc.bucket].map((opt) => (
                    <option key={opt.value} value={opt.value}>{opt.label}</option>
                  ))}
                </StyledSelect>
              </label>
            </div>

            <div className="grid grid-cols-3 gap-2.5">
              <label className="col-span-2 block">
                <span className="text-slate-400">Account / Fund Name</span>
                <input
                  type="text"
                  placeholder="e.g. KKP Thai ESG, Hua Seng Heng"
                  value={newAcc.name}
                  onChange={(e) => setNewAcc((p) => ({ ...p, name: e.target.value }))}
                  className="mt-1 h-9 w-full btn-dark px-2.5 text-white placeholder-slate-500"
                />
              </label>
              <label className="block">
                <span className="text-slate-400">Currency</span>
                <StyledSelect
                  wrapperClassName="relative mt-1"
                  chevronClassName="right-2 h-3.5 w-3.5 text-slate-400"
                  value={newAcc.currency}
                  onChange={(e) => setNewAcc((p) => ({ ...p, currency: e.target.value as Currency }))}
                  className="h-9 w-full btn-dark pl-2.5 pr-7 text-white"
                >
                  <option value="THB">THB (฿)</option>
                  <option value="USD">USD ($)</option>
                </StyledSelect>
              </label>
            </div>

            <label className="row pt-0.5 t11 text-slate-300 cursor-pointer">
              <input
                type="checkbox"
                checked={newAcc.isPriorBalance}
                onChange={(e) => setNewAcc((p) => ({ ...p, isPriorBalance: e.target.checked }))}
                className="ico-sm accent-emerald-500"
              />
              <span>
                This is an existing balance from prior years (don&apos;t count as a new {txDate.slice(0, 4)} buy)
              </span>
            </label>
          </div>
        ) : (
          <>
            <label className="block">
              <span className="text-slate-400">Select Account</span>
              <StyledSelect
                wrapperClassName="relative mt-1"
                value={selectedAccountId}
                onChange={(e) => {
                  setSelectedAccountId(Number(e.target.value));
                  setRemainingTouched(false);
                }}
                className="h-9 w-full inp-base pl-3 pr-8 font-semibold text-white"
              >
                {accounts.map((acc) => (
                  <option key={acc.id} value={acc.id}>
                    [{acc.asset_type}] {acc.name} — {formatNativeCurrency(acc.balance, acc.currency)} (Cost{' '}
                    {formatNativeCurrency(acc.cost_basis ?? acc.balance, acc.currency)})
                  </option>
                ))}
              </StyledSelect>
            </label>

            <div className="grid grid-cols-2 gap-1.5 sm:grid-cols-4 font-bold">
              {EVENT_PILLS.map(({ id, label, Icon, activeCls }) => (
                <button
                  key={id}
                  type="button"
                  onClick={() => {
                    setEventType(id);
                    if (id === 'SELL') setRemainingTouched(false);
                    if (id === 'VALUATION' && activeAccount) setAmountStr(String(activeAccount.balance));
                  }}
                  className={`inline-flex items-center justify-center gap-1 rounded-xl border py-2 px-2 transition ${
                    eventType === id ? activeCls : 'border-slate-800 bg-slate-950 text-slate-400 hover:text-slate-200'
                  }`}
                >
                  <Icon className="ico-sm" />
                  <span>{label}</span>
                </button>
              ))}
            </div>
          </>
        )}

        {isTaxDeductibleBuy && (
          <div className="row rounded-xl border border-emerald-500/35 bg-emerald-500/10 px-3 py-2 t11 text-emerald-200">
            <Sparkles className="ico-sm text-emerald-400 shrink-0" />
            <span>
              <strong>Auto Tax Deduction:</strong> This {activeAssetType === 'THAI_ESG' ? 'Thai ESG' : 'RMF'} purchase
              will automatically deduct from your <strong>{txDate.slice(0, 4)}</strong> Thai taxable income.
            </span>
          </div>
        )}

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <label className="block">
            <span className="text-slate-400">{amountLabel} ({activeCurrency})</span>
            <input
              type="number"
              min="0"
              step="any"
              placeholder="0.00"
              value={amountStr}
              onChange={(e) => setAmountStr(e.target.value)}
              className="mt-1 h-9 w-full inp-base px-2.5 font-mono text-sm font-bold text-white focus:border-emerald-500 focus:outline-none"
            />
          </label>
          <label className="block">
            <span className="text-slate-400">Transaction Date</span>
            <input
              type="date"
              value={txDate}
              onChange={(e) => setTxDate(e.target.value)}
              className="mt-1 h-9 w-full inp-base px-2.5 font-mono text-white focus:border-emerald-500 focus:outline-none"
            />
          </label>
        </div>

        {!isNewAccountMode && eventType === 'SELL' && activeAccount && (
          <div className="box bg-slate-950/80 p-3 space-y-2.5">
            <div className="row-b">
              <span className="text-slate-300 font-semibold">
                Remaining Value in {activeAccount.name} After Sale ({activeCurrency})
              </span>
              <button
                type="button"
                onClick={() => {
                  setRemainingStr('0');
                  setRemainingTouched(true);
                }}
                className="rounded-md border border-slate-700 bg-slate-800 px-2 py-0.5 t10 font-bold text-slate-200 hover:bg-slate-700"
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
              className="h-9 w-full btn-dark px-2.5 font-mono text-white"
            />
            {sellPreview && (
              <div className="flex items-center justify-between border-t border-slate-800 pt-2 t11">
                <span className="text-slate-400">
                  Cost basis sold: {formatNativeCurrency(sellPreview.costSold, activeCurrency)}
                </span>
                <span className={`font-mono font-bold ${pnlTextClass(sellPreview.realizedPnl)}`}>
                  Realized P&amp;L: {sellPreview.realizedPnl >= 0 ? '+' : ''}
                  {formatNativeCurrency(sellPreview.realizedPnl, activeCurrency)} ({formatSignedPct(sellPreview.pct, 1)})
                </span>
              </div>
            )}
          </div>
        )}

        {!isNewAccountMode && eventType === 'VALUATION' && valuationPreview && (
          <div className="flex items-center justify-between box bg-slate-950/80 px-3 py-2.5 t11">
            <span className="text-slate-400">
              Value change: {valuationPreview.delta >= 0 ? '+' : ''}
              {formatNativeCurrency(valuationPreview.delta, activeCurrency)}
            </span>
            <span className={`font-mono font-bold ${pnlTextClass(valuationPreview.unrealized)}`}>
              Open P&amp;L vs Cost: {valuationPreview.unrealized >= 0 ? '+' : ''}
              {formatNativeCurrency(valuationPreview.unrealized, activeCurrency)}
            </span>
          </div>
        )}

        <label className="block">
          <span className="text-slate-400">Note (optional)</span>
          <input
            type="text"
            placeholder="e.g. Year-end Thai ESG tax shield, bought 0.5 baht gold dip..."
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
            className="mt-1 h-9 w-full inp-base px-2.5 text-white placeholder-slate-500"
          />
        </label>

        {error && <p className="text-rose-400 font-semibold">{error}</p>}

        <ModalActions
          onCancel={onClose}
          disabled={isSaving}
          className="flex justify-end gap-2 border-t border-slate-800 pt-3.5"
          submitLabel={isSaving ? 'Recording...' : 'Record Transaction'}
        />
      </form>
    </ModalShell>
  );
};
