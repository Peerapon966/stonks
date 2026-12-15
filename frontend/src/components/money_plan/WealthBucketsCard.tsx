import React, { useState } from 'react';
import {
  ArrowUpRight,
  ChevronDown,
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
  formatSignedThbMoney,
  formatThbMoney,
  ManualWealthBucketId,
  MoneyPlanDashboard,
  WealthAccount,
  WealthAssetType,
  WealthBucketId,
} from '../../api';
import { WealthTxModalPreset } from './WealthTransactionModal';

interface WealthBucketsCardProps {
  data: MoneyPlanDashboard;
  currency: Currency;
  isSaving: boolean;
  onGoToUsPortfolio: () => void;
  onOpenWealthTxModal: (preset?: WealthTxModalPreset) => void;
  onUpdateAccount: (
    accountId: number,
    payload: {
      asset_type?: WealthAssetType;
      name?: string;
      currency?: Currency;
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
    bar: string;
  }
> = {
  us_portfolio: {
    icon: <TrendingUp className="h-4 w-4 text-sky-400" />,
    ring: 'border-sky-500/25',
    bar: 'bg-sky-400',
  },
  cash_emergency: {
    icon: <Shield className="h-4 w-4 text-emerald-400" />,
    ring: 'border-emerald-500/25',
    bar: 'bg-emerald-400',
  },
  thai_retirement: {
    icon: <Landmark className="h-4 w-4 text-violet-400" />,
    ring: 'border-violet-500/25',
    bar: 'bg-violet-400',
  },
  gold_crypto: {
    icon: <Coins className="h-4 w-4 text-amber-400" />,
    ring: 'border-amber-500/25',
    bar: 'bg-amber-400',
  },
};

const EDIT_ASSET_TYPES: Record<ManualWealthBucketId, WealthAssetType[]> = {
  cash_emergency: ['CASH'],
  thai_retirement: ['THAI_ESG', 'RMF', 'PVD', 'SSF'],
  gold_crypto: ['GOLD', 'CRYPTO', 'OTHER'],
};

function renderPaceBadge(status?: string) {
  if (status === 'outperforming') {
    return (
      <span className="rounded border border-emerald-500/35 bg-emerald-500/15 px-1.5 py-0.5 text-[10px] font-bold text-emerald-300">
        Outperforming
      </span>
    );
  }
  if (status === 'underperforming') {
    return (
      <span className="rounded border border-rose-500/35 bg-rose-500/15 px-1.5 py-0.5 text-[10px] font-bold text-rose-300">
        Lagging Baseline
      </span>
    );
  }
  if (status === 'safety_net') {
    return (
      <span className="rounded border border-emerald-500/25 bg-slate-900 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-300">
        Protected Safety Net
      </span>
    );
  }
  if (status === 'empty') {
    return null;
  }
  return (
    <span className="rounded border border-slate-700 bg-slate-900 px-1.5 py-0.5 text-[10px] font-semibold text-slate-300">
      On Baseline
    </span>
  );
}

export const WealthBucketsCard: React.FC<WealthBucketsCardProps> = ({
  data,
  currency,
  isSaving,
  onGoToUsPortfolio,
  onOpenWealthTxModal,
  onUpdateAccount,
  onDeleteAccount,
}) => {
  const fxRate = data.fx.rate || 34.5;
  const [editingAccount, setEditingAccount] = useState<WealthAccount | null>(null);
  const [formName, setFormName] = useState('');
  const [formAssetType, setFormAssetType] = useState<WealthAssetType>('CASH');
  const [formCurrency, setFormCurrency] = useState<Currency>('THB');
  const [formNotes, setFormNotes] = useState('');
  const [formError, setFormError] = useState<string | null>(null);

  const openEditForm = (acc: WealthAccount) => {
    setEditingAccount(acc);
    setFormName(acc.name);
    setFormAssetType(acc.asset_type || 'CASH');
    setFormCurrency(acc.currency);
    setFormNotes(acc.notes || '');
    setFormError(null);
  };

  const closeForm = () => {
    setEditingAccount(null);
    setFormError(null);
  };

  const handleSubmitEdit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!editingAccount) return;
    const cleanName = formName.trim();
    if (!cleanName) {
      setFormError('Please enter an account name.');
      return;
    }
    try {
      await onUpdateAccount(editingAccount.id, {
        name: cleanName,
        asset_type: formAssetType,
        currency: formCurrency,
        notes: formNotes.trim(),
      });
      closeForm();
    } catch (err) {
      setFormError(err instanceof Error ? err.message : 'Failed to update account');
    }
  };

