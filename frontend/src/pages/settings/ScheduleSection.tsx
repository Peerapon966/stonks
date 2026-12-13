import React from 'react';
import { CalendarClock, ChevronDown, Clock, Globe } from 'lucide-react';
import {
  AppSettings,
  formatDateTimeInTz,
  formatTimeInTz,
  MarketScheduleConfig,
  MarketSchedulerStatus,
  SchedulerStatus,
} from '../../api';

const COMMON_TIMEZONES = [
  { value: 'UTC', label: 'UTC (Default — Coordinated Universal Time)' },
  { value: 'Asia/Bangkok', label: 'Asia/Bangkok (ICT — UTC+7)' },
  { value: 'Asia/Singapore', label: 'Asia/Singapore (SGT — UTC+8)' },
  { value: 'Asia/Tokyo', label: 'Asia/Tokyo (JST — UTC+9)' },
  { value: 'America/New_York', label: 'America/New_York (US Eastern — ET)' },
  { value: 'America/Chicago', label: 'America/Chicago (US Central — CT)' },
  { value: 'America/Los_Angeles', label: 'America/Los_Angeles (US Pacific — PT)' },
  { value: 'Europe/London', label: 'Europe/London (GMT / BST)' },
  { value: 'Europe/Berlin', label: 'Europe/Berlin (CET / CEST)' },
  { value: 'Australia/Sydney', label: 'Australia/Sydney (AEST / AEDT)' },
];

const WEEKLY_DAYS = [
  { value: 'sun', label: 'Sunday' },
  { value: 'mon', label: 'Monday' },
  { value: 'tue', label: 'Tuesday' },
  { value: 'wed', label: 'Wednesday' },
  { value: 'thu', label: 'Thursday' },
  { value: 'fri', label: 'Friday' },
  { value: 'sat', label: 'Saturday' },
];

interface ScheduleSectionProps {
  formSettings: AppSettings;
  scheduler: SchedulerStatus | null;
  validationErrors: Record<string, string>;
  onChangeSettings: (next: AppSettings) => void;
  onSubmit: (e: React.FormEvent) => void;
}

