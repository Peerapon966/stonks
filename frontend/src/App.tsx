import React, { Suspense, lazy, useCallback, useEffect, useRef, useState } from 'react';
import { AlertTriangle, CheckCircle2, X } from 'lucide-react';
import {
  api,
  ApiHttpError,
  AppSettings,
  AppTabId,
  CfoChatMessage,
  connectLiveEvents,
  Currency,
  DailySession,
  EquitySnapshotPoint,
  FxInfo,
  HoldingItem,
  LiveBriefingState,
  NewsFeedResponse,
  PortfolioSummary,
  RegisteredChannelItem,
  SchedulerStatus,
  SessionListItem,
  SupportedEventItem,
  TransactionModalPreset,
  TransactionRecord,
  WatchlistItem,
  WebSessionChatState,
} from './api';
import { AuthGateView } from './components/AuthGateView';
import { LoadingSpinner } from './components/LoadingSpinner';
import { RunBriefingModal } from './components/RunBriefingModal';
import { TopNavHeader } from './components/TopNavHeader';
import type { SettingsSectionId } from './pages/SettingsPage';

const MoneyPlanPage = lazy(() =>
  import('./pages/MoneyPlanPage').then((m) => ({ default: m.MoneyPlanPage }))
);
const OverviewPage = lazy(() =>
  import('./pages/OverviewPage').then((m) => ({ default: m.OverviewPage }))
);
const NewsPage = lazy(() =>
  import('./pages/NewsPage').then((m) => ({ default: m.NewsPage }))
);
const SettingsPage = lazy(() =>
  import('./pages/SettingsPage').then((m) => ({ default: m.SettingsPage }))
);
const TransactionModal = lazy(() =>
  import('./components/TransactionModal').then((m) => ({ default: m.TransactionModal }))
);

const CURRENCY_STORAGE_KEY = 'stonks_ui_currency';

function readStoredCurrency(): Currency {
  try {
    const raw = window.localStorage.getItem(CURRENCY_STORAGE_KEY);
    if (raw === 'THB' || raw === 'USD') return raw;
  } catch {
    // ignore storage errors
  }
  return 'USD';
}

const DEFAULT_SETTINGS: AppSettings = {
  ai_flagship_model: 'anthropic/claude-opus-4.6',
  ai_news_model: '',
  enable_reasoning: true,
  investor_level: 'beginner',
  custom_advisor_prompt: '',
  line_user_id: '',
  line_enabled: false,
  display_currency: 'USD',
  user_timezone: 'UTC',
  market_schedules: {
    US: {
      enabled: true,
      offset_minutes: 30,
    },
  },
  event_notifications_enabled: true,
  event_channels: ['line'],
  subscribed_events: [
    'login_success',
    'login_failed',
    'session_revoked',
    'portfolio_updated',
    'settings_updated',
  ],
  money_plan_weekly_digest_enabled: true,
  money_plan_weekly_day: 'sun',
  money_plan_weekly_hour: 19,
  money_plan_weekly_minute: 0,
  money_plan_timezone: 'Asia/Bangkok',
};

