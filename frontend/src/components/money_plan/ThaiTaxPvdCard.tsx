import { useEffect, useRef, useState } from 'preact/hooks';
import { Calculator, CheckCircle2, Loader2, Plus, Scale, Sparkles } from '../icons';
import {
  api, Currency, DEFAULT_FX_RATE, formatCompactThbMoney, formatNativeCurrency,
  formatSignedThbMoney, MoneyPlanDashboard, TaxWhatIfResult,
} from '../../api';
import { AlertBanner, StatTile } from '../ui';

const thb = (v: number) => formatNativeCurrency(v, 'THB');

export const ThaiTaxPvdCard = ({ data, currency, onLogTaxBuy }: {
  data: MoneyPlanDashboard; currency: Currency; onLogTaxBuy?: (assetType: 'THAI_ESG' | 'RMF') => void;
}) => {
  const fxRate = data.fx.rate || DEFAULT_FX_RATE;
  const { tax, profile } = data;
  const ytd = tax.ytd_ledger;
  const curRmf = ytd?.rmf_bought_thb ?? profile.annual_rmf_thb;
  const curEsg = ytd?.thai_esg_bought_thb ?? profile.annual_thai_esg_thb;

  const [candPvd, setCandPvd] = useState(() => (profile.pvd_employee_pct > 3 ? 3 : 15));
  const [candRmf, setCandRmf] = useState(curRmf);
  const [candEsg, setCandEsg] = useState(curEsg);
  const [simResult, setSimResult] = useState<TaxWhatIfResult | null>(null);
  const [isSim, setIsSim] = useState(false);
  const [simErr, setSimErr] = useState<string | null>(null);
  const seqRef = useRef(0);
  const mountedRef = useRef(true);

  useEffect(() => { mountedRef.current = true; return () => { mountedRef.current = false; }; }, []);

  const runSim = async (ov?: { pvd?: number; rmf?: number; esg?: number }) => {
    const id = ++seqRef.current;
    setIsSim(true); setSimErr(null);
    try {
      const res = await api.simulateTaxWhatIf({
        candidate_pvd_employee_pct: ov?.pvd ?? candPvd, candidate_pvd_employer_pct: profile.pvd_employer_pct,
        candidate_annual_rmf_thb: ov?.rmf ?? candRmf, candidate_annual_thai_esg_thb: ov?.esg ?? candEsg,
      });
      if (mountedRef.current && id === seqRef.current) setSimResult(res);
    } catch (err) {
      if (mountedRef.current && id === seqRef.current) setSimErr(err instanceof Error ? err.message : 'Simulation failed');
    } finally { if (mountedRef.current && id === seqRef.current) setIsSim(false); }
  };

  useEffect(() => {
    const def = profile.pvd_employee_pct > 3 ? 3 : 15;
    setCandPvd(def); setCandRmf(curRmf); setCandEsg(curEsg);
    runSim({ pvd: def, rmf: curRmf, esg: curEsg });
  }, [profile.monthly_gross_salary_thb, profile.annual_bonus_thb, profile.pvd_employee_pct, profile.pvd_employer_pct, curRmf, curEsg, profile.other_tax_deductions_thb, profile.target_age, profile.current_age]);

  const quotas = [
    { label: 'PVD + RMF Combined Cap', used: tax.quotas.retirement_used_thb, cap: tax.quotas.retirement_cap_thb, bar: 'bg-violet-400' },
    { label: 'Thai ESG Separate Cap (30% / ฿300k)', used: tax.quotas.thai_esg_used_thb, cap: tax.quotas.thai_esg_cap_thb, bar: 'bg-emerald-400' },
  ];
  const inputs = [
    { label: 'Test Candidate PVD %', value: candPvd, onChange: setCandPvd, max: 15 },
    { label: 'What-If RMF Buy (฿/yr)', value: candRmf, onChange: setCandRmf },
    { label: 'What-If Thai ESG Buy (฿/yr)', value: candEsg, onChange: setCandEsg },
  ];

  return (
    <section className="card p-5">
      <div className="row-bw">
        <div className="row"><Calculator className="h-4 w-4 text-amber-400" /><h2 className="text-sm font-bold text-white">Thai Income Tax &amp; PVD / RMF / Thai ESG Optimizer</h2></div>
        <span className="rounded-full border border-amber-500/35 bg-amber-500/15 px-2.5 py-0.5 font-mono t11 font-bold text-amber-300">Current Marginal Band: {tax.marginal_tax_bracket_pct}%</span>
      </div>

      <div className="mt-4 grid grid-cols-2 gap-2.5 sm:grid-cols-4 text-xs">
        <StatTile label="Net Taxable Income" value={thb(tax.net_taxable_income_thb)} sub={`Gross ${thb(tax.annual_gross_thb)}/yr`} />
        <StatTile label="Est. Annual Tax" value={thb(tax.estimated_annual_tax_thb)} valueClass="text-rose-300" sub={`Effective ${tax.effective_tax_rate_pct}% · ${thb(tax.estimated_monthly_tax_thb)}/mo`} />
        <StatTile label="Next Tax Cliff" value={tax.headroom_to_next_bracket_thb !== null ? thb(tax.headroom_to_next_bracket_thb) : 'Top Band'} valueClass="text-amber-300" sub={tax.next_bracket_threshold_thb !== null ? `headroom to ${tax.next_bracket_rate_pct}% (฿${(tax.next_bracket_threshold_thb / 1000).toFixed(0)}k)` : '35% ceiling'} />
        <StatTile label="PVD + Free Match" value={`${tax.pvd.employee_pct}% + ${tax.pvd.employer_pct}%`} valueClass="text-emerald-300" sub={`Employer adds ${thb(tax.pvd.employer_annual_thb)}/yr`} />
      </div>

      {ytd && (
        <div className="mt-3 row-bw rounded-xl border border-emerald-500/25 bg-emerald-500/10 px-3.5 py-2.5 text-xs">
          <div className="row-w text-slate-200">
            <span className="font-bold text-emerald-300">{ytd.tax_year} Logged Tax Buys:</span>
            <span className="font-mono">RMF {thb(ytd.rmf_bought_thb)} ({ytd.rmf_tx_count})</span>
            <span className="text-slate-500">·</span>
            <span className="font-mono">Thai ESG {thb(ytd.thai_esg_bought_thb)} ({ytd.thai_esg_tx_count})</span>
            <span className="text-slate-500">·</span>
            <span className="font-mono text-emerald-300 font-bold">Tax Saved (PVD+RMF+ESG): {thb(ytd.annual_tax_saved_from_pvd_rmf_esg_thb)}/yr</span>
          </div>
          {onLogTaxBuy && (
            <div className="row-sm">
              {([{ id: 'THAI_ESG', label: 'Buy Thai ESG', cls: 'border-emerald-500/40 text-emerald-300 hover:bg-emerald-500/20' }, { id: 'RMF', label: 'Buy RMF', cls: 'border-violet-500/40 text-violet-300 hover:bg-violet-500/20' }] as const).map((b) => (
                <button key={b.id} type="button" onClick={() => onLogTaxBuy(b.id)} className={`iflex-sm rounded-lg border bg-slate-950 px-2.5 py-1 t11 font-bold transition ${b.cls}`}>
                  <Plus className="h-3 w-3" /><span>{b.label}</span>
                </button>
              ))}
            </div>
          )}
        </div>
      )}

      <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2 text-xs">
        {quotas.map((q) => (
          <div key={q.label} className="subcard p-3">
            <div className="flex justify-between"><span className="font-semibold text-slate-300">{q.label}</span><span className="font-mono text-slate-400">{thb(q.used)} / {thb(q.cap)}</span></div>
            <div className="mt-1.5 h-1.5 w-full rounded-full bg-slate-800 overflow-hidden"><div className={`h-full rounded-full ${q.bar}`} style={{ width: `${q.cap > 0 ? Math.min(100, (q.used / q.cap) * 100) : 0}%` }} /></div>
          </div>
        ))}
      </div>

      <div className="mt-4 box bg-slate-950/80 p-4">
        <div className="row-bw">
          <div className="row text-xs font-bold text-white"><Scale className="h-4 w-4 text-sky-400" /><span>What-If PVD &amp; Deduction vs. Age-{profile.target_age} Growth Comparator</span></div>
          <div className="flex flex-wrap gap-1.5">
            <button type="button" onClick={() => { setCandPvd(3); setCandEsg(0); runSim({ pvd: 3, esg: 0 }); }} className="btn-dark px-2.5 py-1 t11 font-bold text-slate-200 hover:border-sky-500/50 hover:text-sky-300 transition">Test 3% PVD + US Stocks</button>
            <button type="button" onClick={() => { const s = Math.round(simResult?.comparison.thai_esg_to_stay_below_cliff_thb || 50000); setCandPvd(3); setCandEsg(s); runSim({ pvd: 3, esg: s }); }} className="btn-dark px-2.5 py-1 t11 font-bold text-slate-200 hover:border-emerald-500/50 hover:text-emerald-300 transition">Test 3% PVD + Thai ESG Cliff Shield</button>
          </div>
        </div>
        <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-3 text-xs">
          {inputs.map((inp) => (
            <label key={inp.label} className="block">
              <span className="t11 text-slate-400">{inp.label}</span>
              <input type="number" min={0} max={inp.max} step="any" value={inp.value} onInput={(e) => inp.onChange(Number(e.currentTarget.value))} className="mt-1 w-full btn-dark px-2.5 py-1.5 font-mono text-white focus:border-sky-500 focus:outline-none" />
            </label>
          ))}
        </div>
        <div className="mt-3 row-bw">
          <span className="t11 text-slate-500 font-mono">Model baselines: PVD/RMF/ESG 6%/yr vs. Liquid US Stocks 10%/yr</span>
          <button type="button" onClick={() => runSim()} disabled={isSim} className="iflex rounded-xl bg-sky-500 px-3.5 py-1.5 text-xs font-bold text-slate-950 hover:bg-sky-400 disabled:opacity-50 transition">
            {isSim ? <Loader2 className="ico-sm animate-spin" /> : <Sparkles className="ico-sm" />}<span>Compare vs. Current ({profile.pvd_employee_pct}% PVD)</span>
          </button>
        </div>
        {simErr && <p className="mt-2 text-xs text-rose-400">{simErr}</p>}

        {simResult && (
          <div className="mt-4 space-y-3 border-t border-slate-800 pt-3.5">
            {simResult.comparison.crossed_higher_bracket && (
              <AlertBanner tone="amber">
                Marginal tax band rises <strong>{simResult.comparison.baseline_marginal_pct}% → {simResult.comparison.candidate_marginal_pct}%</strong>. Buying <strong>{thb(simResult.comparison.thai_esg_to_stay_below_cliff_thb)}</strong> of Thai ESG would keep you below that cliff.
              </AlertBanner>
            )}
            <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-3 text-xs">
              <StatTile label="Annual Tax Change" value={`${simResult.comparison.annual_tax_delta_thb >= 0 ? '+' : ''}${thb(simResult.comparison.annual_tax_delta_thb)}/yr`} valueClass={simResult.comparison.annual_tax_delta_thb > 0 ? 'text-rose-300' : 'text-emerald-300'} sub={`Band: ${simResult.comparison.baseline_marginal_pct}% → ${simResult.comparison.candidate_marginal_pct}%`} className="box-sm bg-slate-900/75 p-3" />
              <StatTile label="Liquid Cash Freed / Absorbed" value={`${formatSignedThbMoney(simResult.comparison.monthly_liquid_cash_delta_thb, currency, fxRate)}/mo`} valueClass={simResult.comparison.monthly_liquid_cash_delta_thb >= 0 ? 'text-sky-300' : 'text-amber-300'} sub="After tax & deduction adjustments" className="box-sm bg-slate-900/75 p-3" />
              <StatTile
                label={<span className="flex items-center justify-between text-slate-300"><span>Age {profile.target_age} Net Wealth Delta</span><CheckCircle2 className="ico-sm text-emerald-400" /></span>}
                value={`${simResult.comparison.net_wealth_delta_at_target_thb >= 0 ? '+' : ''}${formatCompactThbMoney(simResult.comparison.net_wealth_delta_at_target_thb, currency, fxRate)}`}
                valueClass={`font-black ${simResult.comparison.net_wealth_delta_at_target_thb >= 0 ? 'text-emerald-300' : 'text-rose-300'}`}
                sub={simResult.comparison.breakeven_years !== null ? `Higher return overtakes upfront tax in ~${simResult.comparison.breakeven_years} yrs` : `Over ${simResult.years_to_target} yrs (${simResult.pvd_return_pct}% vs ${simResult.redirect_return_pct}%)`}
                className={`rounded-lg border p-3 ${simResult.comparison.net_wealth_delta_at_target_thb >= 0 ? 'border-emerald-500/35 bg-emerald-500/10' : 'border-rose-500/35 bg-rose-500/10'}`}
              />
            </div>
          </div>
        )}
      </div>
    </section>
  );
};