  return (
    <section className="rounded-2xl border border-slate-800/90 bg-slate-900/75 p-5 shadow-lg">
      <div className="flex flex-wrap items-center justify-between gap-2.5">
        <div>
          <div className="flex items-center gap-2">
            <Layers className="h-4 w-4 text-emerald-400" />
            <h2 className="text-sm font-bold text-white">4 Auditable Wealth Buckets</h2>
          </div>
          <p className="mt-0.5 text-xs text-slate-400">
            Every buy, sell, interest &amp; value update is logged for P&amp;L and Thai tax
          </p>
        </div>
        <button
          type="button"
          onClick={() => onOpenWealthTxModal({ eventType: 'BUY' })}
          className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-500 px-3 py-1.5 text-xs font-bold text-slate-950 shadow hover:bg-emerald-400 transition"
        >
          <Plus className="h-3.5 w-3.5 stroke-[2.5]" />
          <span>Log Wealth Move</span>
        </button>
      </div>

      <div className="mt-4 grid grid-cols-1 gap-4 lg:grid-cols-2">
        {data.buckets.map((bucket) => {
          const accent = BUCKET_ACCENT[bucket.id];
          const perf = bucket.performance;
          const isEditOpenHere = Boolean(
            editingAccount && editingAccount.bucket === bucket.id
          );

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
                      <span title="Internal historical baseline used for plan projections">
                        {bucket.expected_return_pct}%/yr model
                      </span>
                    </div>
                  </div>
                </div>

                {/* Weight bar */}
                <div className="mt-2.5 h-1.5 w-full overflow-hidden rounded-full bg-slate-800">
                  <div
                    className={`h-full rounded-full ${accent.bar}`}
                    style={{
                      width: `${Math.min(
                        100,
                        Math.max(bucket.value_thb > 0 ? 2 : 0, bucket.weight_pct)
                      )}%`,
                    }}
                  />
                </div>

                {/* Actual vs Expected Performance Strip */}
                {perf && (perf.value_thb > 0 || perf.principal_invested_thb > 0) && (
                  <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-800/80 bg-slate-900/50 px-2.5 py-1.5 text-[11px]">
                    {bucket.id === 'cash_emergency' ? (
                      <span className="text-slate-300">
                        Runway:{' '}
                        <strong className="font-mono text-emerald-300">
                          {data.summary.runway_months.toFixed(1)} mo
                        </strong>{' '}
                        / {data.summary.target_runway_months} mo target
                      </span>
                    ) : (
                      <span className="font-mono text-slate-300">
                        P&amp;L:{' '}
                        <strong
                          className={
                            perf.total_pnl_thb >= 0 ? 'text-emerald-400' : 'text-rose-400'
                          }
                        >
                          {formatSignedThbMoney(perf.total_pnl_thb, currency, fxRate)} (
                          {perf.actual_return_pct >= 0 ? '+' : ''}
                          {perf.actual_return_pct.toFixed(1)}%)
                        </strong>
                      </span>
                    )}
                    {renderPaceBadge(perf.status)}
                  </div>
                )}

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
                      <span>Open US Ledger</span>
                      <ArrowUpRight className="h-3.5 w-3.5" />
                    </button>
                  </div>
                ) : (
                  <div className="mt-3 space-y-2">
                    {bucket.accounts.length === 0 && (
                      <div className="rounded-lg border border-dashed border-slate-800 px-3 py-2.5 text-xs text-slate-500">
                        No accounts yet. Click <strong>+ Add Account / Buy</strong> below.
                      </div>
                    )}

                    {bucket.accounts.map((acc) => {
                      const accPnl = acc.total_pnl ?? 0;
                      const accPct = acc.return_pct ?? 0;
                      return (
                        <div
                          key={acc.id}
                          className="flex items-center justify-between gap-2 rounded-lg border border-slate-800/80 bg-slate-900/60 px-3 py-2 text-xs"
                        >
                          <div className="min-w-0">
                            <div className="flex flex-wrap items-center gap-1.5">
                              <span className="font-semibold text-slate-100 truncate">
                                {acc.name}
                              </span>
                              <span className="rounded border border-slate-700 bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] font-bold text-slate-300">
                                {acc.asset_type}
                              </span>
                              {acc.is_stale && (
                                <span className="rounded bg-amber-500/15 px-1.5 py-0.5 text-[10px] font-bold text-amber-300">
                                  {acc.days_since_checkin}d old
                                </span>
                              )}
                            </div>
                            <div className="mt-0.5 flex flex-wrap items-center gap-1.5 text-[11px] font-mono text-slate-500">
                              <span>
                                Cost {formatNativeCurrency(acc.cost_basis ?? acc.balance, acc.currency)}
                              </span>
                              {Math.abs(accPnl) >= 0.5 && (
                                <span
                                  className={
                                    accPnl >= 0 ? 'text-emerald-400 font-semibold' : 'text-rose-400 font-semibold'
                                  }
                                >
                                  · {accPnl >= 0 ? '+' : ''}
                                  {formatNativeCurrency(accPnl, acc.currency)} (
                                  {accPct >= 0 ? '+' : ''}
                                  {accPct.toFixed(1)}%)
                                </span>
                              )}
                            </div>
                          </div>

                          <div className="flex items-center gap-1.5 shrink-0">
                            <div className="text-right mr-1">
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
                              onClick={() =>
                                onOpenWealthTxModal({
                                  accountId: acc.id,
                                  eventType: 'BUY',
                                })
                              }
                              title={`Log transaction for ${acc.name}`}
                              className="rounded-md border border-emerald-500/35 bg-emerald-500/10 px-2 py-1 text-[10px] font-bold text-emerald-300 hover:bg-emerald-500/20 transition"
                            >
                              + Log
                            </button>
                            <button
                              type="button"
                              onClick={() => openEditForm(acc)}
                              title="Edit account name / type"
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
                      );
                    })}

                    {/* Metadata-only Edit Form (all balance moves go through auditable transactions!) */}
                    {isEditOpenHere && editingAccount && (
                      <form
                        onSubmit={handleSubmitEdit}
                        className="rounded-lg border border-slate-700 bg-slate-900 p-3 space-y-2.5 text-xs"
                      >
                        <div className="flex items-center justify-between">
                          <span className="font-bold text-slate-200">
                            Edit {editingAccount.name} Details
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
                            placeholder="Account name"
                            value={formName}
                            onChange={(e) => setFormName(e.target.value)}
                            className="h-8 rounded-lg border border-slate-700 bg-slate-950 px-2.5 text-white"
                          />
                          <div className="relative">
                            <select
                              value={formAssetType}
                              onChange={(e) => setFormAssetType(e.target.value as WealthAssetType)}
                              className="appearance-none h-8 w-full rounded-lg border border-slate-700 bg-slate-950 pl-2.5 pr-7 text-white"
                            >
                              {EDIT_ASSET_TYPES[editingAccount.bucket].map((t) => (
                                <option key={t} value={t}>
                                  {t}
                                </option>
                              ))}
                            </select>
                            <ChevronDown className="pointer-events-none absolute right-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
                          </div>
                          <div className="relative">
                            <select
                              value={formCurrency}
                              onChange={(e) => setFormCurrency(e.target.value as Currency)}
                              className="appearance-none h-8 w-full rounded-lg border border-slate-700 bg-slate-950 pl-2.5 pr-7 text-white"
                            >
                              <option value="THB">THB (฿)</option>
                              <option value="USD">USD ($)</option>
                            </select>
                            <ChevronDown className="pointer-events-none absolute right-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
                          </div>
                        </div>

                        <input
                          type="text"
                          placeholder="Optional note"
                          value={formNotes}
                          onChange={(e) => setFormNotes(e.target.value)}
                          className="h-8 w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 text-white placeholder-slate-500"
                        />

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
                            Save Details
                          </button>
                        </div>
                      </form>
                    )}
                  </div>
                )}
              </div>

              {!bucket.is_auto && (
                <div className="mt-3 pt-2 border-t border-slate-800/70 flex items-center justify-between">
                  <span className="text-[11px] text-slate-500">
                    Planned DCA: {formatThbMoney(bucket.monthly_dca_thb, currency, fxRate)}/mo
                  </span>
                  <button
                    type="button"
                    onClick={() =>
                      onOpenWealthTxModal({
                        bucket: bucket.id as ManualWealthBucketId,
                        createNew: true,
                      })
                    }
                    className="inline-flex items-center gap-1 rounded-lg border border-slate-800 bg-slate-900 px-2.5 py-1 text-[11px] font-bold text-slate-300 hover:border-slate-700 hover:text-white transition"
                  >
                    <Plus className="h-3 w-3" />
                    <span>Add Account / Buy</span>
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
