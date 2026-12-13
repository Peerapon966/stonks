import React from 'react';
import { ArrowRightLeft, PieChart, SlidersHorizontal } from 'lucide-react';
import {
  Currency,
  formatThbMoney,
  MoneyPlanDashboard,
} from '../../api';

interface AllocationDcaCardProps {
  data: MoneyPlanDashboard;
  currency: Currency;
  onOpenSetup: () => void;
}

export const AllocationDcaCard: React.FC<AllocationDcaCardProps> = ({
  data,
  currency,
  onOpenSetup,
}) => {
  const fxRate = data.fx.rate || 34.5;
  const { allocation, cashflow } = data;

  return (
    <section className="rounded-2xl border border-slate-800/90 bg-slate-900/75 p-5 shadow-lg">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <PieChart className="h-4 w-4 text-violet-400" />
          <h2 className="text-sm font-bold text-white">
            Allocation Drift &amp; Next Month&apos;s DCA Guide
          </h2>
        </div>
        <button
          type="button"
          onClick={onOpenSetup}
          className="inline-flex items-center gap-1 text-[11px] font-bold text-slate-400 hover:text-white transition"
        >
          <SlidersHorizontal className="h-3 w-3" />
          <span>Edit Targets</span>
        </button>
      </div>

      {/* Macro Monthly Cashflow Waterfall */}
      <div className="mt-4 grid grid-cols-2 gap-2.5 sm:grid-cols-4 text-xs">
        <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3">
          <div className="text-[10px] uppercase font-bold text-slate-500">Est. Take-Home</div>
          <div className="mt-1 font-mono text-sm font-bold text-white">
            {formatThbMoney(cashflow.monthly_take_home_ex_bonus_thb, currency, fxRate)}
          </div>
          <div className="mt-0.5 text-[10px] text-slate-500">After PVD, SSO &amp; tax</div>
        </div>
        <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3">
          <div className="text-[10px] uppercase font-bold text-slate-500">Living Burn</div>
          <div className="mt-1 font-mono text-sm font-bold text-amber-300">
            {formatThbMoney(cashflow.monthly_living_burn_thb, currency, fxRate)}
          </div>
          <div className="mt-0.5 text-[10px] text-slate-500">Fixed monthly expenses</div>
        </div>
        <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3">
          <div className="text-[10px] uppercase font-bold text-slate-500">Planned DCA</div>
          <div className="mt-1 font-mono text-sm font-bold text-emerald-300">
            {formatThbMoney(cashflow.total_discretionary_dca_thb, currency, fxRate)}
          </div>
          <div className="mt-0.5 text-[10px] text-slate-500">
            + {formatThbMoney(cashflow.auto_retirement_monthly_thb, currency, fxRate)} auto PVD/Tax
          </div>
        </div>
        <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3">
          <div className="text-[10px] uppercase font-bold text-slate-500">Unallocated</div>
          <div
            className={`mt-1 font-mono text-sm font-bold ${
              cashflow.monthly_unallocated_cashflow_thb >= 0 ? 'text-sky-300' : 'text-rose-400'
            }`}
          >
            {formatThbMoney(cashflow.monthly_unallocated_cashflow_thb, currency, fxRate)}
          </div>
          <div className="mt-0.5 text-[10px] text-slate-500">
            {cashflow.monthly_unallocated_cashflow_thb >= 0 ? 'Extra buffer/month' : 'DCA exceeds surplus'}
          </div>
        </div>
      </div>

      {/* Allocation Drift + Next DCA Table */}
      <div className="mt-4 space-y-2.5">
        {!allocation.has_valid_targets && (
          <div className="rounded-xl border border-slate-800 bg-slate-950/60 px-3.5 py-2.5 text-xs text-slate-400">
            Optional target % weights aren&apos;t set (or don&apos;t sum to 100%) — showing your configured monthly DCA split. Set Target Allocation % in{' '}
            <button
              type="button"
              onClick={onOpenSetup}
              className="font-bold text-emerald-400 hover:underline"
            >
              Edit Plan
            </button>{' '}
            to unlock automatic rebalance-by-contribution guidance.
          </div>
        )}

        {allocation.has_valid_targets && (
          <div className="flex items-center gap-2 rounded-xl border border-emerald-500/25 bg-emerald-500/10 px-3.5 py-2 text-xs text-emerald-200">
            <ArrowRightLeft className="h-3.5 w-3.5 text-emerald-400 shrink-0" />
            <span>
              <strong>Rebalance via New Cash:</strong> Direct your{' '}
              <strong>{formatThbMoney(allocation.total_monthly_dca_thb, currency, fxRate)}</strong>{' '}
              monthly DCA into underweight buckets below — no selling required.
            </span>
          </div>
        )}

        <div className="space-y-2">
          {allocation.buckets.map((row) => {
            const driftBadge =
              row.status === 'underweight'
                ? 'bg-sky-500/15 text-sky-300 border-sky-500/30'
                : row.status === 'overweight'
                ? 'bg-amber-500/15 text-amber-300 border-amber-500/30'
                : row.status === 'on_target'
                ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30'
                : 'bg-slate-800 text-slate-400 border-slate-700';

            return (
              <div
                key={row.bucket}
                className="rounded-xl border border-slate-800/80 bg-slate-950/60 px-3.5 py-3 text-xs"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <span className="font-bold text-white">{row.short_label}</span>
                    <span className="font-mono text-slate-300">{row.current_pct.toFixed(1)}%</span>
                    {row.target_pct !== null && (
                      <>
                        <span className="text-slate-600">→</span>
                        <span className="font-mono text-slate-400">Target {row.target_pct}%</span>
                        <span className={`rounded border px-1.5 py-0.5 font-mono text-[10px] font-bold ${driftBadge}`}>
                          {row.drift_pct! >= 0 ? '+' : ''}
                          {row.drift_pct!.toFixed(1)}%
                        </span>
                      </>
                    )}
                  </div>

                  <div className="text-right font-mono">
                    <span className="text-[11px] text-slate-400">Next DCA: </span>
                    <span className="font-bold text-emerald-300">
                      {formatThbMoney(row.suggested_next_dca_thb, currency, fxRate)}
                    </span>
                  </div>
                </div>

                {/* Dual current vs target indicator bar */}
                <div className="relative mt-2 h-2 w-full overflow-hidden rounded-full bg-slate-800">
                  <div
                    className="h-full rounded-full bg-violet-400/80"
                    style={{ width: `${Math.min(100, Math.max(0, row.current_pct))}%` }}
                  />
                  {row.target_pct !== null && (
                    <div
                      title={`Target ${row.target_pct}%`}
                      className="absolute top-0 bottom-0 w-0.5 bg-white shadow"
                      style={{ left: `${Math.min(100, Math.max(0, row.target_pct))}%` }}
                    />
                  )}
                </div>
              </div>
            );
          })}
        </div>
      </div>
    </section>
  );
};
