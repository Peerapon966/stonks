import React, { useMemo, useState } from 'react';
import { LineChart } from '../icons';
import { Currency, EquitySnapshotPoint, formatMoney, formatSignedMoney } from '../../api';
import { CollapsibleCardHeader, SegmentedControl, useStoredBool } from '../ui';

interface PerformanceChartProps {
  history: EquitySnapshotPoint[];
  currency: Currency;
  fxRate: number;
}

type RangeKey = '1W' | '1M' | '3M' | 'ALL';
type MetricMode = 'pnl' | 'pct';

const STORAGE_KEY_CHART_EXPANDED = 'stonks_ui_perf_chart_expanded';
const RANGE_DAYS: Record<Exclude<RangeKey, 'ALL'>, number> = { '1W': 7, '1M': 30, '3M': 90 };

export const PerformanceChart: React.FC<PerformanceChartProps> = React.memo(
  ({ history, currency, fxRate }) => {
    const [expanded, setExpanded] = useStoredBool(STORAGE_KEY_CHART_EXPANDED, true);
    const [range, setRange] = useState<RangeKey>('1M');
    const [metric, setMetric] = useState<MetricMode>('pnl');
    const [showVoo, setShowVoo] = useState(true);
    const [hoverIdx, setHoverIdx] = useState<number | null>(null);

    const points = useMemo(() => {
      if (!history?.length) return [];
      return range === 'ALL' ? history : history.slice(-Math.max(2, RANGE_DAYS[range]));
    }, [history, range]);

    const hasVooSeries = useMemo(
      () => points.filter((p) => (p.voo_price_usd ?? 0) > 0).length >= 2,
      [points]
    );

    const vooPctSeries = useMemo(() => {
      const firstWithVoo = points.find((p) => (p.voo_price_usd ?? 0) > 0);
      const basePx = firstWithVoo?.voo_price_usd || 0;
      const basePortPct = firstWithVoo?.all_time_return_pct || 0;
      if (basePx <= 0) return points.map(() => null);
      return points.map((p) =>
        p.voo_price_usd && p.voo_price_usd > 0
          ? basePortPct + ((p.voo_price_usd - basePx) / basePx) * 100
          : null
      );
    }, [points]);

    const svgWidth = 640;
    const svgHeight = 164;
    const padX = 12;
    const padY = 16;

    const chartGeom = useMemo(() => {
      const portVals = points.map((p) =>
        metric === 'pnl' ? p.all_time_pnl_usd : p.all_time_return_pct
      );
      const benchVals =
        metric === 'pct' && showVoo && hasVooSeries
          ? vooPctSeries.filter((v): v is number => v !== null)
          : [];
      const allVals = [...portVals, ...benchVals, 0];
      const minVal = Math.min(...allVals);
      const span = Math.max(...allVals) - minVal || 1;

      const toX = (idx: number) =>
        points.length <= 1
          ? svgWidth / 2
          : padX + (idx / (points.length - 1)) * (svgWidth - padX * 2);
      const toY = (val: number) =>
        svgHeight - padY - ((val - minVal) / span) * (svgHeight - padY * 2);

      const zeroY = toY(0);
      const portPath = portVals
        .map((v, i) => `${i === 0 ? 'M' : 'L'} ${toX(i).toFixed(1)} ${toY(v).toFixed(1)}`)
        .join(' ');
      const areaPath =
        points.length > 1
          ? `${portPath} L ${toX(points.length - 1).toFixed(1)} ${zeroY.toFixed(1)} L ${toX(0).toFixed(1)} ${zeroY.toFixed(1)} Z`
          : '';
      const vooPath =
        metric === 'pct' && showVoo && hasVooSeries
          ? vooPctSeries
              .map((v, i) => (v === null ? null : `${toX(i).toFixed(1)} ${toY(v).toFixed(1)}`))
              .filter((pt): pt is string => pt !== null)
              .map((pt, idx) => `${idx === 0 ? 'M' : 'L'} ${pt}`)
              .join(' ')
          : '';

      return { portVals, toX, toY, zeroY, portPath, areaPath, vooPath };
    }, [points, metric, showVoo, hasVooSeries, vooPctSeries]);

    if (!history?.length) return null;

    const { portVals, toX, toY, zeroY, portPath, areaPath, vooPath } = chartGeom;
    const activeIdx = hoverIdx !== null && points[hoverIdx] ? hoverIdx : points.length - 1;
    const activePoint = points[activeIdx];
    const activeVooPct = vooPctSeries[activeIdx] ?? null;
    const latestPositive = (activePoint?.all_time_pnl_usd ?? 0) >= 0;
    const strokeColor = latestPositive ? '#34d399' : '#fb7185';

    return (
      <div className="rounded-2xl border border-slate-800/90 bg-slate-900/70 p-4 sm:p-5 shadow-lg">
        <CollapsibleCardHeader
          expanded={expanded}
          onToggle={() => setExpanded((prev) => !prev)}
          icon={<LineChart className="h-4 w-4 shrink-0 text-emerald-400" />}
          title="Performance History"
          collapsedBadge={
            activePoint ? (
              <span
                className={`ml-1 rounded-md border border-slate-800 bg-slate-950/90 px-2 py-0.5 font-mono t11 font-semibold ${
                  latestPositive ? 'text-emerald-400' : 'text-rose-400'
                }`}
              >
                {formatSignedMoney(activePoint.all_time_pnl_usd, currency, fxRate)} (
                {activePoint.all_time_return_pct >= 0 ? '+' : ''}
                {activePoint.all_time_return_pct.toFixed(2)}%)
              </span>
            ) : undefined
          }
          rightSlot={
            expanded ? (
              <div className="flex flex-wrap items-center gap-1.5">
                <SegmentedControl
                  options={[
                    { id: 'pnl' as MetricMode, label: `P&L (${currency === 'THB' ? '\u0e3f' : '$'})` },
                    { id: 'pct' as MetricMode, label: '% Return' },
                  ]}
                  value={metric}
                  onChange={setMetric}
                  className="flex box-sm bg-slate-950/90 p-0.5 t11 font-semibold"
                  buttonClassName="rounded-md px-2 py-0.5 transition"
                  activeClassName="bg-slate-800 text-white"
                  inactiveClassName="text-slate-400 hover:text-slate-200"
                />

                {metric === 'pct' && hasVooSeries && (
                  <button
                    type="button"
                    onClick={() => setShowVoo((v) => !v)}
                    className={`rounded-lg border px-2 py-1 t11 font-semibold transition ${
                      showVoo
                        ? 'border-sky-500/50 bg-sky-500/15 text-sky-300'
                        : 'border-slate-800 bg-slate-950/80 text-slate-400 hover:text-slate-200'
                    }`}
                  >
                    vs VOO
                  </button>
                )}

                <SegmentedControl
                  options={(['1W', '1M', '3M', 'ALL'] as RangeKey[]).map((rk) => ({ id: rk, label: rk }))}
                  value={range}
                  onChange={setRange}
                  className="flex box-sm bg-slate-950/90 p-0.5 t11 font-semibold"
                  buttonClassName="rounded-md px-2 py-0.5 transition"
                  activeClassName="bg-emerald-500 text-slate-950 font-bold"
                  inactiveClassName="text-slate-400 hover:text-slate-200"
                />
              </div>
            ) : undefined
          }
        />

        {expanded && activePoint && (
          <div className="mt-3">
            <div className="mb-2 flex flex-wrap items-baseline justify-between gap-2 text-xs">
              <div className="flex flex-wrap items-baseline gap-2">
                <span className="font-mono t11 text-slate-400">{activePoint.trading_date}</span>
                <span className={`font-mono text-sm sm:text-base font-bold ${latestPositive ? 'text-emerald-400' : 'text-rose-400'}`}>
                  {formatSignedMoney(activePoint.all_time_pnl_usd, currency, fxRate)} (
                  {activePoint.all_time_return_pct >= 0 ? '+' : ''}
                  {activePoint.all_time_return_pct.toFixed(2)}%)
                </span>
                {metric === 'pct' && showVoo && activeVooPct !== null && (
                  <span className="font-mono t11 text-sky-300">
                    • S&amp;P 500 (VOO): {activeVooPct >= 0 ? '+' : ''}
                    {activeVooPct.toFixed(2)}%
                  </span>
                )}
              </div>
              <div className="font-mono t11 text-slate-400">
                Capital:{' '}
                <span className="text-slate-200 font-semibold">
                  {formatMoney(activePoint.total_capital_usd, currency, fxRate)}
                </span>
              </div>
            </div>

            {points.length < 2 ? (
              <div className="box-dashed bg-slate-950/50 py-6 text-center text-xs text-slate-400">
                First daily snapshot recorded ({activePoint.trading_date}). Your trend line will
                grow automatically each trading day.
              </div>
            ) : (
              <div
                className="relative rounded-xl border border-slate-800/80 bg-slate-950/70 p-2"
                onMouseLeave={() => setHoverIdx(null)}
              >
                <svg
                  viewBox={`0 0 ${svgWidth} ${svgHeight}`}
                  className="h-40 w-full overflow-visible"
                  onMouseMove={(e) => {
                    const rect = e.currentTarget.getBoundingClientRect();
                    const relX = ((e.clientX - rect.left) / rect.width) * svgWidth;
                    const ratio = Math.max(0, Math.min(1, (relX - padX) / (svgWidth - padX * 2)));
                    setHoverIdx(Math.round(ratio * (points.length - 1)));
                  }}
                >
                  <defs>
                    <linearGradient id="stonksPerfFill" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="0%" stopColor={strokeColor} stopOpacity="0.24" />
                      <stop offset="100%" stopColor={strokeColor} stopOpacity="0.01" />
                    </linearGradient>
                  </defs>
                  <line
                    x1={padX}
                    x2={svgWidth - padX}
                    y1={zeroY}
                    y2={zeroY}
                    stroke="#334155"
                    strokeDasharray="4 4"
                    strokeWidth="1"
                  />
                  {areaPath && <path d={areaPath} fill="url(#stonksPerfFill)" />}
                  {vooPath && (
                    <path
                      d={vooPath}
                      fill="none"
                      stroke="#38bdf8"
                      strokeWidth="1.75"
                      strokeDasharray="4 3"
                      opacity="0.85"
                    />
                  )}
                  <path
                    d={portPath}
                    fill="none"
                    stroke={strokeColor}
                    strokeWidth="2.4"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                  />
                  {hoverIdx !== null && (
                    <line
                      x1={toX(activeIdx)}
                      x2={toX(activeIdx)}
                      y1={padY / 2}
                      y2={svgHeight - padY / 2}
                      stroke="#64748b"
                      strokeDasharray="2 2"
                      strokeWidth="1"
                    />
                  )}
                  <circle
                    cx={toX(activeIdx)}
                    cy={toY(portVals[activeIdx])}
                    r="4.5"
                    fill={strokeColor}
                    stroke="#020617"
                    strokeWidth="2"
                  />
                </svg>

                <div className="mt-1 flex items-center justify-between px-1 font-mono t10 text-slate-500">
                  <span>{points[0].trading_date}</span>
                  <span>{points[points.length - 1].trading_date}</span>
                </div>
              </div>
            )}
          </div>
        )}
      </div>
    );
  }
);
