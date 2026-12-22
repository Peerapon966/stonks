import React, { useState } from 'react';
import { Info, Save, SlidersHorizontal } from '../icons';
import { BucketConfigEntry, MoneyPlanProfile, SwingHorizon, WealthBucketId } from '../../api';
import { ModalActions, ModalShell } from '../ModalShell';
import { StyledSelect } from '../StyledSelect';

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
  { id: 'us_portfolio', label: 'US Portfolio', baselinePct: 10, hint: 'Monthly cash sent to US stocks/ETFs' },
  { id: 'gold_crypto', label: 'Gold & Crypto / Alternatives', baselinePct: 8, hint: 'Monthly gold or crypto accumulation' },
  { id: 'thai_retirement', label: 'Extra RMF / Thai ESG', baselinePct: 6, hint: 'Optional monthly DCA on top of payroll PVD' },
  { id: 'cash_emergency', label: 'Cash & Emergency Shield', baselinePct: 2, hint: 'Monthly cash top-up (set 0 once 6-mo full)' },
];

type NumericProfileKey =
  | 'current_age'
  | 'target_age'
  | 'target_net_worth_thb'
  | 'emergency_target_months'
  | 'monthly_gross_salary_thb'
  | 'annual_bonus_thb'
  | 'monthly_living_burn_thb'
  | 'pvd_employee_pct'
  | 'pvd_employer_pct'
  | 'other_tax_deductions_thb'
  | 'trading_sleeve_pct'
  | 'max_single_swing_pct'
  | 'target_dry_powder_pct';

interface NumFieldSpec {
  key: NumericProfileKey;
  label: string;
  min?: number;
  max?: number;
  step?: string;
  title?: string;
}

const GOAL_FIELDS: NumFieldSpec[] = [
  { key: 'current_age', label: 'Current Age', min: 15, max: 95 },
  { key: 'target_age', label: 'Target Age', min: 16, max: 100 },
  { key: 'target_net_worth_thb', label: 'Goal Net Worth (฿)', min: 1, step: 'any' },
  { key: 'emergency_target_months', label: 'Safety Cushion (mo)', min: 1, max: 36, step: 'any' },
];

const INCOME_FIELDS: NumFieldSpec[] = [
  { key: 'monthly_gross_salary_thb', label: 'Monthly Gross Salary (฿)', min: 0, step: 'any' },
  { key: 'annual_bonus_thb', label: 'Annual Bonus (฿)', min: 0, step: 'any' },
  { key: 'monthly_living_burn_thb', label: 'Monthly Living Cost (฿)', min: 0, step: 'any' },
  { key: 'pvd_employee_pct', label: 'My PVD % (0–15%)', min: 0, max: 15, step: 'any' },
  { key: 'pvd_employer_pct', label: 'Company PVD Match %', min: 0, max: 15, step: 'any' },
  { key: 'other_tax_deductions_thb', label: 'Other Tax Deductions (฿/yr)', min: 0, step: 'any' },
];

type SetupDraft = Record<NumericProfileKey, number> & {
  swing_horizon: SwingHorizon;
  bucket_config: Record<WealthBucketId, BucketConfigEntry>;
};

