import React, { useEffect, useMemo, useState } from 'react';
import { Moon, Sun, Sunrise, Sunset } from 'lucide-react';
import { UsMarketSessionState, UsMarketStatus } from '../api';

interface MarketStatusBadgeProps {
  marketStatus?: UsMarketStatus | null;
}

const NY_PARTS_FMT = new Intl.DateTimeFormat('en-US', {
  timeZone: 'America/New_York',
  year: 'numeric',
  month: '2-digit',
  day: '2-digit',
  weekday: 'short',
  hour: '2-digit',
  minute: '2-digit',
  hourCycle: 'h23',
  timeZoneName: 'short',
});

function getNyParts(now: Date) {
  const parts = NY_PARTS_FMT.formatToParts(now);

  const get = (type: string) => parts.find((p) => p.type === type)?.value || '';
  return {
    dateIso: `${get('year')}-${get('month')}-${get('day')}`,
    weekday: get('weekday'),
    hour: Number(get('hour')) % 24,
    minute: Number(get('minute')),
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

const STATE_META: Record<
  UsMarketSessionState,
  {
    icon: React.FC<{ className?: string }>;
    className: string;
  }
> = {
  open: {
    icon: Sun,
    className: 'text-emerald-400 drop-shadow-[0_0_6px_rgba(52,211,153,0.45)]',
  },
  pre_market: {
    icon: Sunrise,
    className: 'text-amber-400',
  },
  after_hours: {
    icon: Sunset,
    className: 'text-sky-400',
  },
  closed: {
    icon: Moon,
    className: 'text-slate-500',
  },
};

export const MarketStatusBadge: React.FC<MarketStatusBadgeProps> = React.memo(({ marketStatus }) => {
  const [now, setNow] = useState<Date>(() => new Date());

  useEffect(() => {
    const tick = () => {
      if (!document.hidden) setNow(new Date());
    };
    const id = setInterval(tick, 30_000);
    document.addEventListener('visibilitychange', tick);
    return () => {
      clearInterval(id);
      document.removeEventListener('visibilitychange', tick);
    };
  }, []);

  const { state, tooltip } = useMemo(() => {
    const ny = getNyParts(now);
    const nyTime = `${String(ny.hour).padStart(2, '0')}:${String(ny.minute).padStart(2, '0')} ${ny.tzShort}`;
    const isWeekend = ny.weekday === 'Sat' || ny.weekday === 'Sun';
    const holiday =
      marketStatus && marketStatus.ny_date === ny.dateIso ? marketStatus.holiday_name : null;
    const mins = ny.hour * 60 + ny.minute;

    let sessionState: UsMarketSessionState = 'closed';
    let label = 'US Market Closed';

    if (isWeekend) {
      label = 'US Market Closed (Weekend)';
    } else if (holiday) {
      label = `US Market Closed (${holiday})`;
    } else if (mins >= 9 * 60 + 30 && mins < 16 * 60) {
      sessionState = 'open';
      label = 'US Market Open';
    } else if (mins >= 4 * 60 && mins < 9 * 60 + 30) {
      sessionState = 'pre_market';
      label = 'US Pre-Market';
    } else if (mins >= 16 * 60 && mins < 20 * 60) {
      sessionState = 'after_hours';
      label = 'US After-Hours';
    }

    let countdown: string | null = null;
    const nowMs = now.getTime();
    if (sessionState === 'open') {
      const closeMs = marketStatus?.closes_at_iso
        ? new Date(marketStatus.closes_at_iso).getTime()
        : nowMs + (16 * 60 - mins) * 60_000;
      const dur = formatDuration(closeMs - nowMs);
      if (dur) countdown = `Closes in ${dur}`;
    } else if (marketStatus?.next_open_iso) {
      const dur = formatDuration(new Date(marketStatus.next_open_iso).getTime() - nowMs);
      if (dur) countdown = `Opens in ${dur}`;
    }

    return {
      state: sessionState,
      tooltip: [label, nyTime, countdown].filter(Boolean).join(' · '),
    };
  }, [now, marketStatus]);

  const meta = STATE_META[state];
  const Icon = meta.icon;

  return (
    <span
      title={tooltip}
      aria-label={tooltip}
      className={`inline-flex items-center justify-center shrink-0 ${meta.className}`}
    >
      <Icon className="h-3.5 w-3.5" />
    </span>
  );
});
