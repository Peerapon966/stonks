import React, { useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  Calculator,
  CheckCircle2,
  Loader2,
  Plus,
  Scale,
  Sparkles,
} from 'lucide-react';
import {
  api,
  Currency,
  formatCompactThbMoney,
  formatSignedThbMoney,
  MoneyPlanDashboard,
  TaxWhatIfResult,
} from '../../api';

interface ThaiTaxPvdCardProps {
  data: MoneyPlanDashboard;
  currency: Currency;
  onLogTaxBuy?: (assetType: 'THAI_ESG' | 'RMF') => void;
}

export const ThaiTaxPvdCard: React.FC<ThaiTaxPvdCardProps> = ({
  data,
  currency,
  onLogTaxBuy,
}) => {
  const fxRate = data.fx.rate || 34.5;
  const { tax, profile } = data;
  const ytdLedger = tax.ytd_ledger;
  const currentRmfThb = ytdLedger?.rmf_bought_thb ?? profile.annual_rmf_thb;
  const currentEsgThb = ytdLedger?.thai_esg_bought_thb ?? profile.annual_thai_esg_thb;

  const [candPvdPct, setCandPvdPct] = useState<number>(() =>
    profile.pvd_employee_pct > 3 ? 3 : 15
  );
  const [candRmfThb, setCandRmfThb] = useState<number>(currentRmfThb);
  const [candThaiEsgThb, setCandThaiEsgThb] = useState<number>(currentEsgThb);
  const [simResult, setSimResult] = useState<TaxWhatIfResult | null>(null);
  const [isSimulating, setIsSimulating] = useState(false);
  const [simError, setSimError] = useState<string | null>(null);
  const simReqSeqRef = useRef(0);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  const runSimulation = async (overrides?: {
    pvdPct?: number;
    rmfThb?: number;
    esgThb?: number;
  }) => {
    const pvd = overrides?.pvdPct ?? candPvdPct;
    const rmf = overrides?.rmfThb ?? candRmfThb;
    const esg = overrides?.esgThb ?? candThaiEsgThb;
    const reqId = ++simReqSeqRef.current;

    setIsSimulating(true);
    setSimError(null);
    try {
      const res = await api.simulateTaxWhatIf({
        candidate_pvd_employee_pct: pvd,
        candidate_pvd_employer_pct: profile.pvd_employer_pct,
        candidate_annual_rmf_thb: rmf,
        candidate_annual_thai_esg_thb: esg,
      });
      if (!mountedRef.current || reqId !== simReqSeqRef.current) return;
      setSimResult(res);
    } catch (err) {
      if (!mountedRef.current || reqId !== simReqSeqRef.current) return;
      setSimError(err instanceof Error ? err.message : 'Simulation failed');
    } finally {
      if (mountedRef.current && reqId === simReqSeqRef.current) {
        setIsSimulating(false);
      }
    }
  };

  // Auto-run initial comparison whenever the user's saved profile or YTD tax ledger updates
  useEffect(() => {
    const defaultCand = profile.pvd_employee_pct > 3 ? 3 : 15;
    setCandPvdPct(defaultCand);
    setCandRmfThb(currentRmfThb);
    setCandThaiEsgThb(currentEsgThb);
    runSimulation({
      pvdPct: defaultCand,
      rmfThb: currentRmfThb,
      esgThb: currentEsgThb,
    });
  }, [
    profile.monthly_gross_salary_thb,
    profile.annual_bonus_thb,
    profile.pvd_employee_pct,
    profile.pvd_employer_pct,
    currentRmfThb,
    currentEsgThb,
    profile.other_tax_deductions_thb,
    profile.target_age,
    profile.current_age,
  ]);

  const retQuotaPct =
    tax.quotas.retirement_cap_thb > 0
      ? Math.min(100, (tax.quotas.retirement_used_thb / tax.quotas.retirement_cap_thb) * 100)
      : 0;
  const esgQuotaPct =
    tax.quotas.thai_esg_cap_thb > 0
      ? Math.min(100, (tax.quotas.thai_esg_used_thb / tax.quotas.thai_esg_cap_thb) * 100)
      : 0;

  return (
    <section className="rounded-2xl border border-slate-800/90 bg-slate-900/75 p-5 shadow-lg">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Calculator className="h-4 w-4 text-amber-400" />
          <h2 className="text-sm font-bold text-white">
            Thai Income Tax &amp; PVD / RMF / Thai ESG Optimizer
          </h2>
        </div>
        <span className="rounded-full border border-amber-500/35 bg-amber-500/15 px-2.5 py-0.5 font-mono text-[11px] font-bold text-amber-300">
          Current Marginal Band: {tax.marginal_tax_bracket_pct}%
        </span>
      </div>

      {/* Current Tax Snapshot Grid */}
      <div className="mt-4 grid grid-cols-2 gap-2.5 sm:grid-cols-4 text-xs">
        <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3">
          <div className="text-[10px] font-bold uppercase text-slate-500">Net Taxable Income</div>
          <div className="mt-1 font-mono text-sm font-bold text-white">
            ฿{tax.net_taxable_income_thb.toLocaleString(undefined, { maximumFractionDigits: 0 })}
          </div>
          <div className="mt-0.5 text-[10px] text-slate-400">
            Gross ฿{tax.annual_gross_thb.toLocaleString(undefined, { maximumFractionDigits: 0 })}/yr
          </div>
        </div>

        <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3">
          <div className="text-[10px] font-bold uppercase text-slate-500">Est. Annual Tax</div>
          <div className="mt-1 font-mono text-sm font-bold text-rose-300">
            ฿{tax.estimated_annual_tax_thb.toLocaleString(undefined, { maximumFractionDigits: 0 })}
          </div>
          <div className="mt-0.5 text-[10px] text-slate-400">
            Effective {tax.effective_tax_rate_pct}% · ฿
            {tax.estimated_monthly_tax_thb.toLocaleString(undefined, { maximumFractionDigits: 0 })}/mo
          </div>
        </div>

        <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3">
          <div className="text-[10px] font-bold uppercase text-slate-500">Next Tax Cliff</div>
          <div className="mt-1 font-mono text-sm font-bold text-amber-300">
            {tax.headroom_to_next_bracket_thb !== null
              ? `฿${tax.headroom_to_next_bracket_thb.toLocaleString(undefined, { maximumFractionDigits: 0 })}`
              : 'Top Band'}
          </div>
          <div className="mt-0.5 text-[10px] text-slate-400">
            {tax.next_bracket_threshold_thb !== null
              ? `headroom to ${tax.next_bracket_rate_pct}% (฿${(
                  tax.next_bracket_threshold_thb / 1000
                ).toFixed(0)}k)`
              : '35% ceiling'}
          </div>
        </div>

        <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3">
          <div className="text-[10px] font-bold uppercase text-slate-500">PVD + Free Match</div>
          <div className="mt-1 font-mono text-sm font-bold text-emerald-300">
            {tax.pvd.employee_pct}% + {tax.pvd.employer_pct}%
          </div>
          <div className="mt-0.5 text-[10px] text-slate-400">
            Employer adds ฿{tax.pvd.employer_annual_thb.toLocaleString(undefined, { maximumFractionDigits: 0 })}/yr
          </div>
        </div>
      </div>

      {/* Quota Bars (PVD+RMF vs Thai ESG) */}
      {ytdLedger && (
        <div className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-emerald-500/25 bg-emerald-500/10 px-3.5 py-2.5 text-xs">
          <div className="flex flex-wrap items-center gap-2 text-slate-200">
            <span className="font-bold text-emerald-300">
              {ytdLedger.tax_year} Logged Tax Buys:
            </span>
            <span className="font-mono">
              RMF ฿{ytdLedger.rmf_bought_thb.toLocaleString()} ({ytdLedger.rmf_tx_count})
            </span>
            <span className="text-slate-500">·</span>
            <span className="font-mono">
              Thai ESG ฿{ytdLedger.thai_esg_bought_thb.toLocaleString()} (
              {ytdLedger.thai_esg_tx_count})
            </span>
            <span className="text-slate-500">·</span>
            <span className="font-mono text-emerald-300 font-bold">
              Tax Saved (PVD+RMF+ESG): ฿
              {ytdLedger.annual_tax_saved_from_pvd_rmf_esg_thb.toLocaleString()}/yr
            </span>
          </div>
          {onLogTaxBuy && (
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                onClick={() => onLogTaxBuy('THAI_ESG')}
                className="inline-flex items-center gap-1 rounded-lg border border-emerald-500/40 bg-slate-950 px-2.5 py-1 text-[11px] font-bold text-emerald-300 hover:bg-emerald-500/20 transition"
              >
                <Plus className="h-3 w-3" />
                <span>Buy Thai ESG</span>
              </button>
              <button
                type="button"
                onClick={() => onLogTaxBuy('RMF')}
                className="inline-flex items-center gap-1 rounded-lg border border-violet-500/40 bg-slate-950 px-2.5 py-1 text-[11px] font-bold text-violet-300 hover:bg-violet-500/20 transition"
              >
                <Plus className="h-3 w-3" />
                <span>Buy RMF</span>
              </button>
            </div>
          )}
        </div>
      )}

      <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2 text-xs">
        <div className="rounded-xl border border-slate-800/80 bg-slate-950/50 p-3">
          <div className="flex justify-between">
            <span className="font-semibold text-slate-300">PVD + RMF Combined Cap</span>
            <span className="font-mono text-slate-400">
              ฿{tax.quotas.retirement_used_thb.toLocaleString(undefined, { maximumFractionDigits: 0 })} / ฿
              {tax.quotas.retirement_cap_thb.toLocaleString(undefined, { maximumFractionDigits: 0 })}
            </span>
          </div>
          <div className="mt-1.5 h-1.5 w-full rounded-full bg-slate-800 overflow-hidden">
            <div className="h-full bg-violet-400 rounded-full" style={{ width: `${retQuotaPct}%` }} />
          </div>
        </div>

        <div className="rounded-xl border border-slate-800/80 bg-slate-950/50 p-3">
          <div className="flex justify-between">
            <span className="font-semibold text-slate-300">Thai ESG Separate Cap (30% / ฿300k)</span>
            <span className="font-mono text-slate-400">
              ฿{tax.quotas.thai_esg_used_thb.toLocaleString(undefined, { maximumFractionDigits: 0 })} / ฿
              {tax.quotas.thai_esg_cap_thb.toLocaleString(undefined, { maximumFractionDigits: 0 })}
            </span>
          </div>
          <div className="mt-1.5 h-1.5 w-full rounded-full bg-slate-800 overflow-hidden">
            <div className="h-full bg-emerald-400 rounded-full" style={{ width: `${esgQuotaPct}%` }} />
          </div>
        </div>
      </div>

      {/* Interactive What-If PVD & Tax vs. Compounding Comparator */}
      <div className="mt-4 rounded-xl border border-slate-800 bg-slate-950/80 p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2 text-xs font-bold text-white">
            <Scale className="h-4 w-4 text-sky-400" />
            <span>What-If PVD &amp; Deduction vs. Age-{profile.target_age} Growth Comparator</span>
          </div>

          <div className="flex flex-wrap gap-1.5">
            <button
              type="button"
              onClick={() => {
                setCandPvdPct(3);
                setCandThaiEsgThb(0);
                runSimulation({ pvdPct: 3, esgThb: 0 });
              }}
              className="rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1 text-[11px] font-bold text-slate-200 hover:border-sky-500/50 hover:text-sky-300 transition"
            >
              Test 3% PVD + US Stocks
            </button>
            <button
              type="button"
              onClick={() => {
                const shield = simResult?.comparison.thai_esg_to_stay_below_cliff_thb || 50000;
                setCandPvdPct(3);
                setCandThaiEsgThb(Math.round(shield));
                runSimulation({ pvdPct: 3, esgThb: Math.round(shield) });
              }}
              className="rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1 text-[11px] font-bold text-slate-200 hover:border-emerald-500/50 hover:text-emerald-300 transition"
            >
              Test 3% PVD + Thai ESG Cliff Shield
            </button>
          </div>
        </div>

        {/* Inputs Row (No CAGR guesswork — uses internal 6%/yr PVD/ESG vs 10%/yr US baselines) */}
        <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-3 text-xs">
          <label className="block">
            <span className="text-[11px] text-slate-400">Test Candidate PVD %</span>
            <input
              type="number"
              min={0}
              max={15}
              step="any"
              value={candPvdPct}
              onChange={(e) => setCandPvdPct(Number(e.target.value))}
              className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 font-mono text-white focus:border-sky-500 focus:outline-none"
            />
          </label>
          <label className="block">
            <span className="text-[11px] text-slate-400">What-If RMF Buy (฿/yr)</span>
            <input
              type="number"
              min={0}
              step="any"
              value={candRmfThb}
              onChange={(e) => setCandRmfThb(Number(e.target.value))}
              className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 font-mono text-white focus:border-sky-500 focus:outline-none"
            />
          </label>
          <label className="block">
            <span className="text-[11px] text-slate-400">What-If Thai ESG Buy (฿/yr)</span>
            <input
              type="number"
              min={0}
              step="any"
              value={candThaiEsgThb}
              onChange={(e) => setCandThaiEsgThb(Number(e.target.value))}
              className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 font-mono text-white focus:border-sky-500 focus:outline-none"
            />
          </label>
        </div>

        <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
          <span className="text-[11px] text-slate-500 font-mono">
            Model baselines: PVD/RMF/ESG 6%/yr vs. Liquid US Stocks 10%/yr
          </span>
          <button
            type="button"
            onClick={() => runSimulation()}
            disabled={isSimulating}
            className="inline-flex items-center gap-1.5 rounded-xl bg-sky-500 px-3.5 py-1.5 text-xs font-bold text-slate-950 hover:bg-sky-400 disabled:opacity-50 transition"
          >
            {isSimulating ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Sparkles className="h-3.5 w-3.5" />
            )}
            <span>Compare vs. Current ({profile.pvd_employee_pct}% PVD)</span>
          </button>
        </div>

        {simError && <p className="mt-2 text-xs text-rose-400">{simError}</p>}

        {/* Comparison Output */}
        {simResult && (
          <div className="mt-4 space-y-3 border-t border-slate-800 pt-3.5">
            {simResult.comparison.crossed_higher_bracket && (
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-amber-500/35 bg-amber-500/10 px-3 py-2 text-xs text-amber-200">
                <div className="flex items-center gap-2">
                  <AlertTriangle className="h-4 w-4 text-amber-400 shrink-0" />
                  <span>
                    Marginal tax band rises{' '}
                    <strong>
                      {simResult.comparison.baseline_marginal_pct}% →{' '}
                      {simResult.comparison.candidate_marginal_pct}%
                    </strong>
                    . Buying{' '}
                    <strong>
                      ฿
                      {simResult.comparison.thai_esg_to_stay_below_cliff_thb.toLocaleString(
                        undefined,
                        { maximumFractionDigits: 0 }
                      )}
                    </strong>{' '}
                    of Thai ESG would keep you below that cliff.
                  </span>
                </div>
              </div>
            )}

            <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-3 text-xs">
              <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-3">
                <div className="text-[10px] font-bold uppercase text-slate-400">
                  Annual Tax Change
                </div>
                <div
                  className={`mt-1 font-mono text-sm font-bold ${
                    simResult.comparison.annual_tax_delta_thb > 0
                      ? 'text-rose-300'
                      : 'text-emerald-300'
                  }`}
                >
                  {simResult.comparison.annual_tax_delta_thb >= 0 ? '+' : ''}฿
                  {simResult.comparison.annual_tax_delta_thb.toLocaleString(undefined, {
                    maximumFractionDigits: 0,
                  })}
                  /yr
                </div>
                <div className="mt-0.5 text-[10px] text-slate-400">
                  Band: {simResult.comparison.baseline_marginal_pct}% →{' '}
                  {simResult.comparison.candidate_marginal_pct}%
                </div>
              </div>

              <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-3">
                <div className="text-[10px] font-bold uppercase text-slate-400">
                  Liquid Cash Freed / Absorbed
                </div>
                <div
                  className={`mt-1 font-mono text-sm font-bold ${
                    simResult.comparison.monthly_liquid_cash_delta_thb >= 0
                      ? 'text-sky-300'
                      : 'text-amber-300'
                  }`}
                >
                  {formatSignedThbMoney(
                    simResult.comparison.monthly_liquid_cash_delta_thb,
                    currency,
                    fxRate
                  )}
                  /mo
                </div>
                <div className="mt-0.5 text-[10px] text-slate-400">
                  After tax &amp; deduction adjustments
                </div>
              </div>

              <div
                className={`rounded-lg border p-3 ${
                  simResult.comparison.net_wealth_delta_at_target_thb >= 0
                    ? 'border-emerald-500/35 bg-emerald-500/10'
                    : 'border-rose-500/35 bg-rose-500/10'
                }`}
              >
                <div className="flex items-center justify-between text-[10px] font-bold uppercase text-slate-300">
                  <span>Age {profile.target_age} Net Wealth Delta</span>
                  <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" />
                </div>
                <div
                  className={`mt-1 font-mono text-sm font-black ${
                    simResult.comparison.net_wealth_delta_at_target_thb >= 0
                      ? 'text-emerald-300'
                      : 'text-rose-300'
                  }`}
                >
                  {simResult.comparison.net_wealth_delta_at_target_thb >= 0 ? '+' : ''}
                  {formatCompactThbMoney(
                    simResult.comparison.net_wealth_delta_at_target_thb,
                    currency,
                    fxRate
                  )}
                </div>
                <div className="mt-0.5 text-[10px] text-slate-300">
                  {simResult.comparison.breakeven_years !== null
                    ? `Higher return overtakes upfront tax in ~${simResult.comparison.breakeven_years} yrs`
                    : `Over ${simResult.years_to_target} yrs (${simResult.pvd_return_pct}% vs ${simResult.redirect_return_pct}%)`}
                </div>
              </div>
            </div>
          </div>
        )}
      </div>
    </section>
  );
};
