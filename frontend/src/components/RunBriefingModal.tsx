import React from 'react';
import { AlertTriangle, Zap } from './icons';
import { ModalActions, ModalShell } from './ModalShell';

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
}) => (
  <ModalShell
    open={isOpen}
    onClose={onClose}
    maxWidthClass="max-w-md"
    icon={<Zap className="h-4 w-4" />}
    title="Run Manual Briefing"
    subtitle={
      currentTradingDate ? (
        <span className="font-mono t11">US Trading Date: {currentTradingDate}</span>
      ) : undefined
    }
    headerClassName="px-5 pt-5 pb-3"
    bodyClassName="px-5 pb-5 space-y-4"
  >
    {hasExistingTodaySession ? (
      <div className="rounded-xl border border-amber-500/40 bg-amber-500/10 p-3 text-xs text-amber-200 flex items-start gap-2.5 leading-relaxed">
        <AlertTriangle className="h-4 w-4 text-amber-400 shrink-0 mt-0.5" />
        <div>
          A briefing session for{' '}
          <strong className="font-mono text-amber-100">{currentTradingDate}</strong> already exists.
          Running this will{' '}
          <strong className="text-amber-100">
            overwrite today&apos;s Daily Advice and reset today&apos;s chat history
          </strong>
          .
        </div>
      </div>
    ) : (
      <p className="text-xs sm:text-sm text-slate-300 leading-relaxed">
        Generate a fresh AI portfolio briefing
        {currentTradingDate ? ` for ${currentTradingDate}` : ''} using your current holdings and
        news.
      </p>
    )}

    <label className="flex items-start gap-3 box bg-slate-950/75 p-3.5 cursor-pointer hover:border-slate-700 transition">
      <input
        type="checkbox"
        checked={alsoRefreshNews}
        onChange={(e) => onToggleRefreshNews(e.target.checked)}
        className="mt-0.5 h-4 w-4 accent-emerald-500 shrink-0"
      />
      <div>
        <div className="text-xs font-bold text-white">Also refresh news first</div>
        <p className="mt-0.5 t11 text-slate-400 leading-snug">
          Scrapes &amp; AI-summarizes the latest headlines for your holdings first, then runs the
          briefing based on that refreshed news.
        </p>
      </div>
    </label>

    <ModalActions
      onCancel={onClose}
      submitType="button"
      onSubmitClick={onConfirm}
      className="flex items-center justify-end gap-2.5 pt-1"
      submitLabel={
        <>
          <Zap className="ico-sm" />
          {alsoRefreshNews
            ? 'Refresh News & Run Briefing'
            : hasExistingTodaySession
            ? 'Overwrite & Run Briefing'
            : 'Run Briefing'}
        </>
      }
    />
  </ModalShell>
);
