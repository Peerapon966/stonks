import React from 'react';
import { Activity, Award, SlidersHorizontal, TrendingDown } from '../icons';
import { Currency, formatSignedThbMoney, formatThbMoney, MoneyPlanDashboard } from '../../api';
import { PaceBadge, StatTile } from '../ui';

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

  const highlightCards = performance
    ? [
        {
          items: performance.top_winners,
          title: 'Top Winning Positions',
          Icon: Award,
          boxCls: 'border-emerald-500/20 bg-emerald-500/5',
          titleCls: 'text-emerald-300',
          valCls: 'text-emerald-400',
          prefixPlus: true,
        },
        {
          items: performance.top_laggards,
          title: 'Lagging / Drawdown Positions',
          Icon: TrendingDown,
          boxCls: 'border-rose-500/20 bg-rose-500/5',
          titleCls: 'text-rose-300',
          valCls: 'text-rose-400',
          prefixPlus: false,
        },
      ].filter((c) => c.items.length > 0)
    : [];

  return (
    <section className="card p-5">
      <div className="row-bw">
        <div>
          <div className="row">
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
          className="inline-flex items-center gap-1 t11 font-bold text-slate-400 hover:text-white transition"
        >
          <SlidersHorizontal className="h-3 w-3" />
          <span>Edit Monthly DCA</span>
        </button>
      </div>

      <div className="mt-4 grid grid-cols-2 gap-2.5 sm:grid-cols-4 text-xs">
        <StatTile
          label="Est. Take-Home"
          value={formatThbMoney(cashflow.monthly_take_home_ex_bonus_thb, currency, fxRate)}
          sub="After PVD, SSO & tax"
        />
        <StatTile
          label="Living Cost"
          value={formatThbMoney(cashflow.monthly_living_burn_thb, currency, fxRate)}
          valueClass="text-amber-300"
          sub="Fixed monthly expenses"
        />
        <StatTile
          label="Planned DCA"
          value={formatThbMoney(cashflow.total_discretionary_dca_thb, currency, fxRate)}
          valueClass="text-emerald-300"
          sub={`+ ${formatThbMoney(cashflow.auto_retirement_monthly_thb, currency, fxRate)} auto PVD/Tax`}
        />
        <StatTile
          label="Unallocated"
          value={formatThbMoney(cashflow.monthly_unallocated_cashflow_thb, currency, fxRate)}
          valueClass={cashflow.monthly_unallocated_cashflow_thb >= 0 ? 'text-sky-300' : 'text-rose-400'}
          sub={cashflow.monthly_unallocated_cashflow_thb >= 0 ? 'Extra buffer/month' : 'DCA exceeds surplus'}
        />
      </div>

      {performance && (
        <div className="mt-3 row-bw subcard px-3.5 py-2.5 text-xs">
          <div className="row-w text-slate-300">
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
            <span className="rounded border border-emerald-500/30 bg-emerald-500/10 px-2 py-0.5 font-mono t11 font-bold text-emerald-300">
              Closed Exits: {performance.closed_win_count}W–{performance.closed_loss_count}L (
              {performance.closed_win_rate_pct.toFixed(0)}%)
            </span>
          )}
        </div>
      )}

      <div className="mt-3.5 space-y-2">
        {allocation.buckets.map((row) => (
          <div
            key={row.bucket}
            className="rounded-xl border border-slate-800/80 bg-slate-950/60 px-3.5 py-3 text-xs"
          >
            <div className="row-bw">
              <div className="row-w">
                <span className="font-bold text-white">{row.short_label}</span>
                <span className="font-mono text-slate-400">{row.current_pct.toFixed(1)}% share</span>
                <span className="rounded bg-slate-800/90 px-1.5 py-0.5 font-mono t10 text-slate-400">
                  Model: {row.model_annual_return_pct}%/yr
                </span>
                <PaceBadge status={row.status} alphaPct={row.alpha_vs_expected_pct} />
              </div>
              <div className="text-right font-mono">
                <span className="t11 text-slate-400">DCA: </span>
                <span className="font-bold text-emerald-300">
                  {formatThbMoney(row.configured_monthly_dca_thb, currency, fxRate)}/mo
                </span>
              </div>
            </div>

            {row.bucket !== 'cash_emergency' && (row.value_thb > 0 || row.principal_invested_thb > 0) && (
              <div className="mt-1.5 row-bw t11 font-mono text-slate-400">
                <span>
                  Invested {formatThbMoney(row.principal_invested_thb, currency, fxRate)} → Now{' '}
                  {formatThbMoney(row.value_thb, currency, fxRate)}
                </span>
                <span className={row.total_pnl_thb >= 0 ? 'text-emerald-400 font-bold' : 'text-rose-400 font-bold'}>
                  {formatSignedThbMoney(row.total_pnl_thb, currency, fxRate)} (
                  {row.actual_return_pct >= 0 ? '+' : ''}
                  {row.actual_return_pct.toFixed(1)}% actual vs +{row.expected_return_sofar_pct.toFixed(1)}% expected)
                </span>
              </div>
            )}
          </div>
        ))}
      </div>

      {highlightCards.length > 0 && (
        <div className="mt-3.5 grid grid-cols-1 gap-2.5 sm:grid-cols-2 t11">
          {highlightCards.map(({ items, title, Icon, boxCls, titleCls, valCls, prefixPlus }) => (
            <div key={title} className={`rounded-xl border p-3 ${boxCls}`}>
              <div className={`flex items-center gap-1.5 font-bold ${titleCls}`}>
                <Icon className="ico-sm" />
                <span>{title}</span>
              </div>
              <div className="mt-1.5 space-y-1 font-mono">
                {items.slice(0, 3).map((item) => (
                  <div key={`${item.bucket}-${item.name}`} className="flex justify-between">
                    <span className="text-slate-200 truncate mr-2">
                      {item.name} <span className="text-slate-500">[{item.asset_type}]</span>
                    </span>
                    <span className={`${valCls} font-semibold shrink-0`}>
                      {formatSignedThbMoney(item.pnl_thb, currency, fxRate)} (
                      {prefixPlus && item.return_pct >= 0 ? '+' : ''}
                      {item.return_pct.toFixed(1)}%)
                    </span>
                  </div>
                ))}
              </div>
            </div>
          ))}
        </div>
      )}
    </section>
  );
};
