import React from 'react';
import { CalendarClock, Clock, Globe } from '../../components/icons';
import {
  AppSettings, formatDateTimeInTz, formatTimeInTz,
  MarketScheduleConfig, MarketSchedulerStatus, SchedulerStatus,
} from '../../api';
import { StyledSelect } from '../../components/StyledSelect';

const COMMON_TIMEZONES = [
  ['UTC', 'UTC (Default — Coordinated Universal Time)'],
  ['Asia/Bangkok', 'Asia/Bangkok (ICT — UTC+7)'],
  ['Asia/Singapore', 'Asia/Singapore (SGT — UTC+8)'],
  ['Asia/Tokyo', 'Asia/Tokyo (JST — UTC+9)'],
  ['America/New_York', 'America/New_York (US Eastern — ET)'],
  ['America/Chicago', 'America/Chicago (US Central — CT)'],
  ['America/Los_Angeles', 'America/Los_Angeles (US Pacific — PT)'],
  ['Europe/London', 'Europe/London (GMT / BST)'],
  ['Europe/Berlin', 'Europe/Berlin (CET / CEST)'],
  ['Australia/Sydney', 'Australia/Sydney (AEST / AEDT)'],
] as const;

const WEEKLY_DAYS = [
  ['sun', 'Sunday'], ['mon', 'Monday'], ['tue', 'Tuesday'], ['wed', 'Wednesday'],
  ['thu', 'Thursday'], ['fri', 'Friday'], ['sat', 'Saturday'],
] as const;

const HOURS_24 = Array.from({ length: 24 }, (_, h) => h);
const MINS_STEP_5 = Array.from({ length: 12 }, (_, i) => i * 5);
const SELECT_CLS = 'cursor-pointer h-9 w-full inp-base pl-3 pr-7 text-xs sm:text-sm text-white focus:border-emerald-500 focus:outline-none';

const OptSelect: React.FC<{
  ariaLabel?: string; value: string | number; onChange: (v: string) => void;
  options: ReadonlyArray<readonly [string | number, string]>;
  className?: string; wrapperClassName?: string; chevronClassName?: string; optClass?: string;
}> = ({ ariaLabel, value, onChange, options, className = SELECT_CLS, wrapperClassName, chevronClassName, optClass = 'bg-slate-950 text-white' }) => (
  <StyledSelect aria-label={ariaLabel} value={value} onChange={(e) => onChange(e.target.value)} className={className} wrapperClassName={wrapperClassName} chevronClassName={chevronClassName}>
    {options.map(([val, lbl]) => <option key={val} value={val} className={optClass}>{lbl}</option>)}
  </StyledSelect>
);

const AutoRunToggle: React.FC<{ checked: boolean; onChange: (v: boolean) => void }> = ({ checked, onChange }) => (
  <label className="inline-flex items-center gap-2 text-xs font-semibold text-slate-300 cursor-pointer shrink-0">
    <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} className="h-4 w-4 accent-emerald-500" />
    Auto-Run
  </label>
);

interface ScheduleSectionProps {
  formSettings: AppSettings;
  scheduler: SchedulerStatus | null;
  validationErrors: Record<string, string>;
  onChangeSettings: (next: AppSettings) => void;
  onSubmit: (e: React.FormEvent) => void;
}

