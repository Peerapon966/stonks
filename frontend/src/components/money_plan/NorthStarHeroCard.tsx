import React from 'react';
import {
  AlertTriangle,
  CalendarCheck2,
  CheckCircle2,
  Lock,
  RefreshCw,
  ShieldCheck,
  SlidersHorizontal,
  Target,
  Wallet,
} from 'lucide-react';
import {
  Currency,
  formatCompactThbMoney,
  formatThbMoney,
  MoneyPlanDashboard,
} from '../../api';

interface NorthStarHeroCardProps {
  data: MoneyPlanDashboard;
  currency: Currency;
  isRefreshing: boolean;
  onRefresh: () => void;
  onOpenCheckIn: () => void;
  onOpenSetup: () => void;
}

export const NorthStarHeroCard: React.FC<NorthStarHeroCardProps> = ({
  data,
  currency,
  isRefreshing,
  onRefresh,
  onOpenCheckIn,
  onOpenSetup,
}) => {
  const { summary, profile, cashflow, trajectory, milestones = [], trading_profile, fx } = data;
  const fxRate = fx.rate || 34.5;
  const progressClamped = Math.min(100, Math.max(0, summary.goal_progress_pct));
  const nextMilestone = milestones.find((m) => m.is_next) || null;

  const runwayTone =
    summary.runway_status === 'healthy'
      ? 'border-emerald-500/35 bg-emerald-500/10 text-emerald-300'
      : summary.runway_status === 'building'
      ? 'border-amber-500/35 bg-amber-500/10 text-amber-300'
      : 'border-rose-500/35 bg-rose-500/10 text-rose-300';

  return (
    <section className="rounded-2xl border border-slate-800/90 bg-gradient-to-br from-slate-900 via-slate-900/95 to-slate-950 p-5 sm:p-6 shadow-xl">
      {/* Top Row: Eyebrow + Actions */}
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="flex items-center gap-2 text-xs font-bold uppercase tracking-wider text-emerald-400">
            <Target className="h-4 w-4" />
            <span>
              North Star · {formatCompactThbMoney(profile.target_net_worth_thb, currency, fxRate)}{' '}
              by Age {profile.target_age}
            </span>
          </div>
          <div className="mt-2 flex flex-wrap items-baseline gap-x-3 gap-y-1">
            <h1 className="text-3xl sm:text-4xl font-black tracking-tight text-white tabular-nums">
              {formatThbMoney(summary.total_net_worth_thb, currency, fxRate, currency === 'USD' ? 2 : 0)}
            </h1>
            <span className="text-xs font-mono text-slate-400">
              Total Net Worth · FX ฿{fxRate.toFixed(2)}/$
            </span>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={onRefresh}
            disabled={isRefreshing}
            title="Refresh live FX & US Portfolio value"
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-800 bg-slate-900 px-3 py-2 text-xs font-semibold text-slate-300 hover:border-slate-700 hover:text-white transition disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${isRefreshing ? 'animate-spin' : ''}`} />
            <span className="hidden sm:inline">Refresh</span>
          </button>

          <button
            type="button"
            onClick={onOpenSetup}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-800/90 px-3 py-2 text-xs font-semibold text-slate-200 hover:bg-slate-800 transition"
          >
            <SlidersHorizontal className="h-3.5 w-3.5" />
            <span>Edit Plan</span>
          </button>

          <button
            type="button"
            onClick={onOpenCheckIn}
            className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-500 px-3.5 py-2 text-xs font-bold text-slate-950 shadow-lg shadow-emerald-500/20 hover:bg-emerald-400 transition"
          >
            <CalendarCheck2 className="h-3.5 w-3.5 stroke-[2.5]" />
            <span>Monthly Check-In</span>
          </button>
        </div>
      </div>

      {/* Onboarding / Stale Check-in Callouts */}
      {!profile.setup_completed && (
        <div className="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-sky-500/35 bg-sky-500/10 px-4 py-3 text-xs text-sky-200">
          <div>
            <span className="font-bold text-sky-100">Welcome to your Money Plan.</span>{' '}
            Confirm your current age, salary, PVD %, living burn, and target returns so projections &amp; Thai tax math match your real numbers.
          </div>
          <button
            type="button"
            onClick={onOpenSetup}
            className="rounded-lg bg-sky-500 px-3 py-1.5 font-bold text-slate-950 hover:bg-sky-400 transition shrink-0"
          >
            Complete Setup
          </button>
        </div>
      )}

      {summary.stale_accounts_count > 0 && (
        <div className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-500/35 bg-amber-500/10 px-4 py-2.5 text-xs text-amber-200">
          <div className="flex items-center gap-2">
            <AlertTriangle className="h-4 w-4 text-amber-400 shrink-0" />
            <span>
              <strong>{summary.stale_accounts_count}</strong> non-US account
              {summary.stale_accounts_count > 1 ? 's haven’t' : ' hasn’t'} been checked in for{' '}
              <strong>{summary.oldest_checkin_days}+ days</strong>. Run a 2-minute Monthly Check-In to keep your Net Worth chart fresh.
            </span>
          </div>
          <button
            type="button"
            onClick={onOpenCheckIn}
            className="rounded-lg bg-amber-400 px-2.5 py-1 font-bold text-slate-950 hover:bg-amber-300 transition shrink-0"
          >
            Check In Now
          </button>
        </div>
      )}

      {/* Goal Progress Bar */}
      <div className="mt-5">
        <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
          <div className="flex items-center gap-2">
            <span className="font-bold text-white tabular-nums">
              {summary.goal_progress_pct.toFixed(1)}%
            </span>
            <span className="text-slate-400">
              of {formatCompactThbMoney(summary.target_net_worth_thb, currency, fxRate)} target
            </span>
            <span className="text-slate-600">·</span>
            <span className="text-slate-400">
              {summary.years_to_target} yrs left (Age {profile.current_age} → {profile.target_age})
            </span>
          </div>

          <div
            className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[11px] font-bold ${
              summary.on_track
                ? 'border-emerald-500/40 bg-emerald-500/15 text-emerald-300'
                : 'border-amber-500/40 bg-amber-500/15 text-amber-300'
            }`}
          >
            {summary.on_track ? (
              <>
                <CheckCircle2 className="h-3.5 w-3.5" />
                <span>
                  On Track · Base proj{' '}
                  {formatCompactThbMoney(summary.projected_base_at_target_thb, currency, fxRate)}
                </span>
              </>
            ) : (
              <>
                <AlertTriangle className="h-3.5 w-3.5" />
                <span>
                  Base proj{' '}
                  {formatCompactThbMoney(summary.projected_base_at_target_thb, currency, fxRate)}
                  {trajectory.eta_age_at_current_pace
                    ? ` · ETA Age ${trajectory.eta_age_at_current_pace}`
                    : ' · Design life phases or ramp DCA'}
                </span>
              </>
            )}
          </div>
        </div>

        <div className="mt-2 h-3 w-full overflow-hidden rounded-full bg-slate-800/90 p-0.5">
          <div
            className="h-full rounded-full bg-gradient-to-r from-emerald-500 via-teal-400 to-sky-400 transition-all duration-500"
            style={{ width: `${Math.max(2, progressClamped)}%` }}
          />
        </div>
      </div>

      {/* 4 Key Guardrail Tiles */}
      <div className="mt-5 grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
        {/* Liquid vs Retirement-Locked */}
        <div className="rounded-xl border border-slate-800/90 bg-slate-950/60 p-3.5">
          <div className="flex items-center justify-between text-[11px] font-semibold text-slate-400">
            <span className="inline-flex items-center gap-1.5">
              <Wallet className="h-3.5 w-3.5 text-sky-400" />
              Liquid vs. Locked
            </span>
            <span className="font-mono text-sky-300">{summary.liquid_pct}% Liquid</span>
          </div>
          <div className="mt-1.5 text-lg font-bold text-white tabular-nums">
            {formatCompactThbMoney(summary.liquid_net_worth_thb, currency, fxRate)}
          </div>
          <div className="mt-1 flex items-center gap-1.5 text-[11px] text-slate-400">
            <Lock className="h-3 w-3 text-violet-400" />
            <span>
              Retirement-locked:{' '}
              <strong className="text-slate-200">
                {formatCompactThbMoney(summary.retirement_locked_thb, currency, fxRate)}
              </strong>
            </span>
          </div>
        </div>

        {/* Emergency Fund Runway */}
        <div className="rounded-xl border border-slate-800/90 bg-slate-950/60 p-3.5">
          <div className="flex items-center justify-between text-[11px] font-semibold text-slate-400">
            <span className="inline-flex items-center gap-1.5">
              <ShieldCheck className="h-3.5 w-3.5 text-emerald-400" />
              Emergency Runway
            </span>
            <span className={`rounded-md border px-1.5 py-0.5 text-[10px] font-bold uppercase ${runwayTone}`}>
              {summary.runway_status}
            </span>
          </div>
          <div className="mt-1.5 flex items-baseline gap-1.5">
            <span className="text-lg font-bold text-white tabular-nums">
              {summary.runway_months.toFixed(1)} mo
            </span>
            <span className="text-xs text-slate-400">
              / {summary.target_runway_months} mo goal
            </span>
          </div>
          <div className="mt-1 text-[11px] text-slate-400">
            {summary.emergency_gap_thb > 0 ? (
              <>
                Gap:{' '}
                <strong className="text-amber-300">
                  {formatThbMoney(summary.emergency_gap_thb, currency, fxRate)}
                </strong>{' '}
                (Cash bucket only)
              </>
            ) : (
              <>
                Cash buffer funded ({formatCompactThbMoney(summary.emergency_cash_thb, currency, fxRate)})
              </>
            )}
          </div>
        </div>

        {/* Next Milestone & Pace */}
        <div className="rounded-xl border border-slate-800/90 bg-slate-950/60 p-3.5">
          <div className="flex items-center justify-between text-[11px] font-semibold text-slate-400">
            <span>Next Milestone</span>
            <span className="font-mono text-emerald-300">{cashflow.savings_rate_pct}% saved</span>
          </div>
          <div className="mt-1.5 text-lg font-bold text-white tabular-nums">
            {nextMilestone
              ? formatCompactThbMoney(nextMilestone.amount_thb, currency, fxRate)
              : 'Goal Hit!'}
          </div>
          <div className="mt-1 text-[11px] text-slate-400">
            {nextMilestone ? (
              <>
                <strong className="text-sky-300">{nextMilestone.progress_pct}%</strong> there
                {nextMilestone.projected_age ? ` · est. Age ${nextMilestone.projected_age}` : ''}
              </>
            ) : (
              <>CAGR {summary.blended_cagr_pct.toFixed(1)}%/yr</>
            )}
          </div>
        </div>

        {/* Active Trading Ammo & Max Single Swing */}
        <div className="rounded-xl border border-slate-800/90 bg-slate-950/60 p-3.5">
          <div className="flex items-center justify-between text-[11px] font-semibold text-slate-400">
            <span>Run&apos;n Gun Ammo</span>
            <span
              className={`rounded-md border px-1.5 py-0.5 text-[10px] font-bold uppercase ${
                trading_profile?.dry_powder_status === 'build_cash'
                  ? 'border-amber-500/35 bg-amber-500/10 text-amber-300'
                  : 'border-sky-500/35 bg-sky-500/10 text-sky-300'
              }`}
            >
              {trading_profile?.dry_powder_status === 'build_cash' ? 'Save Cash' : 'Ready'}
            </span>
          </div>
          <div className="mt-1.5 text-lg font-bold text-white tabular-nums">
            {trading_profile
              ? formatThbMoney(trading_profile.max_single_swing_thb, currency, fxRate)
              : `${summary.blended_cagr_pct.toFixed(1)}%`}
            <span className="text-xs font-normal text-slate-400"> max/swing</span>
          </div>
          <div className="mt-1 text-[11px] text-slate-400">
            {trading_profile ? (
              <>
                Sleeve {trading_profile.actual_trading_sleeve_pct}% /{' '}
                {trading_profile.trading_sleeve_pct}% · {trading_profile.swing_horizon_label}
              </>
            ) : (
              <>Weighted CAGR {summary.blended_cagr_pct.toFixed(1)}%/yr</>
            )}
          </div>
        </div>
      </div>
    </section>
  );
};
