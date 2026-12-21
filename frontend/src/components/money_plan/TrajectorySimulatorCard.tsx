import React, { useDeferredValue, useMemo, useState } from 'react';
import { ChevronDown, ChevronUp, LineChart, RotateCcw, Sparkles } from 'lucide-react';
import {
  Currency,
  formatCompactThbMoney,
  formatThbMoney,
  LifePhase,
  MoneyPlanDashboard,
  WealthBucketId,
} from '../../api';

interface TrajectorySimulatorCardProps {
  data: MoneyPlanDashboard;
  currency: Currency;
}

const BUCKET_IDS: WealthBucketId[] = [
  'us_portfolio',
  'cash_emergency',
  'thai_retirement',
  'gold_crypto',
];

interface SimPoint {
  age: number;
  calendarYear: number;
  bear: number;
  base: number;
  bull: number;
  checkpoint: number;
}

function simulateClientPath(
  startBalances: Record<WealthBucketId, number>,
  monthlyInflows: Record<WealthBucketId, number>,
  annualReturns: Record<WealthBucketId, number>,
  annualBonusNet: number,
  bonusWeights: Record<WealthBucketId, number>,
  annualGrowthPct: number,
  years: number,
  inflationPct: number,
  rateShiftPct: number,
  currentAge: number,
  lifePhases: LifePhase[],
  autoRetirementMonthly: number,
  extraMonthlyDca: number,
  extraAnnualBonus: number
): number[] {
  const bals: Record<WealthBucketId, number> = { ...startBalances };
  const infl = inflationPct > 0 ? inflationPct / 100 : 0;
  const gY = annualGrowthPct / 100;
  const mRates: Record<WealthBucketId, number> = {
    us_portfolio: 0,
    cash_emergency: 0,
    thai_retirement: 0,
    gold_crypto: 0,
  };

  for (const b of BUCKET_IDS) {
    let rawR = annualReturns[b] + rateShiftPct;
    rawR = b === 'cash_emergency' ? Math.max(0, rawR) : Math.max(-15, rawR);
    const nom = rawR / 100;
    const eff = infl > 0 ? (1 + nom) / (1 + infl) - 1 : nom;
    mRates[b] = Math.pow(1 + eff, 1 / 12) - 1;
  }

  const totals: number[] = [
    bals.us_portfolio + bals.cash_emergency + bals.thai_retirement + bals.gold_crypto,
  ];

  for (let yr = 1; yr <= years; yr++) {
    const ageForYr = currentAge + yr - 1;
    const phase = lifePhases.find((p) => p.start_age <= ageForYr && ageForYr <= p.end_age);
    const step =
      infl > 0
        ? Math.pow((1 + gY) / (1 + infl), yr - 1)
        : Math.pow(1 + gY, yr - 1);
    const deflator = infl > 0 ? Math.pow(1 + infl, yr - 1) : 1;

    const yrMonthly: Record<WealthBucketId, number> = phase
      ? {
          us_portfolio: (Math.max(0, phase.monthly_dca_thb + extraMonthlyDca) * bonusWeights.us_portfolio) / deflator,
          cash_emergency: (Math.max(0, phase.monthly_dca_thb + extraMonthlyDca) * bonusWeights.cash_emergency) / deflator,
          thai_retirement:
            (Math.max(0, phase.monthly_dca_thb + extraMonthlyDca) * bonusWeights.thai_retirement) / deflator +
            autoRetirementMonthly * step,
          gold_crypto: (Math.max(0, phase.monthly_dca_thb + extraMonthlyDca) * bonusWeights.gold_crypto) / deflator,
        }
      : {
          us_portfolio: monthlyInflows.us_portfolio * step,
          cash_emergency: monthlyInflows.cash_emergency * step,
          thai_retirement: monthlyInflows.thai_retirement * step,
          gold_crypto: monthlyInflows.gold_crypto * step,
        };

    for (let m = 0; m < 12; m++) {
      for (const b of BUCKET_IDS) {
        bals[b] = bals[b] * (1 + mRates[b]) + yrMonthly[b];
      }
    }
    const bYr = phase
      ? Math.max(0, phase.annual_bonus_thb + extraAnnualBonus) / deflator
      : annualBonusNet * step;
    if (bYr > 0) {
      for (const b of BUCKET_IDS) {
        bals[b] += bYr * bonusWeights[b];
      }
    }
    totals.push(
      bals.us_portfolio + bals.cash_emergency + bals.thai_retirement + bals.gold_crypto
    );
  }
  return totals;
}

