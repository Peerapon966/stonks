import React, { useEffect, useState } from 'react';
import {
  CheckCircle2,
  Compass,
  Flag,
  Plus,
  Save,
  Sparkles,
  Trash2,
} from 'lucide-react';
import {
  Currency,
  formatCompactThbMoney,
  LifePhase,
  MoneyPlanDashboard,
  MoneyPlanProfile,
} from '../../api';

interface LifePhasesCardProps {
  data: MoneyPlanDashboard;
  currency: Currency;
  isSaving: boolean;
  onSaveProfile: (payload: Partial<MoneyPlanProfile>) => Promise<unknown>;
}

export const LifePhasesCard: React.FC<LifePhasesCardProps> = ({
  data,
  currency,
  isSaving,
  onSaveProfile,
}) => {
  const fxRate = data.fx.rate || 34.5;
  const { profile, trajectory, milestones = [] } = data;
  const targetGoalLabel = formatCompactThbMoney(profile.target_net_worth_thb, currency, fxRate);
  const [phases, setPhases] = useState<LifePhase[]>(profile.life_phases || []);
  const [dirty, setDirty] = useState(false);

  useEffect(() => {
    setPhases(profile.life_phases || []);
    setDirty(false);
  }, [profile.life_phases]);

  const addPhase = () => {
    const lastEnd =
      phases.length > 0 ? phases[phases.length - 1].end_age : profile.current_age - 1;
    const startAge = Math.min(profile.target_age - 1, Math.max(profile.current_age, lastEnd + 1));
    const endAge = Math.min(profile.target_age, startAge + 2);
    setPhases((prev) => [
      ...prev,
      {
        id: `phase_${Date.now()}`,
        label: `Phase ${prev.length + 1}`,
        start_age: startAge,
        end_age: endAge,
        monthly_dca_thb: 50000,
        annual_bonus_thb: 0,
        notes: '',
      },
    ]);
    setDirty(true);
  };

  const loadSampleRoadmap = () => {
    const a0 = profile.current_age;
    const aT = profile.target_age;
    const span = Math.max(4, aT - a0);
    const p1End = Math.min(aT, a0 + Math.max(1, Math.floor(span * 0.2)));
    const p2End = Math.min(aT, p1End + Math.max(2, Math.floor(span * 0.25)));
    const p3End = Math.min(aT, p2End + Math.max(2, Math.floor(span * 0.3)));
    const goalScale = Math.max(0.4, Math.min(4.0, profile.target_net_worth_thb / 40_000_000));
    const roundStep = (val: number, step = 5000) => Math.max(step, Math.round(val / step) * step);

    const sample: LifePhase[] = [
      {
        id: 'p1',
        label: 'Base + Skill Build',
        start_age: a0,
        end_age: p1End,
        monthly_dca_thb: Math.max(20000, Math.round(data.cashflow.total_discretionary_dca_thb)),
        annual_bonus_thb: Math.round(profile.annual_bonus_thb),
        notes: 'Current salary + build emergency buffer & Core US base',
      },
      {
        id: 'p2',
        label: 'Career Jump / Senior',
        start_age: Math.min(aT, p1End + 1),
        end_age: p2End,
        monthly_dca_thb: roundStep(80000 * goalScale),
        annual_bonus_thb: roundStep(150000 * goalScale, 25000),
        notes: 'Job hop or remote USD role + active swing sleeve',
      },
      {
        id: 'p3',
        label: 'Lead + Side Income',
        start_age: Math.min(aT, p2End + 1),
        end_age: p3End,
        monthly_dca_thb: roundStep(180000 * goalScale),
        annual_bonus_thb: roundStep(400000 * goalScale, 25000),
        notes: 'High-income role + consulting/SaaS/business cashflow',
      },
      {
        id: 'p4',
        label: `Scale to ${targetGoalLabel}`,
        start_age: Math.min(aT, p3End + 1),
        end_age: aT,
        monthly_dca_thb: roundStep(320000 * goalScale),
        annual_bonus_thb: roundStep(800000 * goalScale, 50000),
        notes: 'Peak earning + compounding takes over',
      },
    ];
    setPhases(sample);
    setDirty(true);
  };

  const updatePhase = (idx: number, patch: Partial<LifePhase>) => {
    setPhases((prev) => prev.map((p, i) => (i === idx ? { ...p, ...patch } : p)));
    setDirty(true);
  };

  const removePhase = (idx: number) => {
    setPhases((prev) => prev.filter((_, i) => i !== idx));
    setDirty(true);
  };

  const handleSave = async () => {
    await onSaveProfile({ life_phases: phases });
    setDirty(false);
  };

  return (
    <section className="rounded-2xl border border-slate-800/90 bg-slate-900/75 p-5 shadow-lg space-y-5">
      {/* Milestone Staircase */}
      <div>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Flag className="h-4 w-4 text-emerald-400" />
            <h2 className="text-sm font-bold text-white">Milestone Staircase &amp; Pace Reality</h2>
          </div>
          <div className="flex flex-wrap items-center gap-2 text-[11px] font-mono">
            <span className="rounded-lg border border-slate-800 bg-slate-950 px-2.5 py-1 text-slate-300">
              ETA at current plan:{' '}
              <strong className="text-sky-300">
                {trajectory.eta_age_at_current_pace
                  ? `Age ${trajectory.eta_age_at_current_pace}`
                  : 'Age 80+'}
              </strong>
            </span>
            {trajectory.required_annual_dca_ramp_pct !== null &&
              trajectory.required_annual_dca_ramp_pct !== undefined && (
                <span className="rounded-lg border border-slate-800 bg-slate-950 px-2.5 py-1 text-slate-300">
                  Or grow DCA:{' '}
                  <strong className="text-emerald-300">
                    +{trajectory.required_annual_dca_ramp_pct}%/yr
                  </strong>
                </span>
              )}
          </div>
        </div>

        <div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6">
          {milestones.map((m) => (
            <div
              key={m.amount_thb}
              className={`rounded-xl border p-2.5 text-xs ${
                m.achieved
                  ? 'border-emerald-500/40 bg-emerald-500/15 text-emerald-200'
                  : m.is_next
                  ? 'border-sky-500/50 bg-sky-500/15 text-white ring-1 ring-sky-400/30'
                  : 'border-slate-800 bg-slate-950/60 text-slate-400'
              }`}
            >
              <div className="flex items-center justify-between">
                <span className="font-mono font-bold">
                  {formatCompactThbMoney(m.amount_thb, currency, fxRate)}
                </span>
                {m.achieved ? (
                  <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" />
                ) : m.is_next ? (
                  <span className="rounded bg-sky-500 px-1 py-0.5 text-[9px] font-black text-slate-950">
                    NEXT
                  </span>
                ) : null}
              </div>
              <div className="mt-1 font-mono text-[10px]">
                {m.achieved
                  ? 'Reached!'
                  : m.projected_age
                  ? `Age ${m.projected_age} (${m.projected_year})`
                  : 'Design phases ↓'}
              </div>
            </div>
          ))}
        </div>
      </div>

      {/* Multi-Stage Life Phases Designer */}
      <div className="border-t border-slate-800 pt-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <div className="flex items-center gap-2">
              <Compass className="h-4 w-4 text-sky-400" />
              <h3 className="text-sm font-bold text-white">
                Multi-Stage Life Phases (Design Your Curve to{' '}
                {formatCompactThbMoney(profile.target_net_worth_thb, currency, fxRate)})
              </h3>
            </div>
            <p className="mt-0.5 text-xs text-slate-400">
              Flat salaries rarely hit {targetGoalLabel} — map out your career jumps, remote USD roles, or side-income phases so the trajectory graph reflects your real plan.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {phases.length === 0 && (
              <button
                type="button"
                onClick={loadSampleRoadmap}
                className="inline-flex items-center gap-1.5 rounded-xl border border-sky-500/40 bg-sky-500/15 px-3 py-1.5 text-xs font-bold text-sky-300 hover:bg-sky-500/25 transition"
              >
                <Sparkles className="h-3.5 w-3.5" />
                <span>Load Sample {targetGoalLabel} Roadmap</span>
              </button>
            )}
            <button
              type="button"
              onClick={addPhase}
              className="inline-flex items-center gap-1 rounded-xl border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-bold text-slate-200 hover:bg-slate-700 transition"
            >
              <Plus className="h-3.5 w-3.5" />
              <span>Add Phase</span>
            </button>
          </div>
        </div>

        {phases.length === 0 ? (
          <div className="mt-3 rounded-xl border border-dashed border-slate-800 bg-slate-950/50 p-4 text-xs text-slate-400">
            Currently using flat monthly DCA + {profile.annual_income_growth_pct}%/yr growth. Click{' '}
            <strong className="text-sky-300">Load Sample {targetGoalLabel} Roadmap</strong> or{' '}
            <strong className="text-slate-200">Add Phase</strong> to model career jumps &amp; side income, or ask your Co-Pilot on the right to design one with you!
          </div>
        ) : (
          <div className="mt-3 space-y-2.5">
            {phases.map((ph, idx) => (
              <div
                key={ph.id}
                className="grid grid-cols-1 gap-2 sm:grid-cols-12 items-end rounded-xl border border-slate-800 bg-slate-950/70 p-3 text-xs"
              >
                <label className="sm:col-span-3 block">
                  <span className="text-[10px] text-slate-400">Phase Name</span>
                  <input
                    type="text"
                    value={ph.label}
                    onChange={(e) => updatePhase(idx, { label: e.target.value })}
                    className="mt-0.5 w-full rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-white"
                  />
                </label>
                <label className="sm:col-span-2 block">
                  <span className="text-[10px] text-slate-400">Start Age</span>
                  <input
                    type="number"
                    min={15}
                    max={99}
                    step="any"
                    value={ph.start_age}
                    onChange={(e) => updatePhase(idx, { start_age: Number(e.target.value) })}
                    className="mt-0.5 w-full rounded-lg border border-slate-700 bg-slate-900 px-2 py-1.5 font-mono text-white"
                  />
                </label>
                <label className="sm:col-span-2 block">
                  <span className="text-[10px] text-slate-400">End Age</span>
                  <input
                    type="number"
                    min={ph.start_age}
                    max={100}
                    step="any"
                    value={ph.end_age}
                    onChange={(e) => updatePhase(idx, { end_age: Number(e.target.value) })}
                    className="mt-0.5 w-full rounded-lg border border-slate-700 bg-slate-900 px-2 py-1.5 font-mono text-white"
                  />
                </label>
                <label className="sm:col-span-2 block">
                  <span className="text-[10px] text-slate-400">Monthly DCA (฿)</span>
                  <input
                    type="number"
                    min={0}
                    step="any"
                    value={ph.monthly_dca_thb}
                    onChange={(e) =>
                      updatePhase(idx, { monthly_dca_thb: Number(e.target.value) })
                    }
                    className="mt-0.5 w-full rounded-lg border border-slate-700 bg-slate-900 px-2 py-1.5 font-mono text-white"
                  />
                </label>
                <label className="sm:col-span-2 block">
                  <span className="text-[10px] text-slate-400">Annual Bonus (฿)</span>
                  <input
                    type="number"
                    min={0}
                    step="any"
                    value={ph.annual_bonus_thb}
                    onChange={(e) =>
                      updatePhase(idx, { annual_bonus_thb: Number(e.target.value) })
                    }
                    className="mt-0.5 w-full rounded-lg border border-slate-700 bg-slate-900 px-2 py-1.5 font-mono text-white"
                  />
                </label>
                <div className="sm:col-span-1 flex justify-end">
                  <button
                    type="button"
                    onClick={() => removePhase(idx)}
                    title="Remove phase"
                    className="rounded-lg p-2 text-slate-500 hover:bg-rose-500/15 hover:text-rose-300 transition"
                  >
                    <Trash2 className="h-4 w-4" />
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}

        {dirty && (
          <div className="mt-3 flex items-center justify-end gap-2">
            <button
              type="button"
              onClick={() => {
                setPhases(profile.life_phases || []);
                setDirty(false);
              }}
              className="rounded-xl border border-slate-700 px-3.5 py-1.5 text-xs font-semibold text-slate-300 hover:bg-slate-800"
            >
              Reset
            </button>
            <button
              type="button"
              disabled={isSaving}
              onClick={handleSave}
              className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-500 px-4 py-1.5 text-xs font-bold text-slate-950 hover:bg-emerald-400 disabled:opacity-50"
            >
              <Save className="h-3.5 w-3.5" />
              <span>{isSaving ? 'Saving...' : 'Save Life Phases & Recalculate'}</span>
            </button>
          </div>
        )}
      </div>
    </section>
  );
};
