import React from 'react';
import { AlertTriangle, X, Zap } from 'lucide-react';

interface RunBriefingModalProps {
  isOpen: boolean;
  currentTradingDate: string;
  hasExistingTodaySession: boolean;
  alsoRefreshNews: boolean;
  onToggleRefreshNews: (checked: boolean) => void;
  onClose: () => void;
  onConfirm: () => void;
}

export const RunBriefingModal: React.FC<RunBriefingModalProps> = ({
  isOpen,
  currentTradingDate,
  hasExistingTodaySession,
  alsoRefreshNews,
  onToggleRefreshNews,
  onClose,
  onConfirm,
}) => {
  if (!isOpen) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/80 backdrop-blur-sm p-4">
      <div className="w-full max-w-md rounded-2xl border border-slate-700 bg-slate-900 p-5 shadow-2xl space-y-4">
        <div className="flex items-start justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-emerald-500/15 border border-emerald-500/35 text-emerald-400">
              <Zap className="h-4 w-4" />
            </div>
            <div>
              <h3 className="text-base font-bold text-white leading-tight">
                Run Manual Briefing
              </h3>
              {currentTradingDate && (
                <p className="text-[11px] font-mono text-slate-400 mt-0.5">
                  US Trading Date: {currentTradingDate}
                </p>
              )}
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1 text-slate-400 hover:bg-slate-800 hover:text-white transition"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {hasExistingTodaySession ? (
          <div className="rounded-xl border border-amber-500/40 bg-amber-500/10 p-3 text-xs text-amber-200 flex items-start gap-2.5 leading-relaxed">
            <AlertTriangle className="h-4 w-4 text-amber-400 shrink-0 mt-0.5" />
            <div>
              A briefing session for{' '}
              <strong className="font-mono text-amber-100">{currentTradingDate}</strong>{' '}
              already exists. Running this will{' '}
              <strong className="text-amber-100">
                overwrite today&apos;s Daily Advice and reset today&apos;s chat history
              </strong>
              .
            </div>
          </div>
        ) : (
          <p className="text-xs sm:text-sm text-slate-300 leading-relaxed">
            Generate a fresh AI portfolio briefing
            {currentTradingDate ? ` for ${currentTradingDate}` : ''} using your current holdings and news.
          </p>
        )}

        <label className="flex items-start gap-3 rounded-xl border border-slate-800 bg-slate-950/75 p-3.5 cursor-pointer hover:border-slate-700 transition">
          <input
            type="checkbox"
            checked={alsoRefreshNews}
            onChange={(e) => onToggleRefreshNews(e.target.checked)}
            className="mt-0.5 h-4 w-4 accent-emerald-500 shrink-0"
          />
          <div>
            <div className="text-xs font-bold text-white">Also refresh news first</div>
            <p className="mt-0.5 text-[11px] text-slate-400 leading-snug">
              Scrapes &amp; AI-summarizes the latest headlines for your holdings first, then runs the briefing based on that refreshed news.
            </p>
          </div>
        </label>

        <div className="flex items-center justify-end gap-2.5 pt-1">
          <button
            type="button"
            onClick={onClose}
            className="rounded-xl border border-slate-700 bg-slate-800 px-4 py-2 text-xs font-bold text-slate-200 hover:bg-slate-700 transition"
          >
            Cancel
          </button>
          <button
            type="button"
            onClick={onConfirm}
            className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-500 px-4 py-2 text-xs font-bold text-slate-950 hover:bg-emerald-400 transition"
          >
            <Zap className="h-3.5 w-3.5" />
            {alsoRefreshNews
              ? 'Refresh News & Run Briefing'
              : hasExistingTodaySession
              ? 'Overwrite & Run Briefing'
              : 'Run Briefing'}
          </button>
        </div>
      </div>
    </div>
  );
};
