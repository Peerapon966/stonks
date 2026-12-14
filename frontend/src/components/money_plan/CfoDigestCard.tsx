import React, { useEffect, useState } from 'react';
import { Bot, CalendarClock, ChevronDown, Loader2, Send, Sparkles } from 'lucide-react';
import {
  Currency,
  formatCompactThbMoney,
  formatDateTimeInTz,
  MoneyPlanDigest,
  MoneyPlanDigestScheduleStatus,
} from '../../api';
import { MarkdownRenderer } from '../MarkdownRenderer';

interface CfoDigestCardProps {
  digests: MoneyPlanDigest[];
  currency: Currency;
  fxRate: number;
  userTimezone: string;
  lineConfigured: boolean;
  weeklySchedule?: MoneyPlanDigestScheduleStatus;
  isRunning: boolean;
  onRunReview: (sendLine: boolean) => Promise<void>;
  onOpenScheduleSettings: () => void;
}

function digestBadge(type: string): { label: string; cls: string } {
  if (type === 'weekly') {
    return {
      label: 'Weekly Calm Pulse',
      cls: 'border-emerald-500/35 bg-emerald-500/15 text-emerald-300',
    };
  }
  if (type === 'line_plan') {
    return {
      label: 'LINE !plan',
      cls: 'border-sky-500/35 bg-sky-500/15 text-sky-300',
    };
  }
  return {
    label: 'CFO Plan Review',
    cls: 'border-violet-500/35 bg-violet-500/15 text-violet-300',
  };
}

