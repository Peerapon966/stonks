import { useEffect, useMemo, useState } from 'preact/hooks';
import { ChevronDown, ChevronUp, LineChart, RotateCcw, Sparkles } from '../icons';
import {
  api,
  Currency,
  DEFAULT_FX_RATE,
  formatCompactThbMoney,
  formatThbMoney,
  MoneyPlanDashboard,
  TrajectoryPoint,
  WealthBucketId,
} from '../../api';
import { SegmentedControl, StatTile } from '../ui';

type RawPoint = Omit<TrajectoryPoint, 'checkpoint_target_thb'>;

export const TrajectorySimulatorCard = ({ data, currency }: { data: MoneyPlanDashboard; currency: Currency }) => {
  const fxRate = data.fx.rate || DEFAULT_FX_RATE;
  const { profile, trajectory, cashflow } = data;
  const [useRealBaht, setUseRealBaht] = useState(false);
  const [extraMonthlyDcaThb, setExtraMonthlyDcaThb] = useState(0);
  const [extraBonusThb, setExtraBonusThb] = useState(0);
  const [whatIfRaw, setWhatIfRaw] = useState<RawPoint[] | null>(null);
  const [showMilestones, setShowMilestones] = useState(false);
  const [hoverIdx, setHoverIdx] = useState<number | null>(null);

  const isWhatIfActive = extraMonthlyDcaThb !== 0 || extraBonusThb !== 0;

  useEffect(() => {
    if (!isWhatIfActive) { setWhatIfRaw(null); return; }
    let cancelled = false;
    const timer = setTimeout(async () => {
      try {
        const start_balances = Object.fromEntries(data.buckets.map((b) => [b.id, b.value_thb])) as Record<WealthBucketId, number>;
        const dca_by_bucket = Object.fromEntries(data.buckets.map((b) => [b.id, b.monthly_dca_thb])) as Record<WealthBucketId, number>;
        const res = await api.simulateTrajectoryWhatIf({
          start_balances,
          dca_by_bucket,
          auto_retirement_monthly_thb: cashflow.auto_retirement_monthly_thb,
          annual_bonus_net_thb: cashflow.annual_bonus_net_est_thb,
          extra_monthly_dca_thb: extraMonthlyDcaThb,
          extra_annual_bonus_thb: extraBonusThb,
        });
        if (!cancelled) setWhatIfRaw(res.points);
      } catch { /* keep previous curve */ }
    }, 150);
    return () => { cancelled = true; clearTimeout(timer); };
  }, [isWhatIfActive, data.buckets, cashflow.auto_retirement_monthly_thb, cashflow.annual_bonus_net_est_thb, extraMonthlyDcaThb, extraBonusThb]);

  const simPoints = useMemo(() => {
    const src = isWhatIfActive && whatIfRaw ? whatIfRaw : trajectory.points;
    return src.map((pt, i) => ({
      age: pt.age,
      calendarYear: pt.calendar_year,
      bear: useRealBaht ? pt.real_bear_thb : pt.nominal_bear_thb,
      base: useRealBaht ? pt.real_base_thb : pt.nominal_base_thb,
      bull: useRealBaht ? pt.real_bull_thb : pt.nominal_bull_thb,
      checkpoint: trajectory.points[i]?.checkpoint_target_thb ?? 0,
    }));
  }, [isWhatIfActive, whatIfRaw, trajectory.points, useRealBaht]);

  const finalPoint = simPoints[simPoints.length - 1];
  const targetVal = profile.target_net_worth_thb;
  const W = 720, H = 250, PAD = { top: 18, right: 20, bottom: 30, left: 66 };
  const plotW = W - PAD.left - PAD.right, plotH = H - PAD.top - PAD.bottom;

  const { maxVal, xFor, yFor, conePolygon, bearPath, bullPath, basePath, targetY } = useMemo(() => {
    const mv = Math.max(targetVal * 1.1, ...simPoints.map((p) => p.bull), 1_000_000);
    const xFn = (i: number) => PAD.left + (simPoints.length > 1 ? (i / (simPoints.length - 1)) * plotW : 0);
    const yFn = (v: number) => PAD.top + plotH - Math.min(1, Math.max(0, v / mv)) * plotH;
    const mk = (pick: (p: (typeof simPoints)[0]) => number) =>
      simPoints.map((p, i) => `${i === 0 ? 'M' : 'L'} ${xFn(i).toFixed(1)} ${yFn(pick(p)).toFixed(1)}`).join(' ');
    return {
      maxVal: mv,
      xFor: xFn,
      yFor: yFn,
      conePolygon: [
        ...simPoints.map((p, i) => `${xFn(i).toFixed(1)},${yFn(p.bull).toFixed(1)}`),
        ...[...simPoints].reverse().map((p, i) => `${xFn(simPoints.length - 1 - i).toFixed(1)},${yFn(p.bear).toFixed(1)}`),
      ].join(' '),
      bearPath: mk((p) => p.bear),
      bullPath: mk((p) => p.bull),
      basePath: mk((p) => p.base),
      targetY: yFn(targetVal),
    };
  }, [simPoints, targetVal, plotW, plotH]);

  const activePt = hoverIdx !== null ? simPoints[hoverIdx] : finalPoint;
  const gapLevers = [
    {
      title: '1. Monthly DCA Lever',
      cls: 'text-emerald-300',
      body: <>Add <strong className="font-mono text-white">+{formatThbMoney(Math.max(0, cashflow.monthly_dca_gap_thb), currency, fxRate)}/mo</strong> flat DCA (or build up via Life Phases above)</>,
    },
    {
      title: '2. Career Step-Up Lever',
      cls: 'text-sky-300',
      body: trajectory.required_annual_dca_ramp_pct != null
        ? <>Grow your monthly DCA by <strong className="font-mono text-white">+{trajectory.required_annual_dca_ramp_pct.toFixed(1)}%/yr</strong> as income rises</>
        : <>Design multi-stage career jumps in Life Phases above</>,
    },
    {
      title: '3. Time Horizon Lever',
      cls: 'text-violet-300',
      body: trajectory.eta_age_at_current_pace != null
        ? <>Current pace reaches goal at <strong className="font-mono text-white">Age {trajectory.eta_age_at_current_pace}</strong> with zero extra effort</>
        : <>Combine career step-ups + a few extra compounding years</>,
    },
  ];
  const sliders = [
    { label: 'Extra Monthly DCA', valueText: `${extraMonthlyDcaThb >= 0 ? '+' : ''}${formatThbMoney(extraMonthlyDcaThb, currency, fxRate)}/mo`, colorCls: 'text-emerald-300', accentCls: 'accent-emerald-400', min: -15000, max: 100000, step: 2500, value: extraMonthlyDcaThb, onChange: setExtraMonthlyDcaThb },
    { label: 'Extra Annual Lump Sum / Bonus', valueText: `+${formatThbMoney(extraBonusThb, currency, fxRate)}/yr`, colorCls: 'text-violet-300', accentCls: 'accent-violet-400', min: 0, max: 500000, step: 25000, value: extraBonusThb, onChange: setExtraBonusThb },
  ];

  return (
    <section className="card p-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <div className="row">
            <LineChart className="h-4 w-4 text-sky-400" />
            <h2 className="text-sm font-bold text-white">Wealth Trajectory Simulator (Age {profile.current_age} → {profile.target_age})</h2>
          </div>
          <p className="mt-0.5 text-xs text-slate-400">Model baselines: US 10%/yr · Gold/Crypto 8%/yr · PVD/RMF/ESG 6%/yr · Cash 2%/yr · Salary +5%/yr · Bear/Bull ±2%</p>
        </div>
        <div className="row-w">
          <SegmentedControl
            options={[
              { id: 'nom' as const, label: 'Nominal', activeClass: 'bg-slate-800 text-white' },
              { id: 'real' as const, label: `Today's Baht (${profile.inflation_rate_pct}% infl)`, activeClass: 'bg-sky-500/20 text-sky-300' },
            ]}
            value={useRealBaht ? 'real' : 'nom'}
            onChange={(v) => setUseRealBaht(v === 'real')}
            className="inline-flex box bg-slate-950 p-0.5 t11 font-bold"
            buttonClassName="rounded-lg px-2.5 py-1 transition"
          />
          {isWhatIfActive && (
            <button type="button" onClick={() => { setExtraMonthlyDcaThb(0); setExtraBonusThb(0); }} className="iflex-sm rounded-xl border border-slate-700 bg-slate-800 px-2.5 py-1.5 t11 font-bold text-slate-200 hover:bg-slate-700">
              <RotateCcw className="h-3 w-3" /><span>Reset What-If</span>
            </button>
          )}
        </div>
      </div>

      {activePt && (
        <div className="mt-4 grid grid-cols-2 gap-2.5 sm:grid-cols-4">
          <StatTile label={hoverIdx !== null ? `Age ${activePt.age} (${activePt.calendarYear})` : `Age ${profile.target_age} Bear`} value={formatCompactThbMoney(activePt.bear, currency, fxRate)} valueClass="text-amber-300" className="subcard px-3 py-2" />
          <StatTile label={hoverIdx !== null ? `Age ${activePt.age} Base` : `Age ${profile.target_age} Base`} value={formatCompactThbMoney(activePt.base, currency, fxRate)} valueClass="font-black text-white" sub={<span className="font-mono t10 text-emerald-300/85">≈ {formatThbMoney((activePt.base * 0.04) / 12, currency, fxRate)}/mo @ 4% yield</span>} className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-3 py-2" />
          <StatTile label={hoverIdx !== null ? `Age ${activePt.age} Bull` : `Age ${profile.target_age} Bull`} value={formatCompactThbMoney(activePt.bull, currency, fxRate)} valueClass="text-sky-300" className="subcard px-3 py-2" />
          <StatTile label={`vs ${formatCompactThbMoney(targetVal, currency, fxRate)} Goal`} value={`${finalPoint.base >= targetVal ? 'On Track' : 'Gap'} ${formatCompactThbMoney(finalPoint.base - targetVal, currency, fxRate)}`} valueClass={finalPoint.base >= targetVal ? 'text-emerald-400' : 'text-rose-300'} className="subcard px-3 py-2" />
        </div>
      )}

      <div className="mt-4 overflow-x-auto">
        <svg viewBox={`0 0 ${W} ${H}`} className="w-full min-w-[460px] h-auto select-none" onMouseLeave={() => setHoverIdx(null)}>
          {[0, 0.25, 0.5, 0.75, 1].map((f) => {
            const val = maxVal * f, y = yFor(val);
            return (
              <g key={f}>
                <line x1={PAD.left} y1={y} x2={W - PAD.right} y2={y} stroke="#1e293b" stroke-dasharray="3 3" />
                <text x={PAD.left - 8} y={y + 3.5} text-anchor="end" className="fill-slate-500 t10 font-mono">{formatCompactThbMoney(val, currency, fxRate)}</text>
              </g>
            );
          })}
          <polygon points={conePolygon} fill="rgba(56, 189, 248, 0.10)" />
          <line x1={PAD.left} y1={targetY} x2={W - PAD.right} y2={targetY} stroke="#f59e0b" stroke-width="1.5" stroke-dasharray="6 4" />
          <text x={W - PAD.right - 4} y={Math.max(14, targetY - 5)} text-anchor="end" className="fill-amber-400 t10 font-bold font-mono">GOAL {formatCompactThbMoney(targetVal, currency, fxRate)}</text>
          <path d={bearPath} fill="none" stroke="#fbbf24" stroke-opacity="0.6" stroke-width="1.5" />
          <path d={bullPath} fill="none" stroke="#38bdf8" stroke-opacity="0.7" stroke-width="1.5" />
          <path d={basePath} fill="none" stroke="#10b981" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round" />
          {simPoints.map((pt, idx) => {
            const x = xFor(idx), isHov = hoverIdx === idx;
            const showLabel = idx === 0 || idx === simPoints.length - 1 || idx % Math.max(1, Math.ceil(simPoints.length / 6)) === 0;
            return (
              <g key={pt.age}>
                {isHov && <line x1={x} y1={PAD.top} x2={x} y2={H - PAD.bottom} stroke="#64748b" stroke-dasharray="3 3" />}
                <circle cx={x} cy={yFor(pt.base)} r={isHov ? 5 : 2.5} className={isHov ? 'fill-emerald-300 stroke-slate-950' : 'fill-emerald-400'} stroke-width={isHov ? 2 : 0} />
                {showLabel && <text x={x} y={H - 8} text-anchor="middle" className="fill-slate-400 t10 font-mono">Age {pt.age}</text>}
                <rect x={x - plotW / Math.max(2, simPoints.length * 2)} y={PAD.top} width={plotW / Math.max(1, simPoints.length)} height={plotH} fill="transparent" onMouseEnter={() => setHoverIdx(idx)} />
              </g>
            );
          })}
        </svg>
      </div>

      <div className="mt-3.5 box bg-slate-950/70 p-3.5 text-xs space-y-2">
        <div className="row-bw">
          <span className="text-slate-300">
            <strong className="text-white">Passive Lifestyle Check (4% Safe Yield):</strong> Your Age-{profile.target_age} Base nest egg pays{' '}
            <strong className="font-mono text-emerald-300">{formatThbMoney((finalPoint.base * 0.04) / 12, currency, fxRate)}/mo</strong> forever without touching principal
            {profile.monthly_living_burn_thb > 0 && <span className="text-slate-400"> ({(((finalPoint.base * 0.04) / 12 / profile.monthly_living_burn_thb) * 100).toFixed(0)}% of your current living cost)</span>}.
          </span>
          <span className="font-mono t11 text-amber-300">Goal {formatCompactThbMoney(targetVal, currency, fxRate)} = {formatThbMoney((targetVal * 0.04) / 12, currency, fxRate)}/mo</span>
        </div>
        {finalPoint.base < targetVal && (
          <div className="grid grid-cols-1 gap-2 border-t border-slate-800 pt-2.5 sm:grid-cols-3 t11">
            {gapLevers.map((l) => (
              <div key={l.title} className="rounded-lg border border-slate-800 bg-slate-900/75 px-2.5 py-2">
                <div className={`font-bold ${l.cls}`}>{l.title}</div>
                <div className="mt-0.5 text-slate-300">{l.body}</div>
              </div>
            ))}
          </div>
        )}
      </div>

      <div className="mt-4 subcard p-3.5">
        <div className="row-sm t11 font-bold kicker"><Sparkles className="ico-sm text-emerald-400" /><span>Interactive What-If Sandbox (does not overwrite saved plan)</span></div>
        <div className="mt-3 grid grid-cols-1 gap-4 md:grid-cols-2 text-xs">
          {sliders.map((s) => (
            <div key={s.label}>
              <div className="flex justify-between"><span className="text-slate-400">{s.label}</span><span className={`font-mono font-bold ${s.colorCls}`}>{s.valueText}</span></div>
              <input type="range" min={s.min} max={s.max} step={s.step} value={s.value} onInput={(e) => s.onChange(Number(e.currentTarget.value))} className={`mt-1.5 w-full ${s.accentCls}`} />
            </div>
          ))}
        </div>
      </div>

      <div className="mt-3">
        <button type="button" onClick={() => setShowMilestones((v) => !v)} className="iflex text-xs font-bold text-slate-300 hover:text-white transition">
          {showMilestones ? <ChevronUp className="h-4 w-4" /> : <ChevronDown className="h-4 w-4" />}
          <span>Yearly Checkpoint Milestones ({simPoints.length - 1} years)</span>
        </button>
        {showMilestones && (
          <div className="mt-2.5 overflow-x-auto box">
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-950/80 t10 uppercase text-slate-400">
                <tr>
                  <th className="px-3 py-2">Age / Year</th><th className="px-3 py-2 text-right">Target Checkpoint</th>
                  <th className="px-3 py-2 text-right">Projected Base</th><th className="px-3 py-2 text-right">Bear / Bull Range</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70 bg-slate-950/70 font-mono">
                {simPoints.slice(1).map((pt) => (
                  <tr key={pt.age} className="hover:bg-slate-900/75">
                    <td className="px-3 py-2 text-slate-200">Age {pt.age} <span className="text-slate-500">({pt.calendarYear})</span></td>
                    <td className="px-3 py-2 text-right text-amber-300">{formatCompactThbMoney(pt.checkpoint, currency, fxRate)}</td>
                    <td className="px-3 py-2 text-right font-bold text-emerald-300">{formatCompactThbMoney(pt.base, currency, fxRate)}</td>
                    <td className="px-3 py-2 text-right text-slate-400">{formatCompactThbMoney(pt.bear, currency, fxRate)} – {formatCompactThbMoney(pt.bull, currency, fxRate)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </section>
  );
};
