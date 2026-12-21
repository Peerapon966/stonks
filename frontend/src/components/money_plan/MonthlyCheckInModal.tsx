import React, { useEffect, useMemo, useRef, useState } from 'react';
import { CalendarCheck2, CheckCircle2, X } from 'lucide-react';
import {
  Currency,
  formatNativeCurrency,
  formatSignedThbMoney,
  formatThbMoney,
  MoneyPlanDashboard,
} from '../../api';

interface MonthlyCheckInModalProps {
  open: boolean;
  data: MoneyPlanDashboard;
  currency: Currency;
  isSaving: boolean;
  onClose: () => void;
  onSubmitCheckIn: (
    accounts: Array<{ account_id: number; balance: number }>,
    snapshotDate?: string
  ) => Promise<unknown>;
}

const BUCKET_TITLES: Record<string, string> = {
  cash_emergency: 'Cash & Emergency Fund',
  thai_retirement: 'Thai Tax-Advantaged & Retirement',
  gold_crypto: 'Gold & Crypto / Alternatives',
};

export const MonthlyCheckInModal: React.FC<MonthlyCheckInModalProps> = ({
  open,
  data,
  currency,
  isSaving,
  onClose,
  onSubmitCheckIn,
}) => {
  const fxRate = data.fx.rate || 34.5;
  const [drafts, setDrafts] = useState<Record<number, string>>({});
  const [error, setError] = useState<string | null>(null);
  const prevOpenRef = useRef(false);

  useEffect(() => {
    const justOpened = open && !prevOpenRef.current;
    prevOpenRef.current = open;
    if (!justOpened) return;
    const init: Record<number, string> = {};
    for (const acc of data.accounts) {
      init[acc.id] = String(acc.balance);
    }
    setDrafts(init);
    setError(null);
  }, [open, data.accounts]);

  const previewStats = useMemo(() => {
    let manualNewThb = 0;
    for (const acc of data.accounts) {
      const raw = Number(drafts[acc.id] ?? acc.balance);
      const safe = Number.isFinite(raw) && raw >= 0 ? raw : acc.balance;
      manualNewThb += acc.currency === 'USD' ? safe * fxRate : safe;
    }
    const newTotalThb = data.summary.us_portfolio_thb + manualNewThb;
    const deltaThb = newTotalThb - data.summary.total_net_worth_thb;
    return { newTotalThb, deltaThb };
  }, [data.accounts, data.summary.total_net_worth_thb, data.summary.us_portfolio_thb, drafts, fxRate]);

  if (!open) return null;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const updates: Array<{ account_id: number; balance: number }> = [];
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
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/80 p-4 backdrop-blur-sm">
      <div className="w-full max-w-xl rounded-2xl border border-slate-800 bg-slate-900 shadow-2xl overflow-hidden">
        <div className="flex items-center justify-between border-b border-slate-800 px-5 py-4">
          <div className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-xl bg-emerald-500/15 text-emerald-400">
              <CalendarCheck2 className="h-4 w-4" />
            </div>
            <div>
              <h2 className="text-base font-bold text-white">Monthly Balance Check-In</h2>
              <p className="text-xs text-slate-400">
                Update non-US balances &amp; log today&apos;s Total Net Worth snapshot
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

        <form onSubmit={handleSubmit} className="max-h-[75vh] overflow-y-auto p-5 space-y-4">
          {/* Live US Portfolio Auto-Synced Row */}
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
              You have no manual accounts yet. Submitting now will still save a Net Worth snapshot of your live US Portfolio.
            </div>
          ) : (
            <div className="space-y-2.5">
              {data.accounts.map((acc) => (
                <div
                  key={acc.id}
                  className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-800 bg-slate-950/70 px-3.5 py-3"
                >
                  <div className="min-w-0">
                    <div className="text-xs font-bold text-white">{acc.name}</div>
                    <div className="text-[11px] text-slate-400">
                      {BUCKET_TITLES[acc.bucket] || acc.bucket} · Prev{' '}
                      {formatNativeCurrency(acc.balance, acc.currency)}
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    <span className="text-xs font-mono text-slate-400">
                      {acc.currency === 'USD' ? '$' : '฿'}
                    </span>
                    <input
                      type="number"
                      step="any"
                      min="0"
                      value={drafts[acc.id] ?? ''}
                      onChange={(e) =>
                        setDrafts((prev) => ({ ...prev, [acc.id]: e.target.value }))
                      }
                      className="w-36 rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-right font-mono text-sm font-bold text-white focus:border-emerald-500 focus:outline-none"
                    />
                  </div>
                </div>
              ))}
            </div>
          )}

          {/* Live Delta Preview */}
          <div className="flex items-center justify-between rounded-xl border border-slate-800 bg-slate-950 px-4 py-3">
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

          <div className="flex justify-end gap-2 pt-1">
            <button
              type="button"
              onClick={onClose}
              className="rounded-xl border border-slate-700 px-4 py-2 text-xs font-semibold text-slate-300 hover:bg-slate-800"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={isSaving}
              className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-500 px-4 py-2 text-xs font-bold text-slate-950 hover:bg-emerald-400 disabled:opacity-50"
            >
              <CheckCircle2 className="h-3.5 w-3.5" />
              <span>{isSaving ? 'Saving...' : 'Save Check-In & Snapshot'}</span>
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};
