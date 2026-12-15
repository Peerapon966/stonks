import React, { useEffect, useMemo, useState } from 'react';
import { AlertCircle, ChevronDown, Layers, ShieldAlert } from 'lucide-react';
import {
  Currency,
  formatMoney,
  formatSignedThbMoney,
  formatThbMoney,
  HoldingItem,
  PortfolioSummary,
  readStoredBool,
  writeStoredBool,
} from '../../api';

const STORAGE_KEY_XRAY_EXPANDED = 'stonks_ui_xray_expanded';

interface PortfolioXrayCardProps {
  summary: PortfolioSummary | null;
  holdings: HoldingItem[];
  currency: Currency;
  fxRate: number;
}

type StressPresetId = 'dip' | 'bear' | 'fx_crash';

const STRESS_PRESETS: Array<{
  id: StressPresetId;
  label: string;
  mktShock: number;
  fxShock: number;
  desc: string;
}> = [
  {
    id: 'dip',
    label: 'Normal Pullback (-15%)',
    mktShock: -0.15,
    fxShock: 0,
    desc: 'Typical once-a-year S&P 500 correction (beta-adjusted per stock)',
  },
  {
    id: 'bear',
    label: '2022 Tech Bear (-30%)',
    mktShock: -0.3,
    fxShock: 0,
    desc: 'Deep growth/tech bear market — high-beta stocks swing harder than VOO',
  },
  {
    id: 'fx_crash',
    label: 'Crash + Strong Baht (-25% / -8% FX)',
    mktShock: -0.25,
    fxShock: -0.08,
    desc: 'US stocks drop -25% while USD/THB strengthens 8% against USD',
  },
];

const CAP_INDEX_SET = new Set(['VOO', 'SPY', 'IVV', 'SPLG', 'VTI', 'ITOT', 'SCHB']);

