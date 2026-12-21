import React, { useEffect, useRef, useState } from 'react';
import { ChevronDown, Info, Save, SlidersHorizontal, X } from 'lucide-react';
import { BucketConfigEntry, MoneyPlanProfile, SwingHorizon, WealthBucketId } from '../../api';

interface MoneyPlanSetupDrawerProps {
  open: boolean;
  profile: MoneyPlanProfile;
  isSaving: boolean;
  onClose: () => void;
  onSaveProfile: (payload: Partial<MoneyPlanProfile>) => Promise<unknown>;
}

const BUCKET_ROWS: Array<{
  id: WealthBucketId;
  label: string;
  baselinePct: number;
  hint: string;
}> = [
  {
    id: 'us_portfolio',
    label: 'US Portfolio',
    baselinePct: 10,
    hint: 'Monthly cash sent to US stocks/ETFs',
  },
  {
    id: 'gold_crypto',
    label: 'Gold & Crypto / Alternatives',
    baselinePct: 8,
    hint: 'Monthly gold or crypto accumulation',
  },
  {
    id: 'thai_retirement',
    label: 'Extra RMF / Thai ESG',
    baselinePct: 6,
    hint: 'Optional monthly DCA on top of payroll PVD',
  },
  {
    id: 'cash_emergency',
    label: 'Cash & Emergency Shield',
    baselinePct: 2,
    hint: 'Monthly cash top-up (set 0 once 6-mo full)',
  },
];