export const CfoDigestCard: React.FC<CfoDigestCardProps> = ({
  digests,
  currency,
  fxRate,
  userTimezone,
  lineConfigured,
  weeklySchedule,
  isRunning,
  onRunReview,
  onOpenScheduleSettings,
}) => {
  const [selectedId, setSelectedId] = useState<number | null>(
    digests.length > 0 ? digests[0].id : null
  );
  const [alsoPushLine, setAlsoPushLine] = useState(false);

  // Automatically focus newest digest whenever a fresh one arrives
  useEffect(() => {
    if (digests.length > 0) {
      setSelectedId(digests[0].id);
    }
  }, [digests.length > 0 ? digests[0].id : null]);

  const activeDigest =
    digests.find((d) => d.id === selectedId) || (digests.length > 0 ? digests[0] : null);

  return (
    <section className="rounded-2xl border border-slate-800/90 bg-slate-900/75 p-5 shadow-lg">
      {/* Header Row */}
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <Bot className="h-4 w-4 text-emerald-400" />
            <h2 className="text-sm font-bold text-white">AI Personal CFO &amp; Weekly Pulse</h2>
            {weeklySchedule && (
              <button
                type="button"
                onClick={onOpenScheduleSettings}
                title="Configure Weekly Money Plan Digest schedule"
                className="inline-flex items-center gap-1 rounded-full border border-slate-700/80 bg-slate-950/80 px-2.5 py-0.5 text-[11px] font-medium text-slate-300 hover:border-emerald-500/40 hover:text-emerald-300 transition"
              >
                <CalendarClock className="h-3 w-3 text-emerald-400" />
                <span>
                  {weeklySchedule.enabled
                    ? `Weekly: ${weeklySchedule.schedule_label}`
                    : 'Weekly Pulse Paused'}
                </span>
              </button>
            )}
          </div>
          <p className="mt-0.5 text-xs text-slate-400">
            Calm once-a-week progress pulse + on-demand holistic audit (or send{' '}
            <code className="rounded bg-slate-800 px-1 py-0.5 font-mono text-[11px] text-emerald-300">
              !plan
            </code>{' '}
            on LINE)
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          {lineConfigured && (
            <label
              title="One-time option: also send a copy to LINE when you click Run CFO Plan Review right now (your Sunday Weekly Pulse already sends to LINE automatically)"
              className="inline-flex items-center gap-1.5 text-xs text-slate-300 cursor-pointer select-none"
            >
              <input
                type="checkbox"
                checked={alsoPushLine}
                onChange={(e) => setAlsoPushLine(e.target.checked)}
                className="h-3.5 w-3.5 accent-emerald-500"
              />
              <Send className="h-3 w-3 text-emerald-400" />
              <span>Also send this run to LINE</span>
            </label>
          )}

          <button
            type="button"
            disabled={isRunning}
            onClick={() => onRunReview(lineConfigured && alsoPushLine)}
            className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-500/15 border border-emerald-500/40 px-3.5 py-2 text-xs font-bold text-emerald-300 hover:bg-emerald-500/25 disabled:opacity-50 transition"
          >
            {isRunning ? (
              <>
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
                <span>Running CFO Review...</span>
              </>
            ) : (
              <>
                <Sparkles className="h-3.5 w-3.5" />
                <span>Run CFO Plan Review</span>
              </>
            )}
          </button>
        </div>
      </div>

      {/* Live Running Banner */}
      {isRunning && (
        <div className="mt-4 flex items-center gap-2.5 rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-4 py-3 text-xs text-emerald-200">
          <Loader2 className="h-4 w-4 animate-spin text-emerald-400 shrink-0" />
          <span>
            Auditing your Total Net Worth, Emergency Runway, Next Month&apos;s DCA, and Thai Tax / PVD tradeoffs...
          </span>
        </div>
      )}

      {/* Body */}
      {!activeDigest && !isRunning ? (
        <div className="mt-4 rounded-xl border border-dashed border-slate-800 bg-slate-950/50 px-4 py-6 text-center text-xs text-slate-400">
          No CFO digest generated yet. Your calm weekly pulse arrives automatically on schedule, or click{' '}
          <strong className="text-slate-200">Run CFO Plan Review</strong> anytime for an on-demand wealth &amp; Thai tax/PVD audit.
        </div>
      ) : (
        activeDigest && (
          <div className="mt-4 rounded-xl border border-slate-800/90 bg-slate-950/70 p-4">
            {/* Metadata & History Switcher */}
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800/80 pb-3 mb-3">
              <div className="flex flex-wrap items-center gap-2 text-xs">
                <span
                  className={`rounded-full border px-2.5 py-0.5 text-[11px] font-bold ${
                    digestBadge(activeDigest.digest_type).cls
                  }`}
                >
                  {digestBadge(activeDigest.digest_type).label}
                </span>
                <span className="font-mono text-[11px] text-slate-400">
                  {formatDateTimeInTz(activeDigest.created_at, userTimezone)}
                </span>
                <span className="text-slate-600">·</span>
                <span className="font-mono text-[11px] text-slate-400">
                  NW {formatCompactThbMoney(activeDigest.total_net_worth_thb, currency, fxRate)} (
                  {activeDigest.goal_progress_pct.toFixed(1)}%)
                </span>
                {activeDigest.sent_to_line && (
                  <span className="rounded bg-emerald-500/15 px-1.5 py-0.5 text-[10px] font-bold text-emerald-300">
                    Sent to LINE
                  </span>
                )}
              </div>

              {digests.length > 1 && (
                <div className="relative">
                  <select
                    aria-label="Select past CFO digest"
                    value={activeDigest.id}
                    onChange={(e) => setSelectedId(Number(e.target.value))}
                    className="appearance-none cursor-pointer rounded-lg border border-slate-700 bg-slate-900 pl-2.5 pr-7 py-1 text-[11px] font-mono text-slate-200 focus:border-emerald-500 focus:outline-none"
                  >
                    {digests.map((d) => (
                      <option key={d.id} value={d.id}>
                        {formatDateTimeInTz(d.created_at, userTimezone)} ·{' '}
                        {digestBadge(d.digest_type).label}
                      </option>
                    ))}
                  </select>
                  <ChevronDown className="pointer-events-none absolute right-2 top-1/2 h-3 w-3 -translate-y-1/2 text-slate-400" />
                </div>
              )}
            </div>

            <MarkdownRenderer
              content={activeDigest.markdown_content}
              className="text-xs sm:text-sm text-slate-200 leading-relaxed"
            />

            <div className="mt-3 pt-2 border-t border-slate-800/60 flex items-center justify-between text-[11px] text-slate-500">
              <span>Model: {activeDigest.model_used}</span>
              <span>Decision-support insight — verify tax rules before filing</span>
            </div>
          </div>
        )
      )}
    </section>
  );
};
