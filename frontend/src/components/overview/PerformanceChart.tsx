import { useMemo, useState } from 'preact/hooks';
import { LineChart } from '../icons';
import { Currency, EquitySnapshotPoint, formatMoney, formatSignedMoney, formatSignedPct, pnlTextClass } from '../../api';
import { CollapsibleCardHeader, SegmentedControl, useStoredBool } from '../ui';

type RangeKey = '1W' | '1M' | '3M' | 'ALL';
type MetricMode = 'pnl' | 'pct';
const RANGE_DAYS: Record<Exclude<RangeKey, 'ALL'>, number> = { '1W': 7, '1M': 30, '3M': 90 };

export const PerformanceChart = ({ history, currency, fxRate }: { history: EquitySnapshotPoint[]; currency: Currency; fxRate: number }) => {
  const [expanded, setExpanded] = useStoredBool('stonks_ui_perf_chart_expanded', true);
  const [range, setRange] = useState<RangeKey>('1M');
  const [metric, setMetric] = useState<MetricMode>('pnl');
  const [showVoo, setShowVoo] = useState(true);
  const [hoverIdx, setHoverIdx] = useState<number | null>(null);

  const points = useMemo(() => (!history?.length ? [] : range === 'ALL' ? history : history.slice(-Math.max(2, RANGE_DAYS[range]))), [history, range]);
  const hasVooSeries = useMemo(() => points.filter((p) => (p.voo_price_usd ?? 0) > 0).length >= 2, [points]);
  const vooPctSeries = useMemo(() => {
    const first = points.find((p) => (p.voo_price_usd ?? 0) > 0);
    const basePx = first?.voo_price_usd || 0, basePct = first?.all_time_return_pct || 0;
    return basePx <= 0 ? points.map(() => null) : points.map((p) => (p.voo_price_usd && p.voo_price_usd > 0 ? basePct + ((p.voo_price_usd - basePx) / basePx) * 100 : null));
  }, [points]);

  const W = 640, H = 164, padX = 12, padY = 16;
  const { portVals, toX, toY, zeroY, portPath, areaPath, vooPath } = useMemo(() => {
    const pv = points.map((p) => (metric === 'pnl' ? p.all_time_pnl_usd : p.all_time_return_pct));
    const bv = metric === 'pct' && showVoo && hasVooSeries ? vooPctSeries.filter((v): v is number => v !== null) : [];
    const all = [...pv, ...bv, 0], minV = Math.min(...all), span = Math.max(...all) - minV || 1;
    const xFn = (i: number) => (points.length <= 1 ? W / 2 : padX + (i / (points.length - 1)) * (W - padX * 2));
    const yFn = (v: number) => H - padY - ((v - minV) / span) * (H - padY * 2);
    const zY = yFn(0);
    const pp = pv.map((v, i) => `${i === 0 ? 'M' : 'L'} ${xFn(i).toFixed(1)} ${yFn(v).toFixed(1)}`).join(' ');
    const ap = points.length > 1 ? `${pp} L ${xFn(points.length - 1).toFixed(1)} ${zY.toFixed(1)} L ${xFn(0).toFixed(1)} ${zY.toFixed(1)} Z` : '';
    const vp = metric === 'pct' && showVoo && hasVooSeries
      ? vooPctSeries.map((v, i) => (v === null ? null : `${xFn(i).toFixed(1)} ${yFn(v).toFixed(1)}`)).filter((pt): pt is string => pt !== null).map((pt, i) => `${i === 0 ? 'M' : 'L'} ${pt}`).join(' ')
      : '';
    return { portVals: pv, toX: xFn, toY: yFn, zeroY: zY, portPath: pp, areaPath: ap, vooPath: vp };
  }, [points, metric, showVoo, hasVooSeries, vooPctSeries]);

  if (!history?.length) return null;
  const activeIdx = hoverIdx !== null && points[hoverIdx] ? hoverIdx : points.length - 1;
  const activePt = points[activeIdx];
  const activeVooPct = vooPctSeries[activeIdx] ?? null;
  const strokeColor = (activePt?.all_time_pnl_usd ?? 0) >= 0 ? '#34d399' : '#fb7185';
  const pnlCls = pnlTextClass(activePt?.all_time_pnl_usd ?? 0);

  return (
    <div className="card p-4 sm:p-5 shadow-lg">
      <CollapsibleCardHeader
        expanded={expanded} onToggle={() => setExpanded((p) => !p)}
        icon={<LineChart className="h-4 w-4 shrink-0 text-emerald-400" />} title="Performance History"
        collapsedBadge={activePt ? (
          <span className={`ml-1 rounded-md border border-slate-800 bg-slate-950/80 px-2 py-0.5 font-mono t11 font-semibold ${pnlCls}`}>
            {formatSignedMoney(activePt.all_time_pnl_usd, currency, fxRate)} ({formatSignedPct(activePt.all_time_return_pct)})
          </span>
        ) : undefined}
        rightSlot={expanded ? (
          <div className="flex flex-wrap items-center gap-1.5">
            <SegmentedControl
              options={[{ id: 'pnl' as MetricMode, label: `P&L (${currency === 'THB' ? '฿' : '$'})` }, { id: 'pct' as MetricMode, label: '% Return' }]}
              value={metric} onChange={setMetric} className="flex box-sm bg-slate-950/80 p-0.5 t11 font-semibold"
              buttonClassName="rounded-md px-2 py-0.5 transition" activeClassName="bg-slate-800 text-white" inactiveClassName="text-slate-400 hover:text-slate-200"
            />
            {metric === 'pct' && hasVooSeries && (
              <button type="button" onClick={() => setShowVoo((v) => !v)} className={`rounded-lg border px-2 py-1 t11 font-semibold transition ${showVoo ? 'border-sky-500/50 bg-sky-500/15 text-sky-300' : 'border-slate-800 bg-slate-950/80 text-slate-400 hover:text-slate-200'}`}>vs VOO</button>
            )}
            <SegmentedControl
              options={(['1W', '1M', '3M', 'ALL'] as RangeKey[]).map((rk) => ({ id: rk, label: rk }))}
              value={range} onChange={setRange} className="flex box-sm bg-slate-950/80 p-0.5 t11 font-semibold"
              buttonClassName="rounded-md px-2 py-0.5 transition" activeClassName="bg-emerald-500 text-slate-950 font-bold" inactiveClassName="text-slate-400 hover:text-slate-200"
            />
          </div>
        ) : undefined}
      />

      {expanded && activePt && (
        <div className="mt-3">
          <div className="mb-2 flex flex-wrap items-baseline justify-between gap-2 text-xs">
            <div className="flex flex-wrap items-baseline gap-2">
              <span className="font-mono t11 text-slate-400">{activePt.trading_date}</span>
              <span className={`font-mono text-sm sm:text-base font-bold ${pnlCls}`}>
                {formatSignedMoney(activePt.all_time_pnl_usd, currency, fxRate)} ({formatSignedPct(activePt.all_time_return_pct)})
              </span>
              {metric === 'pct' && showVoo && activeVooPct !== null && (
                <span className="font-mono t11 text-sky-300">• S&amp;P 500 (VOO): {formatSignedPct(activeVooPct)}</span>
              )}
            </div>
            <div className="font-mono t11 text-slate-400">Capital: <span className="text-slate-200 font-semibold">{formatMoney(activePt.total_capital_usd, currency, fxRate)}</span></div>
          </div>

          {points.length < 2 ? (
            <div className="box-dashed bg-slate-950/70 py-6 text-center text-xs text-slate-400">
              First daily snapshot recorded ({activePt.trading_date}). Your trend line will grow automatically each trading day.
            </div>
          ) : (
            <div className="relative subcard p-2" onMouseLeave={() => setHoverIdx(null)}>
              <svg
                viewBox={`0 0 ${W} ${H}`} className="h-40 w-full overflow-visible"
                onMouseMove={(e) => {
                  const r = e.currentTarget.getBoundingClientRect();
                  const relX = ((e.clientX - r.left) / r.width) * W;
                  setHoverIdx(Math.round(Math.max(0, Math.min(1, (relX - padX) / (W - padX * 2))) * (points.length - 1)));
                }}
              >
                <defs>
                  <linearGradient id="stonksPerfFill" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%" stop-color={strokeColor} stop-opacity="0.24" />
                    <stop offset="100%" stop-color={strokeColor} stop-opacity="0.01" />
                  </linearGradient>
                </defs>
                <line x1={padX} x2={W - padX} y1={zeroY} y2={zeroY} stroke="#334155" stroke-dasharray="4 4" stroke-width="1" />
                {areaPath && <path d={areaPath} fill="url(#stonksPerfFill)" />}
                {vooPath && <path d={vooPath} fill="none" stroke="#38bdf8" stroke-width="1.75" stroke-dasharray="4 3" opacity="0.85" />}
                <path d={portPath} fill="none" stroke={strokeColor} stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" />
                {hoverIdx !== null && <line x1={toX(activeIdx)} x2={toX(activeIdx)} y1={padY / 2} y2={H - padY / 2} stroke="#64748b" stroke-dasharray="2 2" stroke-width="1" />}
                <circle cx={toX(activeIdx)} cy={toY(portVals[activeIdx])} r="4.5" fill={strokeColor} stroke="#020617" stroke-width="2" />
              </svg>
              <div className="mt-1 flex items-center justify-between px-1 font-mono t10 text-slate-500">
                <span>{points[0].trading_date}</span><span>{points[points.length - 1].trading_date}</span>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
};
