import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Moon, Sun, Sunrise, Sunset } from 'lucide-react';
import { UsMarketSessionState, UsMarketStatus } from '../api';

interface MarketStatusBadgeProps {
  marketStatus?: UsMarketStatus | null;
  userTimezone?: string;
  compact?: boolean;
}

interface ComputedMarketView {
  state: UsMarketSessionState;
  shortLabel: string;
  fullLabel: string;
  reason: string;
  nyTimeStr: string;
  countdownLabel: string | null;
  targetLocalStr: string | null;
}

function getNyParts(now: Date): {
  dateIso: string;
  weekday: string;
  hour: number;
  minute: number;
  tzShort: string;
} {
  const parts = new Intl.DateTimeFormat('en-US', {
    timeZone: 'America/New_York',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    weekday: 'short',
    hour: '2-digit',
    minute: '2-digit',
    hourCycle: 'h23',
    timeZoneName: 'short',
  }).formatToParts(now);

  const get = (type: string) => parts.find((p) => p.type === type)?.value || '';
  const hour = Number(get('hour')) % 24;
  const minute = Number(get('minute'));
  return {
    dateIso: `${get('year')}-${get('month')}-${get('day')}`,
    weekday: get('weekday'),
    hour,
    minute,
    tzShort: get('timeZoneName') || 'ET',
  };
}

function formatDuration(diffMs: number): string | null {
  if (!Number.isFinite(diffMs) || diffMs <= 0) return null;
  const totalMins = Math.ceil(diffMs / 60_000);
  const days = Math.floor(totalMins / (60 * 24));
  const hours = Math.floor((totalMins % (60 * 24)) / 60);
  const mins = totalMins % 60;
  if (days > 0) return `${days}d ${hours}h`;
  if (hours > 0) return `${hours}h ${mins}m`;
  return `${mins}m`;
}

function formatLocalTime(iso: string | null | undefined, tz: string): string | null {
  if (!iso) return null;
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return null;
  try {
    return new Intl.DateTimeFormat('en-US', {
      timeZone: tz,
      weekday: 'short',
      hour: '2-digit',
      minute: '2-digit',
      hourCycle: 'h23',
    }).format(dt);
  } catch {
    return new Intl.DateTimeFormat('en-US', {
      weekday: 'short',
      hour: '2-digit',
      minute: '2-digit',
      hourCycle: 'h23',
    }).format(dt);
  }
}

function computeMarketView(
  now: Date,
  backendStatus?: UsMarketStatus | null,
  userTimezone = 'Asia/Bangkok'
): ComputedMarketView {
  const ny = getNyParts(now);
  const nyTimeStr = `${String(ny.hour).padStart(2, '0')}:${String(ny.minute).padStart(2, '0')} ${ny.tzShort}`;
  const isWeekend = ny.weekday === 'Sat' || ny.weekday === 'Sun';
  const holidayName =
    backendStatus && backendStatus.ny_date === ny.dateIso
      ? backendStatus.holiday_name
      : null;
  const mins = ny.hour * 60 + ny.minute;

  let state: UsMarketSessionState;
  let shortLabel: string;
  let fullLabel: string;
  let reason: string;

  if (isWeekend) {
    state = 'closed';
    shortLabel = 'Closed';
    fullLabel = 'US Market Closed';
    reason = 'Weekend';
  } else if (holidayName) {
    state = 'closed';
    shortLabel = 'Closed';
    fullLabel = 'US Market Closed';
    reason = holidayName;
  } else if (mins >= 9 * 60 + 30 && mins < 16 * 60) {
    state = 'open';
    shortLabel = 'Open';
    fullLabel = 'US Market Open';
    reason = 'Regular Session';
  } else if (mins >= 4 * 60 && mins < 9 * 60 + 30) {
    state = 'pre_market';
    shortLabel = 'Pre-Mkt';
    fullLabel = 'US Pre-Market';
    reason = 'Extended Hours';
  } else if (mins >= 16 * 60 && mins < 20 * 60) {
    state = 'after_hours';
    shortLabel = 'After-Hrs';
    fullLabel = 'US After-Hours';
    reason = 'Extended Hours';
  } else {
    state = 'closed';
    shortLabel = 'Closed';
    fullLabel = 'US Market Closed';
    reason = 'Overnight';
  }

  let countdownLabel: string | null = null;
  let targetLocalStr: string | null = null;
  const nowMs = now.getTime();

  if (state === 'open') {
    const closeMs = backendStatus?.closes_at_iso
      ? new Date(backendStatus.closes_at_iso).getTime()
      : nowMs + (16 * 60 - mins) * 60_000;
    const dur = formatDuration(closeMs - nowMs);
    if (dur) countdownLabel = `Closes in ${dur}`;
    targetLocalStr = formatLocalTime(
      backendStatus?.closes_at_iso || new Date(closeMs).toISOString(),
      userTimezone
    );
  } else if (backendStatus?.next_open_iso) {
    const openMs = new Date(backendStatus.next_open_iso).getTime();
    if (openMs > nowMs) {
      const dur = formatDuration(openMs - nowMs);
      if (dur) countdownLabel = `Opens in ${dur}`;
      targetLocalStr = formatLocalTime(backendStatus.next_open_iso, userTimezone);
    }
  } else if (state === 'pre_market') {
    const openMs = nowMs + (9 * 60 + 30 - mins) * 60_000;
    const dur = formatDuration(openMs - nowMs);
    if (dur) countdownLabel = `Opens in ${dur}`;
    targetLocalStr = formatLocalTime(new Date(openMs).toISOString(), userTimezone);
  }

  return {
    state,
    shortLabel,
    fullLabel,
    reason,
    nyTimeStr,
    countdownLabel,
    targetLocalStr,
  };
}