export const TrajectorySimulatorCard: React.FC<TrajectorySimulatorCardProps> = React.memo(({
  data,
  currency,
}) => {
  const fxRate = data.fx.rate || 34.5;
  const { profile, trajectory, cashflow } = data;

  const [useRealBaht, setUseRealBaht] = useState(false);
  const [extraMonthlyDcaThb, setExtraMonthlyDcaThb] = useState(0);
  const [extraBonusThb, setExtraBonusThb] = useState(0);
  const deferredExtraMonthlyDcaThb = useDeferredValue(extraMonthlyDcaThb);
  const deferredExtraBonusThb = useDeferredValue(extraBonusThb);
  const [showMilestones, setShowMilestones] = useState(false);
  const [hoverIdx, setHoverIdx] = useState<number | null>(null);

  const isWhatIfActive = extraMonthlyDcaThb !== 0 || extraBonusThb !== 0;
  const isDeferredWhatIfActive =
    deferredExtraMonthlyDcaThb !== 0 || deferredExtraBonusThb !== 0;

  const simPoints = useMemo<SimPoint[]>(() => {
    if (!isDeferredWhatIfActive) {
      return trajectory.points.map((pt) => ({
        age: pt.age,
        calendarYear: pt.calendar_year,
        bear: useRealBaht ? pt.real_bear_thb : pt.nominal_bear_thb,
        base: useRealBaht ? pt.real_base_thb : pt.nominal_base_thb,
        bull: useRealBaht ? pt.real_bull_thb : pt.nominal_bull_thb,
        checkpoint: pt.checkpoint_target_thb,
      }));
    }

    const startBalances: Record<WealthBucketId, number> = {
      us_portfolio: 0,
      cash_emergency: 0,
      thai_retirement: 0,
      gold_crypto: 0,
    };
    const returns: Record<WealthBucketId, number> = {
      us_portfolio: 10,
      cash_emergency: 2,
      thai_retirement: 6,
      gold_crypto: 8,
    };
    const dcaRaw: Record<WealthBucketId, number> = {
      us_portfolio: 0,
      cash_emergency: 0,
      thai_retirement: 0,
      gold_crypto: 0,
    };

    for (const b of data.buckets) {
      startBalances[b.id] = b.value_thb;
      returns[b.id] = b.expected_return_pct;
      dcaRaw[b.id] = b.monthly_dca_thb;
    }

    const totalDca =
      dcaRaw.us_portfolio + dcaRaw.cash_emergency + dcaRaw.thai_retirement + dcaRaw.gold_crypto;
    const weights: Record<WealthBucketId, number> =
      totalDca > 0
        ? {
            us_portfolio: dcaRaw.us_portfolio / totalDca,
            cash_emergency: dcaRaw.cash_emergency / totalDca,
            thai_retirement: dcaRaw.thai_retirement / totalDca,
            gold_crypto: dcaRaw.gold_crypto / totalDca,
          }
        : { us_portfolio: 1, cash_emergency: 0, thai_retirement: 0, gold_crypto: 0 };

    const monthlyInflows: Record<WealthBucketId, number> = {
      us_portfolio: Math.max(0, dcaRaw.us_portfolio + deferredExtraMonthlyDcaThb * weights.us_portfolio),
      cash_emergency: Math.max(0, dcaRaw.cash_emergency + deferredExtraMonthlyDcaThb * weights.cash_emergency),
      thai_retirement:
        Math.max(0, dcaRaw.thai_retirement + deferredExtraMonthlyDcaThb * weights.thai_retirement) +
        cashflow.auto_retirement_monthly_thb,
      gold_crypto: Math.max(0, dcaRaw.gold_crypto + deferredExtraMonthlyDcaThb * weights.gold_crypto),
    };

    const infl = useRealBaht ? profile.inflation_rate_pct : 0;
    const bonusNet = Math.max(0, cashflow.annual_bonus_net_est_thb + deferredExtraBonusThb);
    const phases = profile.life_phases || [];
    const bear = simulateClientPath(
      startBalances,
      monthlyInflows,
      returns,
      bonusNet,
      weights,
      profile.annual_income_growth_pct,
      trajectory.years,
      infl,
      -2,
      profile.current_age,
      phases,
      cashflow.auto_retirement_monthly_thb,
      deferredExtraMonthlyDcaThb,
      deferredExtraBonusThb
    );
    const base = simulateClientPath(
      startBalances,
      monthlyInflows,
      returns,
      bonusNet,
      weights,
      profile.annual_income_growth_pct,
      trajectory.years,
      infl,
      0,
      profile.current_age,
      phases,
      cashflow.auto_retirement_monthly_thb,
      deferredExtraMonthlyDcaThb,
      deferredExtraBonusThb
    );
    const bull = simulateClientPath(
      startBalances,
      monthlyInflows,
      returns,
      bonusNet,
      weights,
      profile.annual_income_growth_pct,
      trajectory.years,
      infl,
      2,
      profile.current_age,
      phases,
      cashflow.auto_retirement_monthly_thb,
      deferredExtraMonthlyDcaThb,
      deferredExtraBonusThb
    );

    return trajectory.points.map((pt, idx) => ({
      age: pt.age,
      calendarYear: pt.calendar_year,
      bear: bear[idx] ?? pt.nominal_bear_thb,
      base: base[idx] ?? pt.nominal_base_thb,
      bull: bull[idx] ?? pt.nominal_bull_thb,
      checkpoint: pt.checkpoint_target_thb,
    }));
  }, [
    isDeferredWhatIfActive,
    trajectory,
    useRealBaht,
    data.buckets,
    deferredExtraMonthlyDcaThb,
    cashflow.auto_retirement_monthly_thb,
    cashflow.annual_bonus_net_est_thb,
    deferredExtraBonusThb,
    profile.inflation_rate_pct,
    profile.annual_income_growth_pct,
    profile.current_age,
    profile.life_phases,
  ]);

  const finalPoint = simPoints[simPoints.length - 1];
  const targetVal = profile.target_net_worth_thb;

  // Pure SVG Chart Dimensions
  const W = 720;
  const H = 250;
  const PAD = { top: 18, right: 20, bottom: 30, left: 66 };
  const plotW = W - PAD.left - PAD.right;
  const plotH = H - PAD.top - PAD.bottom;

  const { maxVal, xFor, yFor, conePolygon, bearPath, bullPath, basePath, targetY } = useMemo(() => {
    const mv = Math.max(targetVal * 1.1, ...simPoints.map((p) => p.bull), 1_000_000);
    const xFn = (idx: number) =>
      PAD.left + (simPoints.length > 1 ? (idx / (simPoints.length - 1)) * plotW : 0);
    const yFn = (val: number) =>
      PAD.top + plotH - Math.min(1, Math.max(0, val / mv)) * plotH;
    const mkPath = (pick: (p: SimPoint) => number) =>
      simPoints
        .map((p, i) => `${i === 0 ? 'M' : 'L'} ${xFn(i).toFixed(1)} ${yFn(pick(p)).toFixed(1)}`)
        .join(' ');
    const poly = [
      ...simPoints.map((p, i) => `${xFn(i).toFixed(1)},${yFn(p.bull).toFixed(1)}`),
      ...[...simPoints].reverse().map((p, revI) => {
        const idx = simPoints.length - 1 - revI;
        return `${xFn(idx).toFixed(1)},${yFn(p.bear).toFixed(1)}`;
      }),
    ].join(' ');
    return {
      maxVal: mv,
      xFor: xFn,
      yFor: yFn,
      conePolygon: poly,
      bearPath: mkPath((p) => p.bear),
      bullPath: mkPath((p) => p.bull),
      basePath: mkPath((p) => p.base),
      targetY: yFn(targetVal),
    };
  }, [simPoints, targetVal, plotW, plotH]);

  const activePt = hoverIdx !== null ? simPoints[hoverIdx] : finalPoint;

  return (
    <section className="rounded-2xl border border-slate-800/90 bg-slate-900/75 p-5 shadow-lg">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <div className="flex items-center gap-2">
            <LineChart className="h-4 w-4 text-sky-400" />
            <h2 className="text-sm font-bold text-white">
              Wealth Trajectory Simulator (Age {profile.current_age} → {profile.target_age})
            </h2>
          </div>
          <p className="mt-0.5 text-xs text-slate-400">
            Model baselines: US 10%/yr · Gold/Crypto 8%/yr · PVD/RMF/ESG 6%/yr · Cash 2%/yr · Salary +5%/yr · Bear/Bull ±2%
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="inline-flex rounded-xl border border-slate-800 bg-slate-950 p-0.5 text-[11px] font-bold">
            <button
              type="button"
              onClick={() => setUseRealBaht(false)}
              className={`rounded-lg px-2.5 py-1 transition ${
                !useRealBaht ? 'bg-slate-800 text-white' : 'text-slate-400 hover:text-slate-200'
              }`}
            >
              Nominal
            </button>
            <button
              type="button"
              onClick={() => setUseRealBaht(true)}
              title={`Adjusted for ${profile.inflation_rate_pct}% annual inflation`}
              className={`rounded-lg px-2.5 py-1 transition ${
                useRealBaht ? 'bg-sky-500/20 text-sky-300' : 'text-slate-400 hover:text-slate-200'
              }`}
            >
              Today&apos;s Baht ({profile.inflation_rate_pct}% infl)
            </button>
          </div>

          {isWhatIfActive && (
            <button
              type="button"
              onClick={() => {
                setExtraMonthlyDcaThb(0);
                setExtraBonusThb(0);
              }}
              className="inline-flex items-center gap-1 rounded-xl border border-slate-700 bg-slate-800 px-2.5 py-1.5 text-[11px] font-bold text-slate-200 hover:bg-slate-700"
            >
              <RotateCcw className="h-3 w-3" />
              <span>Reset What-If</span>
            </button>
          )}
        </div>
      </div>

      {/* Live Readout Strip */}
      {activePt && (
        <div className="mt-4 grid grid-cols-2 gap-2.5 sm:grid-cols-4">
          <div className="rounded-xl border border-slate-800 bg-slate-950/70 px-3 py-2">
            <div className="text-[10px] font-bold uppercase text-slate-500">
              {hoverIdx !== null ? `Age ${activePt.age} (${activePt.calendarYear})` : `Age ${profile.target_age} Bear`}
            </div>
            <div className="mt-0.5 font-mono text-sm font-bold text-amber-300">
              {formatCompactThbMoney(activePt.bear, currency, fxRate)}
            </div>
          </div>
          <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-3 py-2">
            <div className="text-[10px] font-bold uppercase text-emerald-300/80">
              {hoverIdx !== null ? `Age ${activePt.age} Base` : `Age ${profile.target_age} Base`}
            </div>
            <div className="mt-0.5 font-mono text-sm font-black text-white">
              {formatCompactThbMoney(activePt.base, currency, fxRate)}
            </div>
            <div className="mt-0.5 font-mono text-[10px] text-emerald-300/85">
              ≈ {formatThbMoney((activePt.base * 0.04) / 12, currency, fxRate)}/mo @ 4% yield
            </div>
          </div>
          <div className="rounded-xl border border-slate-800 bg-slate-950/70 px-3 py-2">
            <div className="text-[10px] font-bold uppercase text-slate-500">
              {hoverIdx !== null ? `Age ${activePt.age} Bull` : `Age ${profile.target_age} Bull`}
            </div>
            <div className="mt-0.5 font-mono text-sm font-bold text-sky-300">
              {formatCompactThbMoney(activePt.bull, currency, fxRate)}
            </div>
          </div>
          <div className="rounded-xl border border-slate-800 bg-slate-950/70 px-3 py-2">
            <div className="text-[10px] font-bold uppercase text-slate-500">
              vs {formatCompactThbMoney(targetVal, currency, fxRate)} Goal
            </div>
            <div
              className={`mt-0.5 font-mono text-sm font-bold ${
                finalPoint.base >= targetVal ? 'text-emerald-400' : 'text-rose-300'
              }`}
            >
              {finalPoint.base >= targetVal ? 'On Track' : 'Gap'}{' '}
              {formatCompactThbMoney(finalPoint.base - targetVal, currency, fxRate)}
            </div>
          </div>
        </div>
      )}

      {/* Pure SVG Trajectory Chart */}
      <div className="mt-4 overflow-x-auto">
        <svg
          viewBox={`0 0 ${W} ${H}`}
          className="w-full min-w-[460px] h-auto select-none"
          onMouseLeave={() => setHoverIdx(null)}
        >
          {/* Horizontal grid lines */}
          {[0, 0.25, 0.5, 0.75, 1].map((frac) => {
            const val = maxVal * frac;
            const y = yFor(val);
            return (
              <g key={frac}>
                <line
                  x1={PAD.left}
                  y1={y}
                  x2={W - PAD.right}
                  y2={y}
                  stroke="#1e293b"
                  strokeDasharray="3 3"
                />
                <text
                  x={PAD.left - 8}
                  y={y + 3.5}
                  textAnchor="end"
                  className="fill-slate-500 text-[10px] font-mono"
                >
                  {formatCompactThbMoney(val, currency, fxRate)}
                </text>
              </g>
            );
          })}

          {/* Bear-to-Bull Shaded Cone */}
          <polygon points={conePolygon} fill="rgba(56, 189, 248, 0.10)" />

          {/* Target Horizontal Dashed Line */}
          <line
            x1={PAD.left}
            y1={targetY}
            x2={W - PAD.right}
            y2={targetY}
            stroke="#f59e0b"
            strokeWidth="1.5"
            strokeDasharray="6 4"
          />
          <text
            x={W - PAD.right - 4}
            y={Math.max(14, targetY - 5)}
            textAnchor="end"
            className="fill-amber-400 text-[10px] font-bold font-mono"
          >
            GOAL {formatCompactThbMoney(targetVal, currency, fxRate)}
          </text>

          {/* Bear & Bull Lines */}
          <path
            d={bearPath}
            fill="none"
            stroke="#fbbf24"
            strokeOpacity="0.6"
            strokeWidth="1.5"
          />
          <path
            d={bullPath}
            fill="none"
            stroke="#38bdf8"
            strokeOpacity="0.7"
            strokeWidth="1.5"
          />

          {/* Base Projection Line */}
          <path
            d={basePath}
            fill="none"
            stroke="#10b981"
            strokeWidth="2.8"
            strokeLinecap="round"
            strokeLinejoin="round"
          />

          {/* Interactive vertical hover hit zones */}
          {simPoints.map((pt, idx) => {
            const x = xFor(idx);
            const showLabel =
              idx === 0 ||
              idx === simPoints.length - 1 ||
              idx % Math.max(1, Math.ceil(simPoints.length / 6)) === 0;
            const isHovered = hoverIdx === idx;
            return (
              <g key={pt.age}>
                {isHovered && (
                  <line
                    x1={x}
                    y1={PAD.top}
                    x2={x}
                    y2={H - PAD.bottom}
                    stroke="#64748b"
                    strokeDasharray="3 3"
                  />
                )}
                <circle
                  cx={x}
                  cy={yFor(pt.base)}
                  r={isHovered ? 5 : 2.5}
                  className={isHovered ? 'fill-emerald-300 stroke-slate-950' : 'fill-emerald-400'}
                  strokeWidth={isHovered ? 2 : 0}
                />
                {showLabel && (
                  <text
                    x={x}
                    y={H - 8}
                    textAnchor="middle"
                    className="fill-slate-400 text-[10px] font-mono"
                  >
                    Age {pt.age}
                  </text>
                )}
                <rect
                  x={x - plotW / Math.max(2, simPoints.length * 2)}
                  y={PAD.top}
                  width={plotW / Math.max(1, simPoints.length)}
                  height={plotH}
                  fill="transparent"
                  onMouseEnter={() => setHoverIdx(idx)}
                />
              </g>
            );
          })}
        </svg>
      </div>

      {/* Passive Lifestyle Translation & Concrete Ways to Close Any Gap */}
      <div className="mt-3.5 rounded-xl border border-slate-800 bg-slate-950/75 p-3.5 text-xs space-y-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <span className="text-slate-300">
            <strong className="text-white">Passive Lifestyle Check (4% Safe Yield):</strong>{' '}
            Your Age-{profile.target_age} Base nest egg pays{' '}
            <strong className="font-mono text-emerald-300">
              {formatThbMoney((finalPoint.base * 0.04) / 12, currency, fxRate)}/mo
            </strong>{' '}
            forever without touching principal
            {profile.monthly_living_burn_thb > 0 && (
              <span className="text-slate-400">
                {' '}
                ({(((finalPoint.base * 0.04) / 12 / profile.monthly_living_burn_thb) * 100).toFixed(0)}% of your current living cost)
              </span>
            )}
            .
          </span>
          <span className="font-mono text-[11px] text-amber-300">
            Goal {formatCompactThbMoney(targetVal, currency, fxRate)} ={' '}
            {formatThbMoney((targetVal * 0.04) / 12, currency, fxRate)}/mo
          </span>
        </div>

        {finalPoint.base < targetVal && (
          <div className="grid grid-cols-1 gap-2 border-t border-slate-800/80 pt-2.5 sm:grid-cols-3 text-[11px]">
            <div className="rounded-lg border border-slate-800/90 bg-slate-900/60 px-2.5 py-2">
              <div className="font-bold text-emerald-300">1. Monthly DCA Lever</div>
              <div className="mt-0.5 text-slate-300">
                Add{' '}
                <strong className="font-mono text-white">
                  +{formatThbMoney(Math.max(0, cashflow.monthly_dca_gap_thb), currency, fxRate)}/mo
                </strong>{' '}
                flat DCA (or build up via Life Phases above)
              </div>
            </div>
            <div className="rounded-lg border border-slate-800/90 bg-slate-900/60 px-2.5 py-2">
              <div className="font-bold text-sky-300">2. Career Step-Up Lever</div>
              <div className="mt-0.5 text-slate-300">
                {trajectory.required_annual_dca_ramp_pct != null ? (
                  <>
                    Grow your monthly DCA by{' '}
                    <strong className="font-mono text-white">
                      +{trajectory.required_annual_dca_ramp_pct.toFixed(1)}%/yr
                    </strong>{' '}
                    as income rises
                  </>
                ) : (
                  <>Design multi-stage career jumps in Life Phases above</>
                )}
              </div>
            </div>
            <div className="rounded-lg border border-slate-800/90 bg-slate-900/60 px-2.5 py-2">
              <div className="font-bold text-violet-300">3. Time Horizon Lever</div>
              <div className="mt-0.5 text-slate-300">
                {trajectory.eta_age_at_current_pace != null ? (
                  <>
                    Current pace reaches goal at{' '}
                    <strong className="font-mono text-white">
                      Age {trajectory.eta_age_at_current_pace}
                    </strong>{' '}
                    with zero extra effort
                  </>
                ) : (
                  <>Combine career step-ups + a few extra compounding years</>
                )}
              </div>
            </div>
          </div>
        )}
      </div>

      {/* Interactive What-If Sliders */}
      <div className="mt-4 rounded-xl border border-slate-800/80 bg-slate-950/60 p-3.5">
        <div className="flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-wider text-slate-400">
          <Sparkles className="h-3.5 w-3.5 text-emerald-400" />
          <span>Interactive What-If Sandbox (does not overwrite saved plan)</span>
        </div>

        <div className="mt-3 grid grid-cols-1 gap-4 md:grid-cols-2 text-xs">
          <div>
            <div className="flex justify-between">
              <span className="text-slate-400">Extra Monthly DCA</span>
              <span className="font-mono font-bold text-emerald-300">
                {extraMonthlyDcaThb >= 0 ? '+' : ''}
                {formatThbMoney(extraMonthlyDcaThb, currency, fxRate)}/mo
              </span>
            </div>
            <input
              type="range"
              min={-15000}
              max={100000}
              step={2500}
              value={extraMonthlyDcaThb}
              onChange={(e) => setExtraMonthlyDcaThb(Number(e.target.value))}
              className="mt-1.5 w-full accent-emerald-400"
            />
          </div>

          <div>
            <div className="flex justify-between">
              <span className="text-slate-400">Extra Annual Lump Sum / Bonus</span>
              <span className="font-mono font-bold text-violet-300">
                +{formatThbMoney(extraBonusThb, currency, fxRate)}/yr
              </span>
            </div>
            <input
              type="range"
              min={0}
              max={500000}
              step={25000}
              value={extraBonusThb}
              onChange={(e) => setExtraBonusThb(Number(e.target.value))}
              className="mt-1.5 w-full accent-violet-400"
            />
          </div>
        </div>
      </div>

      {/* Collapsible Age-by-Age Checkpoints */}
      <div className="mt-3">
        <button
          type="button"
          onClick={() => setShowMilestones((v) => !v)}
          className="inline-flex items-center gap-1.5 text-xs font-bold text-slate-300 hover:text-white transition"
        >
          {showMilestones ? <ChevronUp className="h-4 w-4" /> : <ChevronDown className="h-4 w-4" />}
          <span>Yearly Checkpoint Milestones ({simPoints.length - 1} years)</span>
        </button>

        {showMilestones && (
          <div className="mt-2.5 overflow-x-auto rounded-xl border border-slate-800">
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-950/90 text-[10px] uppercase text-slate-400">
                <tr>
                  <th className="px-3 py-2">Age / Year</th>
                  <th className="px-3 py-2 text-right">Target Checkpoint</th>
                  <th className="px-3 py-2 text-right">Projected Base</th>
                  <th className="px-3 py-2 text-right">Bear / Bull Range</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70 bg-slate-950/40 font-mono">
                {simPoints.slice(1).map((pt) => (
                  <tr key={pt.age} className="hover:bg-slate-900/60">
                    <td className="px-3 py-2 text-slate-200">
                      Age {pt.age}{' '}
                      <span className="text-slate-500">({pt.calendarYear})</span>
                    </td>
                    <td className="px-3 py-2 text-right text-amber-300">
                      {formatCompactThbMoney(pt.checkpoint, currency, fxRate)}
                    </td>
                    <td className="px-3 py-2 text-right font-bold text-emerald-300">
                      {formatCompactThbMoney(pt.base, currency, fxRate)}
                    </td>
                    <td className="px-3 py-2 text-right text-slate-400">
                      {formatCompactThbMoney(pt.bear, currency, fxRate)} –{' '}
                      {formatCompactThbMoney(pt.bull, currency, fxRate)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </section>
  );
});
