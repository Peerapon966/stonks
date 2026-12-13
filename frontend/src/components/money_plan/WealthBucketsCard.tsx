import React, { useState } from 'react';
import {
  ArrowUpRight,
  Coins,
  Edit3,
  Landmark,
  Layers,
  Plus,
  Shield,
  Trash2,
  TrendingUp,
  X,
} from 'lucide-react';
import {
  Currency,
  formatCompactThbMoney,
  formatNativeCurrency,
  formatThbMoney,
  ManualWealthBucketId,
  MoneyPlanDashboard,
  WealthAccount,
  WealthBucketId,
} from '../../api';

interface WealthBucketsCardProps {
  data: MoneyPlanDashboard;
  currency: Currency;
  isSaving: boolean;
  onGoToUsPortfolio: () => void;
  onCreateAccount: (payload: {
    bucket: ManualWealthBucketId;
    name: string;
    currency: Currency;
    balance: number;
    notes?: string;
  }) => Promise<unknown>;
  onUpdateAccount: (
    accountId: number,
    payload: {
      name?: string;
      currency?: Currency;
      balance?: number;
      notes?: string;
    }
  ) => Promise<unknown>;
  onDeleteAccount: (accountId: number) => Promise<unknown>;
}

const BUCKET_ACCENT: Record<
  WealthBucketId,
  {
    icon: React.ReactNode;
    ring: string;
    badge: string;
    bar: string;
  }
> = {
  us_portfolio: {
    icon: <TrendingUp className="h-4 w-4 text-sky-400" />,
    ring: 'border-sky-500/25',
    badge: 'bg-sky-500/15 text-sky-300 border-sky-500/30',
    bar: 'bg-sky-400',
  },
  cash_emergency: {
    icon: <Shield className="h-4 w-4 text-emerald-400" />,
    ring: 'border-emerald-500/25',
    badge: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30',
    bar: 'bg-emerald-400',
  },
  thai_retirement: {
    icon: <Landmark className="h-4 w-4 text-violet-400" />,
    ring: 'border-violet-500/25',
    badge: 'bg-violet-500/15 text-violet-300 border-violet-500/30',
    bar: 'bg-violet-400',
  },
  gold_crypto: {
    icon: <Coins className="h-4 w-4 text-amber-400" />,
    ring: 'border-amber-500/25',
    badge: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
    bar: 'bg-amber-400',
  },
};

