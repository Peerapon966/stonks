import React, { useEffect, useMemo, useState } from 'react';
import { Moon, Sun, Sunrise, Sunset } from './icons';
import { UsMarketSessionState, UsMarketStatus } from '../api';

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

function formatDuration(diffMs: number): string | null {
  if (!Number.isFinite(diffMs) || diffMs <= 0) return null;
  const totalMins = Math.ceil(diffMs / 60_000);
  const days = Math.floor(totalMins / 1440);
  const hours = Math.floor((totalMins % 1440) / 60);
  const mins = totalMins % 60;
  return days > 0 ? `${days}d ${hours}h` : hours > 0 ? `${hours}h ${mins}m` : `${mins}m`;
}

const STATE_META: Record<UsMarketSessionState, { icon: React.FC<{ className?: string }>; className: string }> = {
  open: { icon: Sun, className: 'text-emerald-400 drop-shadow-[0_0_6px_rgba(52,211,153,0.45)]' },
  pre_market: { icon: Sunrise, className: 'text-amber-400' },
  after_hours: { icon: Sunset, className: 'text-sky-400' },
  closed: { icon: Moon, className: 'text-slate-500' },
};

export const MarketStatusBadge: React.FC<{ marketStatus?: UsMarketStatus | null }> = React.memo(
  ({ marketStatus }) => {
    const [now, setNow] = useState(() => new Date());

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
      const parts = Object.fromEntries(NY_PARTS_FMT.formatToParts(now).map((p) => [p.type, p.value]));
      const dateIso = `${parts.year}-${parts.month}-${parts.day}`;
      const hour = Number(parts.hour) % 24;
      const minute = Number(parts.minute);
      const mins = hour * 60 + minute;
      const nyTime = `${String(hour).padStart(2, '0')}:${String(minute).padStart(2, '0')} ${parts.timeZoneName || 'ET'}`;
      const isWeekend = parts.weekday === 'Sat' || parts.weekday === 'Sun';
      const holiday = marketStatus?.ny_date === dateIso ? marketStatus.holiday_name : null;

      let sessionState: UsMarketSessionState = 'closed';
      let label = 'US Market Closed';
      if (isWeekend) label = 'US Market Closed (Weekend)';
      else if (holiday) label = `US Market Closed (${holiday})`;
      else if (mins >= 570 && mins < 960) {
        sessionState = 'open';
        label = 'US Market Open';
      } else if (mins >= 240 && mins < 570) {
        sessionState = 'pre_market';
        label = 'US Pre-Market';
      } else if (mins >= 960 && mins < 1200) {
        sessionState = 'after_hours';
        label = 'US After-Hours';
      }

      const nowMs = now.getTime();
      let countdown: string | null = null;
      if (sessionState === 'open') {
        const closeMs = marketStatus?.closes_at_iso
          ? new Date(marketStatus.closes_at_iso).getTime()
          : nowMs + (960 - mins) * 60_000;
        const dur = formatDuration(closeMs - nowMs);
        if (dur) countdown = `Closes in ${dur}`;
      } else if (marketStatus?.next_open_iso) {
        const dur = formatDuration(new Date(marketStatus.next_open_iso).getTime() - nowMs);
        if (dur) countdown = `Opens in ${dur}`;
      }

      return { state: sessionState, tooltip: [label, nyTime, countdown].filter(Boolean).join(' · ') };
    }, [now, marketStatus]);

    const { icon: Icon, className } = STATE_META[state];
    return (
      <span
        title={tooltip}
        aria-label={tooltip}
        className={`inline-flex items-center justify-center shrink-0 ${className}`}
      >
        <Icon className="ico-sm" />
      </span>
    );
  }
);