export const ScheduleSection: React.FC<ScheduleSectionProps> = ({
  formSettings,
  scheduler,
  validationErrors,
  onChangeSettings,
  onSubmit,
}) => {
  const activeTz = formSettings.user_timezone || 'UTC';

  const updateMarketSchedule = (
    marketId: string,
    patch: Partial<MarketScheduleConfig>
  ) => {
    const currentAll = formSettings.market_schedules || {
      US: { enabled: true, offset_minutes: 30 },
    };
    const currentMkt = currentAll[marketId] || { enabled: true, offset_minutes: 30 };
    const nextOffset =
      patch.offset_minutes !== undefined
        ? Math.min(1435, Math.max(0, Math.round(patch.offset_minutes / 5) * 5))
        : currentMkt.offset_minutes;
    onChangeSettings({
      ...formSettings,
      market_schedules: {
        ...currentAll,
        [marketId]: {
          ...currentMkt,
          ...patch,
          offset_minutes: nextOffset,
        },
      },
    });
  };

  const markets: MarketSchedulerStatus[] =
    scheduler?.markets && scheduler.markets.length > 0
      ? scheduler.markets
      : [
          {
            id: 'US',
            name: 'US Market (NYSE / NASDAQ)',
            market_timezone: 'America/New_York',
            open_time_local: '09:30',
            enabled: true,
            offset_minutes: 30,
            wraps_previous_day: false,
            day_of_week: 'mon-fri',
            trigger_market_time: '09:00 America/New_York (Mon–Fri)',
            next_market_open_iso: null,
            next_market_open_localized: null,
            next_run_iso: scheduler?.next_run_iso || null,
            next_run_localized: scheduler?.next_run_localized || null,
            next_run_market_tz: scheduler?.next_run_ny || null,
          },
        ];

  return (
    <form
      onSubmit={onSubmit}
      className="rounded-2xl border border-slate-800 bg-slate-900/75 p-4 sm:p-6 shadow-xl space-y-6"
    >
      <div>
        <h2 className="text-base sm:text-lg font-bold text-white flex items-center gap-2">
          <Clock className="h-5 w-5 text-emerald-400" />
          Timezone &amp; Pre-Market Briefing Schedule
        </h2>
        <p className="text-xs text-slate-400 mt-0.5">
          Pick your display timezone and configure how far before market open your daily pre-market briefing runs (0m up to 23h 55m, in 5-minute steps).
        </p>
      </div>

      {/* Display Timezone Selector */}
      <div className="rounded-xl border border-slate-800 bg-slate-950/75 p-4">
        <label className="block text-xs font-bold uppercase tracking-wider text-slate-300 mb-1.5 flex items-center gap-1.5">
          <Globe className="h-4 w-4 text-emerald-400" />
          Display Timezone (Default: UTC)
        </label>
        <div className="relative">
          <select
            value={formSettings.user_timezone || 'UTC'}
            onChange={(e) =>
              onChangeSettings({ ...formSettings, user_timezone: e.target.value })
            }
            className="appearance-none cursor-pointer h-10 w-full rounded-xl border border-slate-700 bg-slate-900 pl-3 pr-9 text-xs sm:text-sm text-white focus:border-emerald-500 focus:outline-none"
          >
            {COMMON_TIMEZONES.map((tz) => (
              <option key={tz.value} value={tz.value} className="bg-slate-900 text-white">
                {tz.label}
              </option>
            ))}
          </select>
          <ChevronDown className="pointer-events-none absolute right-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
        </div>
        {validationErrors.user_timezone && (
          <p className="mt-1.5 text-[11px] font-medium text-rose-400">
            {validationErrors.user_timezone}
          </p>
        )}
      </div>

      {validationErrors.market_schedules && (
        <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 p-3 text-xs text-rose-300">
          {validationErrors.market_schedules}
        </div>
      )}

      {/* Per-Market Schedule Cards */}
      <div className="space-y-4">
        {markets.map((mkt) => {
          const cfg = (formSettings.market_schedules &&
            formSettings.market_schedules[mkt.id]) || {
            enabled: mkt.enabled,
            offset_minutes: mkt.offset_minutes,
          };
          const totalOffsetMins = Math.min(
            1435,
            Math.max(0, Math.round((cfg.offset_minutes ?? 30) / 5) * 5)
          );
          const offsetHours = Math.floor(totalOffsetMins / 60);
          const offsetRemMins = totalOffsetMins % 60;

          const [openHStr, openMStr] = (mkt.open_time_local || '09:30').split(':');
          const openTotalMins =
            (parseInt(openHStr, 10) || 9) * 60 + (parseInt(openMStr, 10) || 30);
          const diffMins = openTotalMins - totalOffsetMins;
          const wrapsPrevDay = diffMins < 0;
          const wrappedTotal = wrapsPrevDay ? diffMins + 1440 : diffMins;
          const trigH = String(Math.floor(wrappedTotal / 60)).padStart(2, '0');
          const trigM = String(wrappedTotal % 60).padStart(2, '0');

          let previewOpenLocalTime = mkt.open_time_local;
          let previewKickoffLocalTime = `${trigH}:${trigM}`;
          let previewKickoffFull = '';
          if (mkt.next_market_open_iso) {
            const openMs = Date.parse(mkt.next_market_open_iso);
            if (!isNaN(openMs)) {
              let kickoffMs = openMs - totalOffsetMins * 60_000;
              const nowMs = Date.now();
              while (kickoffMs <= nowMs) {
                kickoffMs += 24 * 3600 * 1000;
              }
              const openIso = new Date(openMs).toISOString();
              const kickoffIso = new Date(kickoffMs).toISOString();
              previewOpenLocalTime = formatTimeInTz(openIso, activeTz);
              previewKickoffLocalTime = formatTimeInTz(kickoffIso, activeTz);
              previewKickoffFull = formatDateTimeInTz(kickoffIso, activeTz);
            }
          }

          return (
            <div
              key={mkt.id}
              className="rounded-xl border border-slate-800 bg-slate-950/75 p-4 space-y-4"
            >
              <div className="flex items-center justify-between gap-2">
                <div>
                  <div className="text-sm font-bold text-white">{mkt.name}</div>
                  <div className="text-xs text-slate-400">
                    Market opens at{' '}
                    <span className="font-mono text-slate-200">
                      {previewOpenLocalTime}
                    </span>{' '}
                    ({activeTz})
                  </div>
                </div>

                <label className="inline-flex items-center gap-2 text-xs font-semibold text-slate-300 cursor-pointer shrink-0">
                  <input
                    type="checkbox"
                    checked={cfg.enabled}
                    onChange={(e) =>
                      updateMarketSchedule(mkt.id, { enabled: e.target.checked })
                    }
                    className="h-4 w-4 accent-emerald-500"
                  />
                  Auto-Run
                </label>
              </div>

              <div
                className={`flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-800/90 bg-slate-900/60 px-3.5 py-3 transition ${
                  !cfg.enabled ? 'opacity-45 pointer-events-none' : ''
                }`}
              >
                <div className="flex flex-wrap items-center gap-2 text-xs sm:text-sm text-slate-300">
                  <span>Run</span>
                  <div className="relative">
                    <select
                      aria-label="Hours before market open"
                      value={offsetHours}
                      onChange={(e) =>
                        updateMarketSchedule(mkt.id, {
                          offset_minutes: Number(e.target.value) * 60 + offsetRemMins,
                        })
                      }
                      className="appearance-none cursor-pointer h-9 rounded-lg border border-slate-700 bg-slate-950 pl-3 pr-7 font-mono text-xs sm:text-sm text-white focus:border-emerald-500 focus:outline-none"
                    >
                      {Array.from({ length: 24 }, (_, h) => (
                        <option key={h} value={h} className="bg-slate-950 text-white">
                          {h}h
                        </option>
                      ))}
                    </select>
                    <ChevronDown className="pointer-events-none absolute right-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
                  </div>

                  <div className="relative">
                    <select
                      aria-label="Minutes before market open"
                      value={offsetRemMins}
                      onChange={(e) =>
                        updateMarketSchedule(mkt.id, {
                          offset_minutes: offsetHours * 60 + Number(e.target.value),
                        })
                      }
                      className="appearance-none cursor-pointer h-9 rounded-lg border border-slate-700 bg-slate-950 pl-3 pr-7 font-mono text-xs sm:text-sm text-white focus:border-emerald-500 focus:outline-none"
                    >
                      {Array.from({ length: 12 }, (_, idx) => {
                        const m = idx * 5;
                        return (
                          <option key={m} value={m} className="bg-slate-950 text-white">
                            {String(m).padStart(2, '0')}m
                          </option>
                        );
                      })}
                    </select>
                    <ChevronDown className="pointer-events-none absolute right-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
                  </div>
                  <span className="text-slate-400">before open</span>
                </div>

                <div className="flex items-center gap-2">
                  <span className="text-xs text-slate-500">→</span>
                  <span className="rounded-lg border border-emerald-500/35 bg-emerald-500/15 px-3 py-1 font-mono text-sm font-bold text-emerald-300">
                    {previewKickoffLocalTime}
                  </span>
                </div>
              </div>

              {cfg.enabled && previewKickoffFull && (
                <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-400">
                  <span>
                    Next run:{' '}
                    <strong className="font-mono text-slate-200">
                      {previewKickoffFull}
                    </strong>
                  </span>
                  <span className="text-slate-500">
                    {wrapsPrevDay ? 'Sun–Thu (prev day)' : 'Mon–Fri'} • Auto DST &amp; US Holidays
                  </span>
                </div>
              )}
            </div>
          );
        })}
      </div>

      {/* Calm Weekly Money Plan Digest Schedule */}
      <div className="rounded-xl border border-slate-800 bg-slate-950/75 p-4 space-y-4">
        <div className="flex items-start justify-between gap-2">
          <div>
            <div className="flex items-center gap-2 text-sm font-bold text-white">
              <CalendarClock className="h-4 w-4 text-emerald-400" />
              <span>Calm Weekly Money Plan Digest</span>
            </div>
            <p className="mt-0.5 text-xs text-slate-400">
              A low-stress once-a-week 5–6 bullet wealth pulse saved to your Money Plan tab and pushed to LINE OA (plus a gentle reminder when non-US balances are 30+ days old).
            </p>
          </div>

          <label className="inline-flex items-center gap-2 text-xs font-semibold text-slate-300 cursor-pointer shrink-0">
            <input
              type="checkbox"
              checked={formSettings.money_plan_weekly_digest_enabled ?? true}
              onChange={(e) =>
                onChangeSettings({
                  ...formSettings,
                  money_plan_weekly_digest_enabled: e.target.checked,
                })
              }
              className="h-4 w-4 accent-emerald-500"
            />
            <span>Auto-Run</span>
          </label>
        </div>

        <div
          className={`grid grid-cols-1 gap-3 sm:grid-cols-3 rounded-xl border border-slate-800/90 bg-slate-900/60 p-3.5 transition ${
            !(formSettings.money_plan_weekly_digest_enabled ?? true)
              ? 'opacity-45 pointer-events-none'
              : ''
          }`}
        >
          <div>
            <label className="block text-[11px] font-semibold text-slate-400 mb-1">
              Day of Week
            </label>
            <div className="relative">
              <select
                aria-label="Weekly digest day"
                value={formSettings.money_plan_weekly_day || 'sun'}
                onChange={(e) =>
                  onChangeSettings({
                    ...formSettings,
                    money_plan_weekly_day: e.target.value,
                  })
                }
                className="appearance-none cursor-pointer h-9 w-full rounded-lg border border-slate-700 bg-slate-950 pl-3 pr-8 text-xs sm:text-sm text-white focus:border-emerald-500 focus:outline-none"
              >
                {WEEKLY_DAYS.map((d) => (
                  <option key={d.value} value={d.value} className="bg-slate-950 text-white">
                    {d.label}
                  </option>
                ))}
              </select>
              <ChevronDown className="pointer-events-none absolute right-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
            </div>
          </div>

          <div>
            <label className="block text-[11px] font-semibold text-slate-400 mb-1">
              Time (24h)
            </label>
            <div className="flex items-center gap-2">
              <div className="relative flex-1">
                <select
                  aria-label="Weekly digest hour"
                  value={formSettings.money_plan_weekly_hour ?? 19}
                  onChange={(e) =>
                    onChangeSettings({
                      ...formSettings,
                      money_plan_weekly_hour: Number(e.target.value),
                    })
                  }
                  className="appearance-none cursor-pointer h-9 w-full rounded-lg border border-slate-700 bg-slate-950 pl-3 pr-7 font-mono text-xs sm:text-sm text-white focus:border-emerald-500 focus:outline-none"
                >
                  {Array.from({ length: 24 }, (_, h) => (
                    <option key={h} value={h} className="bg-slate-950 text-white">
                      {String(h).padStart(2, '0')}
                    </option>
                  ))}
                </select>
                <ChevronDown className="pointer-events-none absolute right-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
              </div>
              <span className="font-mono text-slate-400">:</span>
              <div className="relative flex-1">
                <select
                  aria-label="Weekly digest minute"
                  value={
                    Math.round(((formSettings.money_plan_weekly_minute ?? 0) as number) / 5) * 5
                  }
                  onChange={(e) =>
                    onChangeSettings({
                      ...formSettings,
                      money_plan_weekly_minute: Number(e.target.value),
                    })
                  }
                  className="appearance-none cursor-pointer h-9 w-full rounded-lg border border-slate-700 bg-slate-950 pl-3 pr-7 font-mono text-xs sm:text-sm text-white focus:border-emerald-500 focus:outline-none"
                >
                  {Array.from({ length: 12 }, (_, idx) => {
                    const m = idx * 5;
                    return (
                      <option key={m} value={m} className="bg-slate-950 text-white">
                        {String(m).padStart(2, '0')}
                      </option>
                    );
                  })}
                </select>
                <ChevronDown className="pointer-events-none absolute right-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
              </div>
            </div>
          </div>

          <div>
            <label className="block text-[11px] font-semibold text-slate-400 mb-1">
              Schedule Timezone
            </label>
            <div className="relative">
              <select
                aria-label="Weekly digest timezone"
                value={formSettings.money_plan_timezone || 'Asia/Bangkok'}
                onChange={(e) =>
                  onChangeSettings({
                    ...formSettings,
                    money_plan_timezone: e.target.value,
                  })
                }
                className="appearance-none cursor-pointer h-9 w-full rounded-lg border border-slate-700 bg-slate-950 pl-3 pr-8 text-xs sm:text-sm text-white focus:border-emerald-500 focus:outline-none"
              >
                {COMMON_TIMEZONES.map((tz) => (
                  <option key={tz.value} value={tz.value} className="bg-slate-950 text-white">
                    {tz.value}
                  </option>
                ))}
              </select>
              <ChevronDown className="pointer-events-none absolute right-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
            </div>
          </div>
        </div>

        {(validationErrors.money_plan_weekly_day ||
          validationErrors.money_plan_weekly_hour ||
          validationErrors.money_plan_weekly_minute ||
          validationErrors.money_plan_timezone) && (
          <p className="text-[11px] font-medium text-rose-400">
            {validationErrors.money_plan_weekly_day ||
              validationErrors.money_plan_weekly_hour ||
              validationErrors.money_plan_weekly_minute ||
              validationErrors.money_plan_timezone}
          </p>
        )}

        {(formSettings.money_plan_weekly_digest_enabled ?? true) &&
          scheduler?.money_plan_digest?.next_run_digest_tz && (
            <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-400">
              <span>
                Next saved weekly pulse:{' '}
                <strong className="font-mono text-slate-200">
                  {scheduler.money_plan_digest.next_run_digest_tz}
                </strong>
              </span>
              <span className="text-slate-500">
                Pushes to LINE OA (when enabled) + saves on Money Plan tab
              </span>
            </div>
          )}
      </div>
    </form>
  );
};