export const WealthBucketsCard: React.FC<WealthBucketsCardProps> = ({
  data,
  currency,
  isSaving,
  onGoToUsPortfolio,
  onCreateAccount,
  onUpdateAccount,
  onDeleteAccount,
}) => {
  const fxRate = data.fx.rate || 34.5;
  const [addingBucket, setAddingBucket] = useState<ManualWealthBucketId | null>(null);
  const [editingAccount, setEditingAccount] = useState<WealthAccount | null>(null);

  const [formName, setFormName] = useState('');
  const [formCurrency, setFormCurrency] = useState<Currency>('THB');
  const [formBalance, setFormBalance] = useState('');
  const [formNotes, setFormNotes] = useState('');
  const [formError, setFormError] = useState<string | null>(null);

  const openAddForm = (bucketId: ManualWealthBucketId) => {
    setEditingAccount(null);
    setAddingBucket(bucketId);
    setFormName('');
    setFormCurrency(bucketId === 'gold_crypto' ? 'THB' : 'THB');
    setFormBalance('');
    setFormNotes('');
    setFormError(null);
  };

  const openEditForm = (acc: WealthAccount) => {
    setAddingBucket(null);
    setEditingAccount(acc);
    setFormName(acc.name);
    setFormCurrency(acc.currency);
    setFormBalance(String(acc.balance));
    setFormNotes(acc.notes || '');
    setFormError(null);
  };

  const closeForm = () => {
    setAddingBucket(null);
    setEditingAccount(null);
    setFormError(null);
  };

  const handleSubmitForm = async (e: React.FormEvent) => {
    e.preventDefault();
    const cleanName = formName.trim();
    const numBal = Number(formBalance);
    if (!cleanName) {
      setFormError('Please enter an account name.');
      return;
    }
    if (!Number.isFinite(numBal) || numBal < 0) {
      setFormError('Balance must be 0 or greater.');
      return;
    }

    try {
      if (editingAccount) {
        await onUpdateAccount(editingAccount.id, {
          name: cleanName,
          currency: formCurrency,
          balance: numBal,
          notes: formNotes.trim(),
        });
      } else if (addingBucket) {
        await onCreateAccount({
          bucket: addingBucket,
          name: cleanName,
          currency: formCurrency,
          balance: numBal,
          notes: formNotes.trim(),
        });
      }
      closeForm();
    } catch (err) {
      setFormError(err instanceof Error ? err.message : 'Failed to save account');
    }
  };

  return (
    <section className="rounded-2xl border border-slate-800/90 bg-slate-900/75 p-5 shadow-lg">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Layers className="h-4 w-4 text-emerald-400" />
          <h2 className="text-sm font-bold text-white">4 Wealth Buckets</h2>
        </div>
        <span className="text-xs text-slate-400">
          Live US stocks + named THB/USD accounts
        </span>
      </div>

      <div className="mt-4 grid grid-cols-1 gap-4 lg:grid-cols-2">
        {data.buckets.map((bucket) => {
          const accent = BUCKET_ACCENT[bucket.id];
          const isFormOpenHere =
            (!bucket.is_auto && addingBucket === bucket.id) ||
            (editingAccount && editingAccount.bucket === bucket.id);

          return (
            <div
              key={bucket.id}
              className={`flex flex-col justify-between rounded-xl border bg-slate-950/70 p-4 ${accent.ring}`}
            >
              <div>
                {/* Bucket Header */}
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      {accent.icon}
                      <h3 className="text-sm font-bold text-white truncate">{bucket.label}</h3>
                    </div>
                    <p className="mt-0.5 text-[11px] text-slate-400">{bucket.description}</p>
                  </div>
                  <div className="text-right shrink-0">
                    <div className="text-base font-extrabold text-white tabular-nums">
                      {formatThbMoney(bucket.value_thb, currency, fxRate)}
                    </div>
                    <div className="mt-0.5 flex items-center justify-end gap-1.5 text-[11px] font-mono text-slate-400">
                      <span>{bucket.weight_pct.toFixed(1)}%</span>
                      <span>·</span>
                      <span>{bucket.expected_return_pct}% CAGR</span>
                    </div>
                  </div>
                </div>

                {/* Weight bar */}
                <div className="mt-2.5 h-1.5 w-full overflow-hidden rounded-full bg-slate-800">
                  <div
                    className={`h-full rounded-full ${accent.bar}`}
                    style={{ width: `${Math.min(100, Math.max(bucket.value_thb > 0 ? 2 : 0, bucket.weight_pct))}%` }}
                  />
                </div>

                {/* Auto US Portfolio Body vs Manual Accounts List */}
                {bucket.is_auto ? (
                  <div className="mt-3 flex items-center justify-between rounded-lg border border-slate-800/80 bg-slate-900/70 px-3 py-2.5 text-xs">
                    <div className="text-slate-300">
                      <span className="font-semibold text-white">{bucket.account_count}</span>{' '}
                      US holdings + cash ·{' '}
                      <span className="font-mono text-sky-300">
                        ${bucket.value_usd.toLocaleString(undefined, { maximumFractionDigits: 2 })}
                      </span>
                    </div>
                    <button
                      type="button"
                      onClick={onGoToUsPortfolio}
                      className="inline-flex items-center gap-1 font-bold text-sky-400 hover:text-sky-300 transition shrink-0"
                    >
                      <span>Open US Portfolio</span>
                      <ArrowUpRight className="h-3.5 w-3.5" />
                    </button>
                  </div>
                ) : (
                  <div className="mt-3 space-y-2">
                    {bucket.accounts.length === 0 && !isFormOpenHere && (
                      <div className="rounded-lg border border-dashed border-slate-800 px-3 py-2.5 text-xs text-slate-500">
                        No accounts added yet. Add your first account below.
                      </div>
                    )}

                    {bucket.accounts.map((acc) => (
                      <div
                        key={acc.id}
                        className="flex items-center justify-between gap-2 rounded-lg border border-slate-800/80 bg-slate-900/60 px-3 py-2 text-xs"
                      >
                        <div className="min-w-0">
                          <div className="flex items-center gap-1.5">
                            <span className="font-semibold text-slate-100 truncate">{acc.name}</span>
                            <span className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] text-slate-400">
                              {acc.currency}
                            </span>
                            {acc.is_stale && (
                              <span className="rounded bg-amber-500/15 px-1.5 py-0.5 text-[10px] font-bold text-amber-300">
                                {acc.days_since_checkin}d old
                              </span>
                            )}
                          </div>
                          {acc.notes && (
                            <div className="mt-0.5 text-[11px] text-slate-500 truncate">
                              {acc.notes}
                            </div>
                          )}
                        </div>

                        <div className="flex items-center gap-2 shrink-0">
                          <div className="text-right">
                            <div className="font-mono font-bold text-white">
                              {formatNativeCurrency(acc.balance, acc.currency)}
                            </div>
                            {acc.currency !== currency && (
                              <div className="font-mono text-[10px] text-slate-400">
                                ≈ {formatCompactThbMoney(acc.balance_thb, currency, fxRate)}
                              </div>
                            )}
                          </div>
                          <button
                            type="button"
                            onClick={() => openEditForm(acc)}
                            title="Edit account"
                            className="rounded-md p-1 text-slate-400 hover:bg-slate-800 hover:text-white transition"
                          >
                            <Edit3 className="h-3.5 w-3.5" />
                          </button>
                          <button
                            type="button"
                            onClick={() => onDeleteAccount(acc.id)}
                            disabled={isSaving}
                            title="Delete account"
                            className="rounded-md p-1 text-slate-500 hover:bg-rose-500/15 hover:text-rose-300 transition"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        </div>
                      </div>
                    ))}

                    {/* Inline Add/Edit Account Form */}
                    {isFormOpenHere && (
                      <form
                        onSubmit={handleSubmitForm}
                        className="rounded-lg border border-slate-700 bg-slate-900 p-3 space-y-2.5 text-xs"
                      >
                        <div className="flex items-center justify-between">
                          <span className="font-bold text-slate-200">
                            {editingAccount ? `Edit ${editingAccount.name}` : `Add to ${bucket.short_label}`}
                          </span>
                          <button
                            type="button"
                            onClick={closeForm}
                            className="text-slate-400 hover:text-white"
                          >
                            <X className="h-3.5 w-3.5" />
                          </button>
                        </div>

                        <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                          <input
                            type="text"
                            placeholder="Account name (e.g. KBank, PVD)"
                            value={formName}
                            onChange={(e) => setFormName(e.target.value)}
                            className="sm:col-span-2 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-white placeholder-slate-500 focus:border-emerald-500 focus:outline-none"
                          />
                          <select
                            value={formCurrency}
                            onChange={(e) => setFormCurrency(e.target.value as Currency)}
                            className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-white focus:border-emerald-500 focus:outline-none"
                          >
                            <option value="THB">THB (฿)</option>
                            <option value="USD">USD ($)</option>
                          </select>
                        </div>

                        <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                          <input
                            type="number"
                            step="any"
                            min="0"
                            placeholder={`Current balance (${formCurrency})`}
                            value={formBalance}
                            onChange={(e) => setFormBalance(e.target.value)}
                            className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 font-mono text-white placeholder-slate-500 focus:border-emerald-500 focus:outline-none"
                          />
                          <input
                            type="text"
                            placeholder="Optional note (e.g. 2% yield)"
                            value={formNotes}
                            onChange={(e) => setFormNotes(e.target.value)}
                            className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-white placeholder-slate-500 focus:border-emerald-500 focus:outline-none"
                          />
                        </div>

                        {formError && <p className="text-rose-400">{formError}</p>}

                        <div className="flex justify-end gap-2">
                          <button
                            type="button"
                            onClick={closeForm}
                            className="rounded-lg border border-slate-700 px-3 py-1 font-semibold text-slate-300 hover:bg-slate-800"
                          >
                            Cancel
                          </button>
                          <button
                            type="submit"
                            disabled={isSaving}
                            className="rounded-lg bg-emerald-500 px-3 py-1 font-bold text-slate-950 hover:bg-emerald-400 disabled:opacity-50"
                          >
                            {editingAccount ? 'Save Changes' : 'Add Account'}
                          </button>
                        </div>
                      </form>
                    )}
                  </div>
                )}
              </div>

              {!bucket.is_auto && !isFormOpenHere && (
                <div className="mt-3 pt-2 border-t border-slate-800/70 flex items-center justify-between">
                  <span className="text-[11px] text-slate-500">
                    DCA target: {formatThbMoney(bucket.monthly_dca_thb, currency, fxRate)}/mo
                  </span>
                  <button
                    type="button"
                    onClick={() => openAddForm(bucket.id as ManualWealthBucketId)}
                    className="inline-flex items-center gap-1 rounded-lg border border-slate-800 bg-slate-900 px-2.5 py-1 text-[11px] font-bold text-slate-300 hover:border-slate-700 hover:text-white transition"
                  >
                    <Plus className="h-3 w-3" />
                    <span>Add Account</span>
                  </button>
                </div>
              )}
            </div>
          );
        })}
      </div>
    </section>
  );
};
