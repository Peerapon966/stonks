import React, { useEffect, useState } from 'react';
import { Bot, CalendarClock, Loader2, Sparkles } from '../icons';
import {
  Currency,
  formatCompactThbMoney,
  formatDateTimeInTz,
  MoneyPlanDigest,
  MoneyPlanDigestScheduleStatus,
} from '../../api';
import { MarkdownRenderer } from '../MarkdownRenderer';
import { StyledSelect } from '../StyledSelect';

interface CfoDigestCardProps {
  digests: MoneyPlanDigest[];
  currency: Currency;
  fxRate: number;
  userTimezone: string;
  weeklySchedule?: MoneyPlanDigestScheduleStatus;
  isRunning: boolean;
  onRunReview: () => Promise<void>;
  onOpenScheduleSettings: () => void;
}

const DIGEST_BADGES: Record<string, { label: string; cls: string }> = {
  weekly: { label: 'Weekly Calm Pulse', cls: 'border-emerald-500/35 bg-emerald-500/15 text-emerald-300' },
  line_plan: { label: 'LINE !plan', cls: 'border-sky-500/35 bg-sky-500/15 text-sky-300' },
};
const DEFAULT_BADGE = { label: 'CFO Plan Review', cls: 'border-violet-500/35 bg-violet-500/15 text-violet-300' };
const getDigestBadge = (type: string) => DIGEST_BADGES[type] || DEFAULT_BADGE;

export const CfoDigestCard: React.FC<CfoDigestCardProps> = ({
  digests,
  currency,
  fxRate,
  userTimezone,
  weeklySchedule,
  isRunning,
  onRunReview,
  onOpenScheduleSettings,
}) => {
  const newestId = digests[0]?.id ?? null;
  const [selectedId, setSelectedId] = useState<number | null>(newestId);

  useEffect(() => {
    if (newestId !== null) setSelectedId(newestId);
  }, [newestId]);

  const activeDigest = digests.find((d) => d.id === selectedId) || digests[0] || null;
  const activeBadge = activeDigest ? getDigestBadge(activeDigest.digest_type) : DEFAULT_BADGE;

  return (
    <section className="card p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="row-w">
            <Bot className="h-4 w-4 text-emerald-400" />
            <h2 className="text-sm font-bold text-white">AI Personal CFO &amp; Weekly Pulse</h2>
            {weeklySchedule && (
              <button
                type="button"
                onClick={onOpenScheduleSettings}
                title="Configure Weekly Money Plan Digest schedule"
                className="inline-flex items-center gap-1 rounded-full border border-slate-700/80 bg-slate-950/80 px-2.5 py-0.5 t11 font-medium text-slate-300 hover:border-emerald-500/40 hover:text-emerald-300 transition"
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
            <code className="rounded bg-slate-800 px-1 py-0.5 font-mono t11 text-emerald-300">
              !plan
            </code>{' '}
            on LINE)
          </p>
        </div>

        <button
          type="button"
          disabled={isRunning}
          onClick={() => onRunReview()}
          className="iflex rounded-xl bg-emerald-500/15 border border-emerald-500/40 px-3.5 py-2 text-xs font-bold text-emerald-300 hover:bg-emerald-500/25 disabled:opacity-50 transition"
        >
          {isRunning ? <Loader2 className="ico-sm animate-spin" /> : <Sparkles className="ico-sm" />}
          <span>{isRunning ? 'Running CFO Review...' : 'Run CFO Plan Review'}</span>
        </button>
      </div>

      {isRunning && (
        <div className="mt-4 row gap-2.5 rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-4 py-3 text-xs text-emerald-200">
          <Loader2 className="h-4 w-4 animate-spin text-emerald-400 shrink-0" />
          <span>
            Auditing your Total Net Worth, Emergency Runway, Next Month&apos;s DCA, and Thai Tax /
            PVD tradeoffs...
          </span>
        </div>
      )}

      {!activeDigest && !isRunning ? (
        <div className="mt-4 box-dashed bg-slate-950/50 px-4 py-6 text-center text-xs text-slate-400">
          No CFO digest generated yet. Your calm weekly pulse arrives automatically on schedule, or
          click <strong className="text-slate-200">Run CFO Plan Review</strong> anytime for an
          on-demand wealth &amp; Thai tax/PVD audit.
        </div>
      ) : (
        activeDigest && (
          <div className="mt-4 rounded-xl border border-slate-800/90 bg-slate-950/70 p-4">
            <div className="row-bw border-b border-slate-800/80 pb-3 mb-3">
              <div className="row-w text-xs">
                <span className={`rounded-full border px-2.5 py-0.5 t11 font-bold ${activeBadge.cls}`}>
                  {activeBadge.label}
                </span>
                <span className="font-mono t11 text-slate-400">
                  {formatDateTimeInTz(activeDigest.created_at, userTimezone)}
                </span>
                <span className="text-slate-600">·</span>
                <span className="font-mono t11 text-slate-400">
                  NW {formatCompactThbMoney(activeDigest.total_net_worth_thb, currency, fxRate)} (
                  {activeDigest.goal_progress_pct.toFixed(1)}%)
                </span>
                {activeDigest.sent_to_line && (
                  <span className="rounded bg-emerald-500/15 px-1.5 py-0.5 t10 font-bold text-emerald-300">
                    Sent to LINE
                  </span>
                )}
              </div>

              {digests.length > 1 && (
                <StyledSelect
                  aria-label="Select past CFO digest"
                  chevronClassName="right-2 h-3 w-3 text-slate-400"
                  value={activeDigest.id}
                  onChange={(e) => setSelectedId(Number(e.target.value))}
                  className="cursor-pointer btn-dark pl-2.5 pr-7 py-1 t11 font-mono text-slate-200 focus:border-emerald-500 focus:outline-none"
                >
                  {digests.map((d) => (
                    <option key={d.id} value={d.id}>
                      {formatDateTimeInTz(d.created_at, userTimezone)} · {getDigestBadge(d.digest_type).label}
                    </option>
                  ))}
                </StyledSelect>
              )}
            </div>

            <MarkdownRenderer
              content={activeDigest.markdown_content}
              className="text-xs sm:text-sm text-slate-200 leading-relaxed"
            />

            <div className="mt-3 pt-2 border-t border-slate-800/60 flex items-center justify-between t11 text-slate-500">
              <span>Model: {activeDigest.model_used}</span>
              <span>Decision-support insight — verify tax rules before filing</span>
            </div>
          </div>
        )
      )}
    </section>
  );
};