export const MoneyPlanSetupDrawer: React.FC<MoneyPlanSetupDrawerProps> = ({
  open,
  profile,
  isSaving,
  onClose,
  onSaveProfile,
}) => {
  const [currentAge, setCurrentAge] = useState(profile.current_age);
  const [targetAge, setTargetAge] = useState(profile.target_age);
  const [targetNetWorth, setTargetNetWorth] = useState(profile.target_net_worth_thb);
  const [emergencyMonths, setEmergencyMonths] = useState(profile.emergency_target_months);
  const [grossSalary, setGrossSalary] = useState(profile.monthly_gross_salary_thb);
  const [annualBonus, setAnnualBonus] = useState(profile.annual_bonus_thb);
  const [livingBurn, setLivingBurn] = useState(profile.monthly_living_burn_thb);
  const [pvdEmpPct, setPvdEmpPct] = useState(profile.pvd_employee_pct);
  const [pvdErPct, setPvdErPct] = useState(profile.pvd_employer_pct);
  const [otherDeductions, setOtherDeductions] = useState(profile.other_tax_deductions_thb);
  const [tradingSleevePct, setTradingSleevePct] = useState(profile.trading_sleeve_pct ?? 25);
  const [maxSingleSwingPct, setMaxSingleSwingPct] = useState(profile.max_single_swing_pct ?? 10);
  const [swingHorizon, setSwingHorizon] = useState<SwingHorizon>(profile.swing_horizon ?? '1-4w');
  const [targetDryPowderPct, setTargetDryPowderPct] = useState(profile.target_dry_powder_pct ?? 10);
  const [buckets, setBuckets] = useState<Record<WealthBucketId, BucketConfigEntry>>(
    profile.bucket_config
  );
  const [error, setError] = useState<string | null>(null);
  const prevOpenRef = useRef(false);

  useEffect(() => {
    const justOpened = open && !prevOpenRef.current;
    prevOpenRef.current = open;
    if (!justOpened) return;
    setCurrentAge(profile.current_age);
    setTargetAge(profile.target_age);
    setTargetNetWorth(profile.target_net_worth_thb);
    setEmergencyMonths(profile.emergency_target_months);
    setGrossSalary(profile.monthly_gross_salary_thb);
    setAnnualBonus(profile.annual_bonus_thb);
    setLivingBurn(profile.monthly_living_burn_thb);
    setPvdEmpPct(profile.pvd_employee_pct);
    setPvdErPct(profile.pvd_employer_pct);
    setOtherDeductions(profile.other_tax_deductions_thb);
    setTradingSleevePct(profile.trading_sleeve_pct ?? 25);
    setMaxSingleSwingPct(profile.max_single_swing_pct ?? 10);
    setSwingHorizon(profile.swing_horizon ?? '1-4w');
    setTargetDryPowderPct(profile.target_dry_powder_pct ?? 10);
    setBuckets(JSON.parse(JSON.stringify(profile.bucket_config)));
    setError(null);
  }, [open, profile]);

  if (!open) return null;

  const updateBucketDca = (id: WealthBucketId, monthlyDcaThb: number) => {
    setBuckets((prev) => ({
      ...prev,
      [id]: {
        ...prev[id],
        monthly_dca_thb: Math.max(0, monthlyDcaThb),
      },
    }));
  };

  const totalMonthlyDca = BUCKET_ROWS.reduce(
    (sum, r) => sum + (buckets[r.id]?.monthly_dca_thb ?? 0),
    0
  );

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (targetAge <= currentAge) {
      setError('Target age must be greater than current age.');
      return;
    }
    setError(null);
    try {
      await onSaveProfile({
        current_age: currentAge,
        target_age: targetAge,
        target_net_worth_thb: targetNetWorth,
        emergency_target_months: emergencyMonths,
        monthly_gross_salary_thb: grossSalary,
        annual_bonus_thb: annualBonus,
        monthly_living_burn_thb: livingBurn,
        pvd_employee_pct: pvdEmpPct,
        pvd_employer_pct: pvdErPct,
        other_tax_deductions_thb: otherDeductions,
        trading_sleeve_pct: tradingSleevePct,
        max_single_swing_pct: maxSingleSwingPct,
        swing_horizon: swingHorizon,
        target_dry_powder_pct: targetDryPowderPct,
        bucket_config: buckets,
        setup_completed: true,
      });
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to save Money Plan');
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/80 p-4 backdrop-blur-sm">
      <div className="w-full max-w-2xl rounded-2xl border border-slate-800 bg-slate-900 shadow-2xl overflow-hidden">
        <div className="flex items-center justify-between border-b border-slate-800 px-5 py-4">
          <div className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-xl bg-sky-500/15 text-sky-400">
              <SlidersHorizontal className="h-4 w-4" />
            </div>
            <div>
              <h2 className="text-base font-bold text-white">Edit My Money Plan</h2>
              <p className="text-xs text-slate-400">
                Enter only your real-life numbers in THB (฿) — no growth % guesswork required
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-800 hover:text-white"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="max-h-[78vh] overflow-y-auto p-5 space-y-5 text-xs">
          {/* Section 1: Goal & Safety Net */}
          <div>
            <h3 className="font-bold uppercase tracking-wider text-emerald-400 text-[11px]">
              1. My Goal &amp; Emergency Safety Net
            </h3>
            <div className="mt-2.5 grid grid-cols-2 gap-3 sm:grid-cols-4">
              <label className="block">
                <span className="text-slate-400">Current Age</span>
                <input
                  type="number"
                  min={15}
                  max={95}
                  value={currentAge}
                  onChange={(e) => setCurrentAge(Number(e.target.value))}
                  className="mt-1 h-9 w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 font-mono text-white"
                />
              </label>
              <label className="block">
                <span className="text-slate-400">Target Age</span>
                <input
                  type="number"
                  min={16}
                  max={100}
                  value={targetAge}
                  onChange={(e) => setTargetAge(Number(e.target.value))}
                  className="mt-1 h-9 w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 font-mono text-white"
                />
              </label>
              <label className="block">
                <span className="text-slate-400">Goal Net Worth (฿)</span>
                <input
                  type="number"
                  min={1}
                  step="any"
                  value={targetNetWorth}
                  onChange={(e) => setTargetNetWorth(Number(e.target.value))}
                  className="mt-1 h-9 w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 font-mono text-white"
                />
              </label>
              <label className="block">
                <span className="text-slate-400">Safety Cushion (mo)</span>
                <input
                  type="number"
                  min={1}
                  max={36}
                  step="any"
                  value={emergencyMonths}
                  onChange={(e) => setEmergencyMonths(Number(e.target.value))}
                  className="mt-1 h-9 w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 font-mono text-white"
                />
              </label>
            </div>
          </div>

          {/* Section 2: Income, Living Cost & Payroll PVD */}
          <div className="border-t border-slate-800 pt-4">
            <h3 className="font-bold uppercase tracking-wider text-amber-400 text-[11px]">
              2. My Income, Living Cost &amp; Payroll PVD
            </h3>
            <div className="mt-2.5 grid grid-cols-2 gap-3 sm:grid-cols-3">
              <label className="block">
                <span className="text-slate-400">Monthly Gross Salary (฿)</span>
                <input
                  type="number"
                  min={0}
                  step="any"
                  value={grossSalary}
                  onChange={(e) => setGrossSalary(Number(e.target.value))}
                  className="mt-1 h-9 w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 font-mono text-white"
                />
              </label>
              <label className="block">
                <span className="text-slate-400">Annual Bonus (฿)</span>
                <input
                  type="number"
                  min={0}
                  step="any"
                  value={annualBonus}
                  onChange={(e) => setAnnualBonus(Number(e.target.value))}
                  className="mt-1 h-9 w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 font-mono text-white"
                />
              </label>
              <label className="block">
                <span className="text-slate-400">Monthly Living Cost (฿)</span>
                <input
                  type="number"
                  min={0}
                  step="any"
                  value={livingBurn}
                  onChange={(e) => setLivingBurn(Number(e.target.value))}
                  className="mt-1 h-9 w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 font-mono text-white"
                />
              </label>
              <label className="block">
                <span className="text-slate-400">My PVD % (0–15%)</span>
                <input
                  type="number"
                  min={0}
                  max={15}
                  step="any"
                  value={pvdEmpPct}
                  onChange={(e) => setPvdEmpPct(Number(e.target.value))}
                  className="mt-1 h-9 w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 font-mono text-white"
                />
              </label>
              <label className="block">
                <span className="text-slate-400">Company PVD Match %</span>
                <input
                  type="number"
                  min={0}
                  max={15}
                  step="any"
                  value={pvdErPct}
                  onChange={(e) => setPvdErPct(Number(e.target.value))}
                  className="mt-1 h-9 w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 font-mono text-white"
                />
              </label>
              <label className="block">
                <span className="text-slate-400">Other Tax Deductions (฿/yr)</span>
                <input
                  type="number"
                  min={0}
                  step="any"
                  value={otherDeductions}
                  onChange={(e) => setOtherDeductions(Number(e.target.value))}
                  className="mt-1 h-9 w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 font-mono text-white"
                />
              </label>
            </div>
            <div className="mt-2.5 flex items-start gap-2 rounded-xl border border-slate-800 bg-slate-950/70 px-3 py-2 text-[11px] text-slate-400">
              <Info className="h-3.5 w-3.5 text-emerald-400 shrink-0 mt-0.5" />
              <span>
                <strong className="text-slate-200">RMF &amp; Thai ESG tax deductions are automatic:</strong>{' '}
                just log your RMF or Thai ESG purchases as transactions in your Wealth Buckets and this year&apos;s tax savings calculate automatically.
              </span>
            </div>
          </div>

          {/* Section 3: Monthly Planned Investment Split */}
          <div className="border-t border-slate-800 pt-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="font-bold uppercase tracking-wider text-sky-400 text-[11px]">
                3. Monthly Planned Investment Split (DCA)
              </h3>
              <span className="font-mono text-[11px] font-bold text-emerald-400">
                Total Planned: ฿{totalMonthlyDca.toLocaleString()}/mo
              </span>
            </div>
            <p className="mt-0.5 text-[11px] text-slate-400">
              Projection curve uses internal historical baselines (US 10%/yr · Gold/Crypto 8%/yr · PVD/RMF/ESG 6%/yr · Cash 2%/yr · Salary +5%/yr · Inflation 2.5%/yr) and compares them against your actual logged results.
            </p>
            <div className="mt-2.5 grid grid-cols-1 gap-2.5 sm:grid-cols-2">
              {BUCKET_ROWS.map((row) => (
                <label
                  key={row.id}
                  className="block rounded-xl border border-slate-800 bg-slate-950/60 p-3"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-bold text-slate-200">{row.label}</span>
                    <span className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] text-slate-400">
                      {row.baselinePct}%/yr baseline
                    </span>
                  </div>
                  <div className="mt-0.5 text-[10px] text-slate-500">{row.hint}</div>
                  <div className="relative mt-1.5">
                    <span className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 font-mono text-slate-500">
                      ฿
                    </span>
                    <input
                      type="number"
                      min={0}
                      step="any"
                      value={buckets[row.id]?.monthly_dca_thb ?? 0}
                      onChange={(e) => updateBucketDca(row.id, Number(e.target.value))}
                      className="h-9 w-full rounded-lg border border-slate-700 bg-slate-900 pl-6 pr-10 font-mono text-white focus:border-emerald-500 focus:outline-none"
                    />
                    <span className="pointer-events-none absolute right-2.5 top-1/2 -translate-y-1/2 text-[10px] text-slate-500">
                      /mo
                    </span>
                  </div>
                </label>
              ))}
            </div>
          </div>

          {/* Section 4: Short-Term Trading & Cash Rules (Plain English) */}
          <div className="border-t border-slate-800 pt-4">
            <h3 className="font-bold uppercase tracking-wider text-violet-400 text-[11px]">
              4. Short-Term Trading &amp; Dip-Buying Cash Rules
            </h3>
            <p className="mt-0.5 text-[11px] text-slate-400">
              Tells your daily LINE assistant how much of your US stock money you&apos;re willing to use for quick profit trades vs. keeping spare cash ready for dips.
            </p>
            <div className="mt-2.5 grid grid-cols-2 gap-3 sm:grid-cols-4 items-end">
              <label className="block">
                <span className="block truncate text-slate-400" title="Max % of US portfolio used for short-term trades">
                  Short-Term Budget %
                </span>
                <input
                  type="number"
                  min={0}
                  max={100}
                  step="any"
                  value={tradingSleevePct}
                  onChange={(e) => setTradingSleevePct(Number(e.target.value))}
                  className="mt-1 h-9 w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 font-mono text-white focus:border-emerald-500 focus:outline-none"
                />
              </label>
              <label className="block">
                <span className="block truncate text-slate-400" title="Max % of US portfolio risked on a single short-term trade">
                  Max Bet / 1 Trade %
                </span>
                <input
                  type="number"
                  min={1}
                  max={50}
                  step="any"
                  value={maxSingleSwingPct}
                  onChange={(e) => setMaxSingleSwingPct(Number(e.target.value))}
                  className="mt-1 h-9 w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 font-mono text-white focus:border-emerald-500 focus:outline-none"
                />
              </label>
              <label className="block">
                <span className="block truncate text-slate-400">Typical Hold Time</span>
                <div className="relative mt-1">
                  <select
                    value={swingHorizon}
                    onChange={(e) => setSwingHorizon(e.target.value as SwingHorizon)}
                    className="appearance-none cursor-pointer h-9 w-full rounded-lg border border-slate-700 bg-slate-950 pl-2.5 pr-7 text-white focus:border-emerald-500 focus:outline-none"
                  >
                    <option value="1-4w">1–4 Weeks</option>
                    <option value="1-3m">1–3 Months</option>
                  </select>
                  <ChevronDown className="pointer-events-none absolute right-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
                </div>
              </label>
              <label className="block">
                <span className="block truncate text-slate-400" title="Target % of US portfolio kept in brokerage cash to buy dips">
                  Spare Dip Cash %
                </span>
                <input
                  type="number"
                  min={0}
                  max={50}
                  step="any"
                  value={targetDryPowderPct}
                  onChange={(e) => setTargetDryPowderPct(Number(e.target.value))}
                  className="mt-1 h-9 w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 font-mono text-white focus:border-emerald-500 focus:outline-none"
                />
              </label>
            </div>
          </div>

          {error && <p className="text-rose-400 font-semibold">{error}</p>}

          <div className="flex justify-end gap-2 border-t border-slate-800 pt-4">
            <button
              type="button"
              onClick={onClose}
              className="rounded-xl border border-slate-700 px-4 py-2 font-semibold text-slate-300 hover:bg-slate-800"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={isSaving}
              className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-500 px-4 py-2 font-bold text-slate-950 hover:bg-emerald-400 disabled:opacity-50"
            >
              <Save className="h-3.5 w-3.5" />
              <span>{isSaving ? 'Saving...' : 'Save Money Plan'}</span>
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};