export const PortfolioXrayCard: React.FC<PortfolioXrayCardProps> = ({
  summary,
  holdings,
  currency,
  fxRate,
}) => {
  const [expanded, setExpanded] = useState(() =>
    readStoredBool(STORAGE_KEY_XRAY_EXPANDED, true)
  );
  const [stressId, setStressId] = useState<StressPresetId>('dip');

  useEffect(() => {
    writeStoredBool(STORAGE_KEY_XRAY_EXPANDED, expanded);
  }, [expanded]);

  const xray = summary?.xray;
  const activePreset = STRESS_PRESETS.find((p) => p.id === stressId) || STRESS_PRESETS[0];

  const stressStats = useMemo(() => {
    const safeFx = fxRate > 0 ? fxRate : 34.5;
    const cashUsd = Math.max(0, summary?.available_cash_usd ?? 0);
    let currStocksUsd = 0;
    let postStocksUsd = 0;
    let worstTicker = '';
    let worstDropThb = 0;

    for (const h of holdings) {
      const mv = h.market_value_usd || 0;
      currStocksUsd += mv;
      const rawBeta =
        h.quant?.beta ?? (CAP_INDEX_SET.has(h.ticker.toUpperCase()) ? 1.0 : 1.15);
      const beta = Math.min(2.2, Math.max(0.35, Number(rawBeta) || 1.0));
      const shockPct = Math.max(-0.85, activePreset.mktShock * beta);
      const postMv = mv * (1 + shockPct);
      postStocksUsd += postMv;

      const itemCurrThb = mv * safeFx;
      const itemPostThb = postMv * safeFx * (1 + activePreset.fxShock);
      const itemDrop = itemPostThb - itemCurrThb;
      if (itemDrop < worstDropThb) {
        worstDropThb = itemDrop;
        worstTicker = h.ticker;
      }
    }

    const currTotalUsd = currStocksUsd + cashUsd;
    const currTotalThb = currTotalUsd * safeFx;
    const postFx = safeFx * (1 + activePreset.fxShock);
    const postTotalThb = (postStocksUsd + cashUsd) * postFx;
    const deltaThb = postTotalThb - currTotalThb;
    const deltaPct = currTotalThb > 0 ? (deltaThb / currTotalThb) * 100 : 0;

    return {
      currTotalThb,
      postTotalThb,
      deltaThb,
      deltaPct,
      postFx,
      cashUsd,
      worstTicker,
      worstDropThb,
    };
  }, [holdings, summary?.available_cash_usd, fxRate, activePreset]);

  if (!summary || holdings.length === 0 || !xray) return null;

  const pillarEntries = Object.entries(xray.pillar_weights);
  const techPct = xray.lookthrough_tech_growth_pct;
  const hasOverlap =
    xray.cap_weighted_index_syms.length > 0 && xray.sp500_overlap_giants_held.length > 0;

  return (
    <div className="rounded-2xl border border-slate-800/90 bg-slate-900/70 p-4 sm:p-5 shadow-lg">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <button
          type="button"
          onClick={() => setExpanded((v) => !v)}
          aria-expanded={expanded}
          className="group flex items-center gap-2 text-left"
        >
          <ChevronDown
            className={`h-4 w-4 shrink-0 text-slate-400 transition-transform duration-200 group-hover:text-sky-400 ${
              expanded ? '' : '-rotate-90'
            }`}
          />
          <Layers className="h-4 w-4 shrink-0 text-sky-400" />
          <h2 className="text-sm sm:text-base font-bold text-white group-hover:text-sky-200 transition">
            Portfolio X-Ray &amp; Crash Stress Test
          </h2>
        </button>

        <span
          className={`rounded-full border px-2.5 py-0.5 font-mono text-[11px] font-bold ${
            techPct >= 65
              ? 'border-amber-500/35 bg-amber-500/15 text-amber-300'
              : 'border-emerald-500/35 bg-emerald-500/15 text-emerald-300'
          }`}
        >
          Look-Through Tech: ~{techPct.toFixed(0)}%
        </span>
      </div>

      {expanded && (
        <div className="mt-4 space-y-4 text-xs">
          {/* Part 1: Visual Sector / Pillar X-Ray */}
          <div className="space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-400">
              <span>What&apos;s actually inside your US stocks (% of equities)</span>
              <span className="font-mono">
                Direct Tech {xray.direct_tech_growth_weight_pct.toFixed(0)}%
                {xray.cap_weighted_index_weight_pct > 0 &&
                  ` + ~${(xray.cap_weighted_index_weight_pct * 0.32).toFixed(0)}% inside ${xray.cap_weighted_index_syms.join('/')}`}
              </span>
            </div>

            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              {pillarEntries.map(([pillar, weight]) => (
                <div
                  key={pillar}
                  className="rounded-xl border border-slate-800 bg-slate-950/70 px-3 py-2"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="truncate font-semibold text-slate-200">{pillar}</span>
                    <span className="font-mono font-bold text-sky-300 shrink-0">
                      {weight.toFixed(1)}%
                    </span>
                  </div>
                  <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-slate-800">
                    <div
                      className="h-full rounded-full bg-sky-400"
                      style={{ width: `${Math.min(100, Math.max(2, weight))}%` }}
                    />
                  </div>
                </div>
              ))}
            </div>

            {hasOverlap && (
              <div className="flex items-start gap-2 rounded-xl border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-[11px] text-amber-100">
                <AlertCircle className="h-3.5 w-3.5 text-amber-400 shrink-0 mt-0.5" />
                <span>
                  <strong className="text-amber-200">Duplicate Overlap Notice:</strong> You hold{' '}
                  <strong className="font-mono">{xray.cap_weighted_index_syms.join('/')}</strong>{' '}
                  plus{' '}
                  <strong className="font-mono">
                    {xray.sp500_overlap_giants_held.join(', ')}
                  </strong>{' '}
                  (which already make up the biggest chunk of{' '}
                  {xray.cap_weighted_index_syms[0]}). When diversifying next, non-Tech sectors
                  or Gold add smoother protection than more cap-weighted S&amp;P 500.
                </span>
              </div>
            )}

            {xray.missing_pillars.length > 0 && (
              <div className="text-[11px] text-slate-400">
                <span className="font-semibold text-slate-300">0% Exposure Sectors:</span>{' '}
                {xray.missing_pillars.slice(0, 4).join(' · ')}
              </div>
            )}
          </div>

          {/* Part 2: 1-Click Concrete Baht Crash Stress Test */}
          <div className="border-t border-slate-800 pt-3.5 space-y-2.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-1.5 font-bold text-slate-200">
                <ShieldAlert className="h-3.5 w-3.5 text-rose-400" />
                <span>If the Market Drops Tomorrow — Paper Impact Check</span>
              </div>
              <div className="flex flex-wrap gap-1">
                {STRESS_PRESETS.map((p) => (
                  <button
                    key={p.id}
                    type="button"
                    onClick={() => setStressId(p.id)}
                    className={`rounded-lg border px-2.5 py-1 text-[11px] font-bold transition ${
                      stressId === p.id
                        ? 'border-rose-500/50 bg-rose-500/15 text-rose-200'
                        : 'border-slate-800 bg-slate-950 text-slate-400 hover:text-slate-200'
                    }`}
                  >
                    {p.label}
                  </button>
                ))}
              </div>
            </div>

            <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-3 rounded-xl border border-slate-800 bg-slate-950/75 p-3">
              <div>
                <div className="text-[10px] font-bold uppercase text-slate-500">
                  Est. Paper Drawdown
                </div>
                <div className="mt-0.5 font-mono text-sm font-black text-rose-400">
                  {formatSignedThbMoney(stressStats.deltaThb, currency, fxRate)} (
                  {stressStats.deltaPct.toFixed(1)}%)
                </div>
                <div className="mt-0.5 text-[10px] text-slate-500">{activePreset.desc}</div>
              </div>

              <div>
                <div className="text-[10px] font-bold uppercase text-slate-500">
                  Portfolio Value After Drop
                </div>
                <div className="mt-0.5 font-mono text-sm font-bold text-white">
                  {formatThbMoney(stressStats.postTotalThb, currency, fxRate)}
                </div>
                <div className="mt-0.5 text-[10px] text-slate-400 font-mono">
                  FX @ ฿{stressStats.postFx.toFixed(2)}/$ · Spare cash{' '}
                  {formatMoney(stressStats.cashUsd, currency, fxRate)} cushions drop
                </div>
              </div>

              <div>
                <div className="text-[10px] font-bold uppercase text-slate-500">
                  Biggest Swing Driver
                </div>
                <div className="mt-0.5 font-mono text-sm font-bold text-amber-300">
                  {stressStats.worstTicker || '—'}{' '}
                  {stressStats.worstTicker && (
                    <span className="text-xs text-rose-300">
                      ({formatSignedThbMoney(stressStats.worstDropThb, currency, fxRate)})
                    </span>
                  )}
                </div>
                <div className="mt-0.5 text-[10px] text-emerald-300/85">
                  Your separate Emergency Cash bucket stays 100% untouched.
                </div>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