export const ScheduleSection: React.FC<ScheduleSectionProps> = ({
  formSettings, scheduler, validationErrors, onChangeSettings, onSubmit,
}) => {
  const activeTz = formSettings.user_timezone || 'UTC';
  const updateMarketSchedule = (marketId: string, patch: Partial<MarketScheduleConfig>) => {
    const all = formSettings.market_schedules || { US: { enabled: true, offset_minutes: 30 } };
    const cur = all[marketId] || { enabled: true, offset_minutes: 30 };
    const offset_minutes = patch.offset_minutes !== undefined
      ? Math.min(1435, Math.max(0, Math.round(patch.offset_minutes / 5) * 5))
      : cur.offset_minutes;
    onChangeSettings({ ...formSettings, market_schedules: { ...all, [marketId]: { ...cur, ...patch, offset_minutes } } });
  };

  const markets: MarketSchedulerStatus[] = scheduler?.markets?.length ? scheduler.markets : [{
    id: 'US', name: 'US Market (NYSE / NASDAQ)', market_timezone: 'America/New_York',
    open_time_local: '09:30', enabled: true, offset_minutes: 30, wraps_previous_day: false,
    day_of_week: 'mon-fri', trigger_market_time: '09:00 America/New_York (Mon–Fri)',
    next_market_open_iso: null, next_market_open_localized: null,
    next_run_iso: scheduler?.next_run_iso || null,
    next_run_localized: scheduler?.next_run_localized || null,
    next_run_market_tz: scheduler?.next_run_ny || null,
  }];

  const weeklyEnabled = formSettings.money_plan_weekly_digest_enabled ?? true;
  const weeklyError = validationErrors.money_plan_weekly_day || validationErrors.money_plan_weekly_hour
    || validationErrors.money_plan_weekly_minute || validationErrors.money_plan_timezone;

  return (
    <form onSubmit={onSubmit} className="rounded-2xl border border-slate-800 bg-slate-900/75 p-4 sm:p-6 shadow-xl space-y-6">
      <div>
        <h2 className="text-base sm:text-lg font-bold text-white row">
          <Clock className="h-5 w-5 text-emerald-400" /> Timezone &amp; Pre-Market Briefing Schedule
        </h2>
        <p className="text-xs text-slate-400 mt-0.5">
          Pick your display timezone and configure how far before market open your daily pre-market briefing runs (0m up to 23h 55m, in 5-minute steps).
        </p>
      </div>

      <div className="box bg-slate-950/75 p-4">
        <label className="text-xs font-bold uppercase tracking-wider text-slate-300 mb-1.5 flex items-center gap-1.5">
          <Globe className="h-4 w-4 text-emerald-400" /> Display Timezone (Default: UTC)
        </label>
        <OptSelect
          value={activeTz}
          onChange={(v) => onChangeSettings({ ...formSettings, user_timezone: v })}
          options={COMMON_TIMEZONES}
          chevronClassName="right-3 h-4 w-4 text-slate-400"
          className="cursor-pointer h-10 w-full rounded-xl border border-slate-700 bg-slate-900 pl-3 pr-9 text-xs sm:text-sm text-white focus:border-emerald-500 focus:outline-none"
          optClass="bg-slate-900 text-white"
        />
        {validationErrors.user_timezone && <p className="mt-1.5 t11 font-medium text-rose-400">{validationErrors.user_timezone}</p>}
      </div>

      {validationErrors.market_schedules && (
        <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 p-3 text-xs text-rose-300">{validationErrors.market_schedules}</div>
      )}

      <div className="space-y-4">
        {markets.map((mkt) => {
          const cfg = formSettings.market_schedules?.[mkt.id] || { enabled: mkt.enabled, offset_minutes: mkt.offset_minutes };
          const totalOffsetMins = Math.min(1435, Math.max(0, Math.round((cfg.offset_minutes ?? 30) / 5) * 5));
          const offsetHours = Math.floor(totalOffsetMins / 60);
          const offsetRemMins = totalOffsetMins % 60;
          const [openHStr, openMStr] = (mkt.open_time_local || '09:30').split(':');
          const diffMins = (parseInt(openHStr, 10) || 9) * 60 + (parseInt(openMStr, 10) || 30) - totalOffsetMins;
          const wrapsPrevDay = diffMins < 0;
          const wrapped = wrapsPrevDay ? diffMins + 1440 : diffMins;
          let previewOpen = mkt.open_time_local;
          let previewKickoff = `${String(Math.floor(wrapped / 60)).padStart(2, '0')}:${String(wrapped % 60).padStart(2, '0')}`;
          let previewFull = '';

          if (mkt.next_market_open_iso) {
            const openMs = Date.parse(mkt.next_market_open_iso);
            if (!isNaN(openMs)) {
              let kickoffMs = openMs - totalOffsetMins * 60_000;
              while (kickoffMs <= Date.now()) kickoffMs += 86_400_000;
              previewOpen = formatTimeInTz(new Date(openMs).toISOString(), activeTz);
              const iso = new Date(kickoffMs).toISOString();
              previewKickoff = formatTimeInTz(iso, activeTz);
              previewFull = formatDateTimeInTz(iso, activeTz);
            }
          }

          return (
            <div key={mkt.id} className="box bg-slate-950/75 p-4 space-y-4">
              <div className="row-b">
                <div>
                  <div className="text-sm font-bold text-white">{mkt.name}</div>
                  <div className="text-xs text-slate-400">
                    Market opens at <span className="font-mono text-slate-200">{previewOpen}</span> ({activeTz})
                  </div>
                </div>
                <AutoRunToggle checked={cfg.enabled} onChange={(v) => updateMarketSchedule(mkt.id, { enabled: v })} />
              </div>

              <div className={`flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-800/90 bg-slate-900/60 px-3.5 py-3 transition ${!cfg.enabled ? 'opacity-45 pointer-events-none' : ''}`}>
                <div className="row-w text-xs sm:text-sm text-slate-300">
                  <span>Run</span>
                  <OptSelect
                    ariaLabel="Hours before market open" value={offsetHours}
                    onChange={(v) => updateMarketSchedule(mkt.id, { offset_minutes: Number(v) * 60 + offsetRemMins })}
                    options={HOURS_24.map((h) => [h, `${h}h`])}
                    chevronClassName="right-2 h-3.5 w-3.5 text-slate-400" className={`${SELECT_CLS} font-mono`}
                  />
                  <OptSelect
                    ariaLabel="Minutes before market open" value={offsetRemMins}
                    onChange={(v) => updateMarketSchedule(mkt.id, { offset_minutes: offsetHours * 60 + Number(v) })}
                    options={MINS_STEP_5.map((m) => [m, `${String(m).padStart(2, '0')}m`])}
                    chevronClassName="right-2 h-3.5 w-3.5 text-slate-400" className={`${SELECT_CLS} font-mono`}
                  />
                  <span className="text-slate-400">before open</span>
                </div>
                <div className="row">
                  <span className="text-xs text-slate-500">→</span>
                  <span className="rounded-lg border border-emerald-500/35 bg-emerald-500/15 px-3 py-1 font-mono text-sm font-bold text-emerald-300">
                    {previewKickoff}
                  </span>
                </div>
              </div>

              {cfg.enabled && previewFull && (
                <div className="row-bw t11 text-slate-400">
                  <span>Next run: <strong className="font-mono text-slate-200">{previewFull}</strong></span>
                  <span className="text-slate-500">{wrapsPrevDay ? 'Sun–Thu (prev day)' : 'Mon–Fri'} • Auto DST &amp; US Holidays</span>
                </div>
              )}
            </div>
          );
        })}
      </div>

      <div className="box bg-slate-950/75 p-4 space-y-4">
        <div className="flex items-start justify-between gap-2">
          <div>
            <div className="row text-sm font-bold text-white">
              <CalendarClock className="h-4 w-4 text-emerald-400" /> <span>Calm Weekly Money Plan Digest</span>
            </div>
            <p className="mt-0.5 text-xs text-slate-400">
              A low-stress once-a-week 5–6 bullet wealth pulse saved to your Money Plan tab and pushed to LINE OA (plus a gentle reminder when non-US balances are 30+ days old).
            </p>
          </div>
          <AutoRunToggle checked={weeklyEnabled} onChange={(v) => onChangeSettings({ ...formSettings, money_plan_weekly_digest_enabled: v })} />
        </div>

        <div className={`grid grid-cols-1 gap-3 sm:grid-cols-3 rounded-xl border border-slate-800/90 bg-slate-900/60 p-3.5 transition ${!weeklyEnabled ? 'opacity-45 pointer-events-none' : ''}`}>
          <div>
            <label className="block t11 font-semibold text-slate-400 mb-1">Day of Week</label>
            <OptSelect ariaLabel="Weekly digest day" value={formSettings.money_plan_weekly_day || 'sun'} onChange={(v) => onChangeSettings({ ...formSettings, money_plan_weekly_day: v })} options={WEEKLY_DAYS} />
          </div>
          <div>
            <label className="block t11 font-semibold text-slate-400 mb-1">Time (24h)</label>
            <div className="row">
              <OptSelect
                ariaLabel="Weekly digest hour" wrapperClassName="relative flex-1" chevronClassName="right-2 h-3.5 w-3.5 text-slate-400"
                value={formSettings.money_plan_weekly_hour ?? 19}
                onChange={(v) => onChangeSettings({ ...formSettings, money_plan_weekly_hour: Number(v) })}
                options={HOURS_24.map((h) => [h, String(h).padStart(2, '0')])} className={`${SELECT_CLS} font-mono`}
              />
              <span className="font-mono text-slate-400">:</span>
              <OptSelect
                ariaLabel="Weekly digest minute" wrapperClassName="relative flex-1" chevronClassName="right-2 h-3.5 w-3.5 text-slate-400"
                value={Math.round(((formSettings.money_plan_weekly_minute ?? 0) as number) / 5) * 5}
                onChange={(v) => onChangeSettings({ ...formSettings, money_plan_weekly_minute: Number(v) })}
                options={MINS_STEP_5.map((m) => [m, String(m).padStart(2, '0')])} className={`${SELECT_CLS} font-mono`}
              />
            </div>
          </div>
          <div>
            <label className="block t11 font-semibold text-slate-400 mb-1">Schedule Timezone</label>
            <OptSelect
              ariaLabel="Weekly digest timezone" value={formSettings.money_plan_timezone || 'Asia/Bangkok'}
              onChange={(v) => onChangeSettings({ ...formSettings, money_plan_timezone: v })}
              options={COMMON_TIMEZONES.map(([v]) => [v, v])}
            />
          </div>
        </div>

        {weeklyError && <p className="t11 font-medium text-rose-400">{weeklyError}</p>}
        {weeklyEnabled && scheduler?.money_plan_digest?.next_run_digest_tz && (
          <div className="row-bw t11 text-slate-400">
            <span>Next saved weekly pulse: <strong className="font-mono text-slate-200">{scheduler.money_plan_digest.next_run_digest_tz}</strong></span>
            <span className="text-slate-500">Pushes to LINE OA (when enabled) + saves on Money Plan tab</span>
          </div>
        )}
      </div>
    </form>
  );
};