export const MoneyPlanSetupDrawer: React.FC<MoneyPlanSetupDrawerProps> = ({
  open,
  profile,
  isSaving,
  onClose,
  onSaveProfile,
}) => {
  const [draft, setDraft] = useState<SetupDraft>(() => ({
    current_age: profile.current_age,
    target_age: profile.target_age,
    target_net_worth_thb: profile.target_net_worth_thb,
    emergency_target_months: profile.emergency_target_months,
    monthly_gross_salary_thb: profile.monthly_gross_salary_thb,
    annual_bonus_thb: profile.annual_bonus_thb,
    monthly_living_burn_thb: profile.monthly_living_burn_thb,
    pvd_employee_pct: profile.pvd_employee_pct,
    pvd_employer_pct: profile.pvd_employer_pct,
    other_tax_deductions_thb: profile.other_tax_deductions_thb,
    trading_sleeve_pct: profile.trading_sleeve_pct ?? 25,
    max_single_swing_pct: profile.max_single_swing_pct ?? 10,
    target_dry_powder_pct: profile.target_dry_powder_pct ?? 10,
    swing_horizon: profile.swing_horizon ?? '1-4w',
    bucket_config: JSON.parse(JSON.stringify(profile.bucket_config)),
  }));
  const [error, setError] = useState<string | null>(null);

  const patchDraft = <K extends keyof SetupDraft>(key: K, value: SetupDraft[K]) =>
    setDraft((prev) => ({ ...prev, [key]: value }));

  const updateBucketDca = (id: WealthBucketId, monthlyDcaThb: number) =>
    setDraft((prev) => ({
      ...prev,
      bucket_config: {
        ...prev.bucket_config,
        [id]: { ...prev.bucket_config[id], monthly_dca_thb: Math.max(0, monthlyDcaThb) },
      },
    }));

  const renderNumField = (f: NumFieldSpec, truncateLabel = false) => (
    <label key={f.key} className="block">
      <span className={truncateLabel ? 'block truncate text-slate-400' : 'text-slate-400'} title={f.title}>
        {f.label}
      </span>
      <input
        type="number"
        min={f.min}
        max={f.max}
        step={f.step}
        value={draft[f.key]}
        onChange={(e) => patchDraft(f.key, Number(e.target.value))}
        className="mt-1 h-9 w-full inp-base px-2.5 font-mono text-white focus:border-emerald-500 focus:outline-none"
      />
    </label>
  );

  const totalMonthlyDca = BUCKET_ROWS.reduce(
    (sum, r) => sum + (draft.bucket_config[r.id]?.monthly_dca_thb ?? 0),
    0
  );

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (draft.target_age <= draft.current_age) {
      setError('Target age must be greater than current age.');
      return;
    }
    setError(null);
    try {
      await onSaveProfile({ ...draft, setup_completed: true });
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to save Money Plan');
    }
  };

  return (
    <ModalShell
      open={open}
      onClose={onClose}
      maxWidthClass="max-w-2xl"
      icon={<SlidersHorizontal className="h-4 w-4" />}
      iconBoxClass="bg-sky-500/15 text-sky-400"
      title="Edit My Money Plan"
      subtitle="Enter only your real-life numbers in THB (฿) — no growth % guesswork required"
    >
      <form onSubmit={handleSubmit} className="max-h-[80vh] overflow-y-auto p-5 space-y-5 text-xs">
        <div>
          <h3 className="font-bold uppercase tracking-wider text-emerald-400 t11">
            1. My Goal &amp; Emergency Safety Net
          </h3>
          <div className="mt-2.5 grid grid-cols-2 gap-3 sm:grid-cols-4">
            {GOAL_FIELDS.map((f) => renderNumField(f))}
          </div>
        </div>

        <div className="border-t border-slate-800 pt-4">
          <h3 className="font-bold uppercase tracking-wider text-amber-400 t11">
            2. My Income, Living Cost &amp; Payroll PVD
          </h3>
          <div className="mt-2.5 grid grid-cols-2 gap-3 sm:grid-cols-3">
            {INCOME_FIELDS.map((f) => renderNumField(f))}
          </div>
          <div className="mt-2.5 flex items-start gap-2 subcard px-3 py-2 t11 text-slate-400">
            <Info className="ico-sm text-emerald-400 shrink-0 mt-0.5" />
            <span>
              <strong className="text-slate-200">RMF &amp; Thai ESG tax deductions are automatic:</strong>{' '}
              just log your RMF or Thai ESG purchases as transactions in your Wealth Buckets and this
              year&apos;s tax savings calculate automatically.
            </span>
          </div>
        </div>

        <div className="border-t border-slate-800 pt-4">
          <div className="row-bw">
            <h3 className="font-bold uppercase tracking-wider text-sky-400 t11">
              3. Monthly Planned Investment Split (DCA)
            </h3>
            <span className="font-mono t11 font-bold text-emerald-400">
              Total Planned: ฿{totalMonthlyDca.toLocaleString()}/mo
            </span>
          </div>
          <p className="mt-0.5 t11 text-slate-400">
            Projection curve uses internal historical baselines (US 10%/yr · Gold/Crypto 8%/yr ·
            PVD/RMF/ESG 6%/yr · Cash 2%/yr · Salary +5%/yr · Inflation 2.5%/yr) and compares them
            against your actual logged results.
          </p>
          <div className="mt-2.5 grid grid-cols-1 gap-2.5 sm:grid-cols-2">
            {BUCKET_ROWS.map((row) => (
              <label key={row.id} className="block subcard p-3">
                <div className="row-b">
                  <span className="font-bold text-slate-200">{row.label}</span>
                  <span className="rounded bg-slate-800 px-1.5 py-0.5 font-mono t10 text-slate-400">
                    {row.baselinePct}%/yr baseline
                  </span>
                </div>
                <div className="mt-0.5 t10 text-slate-500">{row.hint}</div>
                <div className="relative mt-1.5">
                  <span className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 font-mono text-slate-500">
                    ฿
                  </span>
                  <input
                    type="number"
                    min={0}
                    step="any"
                    value={draft.bucket_config[row.id]?.monthly_dca_thb ?? 0}
                    onChange={(e) => updateBucketDca(row.id, Number(e.target.value))}
                    className="h-9 w-full btn-dark pl-6 pr-10 font-mono text-white focus:border-emerald-500 focus:outline-none"
                  />
                  <span className="pointer-events-none absolute right-2.5 top-1/2 -translate-y-1/2 t10 text-slate-500">
                    /mo
                  </span>
                </div>
              </label>
            ))}
          </div>
        </div>

        <div className="border-t border-slate-800 pt-4">
          <h3 className="font-bold uppercase tracking-wider text-violet-400 t11">
            4. Short-Term Trading &amp; Dip-Buying Cash Rules
          </h3>
          <p className="mt-0.5 t11 text-slate-400">
            Tells your daily LINE assistant how much of your US stock money you&apos;re willing to
            use for quick profit trades vs. keeping spare cash ready for dips.
          </p>
          <div className="mt-2.5 grid grid-cols-2 gap-3 sm:grid-cols-4 items-end">
            {renderNumField(
              {
                key: 'trading_sleeve_pct',
                label: 'Short-Term Budget %',
                min: 0,
                max: 100,
                step: 'any',
                title: 'Max % of US portfolio used for short-term trades',
              },
              true
            )}
            {renderNumField(
              {
                key: 'max_single_swing_pct',
                label: 'Max Bet / 1 Trade %',
                min: 1,
                max: 50,
                step: 'any',
                title: 'Max % of US portfolio risked on a single short-term trade',
              },
              true
            )}
            <label className="block">
              <span className="block truncate text-slate-400">Typical Hold Time</span>
              <StyledSelect
                wrapperClassName="relative mt-1"
                chevronClassName="right-2 h-3.5 w-3.5 text-slate-400"
                value={draft.swing_horizon}
                onChange={(e) => patchDraft('swing_horizon', e.target.value as SwingHorizon)}
                className="cursor-pointer h-9 w-full inp-base pl-2.5 pr-7 text-white focus:border-emerald-500 focus:outline-none"
              >
                <option value="1-4w">1–4 Weeks</option>
                <option value="1-3m">1–3 Months</option>
              </StyledSelect>
            </label>
            {renderNumField(
              {
                key: 'target_dry_powder_pct',
                label: 'Spare Dip Cash %',
                min: 0,
                max: 50,
                step: 'any',
                title: 'Target % of US portfolio kept in brokerage cash to buy dips',
              },
              true
            )}
          </div>
        </div>

        {error && <p className="text-rose-400 font-semibold">{error}</p>}

        <ModalActions
          onCancel={onClose}
          disabled={isSaving}
          className="flex justify-end gap-2 border-t border-slate-800 pt-4"
          submitLabel={
            <>
              <Save className="ico-sm" />
              <span>{isSaving ? 'Saving...' : 'Save Money Plan'}</span>
            </>
          }
        />
      </form>
    </ModalShell>
  );
};
