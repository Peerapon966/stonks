import React, { useMemo, useState } from 'react';
import { ChevronDown, ChevronUp, LineChart, RotateCcw, Sparkles } from '../icons';
import {
  Currency,
  formatCompactThbMoney,
  formatThbMoney,
  LifePhase,
  MoneyPlanDashboard,
  WealthBucketId,
} from '../../api';
import { StatTile } from '../ui';

const BUCKET_IDS: WealthBucketId[] = ['us_portfolio', 'cash_emergency', 'thai_retirement', 'gold_crypto'];
const zeroBuckets = (): Record<WealthBucketId, number> => ({
  us_portfolio: 0,
  cash_emergency: 0,
  thai_retirement: 0,
  gold_crypto: 0,
});
const sumBuckets = (r: Record<WealthBucketId, number>) =>
  r.us_portfolio + r.cash_emergency + r.thai_retirement + r.gold_crypto;

interface SimPoint {
  age: number;
  calendarYear: number;
  bear: number;
  base: number;
  bull: number;
  checkpoint: number;
}

interface SimConfig {
  startBalances: Record<WealthBucketId, number>;
  monthlyInflows: Record<WealthBucketId, number>;
  annualReturns: Record<WealthBucketId, number>;
  annualBonusNet: number;
  bonusWeights: Record<WealthBucketId, number>;
  annualGrowthPct: number;
  years: number;
  inflationPct: number;
  currentAge: number;
  lifePhases: LifePhase[];
  autoRetirementMonthly: number;
  extraMonthlyDca: number;
  extraAnnualBonus: number;
}

function simulateClientPath(cfg: SimConfig, rateShiftPct: number): number[] {
  const bals = { ...cfg.startBalances };
  const infl = cfg.inflationPct > 0 ? cfg.inflationPct / 100 : 0;
  const gY = cfg.annualGrowthPct / 100;
  const mRates = zeroBuckets();

  for (const b of BUCKET_IDS) {
    const nom = Math.max(b === 'cash_emergency' ? 0 : -15, cfg.annualReturns[b] + rateShiftPct) / 100;
    mRates[b] = Math.pow(1 + (infl > 0 ? (1 + nom) / (1 + infl) - 1 : nom), 1 / 12) - 1;
  }

  const totals = [sumBuckets(bals)];
  for (let yr = 1; yr <= cfg.years; yr++) {
    const ageForYr = cfg.currentAge + yr - 1;
    const phase = cfg.lifePhases.find((p) => p.start_age <= ageForYr && ageForYr <= p.end_age);
    const step = infl > 0 ? Math.pow((1 + gY) / (1 + infl), yr - 1) : Math.pow(1 + gY, yr - 1);
    const deflator = infl > 0 ? Math.pow(1 + infl, yr - 1) : 1;

    const yrMonthly = zeroBuckets();
    for (const b of BUCKET_IDS) {
      yrMonthly[b] = phase
        ? (Math.max(0, phase.monthly_dca_thb + cfg.extraMonthlyDca) * cfg.bonusWeights[b]) / deflator +
          (b === 'thai_retirement' ? cfg.autoRetirementMonthly * step : 0)
        : cfg.monthlyInflows[b] * step;
    }

    for (let m = 0; m < 12; m++) {
      for (const b of BUCKET_IDS) bals[b] = bals[b] * (1 + mRates[b]) + yrMonthly[b];
    }
    const bYr = phase
      ? Math.max(0, phase.annual_bonus_thb + cfg.extraAnnualBonus) / deflator
      : cfg.annualBonusNet * step;
    if (bYr > 0) for (const b of BUCKET_IDS) bals[b] += bYr * cfg.bonusWeights[b];
    totals.push(sumBuckets(bals));
  }
  return totals;
}