export const App: React.FC = () => {
  const [authChecking, setAuthChecking] = useState(true);
  const [authEnabled, setAuthEnabled] = useState(false);
  const [isAuthenticated, setIsAuthenticated] = useState(false);
  const [loginPassword, setLoginPassword] = useState('');
  const [loginError, setLoginError] = useState<string | null>(null);
  const [isLoggingIn, setIsLoggingIn] = useState(false);

  // Global Transaction Modal (both top-bar "+ Transaction" and LINE 5-min quick-trade link)
  const [txModalOpen, setTxModalOpen] = useState(false);
  const [txModalLineMode, setTxModalLineMode] = useState(false);
  const [txModalPreset, setTxModalPreset] = useState<TransactionModalPreset | null>(null);

  // 4-Tab Navigation & Unsaved Settings guard (Money Plan default landing tab)
  const [activeTab, setActiveTab] = useState<AppTabId>('money_plan');
  const [hasVisitedOverview, setHasVisitedOverview] = useState(false);
  const [moneyPlanVersion, setMoneyPlanVersion] = useState(0);
  const [pendingTabAfterDiscard, setPendingTabAfterDiscard] = useState<AppTabId | null>(null);
  const [hasUnsavedSettings, setHasUnsavedSettings] = useState(false);

  const [settingsSection, setSettingsSection] = useState<SettingsSectionId>('ai');

  const [currency, setCurrency] = useState<Currency>(() => readStoredCurrency());
  const [fx, setFx] = useState<FxInfo>({
    rate: 34.5,
    updated_at: null,
    source: 'default',
  });
  const [summary, setSummary] = useState<PortfolioSummary | null>(null);
  const [holdings, setHoldings] = useState<HoldingItem[]>([]);
  const [watchlist, setWatchlist] = useState<WatchlistItem[]>([]);
  const [equityHistory, setEquityHistory] = useState<EquitySnapshotPoint[]>([]);
  const [recentTransactions, setRecentTransactions] = useState<TransactionRecord[]>([]);
  const [latestSession, setLatestSession] = useState<DailySession | null>(null);
  const [recentSessions, setRecentSessions] = useState<SessionListItem[]>([]);
  const [currentTradingDate, setCurrentTradingDate] = useState<string>('');
  const [newsFeed, setNewsFeed] = useState<NewsFeedResponse>({
    updated_at: null,
    model_used: '',
    items: [],
  });
  const [scheduler, setScheduler] = useState<SchedulerStatus | null>(null);
  const [settings, setSettings] = useState<AppSettings>(DEFAULT_SETTINGS);
  const [supportedEvents, setSupportedEvents] = useState<SupportedEventItem[]>([]);
  const [registeredChannels, setRegisteredChannels] = useState<RegisteredChannelItem[]>([]);
  const [coreSystemPrompt, setCoreSystemPrompt] = useState<string>('');

  const [isLoadingPortfolio, setIsLoadingPortfolio] = useState(true);
  const [isLoadingBriefing, setIsLoadingBriefing] = useState(true);
  const [isLoadingNews, setIsLoadingNews] = useState(true);
  const [isRefreshingFx, setIsRefreshingFx] = useState(false);
  const [isRefreshingNews, setIsRefreshingNews] = useState(false);
  const [isRunningBriefing, setIsRunningBriefing] = useState(false);
  const [isBriefingRefreshingNews, setIsBriefingRefreshingNews] = useState(false);

  const [serverBriefing, setServerBriefing] = useState<LiveBriefingState>({
    running: false,
    trading_date: null,
    refresh_news: false,
    source: null,
  });
  const [serverNewsRefreshing, setServerNewsRefreshing] = useState(false);
  const [serverCfoRunning, setServerCfoRunning] = useState(false);
  const [liveCfoChatSyncEvent, setLiveCfoChatSyncEvent] = useState<{
    seq: number;
    messages: CfoChatMessage[];
  } | null>(null);
  const [liveWebChats, setLiveWebChats] = useState<Record<number, WebSessionChatState>>({});
  const [liveSyncedSessionEvent, setLiveSyncedSessionEvent] = useState<{
    seq: number;
    completed_request_id: string | null;
    session: DailySession;
  } | null>(null);
  const [authSessionsVersion, setAuthSessionsVersion] = useState(0);
  const syncSeqRef = useRef(0);

  const [appNotice, setAppNotice] = useState<{
    id: number;
    tone: 'amber' | 'rose' | 'emerald';
    message: string;
  } | null>(null);
  const noticeTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const showAppNotice = useCallback(
    (tone: 'amber' | 'rose' | 'emerald', message: string) => {
      if (noticeTimerRef.current) {
        clearTimeout(noticeTimerRef.current);
      }
      const id = Date.now();
      setAppNotice({ id, tone, message });
      noticeTimerRef.current = setTimeout(() => {
        setAppNotice((curr) => (curr?.id === id ? null : curr));
        noticeTimerRef.current = null;
      }, 6000);
    },
    []
  );

  const [showRunBriefingModal, setShowRunBriefingModal] = useState(false);
  const [briefingAlsoRefreshNews, setBriefingAlsoRefreshNews] = useState(false);

  const hasLoadedPortfolioRef = useRef(false);
  const hasLoadedBriefingRef = useRef(false);
  const hasLoadedNewsRef = useRef(false);
  const lastPortfolioFetchAtRef = useRef(0);
  const portfolioFetchInFlightRef = useRef<Promise<HoldingItem[] | null> | null>(null);
  const activeTabRef = useRef<AppTabId>(activeTab);
  activeTabRef.current = activeTab;

  const fetchPortfolioData = useCallback(
    async (forceRefresh = false, showInitialSpinner = false): Promise<HoldingItem[] | null> => {
      if (!forceRefresh && portfolioFetchInFlightRef.current) {
        return portfolioFetchInFlightRef.current;
      }
      if (showInitialSpinner) setIsLoadingPortfolio(true);
      if (forceRefresh) setIsRefreshingFx(true);
      const req = (async () => {
        try {
          const port = await api.getPortfolio(forceRefresh);
          setFx(port.fx);
          setSummary(port.summary);
          setHoldings(port.holdings);
          setWatchlist(port.watchlist || []);
          setEquityHistory(port.equity_history || []);
          setRecentTransactions(port.recent_transactions || []);
          hasLoadedPortfolioRef.current = true;
          lastPortfolioFetchAtRef.current = Date.now();
          return port.holdings;
        } catch (err) {
          console.error('Error loading portfolio:', err);
          return null;
        } finally {
          setIsLoadingPortfolio(false);
          if (forceRefresh) setIsRefreshingFx(false);
          portfolioFetchInFlightRef.current = null;
        }
      })();
      portfolioFetchInFlightRef.current = req;
      return req;
    },
    []
  );

  const fetchNewsFeed = useCallback(async (showInitialSpinner = false) => {
    if (showInitialSpinner) setIsLoadingNews(true);
    try {
      const res = await api.getNews();
      setNewsFeed(res);
      hasLoadedNewsRef.current = true;
    } catch (err) {
      console.error('Error loading news feed:', err);
    } finally {
      setIsLoadingNews(false);
    }
  }, []);

  const fetchSettingsOnly = useCallback(async () => {
    try {
      const settingsRes = await api.getSettings();
      setScheduler(settingsRes.scheduler);
      setSettings(settingsRes.settings);
      if (settingsRes.supported_events) setSupportedEvents(settingsRes.supported_events);
      if (settingsRes.registered_channels) setRegisteredChannels(settingsRes.registered_channels);
      if (settingsRes.core_system_prompt) setCoreSystemPrompt(settingsRes.core_system_prompt);
    } catch (err) {
      console.error('Error loading settings:', err);
    }
  }, []);

  const fetchBriefingOnly = useCallback(async (showInitialSpinner = false) => {
    if (showInitialSpinner) setIsLoadingBriefing(true);
    try {
      const briefingRes = await api.getLatestBriefing();
      setLatestSession(briefingRes.latest_session);
      setRecentSessions(briefingRes.recent_sessions || []);
      if (briefingRes.current_trading_date) {
        setCurrentTradingDate(briefingRes.current_trading_date);
      }
      if (briefingRes.scheduler) setScheduler(briefingRes.scheduler);
      hasLoadedBriefingRef.current = true;
    } catch (err) {
      console.error('Error loading briefing:', err);
    } finally {
      setIsLoadingBriefing(false);
    }
  }, []);

  const fetchBriefingAndSettings = useCallback(
    async (showInitialSpinner = false) => {
      await Promise.all([fetchBriefingOnly(showInitialSpinner), fetchSettingsOnly()]);
    },
    [fetchBriefingOnly, fetchSettingsOnly]
  );

  const handleOpenTransactionModal = useCallback(
    (preset?: TransactionModalPreset) => {
      setTxModalLineMode(false);
      setTxModalPreset(preset || { mode: 'stock', side: 'BUY' });
      setTxModalOpen(true);
      if (!hasLoadedPortfolioRef.current) {
        void fetchPortfolioData(false, true);
      }
    },
    [fetchPortfolioData]
  );

  useEffect(() => {
    const handleUnauthorized = () => {
      setIsAuthenticated(false);
      setAuthEnabled(true);
    };
    window.addEventListener('stonks:unauthorized', handleUnauthorized);
    return () => window.removeEventListener('stonks:unauthorized', handleUnauthorized);
  }, []);

  useEffect(() => {
    let mounted = true;
    const initAuth = async () => {
      const params = new URLSearchParams(window.location.search);
      const lineTicket = params.get('line_ticket');
      const mode = params.get('mode');

      if (lineTicket) {
        try {
          await api.exchangeLineTicket(lineTicket);
          window.history.replaceState({}, document.title, window.location.pathname);
          if (mounted) {
            setIsAuthenticated(true);
            if (mode === 'quick-trade') {
              setTxModalLineMode(true);
              setTxModalPreset({ mode: 'stock', side: 'BUY' });
              setTxModalOpen(true);
            }
          }
        } catch (err: unknown) {
          if (mounted) {
            setLoginError(
              err instanceof Error
                ? err.message
                : 'LINE 5-minute form link expired. Tap Update Port in LINE again.'
            );
          }
        }
      }

      try {
        const status = await api.getAuthStatus();
        if (mounted) {
          setAuthEnabled(status.auth_enabled);
          setIsAuthenticated(status.authenticated);
          if (mode === 'quick-trade' && status.authenticated) {
            setTxModalLineMode(true);
            setTxModalPreset({ mode: 'stock', side: 'BUY' });
            setTxModalOpen(true);
          }
        }
      } catch {
        // ignore
      } finally {
        if (mounted) setAuthChecking(false);
      }
    };

    initAuth();
    return () => {
      mounted = false;
    };
  }, []);

  useEffect(() => {
    if (!isAuthenticated) {
      hasLoadedPortfolioRef.current = false;
      hasLoadedBriefingRef.current = false;
      hasLoadedNewsRef.current = false;
      setIsLoadingPortfolio(true);
      setIsLoadingBriefing(true);
      setIsLoadingNews(true);
      return;
    }
    // Always fetch lightweight settings/scheduler immediately; tab data loads on demand
    void fetchSettingsOnly();

    const interval = setInterval(() => {
      if (
        !document.hidden &&
        activeTabRef.current === 'overview' &&
        hasLoadedPortfolioRef.current
      ) {
        void fetchPortfolioData(false, false);
      }
    }, 120_000);

    return () => clearInterval(interval);
  }, [isAuthenticated, fetchSettingsOnly, fetchPortfolioData]);

  // Lazy-load tab-specific endpoints only when the user actually visits them
  useEffect(() => {
    if (!isAuthenticated) return;
    if (activeTab === 'overview') {
      if (!hasLoadedPortfolioRef.current) {
        void fetchPortfolioData(false, true);
      } else if (Date.now() - lastPortfolioFetchAtRef.current > 120_000) {
        void fetchPortfolioData(false, false);
      }
      if (!hasLoadedBriefingRef.current) {
        void fetchBriefingOnly(true);
      }
    } else if (activeTab === 'news') {
      if (!hasLoadedNewsRef.current) {
        void fetchNewsFeed(true);
      }
      if (!hasLoadedPortfolioRef.current) {
        void fetchPortfolioData(false, false);
      }
    }
  }, [isAuthenticated, activeTab, fetchPortfolioData, fetchBriefingOnly, fetchNewsFeed]);

  // Live WebSocket cross-session event synchronization
  useEffect(() => {
    if (!isAuthenticated) {
      setServerBriefing({
        running: false,
        trading_date: null,
        refresh_news: false,
        source: null,
      });
      setServerNewsRefreshing(false);
      setLiveWebChats({});
      return;
    }

    const disconnect = connectLiveEvents((evt, isReconnect) => {
      switch (evt.type) {
        case 'snapshot': {
          setServerBriefing(evt.briefing);
          setServerNewsRefreshing(Boolean(evt.news_refreshing));
          setServerCfoRunning(Boolean(evt.cfo_review_running));
          const mappedChats: Record<number, WebSessionChatState> = {};
          for (const st of Object.values(evt.web_chats || {})) {
            if (
              st &&
              (st.active_request_id ||
                st.queued_request_ids.length > 0 ||
                st.scouting_prep ||
                st.scouting_active)
            ) {
              mappedChats[st.session_id] = st;
            }
          }
          setLiveWebChats(mappedChats);
          if (evt.briefing.running) {
            setShowRunBriefingModal(false);
          } else if (isReconnect) {
            if (hasLoadedPortfolioRef.current) void fetchPortfolioData(false, false);
            if (hasLoadedBriefingRef.current) void fetchBriefingAndSettings(false);
            else void fetchSettingsOnly();
            if (hasLoadedNewsRef.current) void fetchNewsFeed(false);
            setMoneyPlanVersion((v) => v + 1);
          }
          break;
        }
        case 'briefing_status': {
          setServerBriefing({
            running: evt.running,
            trading_date: evt.trading_date,
            refresh_news: evt.refresh_news,
            source: evt.source,
          });
          if (evt.running) setShowRunBriefingModal(false);
          if (!evt.refresh_news) setIsBriefingRefreshingNews(false);
          break;
        }
        case 'briefing_completed': {
          setServerBriefing({
            running: false,
            trading_date: null,
            refresh_news: false,
            source: null,
          });
          setIsBriefingRefreshingNews(false);
          void fetchBriefingAndSettings(false);
          void fetchPortfolioData(false, false);
          if (evt.refreshed_news) void fetchNewsFeed(false);
          break;
        }
        case 'news_status': {
          setServerNewsRefreshing(evt.running);
          break;
        }
        case 'news_completed': {
          setServerNewsRefreshing(false);
          setIsBriefingRefreshingNews(false);
          void fetchNewsFeed(false);
          break;
        }
        case 'chat_state': {
          setLiveWebChats((prev) => {
            const next = { ...prev };
            if (
              !evt.active_request_id &&
              evt.queued_request_ids.length === 0 &&
              !evt.scouting_prep &&
              !evt.scouting_active
            ) {
              delete next[evt.session_id];
            } else {
              next[evt.session_id] = {
                session_id: evt.session_id,
                active_request_id: evt.active_request_id,
                active_mode: evt.active_mode,
                queued_request_ids: evt.queued_request_ids,
                scouting_prep: evt.scouting_prep,
                scouting_active: evt.scouting_active,
              };
            }
            return next;
          });
          break;
        }
        case 'chat_session_updated': {
          if (evt.session) {
            setLatestSession((prev) =>
              prev && prev.id === evt.session.id ? evt.session : prev
            );
            setRecentSessions((prev) =>
              prev.map((s) =>
                s.id === evt.session.id
                  ? {
                      ...s,
                      message_count: evt.session.messages?.length ?? s.message_count,
                    }
                  : s
              )
            );
            syncSeqRef.current += 1;
            setLiveSyncedSessionEvent({
              seq: syncSeqRef.current,
              completed_request_id: evt.completed_request_id,
              session: evt.session,
            });
          }
          break;
        }
        case 'portfolio_updated': {
          // Dedupe WS echo right after our own local mutation refetch
          if (hasLoadedPortfolioRef.current && Date.now() - lastPortfolioFetchAtRef.current > 1500) {
            void fetchPortfolioData(false, false);
          }
          if (hasLoadedNewsRef.current) {
            void fetchNewsFeed(false);
          }
          setMoneyPlanVersion((v) => v + 1);
          break;
        }
        case 'money_plan_updated': {
          setMoneyPlanVersion((v) => v + 1);
          break;
        }
        case 'money_plan_digest_status': {
          setServerCfoRunning(Boolean(evt.running));
          break;
        }
        case 'cfo_chat_updated': {
          if (Array.isArray(evt.messages)) {
            syncSeqRef.current += 1;
            setLiveCfoChatSyncEvent({
              seq: syncSeqRef.current,
              messages: evt.messages,
            });
          }
          break;
        }
        case 'settings_updated': {
          if (evt.settings) setSettings(evt.settings);
          if (evt.scheduler) setScheduler(evt.scheduler);
          break;
        }
        case 'auth_sessions_changed': {
          setAuthSessionsVersion((v) => v + 1);
          break;
        }
      }
    });

    return () => disconnect();
  }, [isAuthenticated, fetchBriefingAndSettings, fetchSettingsOnly, fetchNewsFeed, fetchPortfolioData]);

  const handleLoginSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!loginPassword.trim() || isLoggingIn) return;
    setIsLoggingIn(true);
    setLoginError(null);
    try {
      await api.login(loginPassword);
      setLoginPassword('');
      setIsAuthenticated(true);
    } catch (err: unknown) {
      setLoginError(err instanceof Error ? err.message : 'Invalid password');
    } finally {
      setIsLoggingIn(false);
    }
  };

  const handleLogoutCurrentDevice = async () => {
    try {
      await api.logout();
      if (authEnabled) setIsAuthenticated(false);
    } catch {
      // ignore
    }
  };

  useEffect(() => {
    if (activeTab === 'overview') setHasVisitedOverview(true);
  }, [activeTab]);

  const handleRequestSelectTab = (nextTab: AppTabId) => {
    if (nextTab === activeTab) return;
    if (activeTab === 'settings' && hasUnsavedSettings) {
      setPendingTabAfterDiscard(nextTab);
      return;
    }
    setActiveTab(nextTab);
  };

  const handleConfirmDiscardAndLeave = () => {
    const dest = pendingTabAfterDiscard || 'overview';
    setPendingTabAfterDiscard(null);
    setHasUnsavedSettings(false);
    setActiveTab(dest);
  };

  const handleToggleCurrency = (nextCurr: Currency) => {
    setCurrency(nextCurr);
    try {
      window.localStorage.setItem(CURRENCY_STORAGE_KEY, nextCurr);
    } catch {
      // ignore
    }
  };

  const effectiveRunningBriefing = isRunningBriefing || serverBriefing.running;
  const effectiveBriefingRefreshingNews =
    (isRunningBriefing && isBriefingRefreshingNews) ||
    (serverBriefing.running && serverBriefing.refresh_news);
  const effectiveRefreshingNews = isRefreshingNews || serverNewsRefreshing;

  const handleRefreshNews = async () => {
    if (effectiveRefreshingNews || effectiveBriefingRefreshingNews || holdings.length === 0) {
      if (effectiveRefreshingNews || effectiveBriefingRefreshingNews) {
        showAppNotice('amber', 'News refresh is already running — syncing live on this screen.');
      }
      return;
    }
    setIsRefreshingNews(true);
    try {
      const res = await api.refreshNews();
      setNewsFeed(res);
    } catch (err) {
      if (err instanceof ApiHttpError && err.status === 409) {
        setServerNewsRefreshing(true);
        showAppNotice(
          'amber',
          'News refresh is already running in another session — syncing live here.'
        );
        await fetchNewsFeed(false);
      } else {
        showAppNotice(
          'rose',
          err instanceof Error ? err.message : 'Failed to refresh news.'
        );
      }
    } finally {
      setIsRefreshingNews(false);
    }
  };

  const existingTodaySession = currentTradingDate
    ? recentSessions.find((s) => s.trading_date === currentTradingDate) || null
    : null;

  const handleOpenRunBriefingModal = async () => {
    let activeHoldings = holdings;
    if (!hasLoadedPortfolioRef.current) {
      const fetched = await fetchPortfolioData(false, false);
      if (fetched) activeHoldings = fetched;
    }
    if (activeHoldings.length === 0) return;
    if (!hasLoadedBriefingRef.current) {
      void fetchBriefingOnly(false);
    }
    if (effectiveRunningBriefing) {
      showAppNotice(
        'amber',
        'A daily briefing is already running — syncing live on this screen.'
      );
      return;
    }
    setBriefingAlsoRefreshNews(newsFeed.items.length === 0);
    setShowRunBriefingModal(true);
  };

  const handleConfirmRunBriefing = async () => {
    const shouldRefreshNews = briefingAlsoRefreshNews;
    setShowRunBriefingModal(false);
    setIsRunningBriefing(true);
    setIsBriefingRefreshingNews(shouldRefreshNews);
    try {
      const res = await api.runBriefingNow(true, shouldRefreshNews);
      setLatestSession(res.session);
      setRecentSessions(res.recent_sessions || []);
      if (res.current_trading_date) setCurrentTradingDate(res.current_trading_date);
      if (shouldRefreshNews && res.news) setNewsFeed(res.news);
      setScheduler(res.scheduler);
      await fetchPortfolioData(false, false);
    } catch (err) {
      if (err instanceof ApiHttpError && err.status === 409) {
        setServerBriefing((prev) => ({ ...prev, running: true }));
        showAppNotice(
          'amber',
          'A daily briefing is already running in another session — syncing live here.'
        );
        await fetchBriefingAndSettings(false);
      } else {
        showAppNotice(
          'rose',
          err instanceof Error ? err.message : 'Failed to run daily briefing.'
        );
      }
    } finally {
      setIsRunningBriefing(false);
      setIsBriefingRefreshingNews(false);
    }
  };

  const userTz = settings.user_timezone || 'UTC';

  if (authChecking) {
    return (
      <div className="flex min-h-[100dvh] items-center justify-center bg-slate-950">
        <LoadingSpinner size="lg" label="Verifying session..." />
      </div>
    );
  }

  if (authEnabled && !isAuthenticated) {
    return (
      <AuthGateView
        password={loginPassword}
        error={loginError}
        isLoggingIn={isLoggingIn}
        onPasswordChange={setLoginPassword}
        onSubmit={handleLoginSubmit}
      />
    );
  }

  const refreshPortfolioAndNews = async () => {
    await Promise.all([fetchPortfolioData(false, false), fetchNewsFeed(false)]);
    setMoneyPlanVersion((v) => v + 1);
  };

  return (
    <div
      className={
        activeTab === 'overview'
          ? 'h-[100dvh] overflow-hidden bg-slate-950 text-slate-100 flex flex-col'
          : 'min-h-[100dvh] bg-slate-950 text-slate-100 flex flex-col'
      }
    >
      <TopNavHeader
        activeTab={activeTab}
        currency={currency}
        marketStatus={scheduler?.market_status}
        isCashNegative={Boolean(summary?.is_cash_negative)}
        newsCount={newsFeed.items.length}
        hasHoldings={!hasLoadedPortfolioRef.current || holdings.length > 0}
        isRunningBriefing={effectiveRunningBriefing}
        authEnabled={authEnabled}
        onSelectTab={handleRequestSelectTab}
        onToggleCurrency={handleToggleCurrency}
        onOpenTransactionModal={() => handleOpenTransactionModal()}
        onOpenRunBriefingModal={handleOpenRunBriefingModal}
        onLogout={handleLogoutCurrentDevice}
      />

      {appNotice && (
        <div className="fixed top-16 right-4 left-4 sm:left-auto z-50 sm:max-w-md pointer-events-none flex justify-end">
          <div
            role="status"
            className={`pointer-events-auto flex items-start gap-2.5 rounded-xl border px-3.5 py-2.5 text-xs shadow-2xl backdrop-blur-md ${
              appNotice.tone === 'amber'
                ? 'border-amber-500/45 bg-slate-900/95 text-amber-200'
                : appNotice.tone === 'rose'
                ? 'border-rose-500/45 bg-slate-900/95 text-rose-200'
                : 'border-emerald-500/45 bg-slate-900/95 text-emerald-200'
            }`}
          >
            {appNotice.tone === 'emerald' ? (
              <CheckCircle2 className="h-4 w-4 text-emerald-400 shrink-0 mt-0.5" />
            ) : (
              <AlertTriangle
                className={`h-4 w-4 shrink-0 mt-0.5 ${
                  appNotice.tone === 'amber' ? 'text-amber-400' : 'text-rose-400'
                }`}
              />
            )}
            <span className="leading-relaxed">{appNotice.message}</span>
            <button
              type="button"
              onClick={() => setAppNotice(null)}
              aria-label="Dismiss notification"
              className="ml-1 rounded p-0.5 text-slate-400 hover:text-white transition"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>
      )}

      <main
        className={
          activeTab === 'overview'
            ? 'flex-1 min-h-0 flex flex-col overflow-hidden'
            : 'flex-1'
        }
      >
        <Suspense
          fallback={
            <div className="flex min-h-[50vh] items-center justify-center">
              <LoadingSpinner label="Loading view..." />
            </div>
          }
        >
        {activeTab === 'money_plan' && (
          <div className="mx-auto max-w-[1600px] px-4 py-5 sm:px-6">
            <MoneyPlanPage
              currency={currency}
              userTimezone={userTz}
              weeklySchedule={scheduler?.money_plan_digest}
              serverCfoRunning={serverCfoRunning}
              liveCfoChatSyncEvent={liveCfoChatSyncEvent}
              refreshVersion={moneyPlanVersion}
              isAuthenticated={isAuthenticated}
              onGoToUsPortfolio={() => handleRequestSelectTab('overview')}
              onOpenScheduleSettings={() => {
                setSettingsSection('general');
                handleRequestSelectTab('settings');
              }}
              onNotify={showAppNotice}
            />
          </div>
        )}

        {(hasVisitedOverview || activeTab === 'overview') && (
        <div
          className={
            activeTab === 'overview'
              ? 'flex-1 min-h-0 flex flex-col overflow-hidden'
              : 'hidden'
          }
        >
          <OverviewPage
            isVisible={activeTab === 'overview'}
            currency={currency}
            userTimezone={userTz}
            configuredModel={settings.ai_flagship_model}
            aiServerReady={settings.ai_server_ready ?? true}
            fx={fx}
            isLoadingPortfolio={isLoadingPortfolio}
            isLoadingBriefing={isLoadingBriefing}
            isRefreshingFx={isRefreshingFx}
            summary={summary}
            holdings={holdings}
            watchlist={watchlist}
            equityHistory={equityHistory}
            recentTransactions={recentTransactions}
            latestSession={latestSession}
            recentSessions={recentSessions}
            isRunningBriefing={effectiveRunningBriefing}
            isBriefingRefreshingNews={effectiveBriefingRefreshingNews}
            activeBriefingTradingDate={serverBriefing.trading_date}
            liveWebChats={liveWebChats}
            liveSyncedSessionEvent={liveSyncedSessionEvent}
            onRefreshFx={() => fetchPortfolioData(true)}
            onOpenTransactionModal={handleOpenTransactionModal}
            onPortfolioChanged={refreshPortfolioAndNews}
            onSessionUpdated={(updated) => {
              if (!latestSession || updated.id === latestSession.id) {
                setLatestSession(updated);
              }
            }}
            onRefreshBriefing={() => fetchBriefingAndSettings(false)}
            onShowNotice={showAppNotice}
          />
        </div>
        )}

        {activeTab === 'news' && (
          <NewsPage
            userTimezone={userTz}
            holdings={holdings}
            newsFeed={newsFeed}
            scheduler={scheduler}
            isLoadingNews={isLoadingNews}
            isRefreshingNews={effectiveRefreshingNews}
            isBriefingRefreshingNews={effectiveBriefingRefreshingNews}
            onRefreshNews={handleRefreshNews}
          />
        )}

        {activeTab === 'settings' && (
          <SettingsPage
            activeSection={settingsSection}
            onActiveSectionChange={setSettingsSection}
            authSessionsVersion={authSessionsVersion}
            settings={settings}
            scheduler={scheduler}
            supportedEvents={supportedEvents}
            registeredChannels={registeredChannels}
            coreSystemPrompt={coreSystemPrompt}
            onDirtyChange={setHasUnsavedSettings}
            onSettingsChanged={(newSettings, newSched, evs, chs) => {
              setSettings(newSettings);
              setScheduler(newSched);
              if (evs) setSupportedEvents(evs);
              if (chs) setRegisteredChannels(chs);
              setHasUnsavedSettings(false);
            }}
            onLoggedOutAll={() => {
              if (authEnabled) setIsAuthenticated(false);
            }}
          />
        )}
        </Suspense>
      </main>

      {txModalOpen && (
        <Suspense fallback={null}>
          <TransactionModal
            isOpen={txModalOpen}
            isLineQuickMode={txModalLineMode}
            preset={txModalPreset}
            currency={currency}
            fxRate={fx.rate || 34.5}
            userTimezone={userTz}
            holdings={holdings}
            recentTransactions={recentTransactions}
            canUndoLast={summary?.can_undo_last_transaction}
            onClose={() => setTxModalOpen(false)}
            onPortfolioChanged={refreshPortfolioAndNews}
            onError={(msg) => showAppNotice('rose', msg)}
          />
        </Suspense>
      )}

      <RunBriefingModal
        isOpen={showRunBriefingModal}
        currentTradingDate={currentTradingDate}
        hasExistingTodaySession={Boolean(existingTodaySession)}
        alsoRefreshNews={briefingAlsoRefreshNews}
        onToggleRefreshNews={setBriefingAlsoRefreshNews}
        onClose={() => setShowRunBriefingModal(false)}
        onConfirm={handleConfirmRunBriefing}
      />

      {pendingTabAfterDiscard && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/80 backdrop-blur-sm p-4">
          <div className="w-full max-w-md rounded-2xl border border-slate-700 bg-slate-900 p-5 shadow-2xl">
            <div className="flex items-center gap-2.5 text-amber-400">
              <AlertTriangle className="h-5 w-5 shrink-0" />
              <h3 className="text-base font-bold text-white">Unsaved Settings Changes</h3>
            </div>
            <p className="mt-2 text-xs sm:text-sm text-slate-300 leading-relaxed">
              You have unsaved changes on the Settings page. If you leave now, your changes will be lost.
            </p>
            <div className="mt-5 flex items-center justify-end gap-2.5">
              <button
                type="button"
                onClick={() => setPendingTabAfterDiscard(null)}
                className="rounded-xl border border-slate-700 bg-slate-800 px-4 py-2 text-xs font-bold text-slate-200 hover:bg-slate-700 transition"
              >
                Stay on Settings
              </button>
              <button
                type="button"
                onClick={handleConfirmDiscardAndLeave}
                className="rounded-xl bg-rose-500 px-4 py-2 text-xs font-bold text-white hover:bg-rose-400 transition"
              >
                Discard &amp; Leave
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
