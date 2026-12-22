import React, { Suspense, useCallback, useEffect, useRef, useState } from 'react';
import { AlertTriangle, CheckCircle2, X } from './components/icons';
import {
  AiKeyHealth,
  AiProviderId,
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
  lazyNamed,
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
import { ModalActions, ModalShell } from './components/ModalShell';
import { RunBriefingModal } from './components/RunBriefingModal';
import { TopNavHeader } from './components/TopNavHeader';
import type { SettingsSectionId } from './pages/SettingsPage';

const MoneyPlanPage = lazyNamed(() => import('./pages/MoneyPlanPage'), 'MoneyPlanPage');
const OverviewPage = lazyNamed(() => import('./pages/OverviewPage'), 'OverviewPage');
const NewsPage = lazyNamed(() => import('./pages/NewsPage'), 'NewsPage');
const SettingsPage = lazyNamed(() => import('./pages/SettingsPage'), 'SettingsPage');
const TransactionModal = lazyNamed(() => import('./components/TransactionModal'), 'TransactionModal');

const CURRENCY_STORAGE_KEY = 'stonks_ui_currency';
const EMPTY_SERVER_BRIEFING: LiveBriefingState = {
  running: false,
  trading_date: null,
  refresh_news: false,
  source: null,
};
const NOTICE_TONE_CLASSES = {
  amber: 'border-amber-500/45 bg-slate-900/95 text-amber-200',
  rose: 'border-rose-500/45 bg-slate-900/95 text-rose-200',
  emerald: 'border-emerald-500/45 bg-slate-900/95 text-emerald-200',
};

const isChatStateActive = (st?: WebSessionChatState | null) =>
  Boolean(
    st &&
      (st.active_request_id ||
        st.queued_request_ids.length > 0 ||
        st.scouting_prep ||
        st.scouting_active)
  );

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
  market_schedules: { US: { enabled: true, offset_minutes: 30 } },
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

  const [txModalOpen, setTxModalOpen] = useState(false);
  const [txModalLineMode, setTxModalLineMode] = useState(false);
  const [txModalPreset, setTxModalPreset] = useState<TransactionModalPreset | null>(null);

  const [activeTab, setActiveTab] = useState<AppTabId>('money_plan');
  const [hasVisitedOverview, setHasVisitedOverview] = useState(false);
  const [moneyPlanVersion, setMoneyPlanVersion] = useState(0);
  const [pendingTabAfterDiscard, setPendingTabAfterDiscard] = useState<AppTabId | null>(null);
  const [hasUnsavedSettings, setHasUnsavedSettings] = useState(false);
  const [settingsSection, setSettingsSection] = useState<SettingsSectionId>('ai');

  const [currency, setCurrency] = useState<Currency>(readStoredCurrency);
  const [fx, setFx] = useState<FxInfo>({ rate: 34.5, updated_at: null, source: 'default' });
  const [summary, setSummary] = useState<PortfolioSummary | null>(null);
  const [holdings, setHoldings] = useState<HoldingItem[]>([]);
  const [watchlist, setWatchlist] = useState<WatchlistItem[]>([]);
  const [equityHistory, setEquityHistory] = useState<EquitySnapshotPoint[]>([]);
  const [recentTransactions, setRecentTransactions] = useState<TransactionRecord[]>([]);
  const [latestSession, setLatestSession] = useState<DailySession | null>(null);
  const [recentSessions, setRecentSessions] = useState<SessionListItem[]>([]);
  const [currentTradingDate, setCurrentTradingDate] = useState('');
  const [newsFeed, setNewsFeed] = useState<NewsFeedResponse>({
    updated_at: null,
    model_used: '',
    items: [],
  });
  const [scheduler, setScheduler] = useState<SchedulerStatus | null>(null);
  const [settings, setSettings] = useState<AppSettings>(DEFAULT_SETTINGS);
  const [supportedEvents, setSupportedEvents] = useState<SupportedEventItem[]>([]);
  const [registeredChannels, setRegisteredChannels] = useState<RegisteredChannelItem[]>([]);
  const [coreSystemPrompt, setCoreSystemPrompt] = useState('');
  const [aiKeyHealth, setAiKeyHealth] = useState<Partial<Record<AiProviderId, AiKeyHealth>>>({});

  const [isLoadingPortfolio, setIsLoadingPortfolio] = useState(true);
  const [isLoadingBriefing, setIsLoadingBriefing] = useState(true);
  const [isLoadingNews, setIsLoadingNews] = useState(true);
  const [isRefreshingFx, setIsRefreshingFx] = useState(false);
  const [isRefreshingNews, setIsRefreshingNews] = useState(false);
  const [isRunningBriefing, setIsRunningBriefing] = useState(false);
  const [isBriefingRefreshingNews, setIsBriefingRefreshingNews] = useState(false);

  const [serverBriefing, setServerBriefing] = useState<LiveBriefingState>(EMPTY_SERVER_BRIEFING);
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
  const [appNotice, setAppNotice] = useState<{
    id: number;
    tone: 'amber' | 'rose' | 'emerald';
    message: string;
  } | null>(null);
  const [showRunBriefingModal, setShowRunBriefingModal] = useState(false);
  const [briefingAlsoRefreshNews, setBriefingAlsoRefreshNews] = useState(false);

  const syncSeqRef = useRef(0);
  const noticeTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const hasLoadedPortfolioRef = useRef(false);
  const hasLoadedBriefingRef = useRef(false);
  const hasLoadedNewsRef = useRef(false);
  const settingsLoadedRef = useRef(false);
  const lastCheckedAiKeyRef = useRef('');
  const lastPortfolioFetchAtRef = useRef(0);
  const portfolioFetchInFlightRef = useRef<Promise<HoldingItem[] | null> | null>(null);
  const activeTabRef = useRef<AppTabId>(activeTab);
  activeTabRef.current = activeTab;

  const showAppNotice = useCallback((tone: 'amber' | 'rose' | 'emerald', message: string) => {
    if (noticeTimerRef.current) clearTimeout(noticeTimerRef.current);
    const id = Date.now();
    setAppNotice({ id, tone, message });
    noticeTimerRef.current = setTimeout(() => {
      setAppNotice((curr) => (curr?.id === id ? null : curr));
      noticeTimerRef.current = null;
    }, 6000);
  }, []);

  const handle409OrError = async (
    err: unknown,
    conflictMsg: string,
    fallbackMsg: string,
    onConflict: () => Promise<void> | void
  ) => {
    if (err instanceof ApiHttpError && err.status === 409) {
      showAppNotice('amber', conflictMsg);
      await onConflict();
    } else {
      showAppNotice('rose', err instanceof Error ? err.message : fallbackMsg);
    }
  };

  const fetchPortfolioData = useCallback(
    async (forceRefresh = false, showInitialSpinner = false): Promise<HoldingItem[] | null> => {
      if (!forceRefresh && portfolioFetchInFlightRef.current) return portfolioFetchInFlightRef.current;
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
      setNewsFeed(await api.getNews());
      hasLoadedNewsRef.current = true;
    } catch (err) {
      console.error('Error loading news feed:', err);
    } finally {
      setIsLoadingNews(false);
    }
  }, []);

  const fetchSettingsOnly = useCallback(async () => {
    try {
      const res = await api.getSettings();
      settingsLoadedRef.current = true;
      setScheduler(res.scheduler);
      setSettings(res.settings);
      if (res.supported_events) setSupportedEvents(res.supported_events);
      if (res.registered_channels) setRegisteredChannels(res.registered_channels);
      if (res.core_system_prompt) setCoreSystemPrompt(res.core_system_prompt);
    } catch (err) {
      console.error('Error loading settings:', err);
    }
  }, []);

  const fetchBriefingOnly = useCallback(async (showInitialSpinner = false) => {
    if (showInitialSpinner) setIsLoadingBriefing(true);
    try {
      const res = await api.getLatestBriefing();
      setLatestSession(res.latest_session);
      setRecentSessions(res.recent_sessions || []);
      if (res.current_trading_date) setCurrentTradingDate(res.current_trading_date);
      if (res.scheduler) setScheduler(res.scheduler);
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
      if (!hasLoadedPortfolioRef.current) void fetchPortfolioData(false, true);
    },
    [fetchPortfolioData]
  );

  useEffect(() => {
    const onUnauth = () => {
      setIsAuthenticated(false);
      setAuthEnabled(true);
    };
    window.addEventListener('stonks:unauthorized', onUnauth);
    return () => window.removeEventListener('stonks:unauthorized', onUnauth);
  }, []);

  useEffect(() => {
    let mounted = true;
    const openQuickTrade = () => {
      setTxModalLineMode(true);
      setTxModalPreset({ mode: 'stock', side: 'BUY' });
      setTxModalOpen(true);
    };
    (async () => {
      const params = new URLSearchParams(window.location.search);
      const lineTicket = params.get('line_ticket');
      const isQuickTrade = params.get('mode') === 'quick-trade';

      if (lineTicket) {
        try {
          await api.exchangeLineTicket(lineTicket);
          window.history.replaceState({}, document.title, window.location.pathname);
          if (mounted) {
            setIsAuthenticated(true);
            if (isQuickTrade) openQuickTrade();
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
          if (isQuickTrade && status.authenticated) openQuickTrade();
        }
      } catch {
        // ignore
      } finally {
        if (mounted) setAuthChecking(false);
      }
    })();
    return () => {
      mounted = false;
    };
  }, []);

  useEffect(() => {
    if (!isAuthenticated) {
      hasLoadedPortfolioRef.current = false;
      hasLoadedBriefingRef.current = false;
      hasLoadedNewsRef.current = false;
      settingsLoadedRef.current = false;
      lastCheckedAiKeyRef.current = '';
      setAiKeyHealth({});
      setIsLoadingPortfolio(true);
      setIsLoadingBriefing(true);
      setIsLoadingNews(true);
      return;
    }
    void fetchSettingsOnly();
    const interval = setInterval(() => {
      if (!document.hidden && activeTabRef.current === 'overview' && hasLoadedPortfolioRef.current) {
        void fetchPortfolioData(false, false);
      }
    }, 120_000);
    return () => clearInterval(interval);
  }, [isAuthenticated, fetchSettingsOnly, fetchPortfolioData]);

  useEffect(() => {
    if (!isAuthenticated || !settingsLoadedRef.current) return;
    const prov: AiProviderId = settings.ai_provider || 'openrouter';
    const keyInfo = settings.ai_provider_key_status?.[prov];
    const fp = `${prov}|${settings.ai_custom_base_url || ''}|${Number(Boolean(settings.ai_server_ready))}|${Number(Boolean(keyInfo?.has_saved_override))}|${Number(Boolean(keyInfo?.has_server_key))}`;
    if (fp === lastCheckedAiKeyRef.current) return;
    lastCheckedAiKeyRef.current = fp;
    if (!settings.ai_server_ready) {
      setAiKeyHealth((prev) => {
        if (!(prov in prev)) return prev;
        const next = { ...prev };
        delete next[prov];
        return next;
      });
      return;
    }
    let cancelled = false;
    api
      .testAiProvider({
        ai_provider: prov,
        ai_custom_base_url: settings.ai_custom_base_url || '',
        ai_flagship_model: (settings.ai_flagship_model || '').trim() || undefined,
      })
      .then((res) => {
        if (cancelled) return;
        setAiKeyHealth((prev) => ({
          ...prev,
          [prov]: {
            ok: Boolean(res.ok),
            text: res.ok ? res.message || 'API key verified.' : res.error || 'API key verification failed.',
          },
        }));
      })
      .catch(() => {
        // Ignore transient network failures on background probe
      });
    return () => {
      cancelled = true;
    };
  }, [isAuthenticated, settings]);

  useEffect(() => {
    if (!isAuthenticated) return;
    if (activeTab === 'overview') {
      if (!hasLoadedPortfolioRef.current) void fetchPortfolioData(false, true);
      else if (Date.now() - lastPortfolioFetchAtRef.current > 120_000) void fetchPortfolioData(false, false);
      if (!hasLoadedBriefingRef.current) void fetchBriefingOnly(true);
    } else if (activeTab === 'news') {
      if (!hasLoadedNewsRef.current) void fetchNewsFeed(true);
      if (!hasLoadedPortfolioRef.current) void fetchPortfolioData(false, false);
    }
  }, [isAuthenticated, activeTab, fetchPortfolioData, fetchBriefingOnly, fetchNewsFeed]);

  useEffect(() => {
    if (!isAuthenticated) {
      setServerBriefing(EMPTY_SERVER_BRIEFING);
      setServerNewsRefreshing(false);
      setLiveWebChats({});
      return;
    }
    return connectLiveEvents((evt, isReconnect) => {
      switch (evt.type) {
        case 'snapshot': {
          setServerBriefing(evt.briefing);
          setServerNewsRefreshing(Boolean(evt.news_refreshing));
          setServerCfoRunning(Boolean(evt.cfo_review_running));
          const mappedChats: Record<number, WebSessionChatState> = {};
          for (const st of Object.values(evt.web_chats || {})) {
            if (isChatStateActive(st)) mappedChats[st.session_id] = st;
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
        case 'briefing_status':
          setServerBriefing({
            running: evt.running,
            trading_date: evt.trading_date,
            refresh_news: evt.refresh_news,
            source: evt.source,
          });
          if (evt.running) setShowRunBriefingModal(false);
          if (!evt.refresh_news) setIsBriefingRefreshingNews(false);
          break;
        case 'briefing_completed':
          setServerBriefing(EMPTY_SERVER_BRIEFING);
          setIsBriefingRefreshingNews(false);
          void fetchBriefingAndSettings(false);
          void fetchPortfolioData(false, false);
          if (evt.refreshed_news) void fetchNewsFeed(false);
          break;
        case 'news_status':
          setServerNewsRefreshing(evt.running);
          break;
        case 'news_completed':
          setServerNewsRefreshing(false);
          setIsBriefingRefreshingNews(false);
          void fetchNewsFeed(false);
          break;
        case 'chat_state':
          setLiveWebChats((prev) => {
            const next = { ...prev };
            if (!isChatStateActive(evt)) delete next[evt.session_id];
            else next[evt.session_id] = evt;
            return next;
          });
          break;
        case 'chat_session_updated':
          if (evt.session) {
            setLatestSession((prev) => (prev && prev.id === evt.session.id ? evt.session : prev));
            setRecentSessions((prev) =>
              prev.map((s) =>
                s.id === evt.session.id
                  ? { ...s, message_count: evt.session.messages?.length ?? s.message_count }
                  : s
              )
            );
            setLiveSyncedSessionEvent({
              seq: ++syncSeqRef.current,
              completed_request_id: evt.completed_request_id,
              session: evt.session,
            });
          }
          break;
        case 'portfolio_updated':
          if (hasLoadedPortfolioRef.current && Date.now() - lastPortfolioFetchAtRef.current > 1500) {
            void fetchPortfolioData(false, false);
          }
          if (hasLoadedNewsRef.current) void fetchNewsFeed(false);
          setMoneyPlanVersion((v) => v + 1);
          break;
        case 'money_plan_updated':
          setMoneyPlanVersion((v) => v + 1);
          break;
        case 'money_plan_digest_status':
          setServerCfoRunning(Boolean(evt.running));
          break;
        case 'cfo_chat_updated':
          if (Array.isArray(evt.messages)) {
            setLiveCfoChatSyncEvent({ seq: ++syncSeqRef.current, messages: evt.messages });
          }
          break;
        case 'settings_updated':
          if (evt.settings) setSettings(evt.settings);
          if (evt.scheduler) setScheduler(evt.scheduler);
          break;
        case 'auth_sessions_changed':
          setAuthSessionsVersion((v) => v + 1);
          break;
      }
    });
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
      setNewsFeed(await api.refreshNews());
    } catch (err) {
      await handle409OrError(
        err,
        'News refresh is already running in another session — syncing live here.',
        'Failed to refresh news.',
        async () => {
          setServerNewsRefreshing(true);
          await fetchNewsFeed(false);
        }
      );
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
    if (!hasLoadedBriefingRef.current) void fetchBriefingOnly(false);
    if (effectiveRunningBriefing) {
      showAppNotice('amber', 'A daily briefing is already running — syncing live on this screen.');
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
      await handle409OrError(
        err,
        'A daily briefing is already running in another session — syncing live here.',
        'Failed to run daily briefing.',
        async () => {
          setServerBriefing((prev) => ({ ...prev, running: true }));
          await fetchBriefingAndSettings(false);
        }
      );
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

  const savedAiProvider: AiProviderId = settings.ai_provider || 'openrouter';
  const activeAiKeyError =
    settings.ai_server_ready && aiKeyHealth[savedAiProvider]?.ok === false
      ? aiKeyHealth[savedAiProvider]?.text
      : undefined;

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
        aiKeyError={activeAiKeyError}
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
            className={`pointer-events-auto flex items-start gap-2.5 rounded-xl border px-3.5 py-2.5 text-xs shadow-2xl backdrop-blur-md ${NOTICE_TONE_CLASSES[appNotice.tone]}`}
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
              <X className="ico-sm" />
            </button>
          </div>
        </div>
      )}

      <main
        className={
          activeTab === 'overview' ? 'flex-1 min-h-0 flex flex-col overflow-hidden' : 'flex-1'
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
                  if (!latestSession || updated.id === latestSession.id) setLatestSession(updated);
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
              aiKeyHealth={aiKeyHealth}
              onUpdateAiKeyHealth={(prov, res) =>
                setAiKeyHealth((prev) => {
                  const next = { ...prev };
                  if (res) next[prov] = res;
                  else delete next[prov];
                  return next;
                })
              }
              onDirtyChange={setHasUnsavedSettings}
              onSettingsChanged={(newSettings, newSched, evs, chs) => {
                settingsLoadedRef.current = true;
                lastCheckedAiKeyRef.current = '';
                setAiKeyHealth({});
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

      <ModalShell
        open={Boolean(pendingTabAfterDiscard)}
        onClose={() => setPendingTabAfterDiscard(null)}
        maxWidthClass="max-w-md"
        icon={<AlertTriangle className="h-4 w-4" />}
        iconBoxClass="bg-amber-500/15 border border-amber-500/35 text-amber-400"
        title="Unsaved Settings Changes"
        headerClassName="px-5 pt-5 pb-2"
        bodyClassName="px-5 pb-5"
      >
        <p className="text-xs sm:text-sm text-slate-300 leading-relaxed">
          You have unsaved changes on the Settings page. If you leave now, your changes will be
          lost.
        </p>
        <ModalActions
          onCancel={() => setPendingTabAfterDiscard(null)}
          cancelLabel="Stay on Settings"
          submitType="button"
          submitLabel="Discard & Leave"
          submitClassName="bg-rose-500 text-white hover:bg-rose-400"
          className="mt-5 flex items-center justify-end gap-2.5"
          onSubmitClick={() => {
            const dest = pendingTabAfterDiscard || 'overview';
            setPendingTabAfterDiscard(null);
            setHasUnsavedSettings(false);
            setActiveTab(dest);
          }}
        />
      </ModalShell>
    </div>
  );
};