const STATE_STYLES: Record<
  UsMarketSessionState,
  {
    pill: string;
    dot: string;
    pulse: boolean;
    icon: React.FC<{ className?: string }>;
    badgeText: string;
  }
> = {
  open: {
    pill: 'border-emerald-500/35 bg-emerald-500/12 text-emerald-300 hover:bg-emerald-500/20',
    dot: 'bg-emerald-400',
    pulse: true,
    icon: Sun,
    badgeText: 'text-emerald-300',
  },
  pre_market: {
    pill: 'border-amber-500/35 bg-amber-500/12 text-amber-300 hover:bg-amber-500/20',
    dot: 'bg-amber-400',
    pulse: true,
    icon: Sunrise,
    badgeText: 'text-amber-300',
  },
  after_hours: {
    pill: 'border-sky-500/35 bg-sky-500/12 text-sky-300 hover:bg-sky-500/20',
    dot: 'bg-sky-400',
    pulse: false,
    icon: Sunset,
    badgeText: 'text-sky-300',
  },
  closed: {
    pill: 'border-slate-800 bg-slate-900/90 text-slate-400 hover:border-slate-700 hover:text-slate-200',
    dot: 'bg-slate-500',
    pulse: false,
    icon: Moon,
    badgeText: 'text-slate-300',
  },
};

export const MarketStatusBadge: React.FC<MarketStatusBadgeProps> = ({
  marketStatus,
  userTimezone = 'Asia/Bangkok',
  compact = false,
}) => {
  const [now, setNow] = useState<Date>(() => new Date());
  const [open, setOpen] = useState(false);
  const containerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const id = setInterval(() => setNow(new Date()), 30_000);
    return () => clearInterval(id);
  }, []);

  useEffect(() => {
    if (!open) return;
    const onOutside = (e: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    const onEsc = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setOpen(false);
    };
    document.addEventListener('mousedown', onOutside);
    document.addEventListener('keydown', onEsc);
    return () => {
      document.removeEventListener('mousedown', onOutside);
      document.removeEventListener('keydown', onEsc);
    };
  }, [open]);

  const view = useMemo(
    () => computeMarketView(now, marketStatus, userTimezone),
    [now, marketStatus, userTimezone]
  );

  const style = STATE_STYLES[view.state];
  const Icon = style.icon;
  const tooltip = [
    `${view.fullLabel} (${view.reason})`,
    `NY: ${view.nyTimeStr}`,
    view.countdownLabel
      ? `${view.countdownLabel}${view.targetLocalStr ? ` · ${view.targetLocalStr}` : ''}`
      : null,
  ]
    .filter(Boolean)
    .join(' · ');

  return (
    <div ref={containerRef} className="relative">
      <button
        type="button"
        onClick={() => setOpen((prev) => !prev)}
        title={tooltip}
        aria-label={tooltip}
        aria-expanded={open}
        className={`inline-flex items-center justify-center rounded-xl border transition ${
          compact ? 'h-9 px-2 gap-1.5' : 'h-9 px-2.5 gap-1.5 text-xs font-bold'
        } ${style.pill}`}
      >
        <span className="relative flex h-2 w-2 shrink-0">
          {style.pulse && (
            <span
              className={`absolute inline-flex h-full w-full rounded-full opacity-75 animate-ping ${style.dot}`}
            />
          )}
          <span className={`relative inline-flex h-2 w-2 rounded-full ${style.dot}`} />
        </span>
        <Icon className="h-3.5 w-3.5 shrink-0" />
        {!compact && <span className="hidden xl:inline whitespace-nowrap">{view.shortLabel}</span>}
      </button>

      {open && (
        <div
          role="dialog"
          aria-label="US Market Hours"
          className="absolute right-0 mt-2 w-64 rounded-xl border border-slate-800 bg-slate-950/98 p-3.5 text-xs shadow-2xl backdrop-blur-md z-50"
        >
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Icon className={`h-4 w-4 ${style.badgeText}`} />
              <span className={`font-bold ${style.badgeText}`}>{view.fullLabel}</span>
            </div>
            <span className="rounded-md border border-slate-800 bg-slate-900 px-1.5 py-0.5 text-[10px] font-semibold text-slate-400">
              NYSE / NASDAQ
            </span>
          </div>

          <div className="mt-2.5 space-y-1.5 text-[11px] text-slate-300">
            <div className="flex items-center justify-between">
              <span className="text-slate-500">Session</span>
              <span className="font-semibold text-slate-200">{view.reason}</span>
            </div>
            <div className="flex items-center justify-between">
              <span className="text-slate-500">New York</span>
              <span className="font-mono text-slate-200">{view.nyTimeStr}</span>
            </div>
            {view.countdownLabel && (
              <div className="flex items-center justify-between">
                <span className="text-slate-500">
                  {view.state === 'open' ? 'Closes' : 'Next Open'}
                </span>
                <span className="font-mono font-semibold text-slate-100">
                  {view.countdownLabel.replace(/^(Opens|Closes) in /, '')}
                  {view.targetLocalStr ? ` (${view.targetLocalStr})` : ''}
                </span>
              </div>
            )}
          </div>

          <div className="mt-2.5 border-t border-slate-800/80 pt-2 text-[10px] text-slate-500">
            Regular hours: Mon–Fri 09:30–16:00 ET
          </div>
        </div>
      )}
    </div>
  );
};
