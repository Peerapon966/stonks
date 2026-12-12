import React, { useEffect, useRef, useState } from 'react';
import { Sparkles, Wallet } from 'lucide-react';
import {
  Currency,
  DailySession,
  EquitySnapshotPoint,
  FxInfo,
  HoldingItem,
  PortfolioSummary,
  SessionListItem,
  TransactionModalPreset,
  TransactionRecord,
  WatchlistItem,
  WebSessionChatState,
} from '../api';
import { AdvisorBriefingCard } from '../components/overview/AdvisorBriefingCard';
import { PerformanceChart } from '../components/overview/PerformanceChart';
import { PortfolioOverviewCard } from '../components/overview/PortfolioOverviewCard';

interface OverviewPageProps {
  isVisible?: boolean;
  currency: Currency;
  userTimezone: string;
  configuredModel: string;
  aiServerReady: boolean;
  fx: FxInfo;
  isLoadingPortfolio: boolean;
  isLoadingBriefing: boolean;
  isRefreshingFx: boolean;
  summary: PortfolioSummary | null;
  holdings: HoldingItem[];
  watchlist: WatchlistItem[];
  equityHistory: EquitySnapshotPoint[];
  recentTransactions: TransactionRecord[];
  latestSession: DailySession | null;
  recentSessions: SessionListItem[];
  isRunningBriefing: boolean;
  isBriefingRefreshingNews: boolean;
  activeBriefingTradingDate?: string | null;
  liveWebChats?: Record<number, WebSessionChatState>;
  liveSyncedSessionEvent?: {
    seq: number;
    completed_request_id: string | null;
    session: DailySession;
  } | null;
  onRefreshFx: () => void;
  onOpenTransactionModal: (preset?: TransactionModalPreset) => void;
  onNavigateSettingsWatchlist: () => void;
  onPortfolioChanged: () => Promise<void>;
  onSessionUpdated: (session: DailySession) => void;
  onRefreshBriefing?: () => Promise<void> | void;
  onShowNotice?: (tone: 'amber' | 'rose' | 'emerald', message: string) => void;
}

