import React, { useMemo, useState } from 'react';
import { CalendarCheck2, CheckCircle2 } from '../icons';
import {
  Currency,
  formatNativeCurrency,
  formatSignedThbMoney,
  formatThbMoney,
  MoneyPlanDashboard,
  MonthlyCheckInAccountInput,
} from '../../api';
import { ModalActions, ModalShell } from '../ModalShell';
import { MANUAL_BUCKET_TITLES } from '../ui';

interface MonthlyCheckInModalProps {
  open: boolean;
  data: MoneyPlanDashboard;
  currency: Currency;
  isSaving: boolean;
  onClose: () => void;
  onSubmitCheckIn: (
    accounts: MonthlyCheckInAccountInput[],
    snapshotDate?: string
  ) => Promise<unknown>;
}

export const MonthlyCheckInModal: React.FC<MonthlyCheckInModalProps> = ({
  open,
  data,
  currency,
  isSaving,
  onClose,
  onSubmitCheckIn,
}) => {
  const fxRate = data.fx.rate || 34.5;
  const [drafts, setDrafts] = useState<Record<number, string>>(() =>
    Object.fromEntries(data.accounts.map((acc) => [acc.id, String(acc.balance)]))
  );
  const [error, setError] = useState<string | null>(null);

  const previewStats = useMemo(() => {
    let manualNewThb = 0;
    for (const acc of data.accounts) {
      const raw = Number(drafts[acc.id] ?? acc.balance);
      const safe = Number.isFinite(raw) && raw >= 0 ? raw : acc.balance;
      manualNewThb += acc.currency === 'USD' ? safe * fxRate : safe;
    }
    const newTotalThb = data.summary.us_portfolio_thb + manualNewThb;
    return { newTotalThb, deltaThb: newTotalThb - data.summary.total_net_worth_thb };
  }, [data.accounts, data.summary.total_net_worth_thb, data.summary.us_portfolio_thb, drafts, fxRate]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const updates: MonthlyCheckInAccountInput[] = [];
    for (const acc of data.accounts) {
      const num = Number(drafts[acc.id]);
      if (!Number.isFinite(num) || num < 0) {
        setError(`Invalid balance for "${acc.name}". Must be 0 or greater.`);
        return;
      }
      updates.push({ account_id: acc.id, balance: num });
    }
    try {
      await onSubmitCheckIn(updates);
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Check-in failed');
    }
  };

  return (
    <ModalShell
      open={open}
      onClose={onClose}
      maxWidthClass="max-w-xl"
      icon={<CalendarCheck2 className="h-4 w-4" />}
      title="Monthly Balance Check-In"
      subtitle="Update non-US balances & log today's Total Net Worth snapshot"
    >
      <form onSubmit={handleSubmit} className="max-h-[80vh] overflow-y-auto p-5 space-y-4">
        <div className="flex items-center justify-between rounded-xl border border-sky-500/25 bg-sky-500/10 px-4 py-3 text-xs">
          <div>
            <div className="font-bold text-sky-200">US Portfolio (Auto-Synced)</div>
            <div className="text-sky-300/75">
              Live market value + brokerage cash @ ฿{fxRate.toFixed(2)}/$
            </div>
          </div>
          <div className="font-mono text-sm font-bold text-white">
            {formatThbMoney(data.summary.us_portfolio_thb, currency, fxRate)}
          </div>
        </div>

        {data.accounts.length === 0 ? (
          <div className="rounded-xl border border-dashed border-slate-700 p-4 text-center text-xs text-slate-400">
            You have no manual accounts yet. Submitting now will still save a Net Worth snapshot of
            your live US Portfolio.
          </div>
        ) : (
          <div className="space-y-2.5">
            {data.accounts.map((acc) => (
              <div
                key={acc.id}
                className="flex flex-wrap items-center justify-between gap-3 subcard px-3.5 py-3"
              >
                <div className="min-w-0">
                  <div className="text-xs font-bold text-white">{acc.name}</div>
                  <div className="t11 text-slate-400">
                    {MANUAL_BUCKET_TITLES[acc.bucket] || acc.bucket} · Prev{' '}
                    {formatNativeCurrency(acc.balance, acc.currency)}
                  </div>
                </div>
                <div className="row">
                  <span className="text-xs font-mono text-slate-400">
                    {acc.currency === 'USD' ? '$' : '฿'}
                  </span>
                  <input
                    type="number"
                    step="any"
                    min="0"
                    value={drafts[acc.id] ?? ''}
                    onChange={(e) => setDrafts((prev) => ({ ...prev, [acc.id]: e.target.value }))}
                    className="w-36 btn-dark px-2.5 py-1.5 text-right font-mono text-sm font-bold text-white focus:border-emerald-500 focus:outline-none"
                  />
                </div>
              </div>
            ))}
          </div>
        )}

        <div className="flex items-center justify-between box bg-slate-950 px-4 py-3">
          <div className="text-xs text-slate-400">New Total Net Worth</div>
          <div className="text-right">
            <div className="font-mono text-base font-black text-white">
              {formatThbMoney(previewStats.newTotalThb, currency, fxRate)}
            </div>
            <div
              className={`font-mono text-xs font-bold ${
                previewStats.deltaThb >= 0 ? 'text-emerald-400' : 'text-rose-400'
              }`}
            >
              {formatSignedThbMoney(previewStats.deltaThb, currency, fxRate)} vs current
            </div>
          </div>
        </div>

        {error && <p className="text-xs text-rose-400">{error}</p>}

        <ModalActions
          onCancel={onClose}
          disabled={isSaving}
          submitLabel={
            <>
              <CheckCircle2 className="ico-sm" />
              <span>{isSaving ? 'Saving...' : 'Save Check-In & Snapshot'}</span>
            </>
          }
        />
      </form>
    </ModalShell>
  );
};
