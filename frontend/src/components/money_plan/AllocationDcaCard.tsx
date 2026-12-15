import React from 'react';
import { Activity, Award, SlidersHorizontal, TrendingDown } from 'lucide-react';
import {
  Currency,
  formatSignedThbMoney,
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
  const { allocation, cashflow, performance } = data;

  return (
    <section className="rounded-2xl border border-slate-800/90 bg-slate-900/75 p-5 shadow-lg">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <div className="flex items-center gap-2">
            <Activity className="h-4 w-4 text-emerald-400" />
            <h2 className="text-sm font-bold text-white">
              Monthly Cashflow &amp; Actual vs. Expected Pace
            </h2>
          </div>
          <p className="mt-0.5 text-xs text-slate-400">
            Compares your auditable all-time P&amp;L against our internal historical baselines
          </p>
        </div>
        <button
          type="button"
          onClick={onOpenSetup}
          className="inline-flex items-center gap-1 text-[11px] font-bold text-slate-400 hover:text-white transition"
        >
          <SlidersHorizontal className="h-3 w-3" />
          <span>Edit Monthly DCA</span>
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
          <div className="text-[10px] uppercase font-bold text-slate-500">Living Cost</div>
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
            {cashflow.monthly_unallocated_cashflow_thb >= 0
              ? 'Extra buffer/month'
              : 'DCA exceeds surplus'}
          </div>
        </div>
      </div>

      {/* Overall Auditable Investment Scorecard */}
      {performance && (
        <div className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-800 bg-slate-950/70 px-3.5 py-2.5 text-xs">
          <div className="flex flex-wrap items-center gap-2 text-slate-300">
            <span>Total Principal Invested:</span>
            <strong className="font-mono text-white">
              {formatThbMoney(performance.total_principal_invested_thb, currency, fxRate)}
            </strong>
            <span className="text-slate-600">·</span>
            <span>All-Time Net P&amp;L:</span>
            <strong
              className={`font-mono ${
                performance.total_investment_pnl_thb >= 0 ? 'text-emerald-400' : 'text-rose-400'
              }`}
            >
              {formatSignedThbMoney(performance.total_investment_pnl_thb, currency, fxRate)} (
              {performance.total_actual_return_pct >= 0 ? '+' : ''}
              {performance.total_actual_return_pct.toFixed(2)}%)
            </strong>
          </div>
          {performance.closed_win_rate_pct !== null && (
            <span className="rounded border border-emerald-500/30 bg-emerald-500/10 px-2 py-0.5 font-mono text-[11px] font-bold text-emerald-300">
              Closed Exits: {performance.closed_win_count}W–{performance.closed_loss_count}L (
              {performance.closed_win_rate_pct.toFixed(0)}%)
            </span>
          )}
        </div>
      )}

      {/* Per-Bucket Actual vs. Read-Only Model Baseline */}
      <div className="mt-3.5 space-y-2">
        {allocation.buckets.map((row) => {
          const badgeClass =
            row.status === 'outperforming'
              ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/35'
              : row.status === 'underperforming'
              ? 'bg-rose-500/15 text-rose-300 border-rose-500/35'
              : row.status === 'safety_net'
              ? 'bg-emerald-500/10 text-emerald-300 border-emerald-500/25'
              : 'bg-slate-800 text-slate-300 border-slate-700';

          const badgeText =
            row.status === 'outperforming'
              ? `Outperforming (${row.alpha_vs_expected_pct >= 0 ? '+' : ''}${row.alpha_vs_expected_pct.toFixed(1)}%)`
              : row.status === 'underperforming'
              ? `Lagging (${row.alpha_vs_expected_pct.toFixed(1)}%)`
              : row.status === 'safety_net'
              ? 'Protected Safety Net'
              : row.status === 'empty'
              ? 'Not Funded Yet'
              : 'On Baseline Pace';

          return (
            <div
              key={row.bucket}
              className="rounded-xl border border-slate-800/80 bg-slate-950/60 px-3.5 py-3 text-xs"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-bold text-white">{row.short_label}</span>
                  <span className="font-mono text-slate-400">
                    {row.current_pct.toFixed(1)}% share
                  </span>
                  <span className="rounded bg-slate-800/90 px-1.5 py-0.5 font-mono text-[10px] text-slate-400">
                    Model: {row.model_annual_return_pct}%/yr
                  </span>
                  <span className={`rounded border px-1.5 py-0.5 font-mono text-[10px] font-bold ${badgeClass}`}>
                    {badgeText}
                  </span>
                </div>

                <div className="text-right font-mono">
                  <span className="text-[11px] text-slate-400">DCA: </span>
                  <span className="font-bold text-emerald-300">
                    {formatThbMoney(row.configured_monthly_dca_thb, currency, fxRate)}/mo
                  </span>
                </div>
              </div>

              {row.bucket !== 'cash_emergency' && (row.value_thb > 0 || row.principal_invested_thb > 0) && (
                <div className="mt-1.5 flex flex-wrap items-center justify-between gap-2 text-[11px] font-mono text-slate-400">
                  <span>
                    Invested {formatThbMoney(row.principal_invested_thb, currency, fxRate)} → Now{' '}
                    {formatThbMoney(row.value_thb, currency, fxRate)}
                  </span>
                  <span
                    className={
                      row.total_pnl_thb >= 0 ? 'text-emerald-400 font-bold' : 'text-rose-400 font-bold'
                    }
                  >
                    {formatSignedThbMoney(row.total_pnl_thb, currency, fxRate)} (
                    {row.actual_return_pct >= 0 ? '+' : ''}
                    {row.actual_return_pct.toFixed(1)}% actual vs +{row.expected_return_sofar_pct.toFixed(1)}% expected)
                  </span>
                </div>
              )}
            </div>
          );
        })}
      </div>

      {/* Top Winners & Laggards Strip */}
      {performance &&
        (performance.top_winners.length > 0 || performance.top_laggards.length > 0) && (
          <div className="mt-3.5 grid grid-cols-1 gap-2.5 sm:grid-cols-2 text-[11px]">
            {performance.top_winners.length > 0 && (
              <div className="rounded-xl border border-emerald-500/20 bg-emerald-500/5 p-3">
                <div className="flex items-center gap-1.5 font-bold text-emerald-300">
                  <Award className="h-3.5 w-3.5" />
                  <span>Top Winning Positions</span>
                </div>
                <div className="mt-1.5 space-y-1 font-mono">
                  {performance.top_winners.slice(0, 3).map((w) => (
                    <div key={`${w.bucket}-${w.name}`} className="flex justify-between">
                      <span className="text-slate-200 truncate mr-2">
                        {w.name} <span className="text-slate-500">[{w.asset_type}]</span>
                      </span>
                      <span className="text-emerald-400 font-semibold shrink-0">
                        {formatSignedThbMoney(w.pnl_thb, currency, fxRate)} (+{w.return_pct.toFixed(1)}%)
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {performance.top_laggards.length > 0 && (
              <div className="rounded-xl border border-rose-500/20 bg-rose-500/5 p-3">
                <div className="flex items-center gap-1.5 font-bold text-rose-300">
                  <TrendingDown className="h-3.5 w-3.5" />
                  <span>Lagging / Drawdown Positions</span>
                </div>
                <div className="mt-1.5 space-y-1 font-mono">
                  {performance.top_laggards.slice(0, 3).map((l) => (
                    <div key={`${l.bucket}-${l.name}`} className="flex justify-between">
                      <span className="text-slate-200 truncate mr-2">
                        {l.name} <span className="text-slate-500">[{l.asset_type}]</span>
                      </span>
                      <span className="text-rose-400 font-semibold shrink-0">
                        {formatSignedThbMoney(l.pnl_thb, currency, fxRate)} ({l.return_pct.toFixed(1)}%)
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        )}
    </section>
  );
};