export const OverviewPage: React.FC<OverviewPageProps> = ({
  isVisible = true,
  currency,
  userTimezone,
  configuredModel,
  aiServerReady,
  fx,
  isLoadingPortfolio,
  isLoadingBriefing,
  isRefreshingFx,
  summary,
  holdings,
  watchlist,
  equityHistory,
  recentTransactions,
  latestSession,
  recentSessions,
  isRunningBriefing,
  isBriefingRefreshingNews,
  activeBriefingTradingDate = null,
  liveWebChats = {},
  liveSyncedSessionEvent = null,
  onRefreshFx,
  onOpenTransactionModal,
  onNavigateSettingsWatchlist,
  onPortfolioChanged,
  onSessionUpdated,
  onRefreshBriefing,
  onShowNotice,
}) => {
  const [mobileTab, setMobileTab] = useState<'portfolio' | 'advisor'>('portfolio');
  const leftPaneScrollRef = useRef<HTMLDivElement>(null);
  const leftPaneScrollTopRef = useRef(0);
  const prevVisibleRef = useRef(isVisible);

  useEffect(() => {
    const justBecameVisible = isVisible && !prevVisibleRef.current;
    prevVisibleRef.current = isVisible;
    if (!justBecameVisible) return;
    const frame = requestAnimationFrame(() => {
      if (leftPaneScrollRef.current) {
        leftPaneScrollRef.current.scrollTop = leftPaneScrollTopRef.current;
      }
    });
    return () => cancelAnimationFrame(frame);
  }, [isVisible]);

  useEffect(() => {
    if (!isVisible || mobileTab !== 'portfolio') return;
    const frame = requestAnimationFrame(() => {
      if (leftPaneScrollRef.current) {
        leftPaneScrollRef.current.scrollTop = leftPaneScrollTopRef.current;
      }
    });
    return () => cancelAnimationFrame(frame);
  }, [mobileTab, isVisible]);

  return (
    <div className="mx-auto flex w-full max-w-[1600px] flex-1 min-h-0 flex-col overflow-hidden px-3.5 pt-3.5 pb-3 sm:px-6 sm:py-5">
      {/* Mobile Segmented Switcher (< 1024px) */}
      <div className="mb-3.5 flex shrink-0 rounded-xl border border-slate-800 bg-slate-900/90 p-1 lg:hidden">
        <button
          type="button"
          onClick={() => setMobileTab('portfolio')}
          className={`flex flex-1 items-center justify-center gap-2 rounded-lg py-2 text-xs font-semibold transition ${
            mobileTab === 'portfolio'
              ? 'bg-emerald-500 text-slate-950 shadow'
              : 'text-slate-400 hover:text-slate-200'
          }`}
        >
          <Wallet className="h-4 w-4" />
          Portfolio &amp; P&amp;L
        </button>
        <button
          type="button"
          onClick={() => setMobileTab('advisor')}
          className={`flex flex-1 items-center justify-center gap-2 rounded-lg py-2 text-xs font-semibold transition ${
            mobileTab === 'advisor'
              ? 'bg-emerald-500 text-slate-950 shadow'
              : 'text-slate-400 hover:text-slate-200'
          }`}
        >
          <Sparkles className="h-4 w-4" />
          AI Advice &amp; Chat
        </button>
      </div>

      {/* Main 2-Column Split Grid */}
      <div className="flex-1 min-h-0 grid grid-cols-1 gap-5 lg:grid-cols-12 overflow-hidden">
        <div
          ref={leftPaneScrollRef}
          onScroll={(e) => {
            if (e.currentTarget.clientHeight > 0) {
              leftPaneScrollTopRef.current = e.currentTarget.scrollTop;
            }
          }}
          className={`h-full min-h-0 overflow-y-auto pr-0.5 space-y-4 pb-4 lg:col-span-7 ${
            mobileTab === 'advisor' ? 'hidden lg:block' : 'block'
          }`}
        >
          <PortfolioOverviewCard
            currency={currency}
            userTimezone={userTimezone}
            fx={fx}
            isLoadingPortfolio={isLoadingPortfolio}
            isRefreshingFx={isRefreshingFx}
            summary={summary}
            holdings={holdings}
            watchlist={watchlist}
            recentTransactions={recentTransactions}
            onRefreshFx={onRefreshFx}
            onOpenTransactionModal={onOpenTransactionModal}
            onNavigateSettingsWatchlist={onNavigateSettingsWatchlist}
            onPortfolioChanged={onPortfolioChanged}
            onShowNotice={onShowNotice}
          />

          <PerformanceChart
            history={equityHistory}
            currency={currency}
            fxRate={fx.rate || 34.5}
          />
        </div>

        <div
          className={`h-full min-h-0 min-w-0 flex flex-col lg:col-span-5 ${
            mobileTab === 'portfolio' ? 'hidden lg:flex' : 'flex'
          }`}
        >
          <AdvisorBriefingCard
            isVisible={isVisible && (mobileTab === 'advisor' || window.innerWidth >= 1024)}
            userTimezone={userTimezone}
            configuredModel={configuredModel}
            aiServerReady={aiServerReady}
            isLoadingBriefing={isLoadingBriefing}
            latestSession={latestSession}
            recentSessions={recentSessions}
            isRunningBriefing={isRunningBriefing}
            isBriefingRefreshingNews={isBriefingRefreshingNews}
            activeBriefingTradingDate={activeBriefingTradingDate}
            liveWebChats={liveWebChats}
            liveSyncedSessionEvent={liveSyncedSessionEvent}
            onSessionUpdated={onSessionUpdated}
            onRefreshBriefing={onRefreshBriefing}
            onShowNotice={onShowNotice}
          />
        </div>
      </div>
    </div>
  );
};