export const TrajectorySimulatorCard: React.FC<{ data: MoneyPlanDashboard; currency: Currency }> = React.memo(
  ({ data, currency }) => {
    const fxRate = data.fx.rate || 34.5;
    const { profile, trajectory, cashflow } = data;

    const [useRealBaht, setUseRealBaht] = useState(false);
    const [extraMonthlyDcaThb, setExtraMonthlyDcaThb] = useState(0);
    const [extraBonusThb, setExtraBonusThb] = useState(0);
    const [showMilestones, setShowMilestones] = useState(false);
    const [hoverIdx, setHoverIdx] = useState<number | null>(null);

    const isWhatIfActive = extraMonthlyDcaThb !== 0 || extraBonusThb !== 0;

    const simPoints = useMemo<SimPoint[]>(() => {
      if (!isWhatIfActive) {
        return trajectory.points.map((pt) => ({
          age: pt.age,
          calendarYear: pt.calendar_year,
          bear: useRealBaht ? pt.real_bear_thb : pt.nominal_bear_thb,
          base: useRealBaht ? pt.real_base_thb : pt.nominal_base_thb,
          bull: useRealBaht ? pt.real_bull_thb : pt.nominal_bull_thb,
          checkpoint: pt.checkpoint_target_thb,
        }));
      }

      const startBalances = zeroBuckets();
      const annualReturns: Record<WealthBucketId, number> = {
        us_portfolio: 10,
        cash_emergency: 2,
        thai_retirement: 6,
        gold_crypto: 8,
      };
      const dcaRaw = zeroBuckets();
      for (const b of data.buckets) {
        startBalances[b.id] = b.value_thb;
        annualReturns[b.id] = b.expected_return_pct;
        dcaRaw[b.id] = b.monthly_dca_thb;
      }
      const totalDca = sumBuckets(dcaRaw);
      const bonusWeights = zeroBuckets();
      const monthlyInflows = zeroBuckets();
      for (const b of BUCKET_IDS) {
        bonusWeights[b] = totalDca > 0 ? dcaRaw[b] / totalDca : b === 'us_portfolio' ? 1 : 0;
        monthlyInflows[b] =
          Math.max(0, dcaRaw[b] + extraMonthlyDcaThb * bonusWeights[b]) +
          (b === 'thai_retirement' ? cashflow.auto_retirement_monthly_thb : 0);
      }

      const cfg: SimConfig = {
        startBalances,
        monthlyInflows,
        annualReturns,
        annualBonusNet: Math.max(0, cashflow.annual_bonus_net_est_thb + extraBonusThb),
        bonusWeights,
        annualGrowthPct: profile.annual_income_growth_pct,
        years: trajectory.years,
        inflationPct: useRealBaht ? profile.inflation_rate_pct : 0,
        currentAge: profile.current_age,
        lifePhases: profile.life_phases || [],
        autoRetirementMonthly: cashflow.auto_retirement_monthly_thb,
        extraMonthlyDca: extraMonthlyDcaThb,
        extraAnnualBonus: extraBonusThb,
      };
      const [bear, base, bull] = [-2, 0, 2].map((shift) => simulateClientPath(cfg, shift));

      return trajectory.points.map((pt, idx) => ({
        age: pt.age,
        calendarYear: pt.calendar_year,
        bear: bear[idx] ?? pt.nominal_bear_thb,
        base: base[idx] ?? pt.nominal_base_thb,
        bull: bull[idx] ?? pt.nominal_bull_thb,
        checkpoint: pt.checkpoint_target_thb,
      }));
    }, [
      isWhatIfActive,
      trajectory,
      useRealBaht,
      data.buckets,
      extraMonthlyDcaThb,
      cashflow.auto_retirement_monthly_thb,
      cashflow.annual_bonus_net_est_thb,
      extraBonusThb,
      profile.inflation_rate_pct,
      profile.annual_income_growth_pct,
      profile.current_age,
      profile.life_phases,
    ]);

    const finalPoint = simPoints[simPoints.length - 1];
    const targetVal = profile.target_net_worth_thb;
    const W = 720, H = 250;
    const PAD = { top: 18, right: 20, bottom: 30, left: 66 };
    const plotW = W - PAD.left - PAD.right;
    const plotH = H - PAD.top - PAD.bottom;

    const { maxVal, xFor, yFor, conePolygon, bearPath, bullPath, basePath, targetY } = useMemo(() => {
      const mv = Math.max(targetVal * 1.1, ...simPoints.map((p) => p.bull), 1_000_000);
      const xFn = (idx: number) => PAD.left + (simPoints.length > 1 ? (idx / (simPoints.length - 1)) * plotW : 0);
      const yFn = (val: number) => PAD.top + plotH - Math.min(1, Math.max(0, val / mv)) * plotH;
      const mkPath = (pick: (p: SimPoint) => number) =>
        simPoints.map((p, i) => `${i === 0 ? 'M' : 'L'} ${xFn(i).toFixed(1)} ${yFn(pick(p)).toFixed(1)}`).join(' ');
      const poly = [
        ...simPoints.map((p, i) => `${xFn(i).toFixed(1)},${yFn(p.bull).toFixed(1)}`),
        ...[...simPoints].reverse().map((p, revI) => `${xFn(simPoints.length - 1 - revI).toFixed(1)},${yFn(p.bear).toFixed(1)}`),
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
    const gapLevers = [
      {
        title: '1. Monthly DCA Lever',
        cls: 'text-emerald-300',
        body: (
          <>
            Add <strong className="font-mono text-white">+{formatThbMoney(Math.max(0, cashflow.monthly_dca_gap_thb), currency, fxRate)}/mo</strong>{' '}
            flat DCA (or build up via Life Phases above)
          </>
        ),
      },
      {
        title: '2. Career Step-Up Lever',
        cls: 'text-sky-300',
        body:
          trajectory.required_annual_dca_ramp_pct != null ? (
            <>
              Grow your monthly DCA by <strong className="font-mono text-white">+{trajectory.required_annual_dca_ramp_pct.toFixed(1)}%/yr</strong> as income rises
            </>
          ) : (
            <>Design multi-stage career jumps in Life Phases above</>
          ),
      },
      {
        title: '3. Time Horizon Lever',
        cls: 'text-violet-300',
        body:
          trajectory.eta_age_at_current_pace != null ? (
            <>
              Current pace reaches goal at <strong className="font-mono text-white">Age {trajectory.eta_age_at_current_pace}</strong> with zero extra effort
            </>
          ) : (
            <>Combine career step-ups + a few extra compounding years</>
          ),
      },
    ];

    const sliders = [
      {
        label: 'Extra Monthly DCA',
        valueText: `${extraMonthlyDcaThb >= 0 ? '+' : ''}${formatThbMoney(extraMonthlyDcaThb, currency, fxRate)}/mo`,
        colorCls: 'text-emerald-300',
        accentCls: 'accent-emerald-400',
        min: -15000,
        max: 100000,
        step: 2500,
        value: extraMonthlyDcaThb,
        onChange: setExtraMonthlyDcaThb,
      },
      {
        label: 'Extra Annual Lump Sum / Bonus',
        valueText: `+${formatThbMoney(extraBonusThb, currency, fxRate)}/yr`,
        colorCls: 'text-violet-300',
        accentCls: 'accent-violet-400',
        min: 0,
        max: 500000,
        step: 25000,
        value: extraBonusThb,
        onChange: setExtraBonusThb,
      },
    ];

    return (
      <section className="card p-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="row">
              <LineChart className="h-4 w-4 text-sky-400" />
              <h2 className="text-sm font-bold text-white">
                Wealth Trajectory Simulator (Age {profile.current_age} → {profile.target_age})
              </h2>
            </div>
            <p className="mt-0.5 text-xs text-slate-400">
              Model baselines: US 10%/yr · Gold/Crypto 8%/yr · PVD/RMF/ESG 6%/yr · Cash 2%/yr · Salary +5%/yr · Bear/Bull ±2%
            </p>
          </div>

          <div className="row-w">
            <div className="inline-flex box bg-slate-950 p-0.5 t11 font-bold">
              <button
                type="button"
                onClick={() => setUseRealBaht(false)}
                className={`rounded-lg px-2.5 py-1 transition ${!useRealBaht ? 'bg-slate-800 text-white' : 'text-slate-400 hover:text-slate-200'}`}
              >
                Nominal
              </button>
              <button
                type="button"
                onClick={() => setUseRealBaht(true)}
                title={`Adjusted for ${profile.inflation_rate_pct}% annual inflation`}
                className={`rounded-lg px-2.5 py-1 transition ${useRealBaht ? 'bg-sky-500/20 text-sky-300' : 'text-slate-400 hover:text-slate-200'}`}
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
                className="inline-flex items-center gap-1 rounded-xl border border-slate-700 bg-slate-800 px-2.5 py-1.5 t11 font-bold text-slate-200 hover:bg-slate-700"
              >
                <RotateCcw className="h-3 w-3" />
                <span>Reset What-If</span>
              </button>
            )}
          </div>
        </div>

        {activePt && (
          <div className="mt-4 grid grid-cols-2 gap-2.5 sm:grid-cols-4">
            <StatTile
              label={hoverIdx !== null ? `Age ${activePt.age} (${activePt.calendarYear})` : `Age ${profile.target_age} Bear`}
              value={formatCompactThbMoney(activePt.bear, currency, fxRate)}
              valueClass="text-amber-300"
              className="subcard px-3 py-2"
            />
            <StatTile
              label={hoverIdx !== null ? `Age ${activePt.age} Base` : `Age ${profile.target_age} Base`}
              value={formatCompactThbMoney(activePt.base, currency, fxRate)}
              valueClass="font-black text-white"
              sub={<span className="font-mono t10 text-emerald-300/85">≈ {formatThbMoney((activePt.base * 0.04) / 12, currency, fxRate)}/mo @ 4% yield</span>}
              className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-3 py-2"
            />
            <StatTile
              label={hoverIdx !== null ? `Age ${activePt.age} Bull` : `Age ${profile.target_age} Bull`}
              value={formatCompactThbMoney(activePt.bull, currency, fxRate)}
              valueClass="text-sky-300"
              className="subcard px-3 py-2"
            />
            <StatTile
              label={`vs ${formatCompactThbMoney(targetVal, currency, fxRate)} Goal`}
              value={`${finalPoint.base >= targetVal ? 'On Track' : 'Gap'} ${formatCompactThbMoney(finalPoint.base - targetVal, currency, fxRate)}`}
              valueClass={finalPoint.base >= targetVal ? 'text-emerald-400' : 'text-rose-300'}
              className="subcard px-3 py-2"
            />
          </div>
        )}

        <div className="mt-4 overflow-x-auto">
          <svg viewBox={`0 0 ${W} ${H}`} className="w-full min-w-[460px] h-auto select-none" onMouseLeave={() => setHoverIdx(null)}>
            {[0, 0.25, 0.5, 0.75, 1].map((frac) => {
              const val = maxVal * frac;
              const y = yFor(val);
              return (
                <g key={frac}>
                  <line x1={PAD.left} y1={y} x2={W - PAD.right} y2={y} stroke="#1e293b" strokeDasharray="3 3" />
                  <text x={PAD.left - 8} y={y + 3.5} textAnchor="end" className="fill-slate-500 t10 font-mono">
                    {formatCompactThbMoney(val, currency, fxRate)}
                  </text>
                </g>
              );
            })}
            <polygon points={conePolygon} fill="rgba(56, 189, 248, 0.10)" />
            <line x1={PAD.left} y1={targetY} x2={W - PAD.right} y2={targetY} stroke="#f59e0b" strokeWidth="1.5" strokeDasharray="6 4" />
            <text x={W - PAD.right - 4} y={Math.max(14, targetY - 5)} textAnchor="end" className="fill-amber-400 t10 font-bold font-mono">
              GOAL {formatCompactThbMoney(targetVal, currency, fxRate)}
            </text>
            <path d={bearPath} fill="none" stroke="#fbbf24" strokeOpacity="0.6" strokeWidth="1.5" />
            <path d={bullPath} fill="none" stroke="#38bdf8" strokeOpacity="0.7" strokeWidth="1.5" />
            <path d={basePath} fill="none" stroke="#10b981" strokeWidth="2.8" strokeLinecap="round" strokeLinejoin="round" />
            {simPoints.map((pt, idx) => {
              const x = xFor(idx);
              const showLabel = idx === 0 || idx === simPoints.length - 1 || idx % Math.max(1, Math.ceil(simPoints.length / 6)) === 0;
              const isHovered = hoverIdx === idx;
              return (
                <g key={pt.age}>
                  {isHovered && <line x1={x} y1={PAD.top} x2={x} y2={H - PAD.bottom} stroke="#64748b" strokeDasharray="3 3" />}
                  <circle cx={x} cy={yFor(pt.base)} r={isHovered ? 5 : 2.5} className={isHovered ? 'fill-emerald-300 stroke-slate-950' : 'fill-emerald-400'} strokeWidth={isHovered ? 2 : 0} />
                  {showLabel && (
                    <text x={x} y={H - 8} textAnchor="middle" className="fill-slate-400 t10 font-mono">
                      Age {pt.age}
                    </text>
                  )}
                  <rect x={x - plotW / Math.max(2, simPoints.length * 2)} y={PAD.top} width={plotW / Math.max(1, simPoints.length)} height={plotH} fill="transparent" onMouseEnter={() => setHoverIdx(idx)} />
                </g>
              );
            })}
          </svg>
        </div>

        <div className="mt-3.5 box bg-slate-950/75 p-3.5 text-xs space-y-2">
          <div className="row-bw">
            <span className="text-slate-300">
              <strong className="text-white">Passive Lifestyle Check (4% Safe Yield):</strong> Your Age-{profile.target_age} Base nest egg pays{' '}
              <strong className="font-mono text-emerald-300">{formatThbMoney((finalPoint.base * 0.04) / 12, currency, fxRate)}/mo</strong>{' '}
              forever without touching principal
              {profile.monthly_living_burn_thb > 0 && (
                <span className="text-slate-400">
                  {' '}({(((finalPoint.base * 0.04) / 12 / profile.monthly_living_burn_thb) * 100).toFixed(0)}% of your current living cost)
                </span>
              )}
              .
            </span>
            <span className="font-mono t11 text-amber-300">
              Goal {formatCompactThbMoney(targetVal, currency, fxRate)} = {formatThbMoney((targetVal * 0.04) / 12, currency, fxRate)}/mo
            </span>
          </div>

          {finalPoint.base < targetVal && (
            <div className="grid grid-cols-1 gap-2 border-t border-slate-800/80 pt-2.5 sm:grid-cols-3 t11">
              {gapLevers.map((l) => (
                <div key={l.title} className="rounded-lg border border-slate-800/90 bg-slate-900/60 px-2.5 py-2">
                  <div className={`font-bold ${l.cls}`}>{l.title}</div>
                  <div className="mt-0.5 text-slate-300">{l.body}</div>
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="mt-4 rounded-xl border border-slate-800/80 bg-slate-950/60 p-3.5">
          <div className="flex items-center gap-1.5 t11 font-bold kicker">
            <Sparkles className="ico-sm text-emerald-400" />
            <span>Interactive What-If Sandbox (does not overwrite saved plan)</span>
          </div>
          <div className="mt-3 grid grid-cols-1 gap-4 md:grid-cols-2 text-xs">
            {sliders.map((s) => (
              <div key={s.label}>
                <div className="flex justify-between">
                  <span className="text-slate-400">{s.label}</span>
                  <span className={`font-mono font-bold ${s.colorCls}`}>{s.valueText}</span>
                </div>
                <input
                  type="range"
                  min={s.min}
                  max={s.max}
                  step={s.step}
                  value={s.value}
                  onChange={(e) => s.onChange(Number(e.target.value))}
                  className={`mt-1.5 w-full ${s.accentCls}`}
                />
              </div>
            ))}
          </div>
        </div>

        <div className="mt-3">
          <button
            type="button"
            onClick={() => setShowMilestones((v) => !v)}
            className="iflex text-xs font-bold text-slate-300 hover:text-white transition"
          >
            {showMilestones ? <ChevronUp className="h-4 w-4" /> : <ChevronDown className="h-4 w-4" />}
            <span>Yearly Checkpoint Milestones ({simPoints.length - 1} years)</span>
          </button>

          {showMilestones && (
            <div className="mt-2.5 overflow-x-auto box">
              <table className="w-full text-left text-xs">
                <thead className="bg-slate-950/90 t10 uppercase text-slate-400">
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
                        Age {pt.age} <span className="text-slate-500">({pt.calendarYear})</span>
                      </td>
                      <td className="px-3 py-2 text-right text-amber-300">{formatCompactThbMoney(pt.checkpoint, currency, fxRate)}</td>
                      <td className="px-3 py-2 text-right font-bold text-emerald-300">{formatCompactThbMoney(pt.base, currency, fxRate)}</td>
                      <td className="px-3 py-2 text-right text-slate-400">
                        {formatCompactThbMoney(pt.bear, currency, fxRate)} – {formatCompactThbMoney(pt.bull, currency, fxRate)}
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
  }
);
