import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  Calculator,
  CheckCircle2,
  KeyRound,
  LayoutDashboard,
  Loader2,
  Lock,
  LogOut,
  Settings as SettingsIcon,
  TrendingUp,
  X,
  Zap,
} from 'lucide-react';
import {
  api,
  ApiHttpError,
  AppSettings,
  connectLiveEvents,
  Currency,
  DailySession,
  FxInfo,
  HoldingItem,
  LiveBriefingState,
  NewsFeedResponse,
  PortfolioSummary,
  RegisteredChannelItem,
  SchedulerStatus,
  SessionListItem,
  SupportedEventItem,
  TransactionRecord,
  WatchlistItem,
  WebSessionChatState,
} from './api';
import { LoadingSpinner } from './components/LoadingSpinner';
import { TransactionForm } from './components/TransactionForm';
import { MainPage } from './pages/MainPage';
import { SettingsPage, SettingsSectionId } from './pages/SettingsPage';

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
};

export const App: React.FC = () => {
  // Auth state
  const [authChecking, setAuthChecking] = useState(true);
  const [authEnabled, setAuthEnabled] = useState(false);
  const [isAuthenticated, setIsAuthenticated] = useState(false);
  const [loginPassword, setLoginPassword] = useState('');
  const [loginError, setLoginError] = useState<string | null>(null);
  const [isLoggingIn, setIsLoggingIn] = useState(false);

  // LINE 5-Min Quick-Trade Modal state
  const [showLineQuickTradeModal, setShowLineQuickTradeModal] = useState(false);

  // Page & Unsaved Settings state
  const [page, setPage] = useState<'main' | 'settings'>('main');
  const [hasUnsavedSettings, setHasUnsavedSettings] = useState(false);
  const [showUnsavedModal, setShowUnsavedModal] = useState(false);

  // Persisted lightweight Settings view state across Main <-> Settings navigation
  const [settingsSection, setSettingsSection] = useState<SettingsSectionId>('portfolio');
  const [settingsHoldingsPage, setSettingsHoldingsPage] = useState(1);
  const [settingsHoldingsSearch, setSettingsHoldingsSearch] = useState('');

  // Local UI preference (per browser/session, not shared across devices)
  const [currency, setCurrency] = useState<Currency>(() => readStoredCurrency());
  const [fx, setFx] = useState<FxInfo>({
    rate: 34.5,
    updated_at: null,
    source: 'default',
  });
  const [summary, setSummary] = useState<PortfolioSummary | null>(null);
  const [holdings, setHoldings] = useState<HoldingItem[]>([]);
  const [watchlist, setWatchlist] = useState<WatchlistItem[]>([]);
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

  // Live SSE cross-session state (syncs Briefing/Cron/News spinners & Chat queues across all open tabs)
  const [serverBriefing, setServerBriefing] = useState<LiveBriefingState>({
    running: false,
    trading_date: null,
    refresh_news: false,
    source: null,
  });
  const [serverNewsRefreshing, setServerNewsRefreshing] = useState(false);
  const [liveWebChats, setLiveWebChats] = useState<Record<number, WebSessionChatState>>({});
  const [liveSyncedSessionEvent, setLiveSyncedSessionEvent] = useState<{
    seq: number;
    completed_request_id: string | null;
    session: DailySession;
  } | null>(null);
  const [authSessionsVersion, setAuthSessionsVersion] = useState(0);
  const syncSeqRef = useRef(0);

  // Non-intrusive status / conflict toast banner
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

  // Run Briefing Confirmation Modal state
  const [showRunBriefingModal, setShowRunBriefingModal] = useState(false);
  const [briefingAlsoRefreshNews, setBriefingAlsoRefreshNews] = useState(false);

  const fetchPortfolioData = useCallback(async (forceRefresh = false, showInitialSpinner = false) => {
    if (showInitialSpinner) setIsLoadingPortfolio(true);
    if (forceRefresh) setIsRefreshingFx(true);
    try {
      const port = await api.getPortfolio(forceRefresh);
      setFx(port.fx);
      setSummary(port.summary);
      setHoldings(port.holdings);
      setWatchlist(port.watchlist || []);
      setRecentTransactions(port.recent_transactions || []);
    } catch (err) {
      console.error('Error loading portfolio:', err);
    } finally {
      setIsLoadingPortfolio(false);
      if (forceRefresh) setIsRefreshingFx(false);
    }
  }, []);

  const fetchNewsFeed = useCallback(async (showInitialSpinner = false) => {
    if (showInitialSpinner) setIsLoadingNews(true);
    try {
      const res = await api.getNews();
      setNewsFeed(res);
    } catch (err) {
      console.error('Error loading news feed:', err);
    } finally {
      setIsLoadingNews(false);
    }
  }, []);

  const fetchBriefingAndSettings = useCallback(async (showInitialSpinner = false) => {
    if (showInitialSpinner) setIsLoadingBriefing(true);
    try {
      const [briefingRes, settingsRes] = await Promise.all([
        api.getLatestBriefing(),
        api.getSettings(),
      ]);
      setLatestSession(briefingRes.latest_session);
      setRecentSessions(briefingRes.recent_sessions || []);
      if (briefingRes.current_trading_date) {
        setCurrentTradingDate(briefingRes.current_trading_date);
      }
      setScheduler(briefingRes.scheduler || settingsRes.scheduler);
      setSettings(settingsRes.settings);
      if (settingsRes.supported_events) setSupportedEvents(settingsRes.supported_events);
      if (settingsRes.registered_channels) setRegisteredChannels(settingsRes.registered_channels);
      if (settingsRes.core_system_prompt) setCoreSystemPrompt(settingsRes.core_system_prompt);
    } catch (err) {
      console.error('Error loading initial briefing/settings:', err);
    } finally {
      setIsLoadingBriefing(false);
    }
  }, []);

  // Listen for 401 unauthorized events (e.g. token revoked or .env password rotated)
  useEffect(() => {
    const handleUnauthorized = () => {
      setIsAuthenticated(false);
      setAuthEnabled(true);
    };
    window.addEventListener('stonks:unauthorized', handleUnauthorized);
    return () => window.removeEventListener('stonks:unauthorized', handleUnauthorized);
  }, []);

  // Check URL for 5-minute LINE magic ticket (?line_ticket=...&mode=quick-trade) or normal auth status
  useEffect(() => {
    let mounted = true;
    const initAuth = async () => {
      const params = new URLSearchParams(window.location.search);
      const lineTicket = params.get('line_ticket');
      const mode = params.get('mode');

      if (lineTicket) {
        try {
          await api.exchangeLineTicket(lineTicket);
          // Clean URL query params so ticket isn't reused on refresh
          window.history.replaceState({}, document.title, window.location.pathname);
          if (mounted) {
            setIsAuthenticated(true);
            if (mode === 'quick-trade') {
              setShowLineQuickTradeModal(true);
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
            setShowLineQuickTradeModal(true);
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

  // Load portfolio, news & briefing once authenticated
  useEffect(() => {
    if (!isAuthenticated) {
      setIsLoadingPortfolio(true);
      setIsLoadingBriefing(true);
      setIsLoadingNews(true);
      return;
    }
    fetchPortfolioData(false, true);
    fetchNewsFeed(true);
    fetchBriefingAndSettings(true);

    const interval = setInterval(() => {
      fetchPortfolioData(false, false);
    }, 120_000); // Update every 2 minutes

    return () => clearInterval(interval);
  }, [isAuthenticated, fetchPortfolioData, fetchNewsFeed, fetchBriefingAndSettings]);

  // Connect live SSE event stream so all open tabs (PC, Mobile, Cron) stay synchronized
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
            void fetchPortfolioData(false, false);
            void fetchBriefingAndSettings(false);
            void fetchNewsFeed(false);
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
          if (evt.running) {
            setShowRunBriefingModal(false);
          }
          if (!evt.refresh_news) {
            setIsBriefingRefreshingNews(false);
          }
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
          if (evt.refreshed_news) {
            void fetchNewsFeed(false);
          }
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
          void fetchPortfolioData(false, false);
          void fetchNewsFeed(false);
          break;
        }
        case 'settings_updated': {
          if (evt.settings) {
            setSettings(evt.settings);
          }
          if (evt.scheduler) {
            setScheduler(evt.scheduler);
          }
          break;
        }
        case 'auth_sessions_changed': {
          setAuthSessionsVersion((v) => v + 1);
          break;
        }
      }
    });

    return () => disconnect();
  }, [isAuthenticated, fetchBriefingAndSettings, fetchNewsFeed, fetchPortfolioData]);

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
      if (authEnabled) {
        setIsAuthenticated(false);
      }
    } catch {
      // ignore
    }
  };

  const handleRequestNavigateMain = () => {
    if (page === 'settings' && hasUnsavedSettings) {
      setShowUnsavedModal(true);
      return;
    }
    setPage('main');
  };

  const handleConfirmDiscardAndLeave = () => {
    setShowUnsavedModal(false);
    setHasUnsavedSettings(false);
    setPage('main');
  };

  const handleToggleCurrency = (nextCurr: Currency) => {
    setCurrency(nextCurr);
    try {
      window.localStorage.setItem(CURRENCY_STORAGE_KEY, nextCurr);
    } catch {
      // ignore storage errors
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
      console.error('Failed to refresh news:', err);
    } finally {
      setIsRefreshingNews(false);
    }
  };

  const existingTodaySession = currentTradingDate
    ? recentSessions.find((s) => s.trading_date === currentTradingDate) || null
    : null;

  const handleOpenRunBriefingModal = () => {
    if (holdings.length === 0) return;
    if (effectiveRunningBriefing) {
      showAppNotice(
        'amber',
        'A daily briefing is already running — syncing live on this screen.'
      );
      return;
    }
    // Default checked only when no stored news exists yet; otherwise keep manual briefing brief-only unless opted in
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
      if (res.current_trading_date) {
        setCurrentTradingDate(res.current_trading_date);
      }
      if (shouldRefreshNews && res.news) {
        setNewsFeed(res.news);
      }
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
      console.error('Failed to run briefing:', err);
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

  // Login Gate Screen when server password protection is enabled and user is not logged in
  if (authEnabled && !isAuthenticated) {
    return (
      <div className="flex min-h-[100dvh] items-center justify-center bg-slate-950 px-4">
        <div className="w-full max-w-md rounded-2xl border border-slate-800 bg-slate-900/90 p-6 shadow-2xl">
          <div className="flex items-center gap-3">
            <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-emerald-500 text-slate-950 shadow-lg shadow-emerald-500/20">
              <Lock className="h-5 w-5 stroke-[2.5]" />
            </div>
            <div>
              <h1 className="text-lg font-black tracking-tight text-white">
                STONKS
              </h1>
              <p className="text-xs text-slate-400">
                Sign in to access your portfolio &amp; AI advisor
              </p>
            </div>
          </div>

          <form onSubmit={handleLoginSubmit} className="mt-6 space-y-4">
            <div>
              <label className="block text-xs font-semibold text-slate-300 mb-1.5 flex items-center gap-1.5">
                <KeyRound className="h-3.5 w-3.5 text-emerald-400" />
                Password
              </label>
              <input
                type="password"
                required
                autoFocus
                value={loginPassword}
                onChange={(e) => setLoginPassword(e.target.value)}
                placeholder="Enter password"
                className="w-full rounded-xl border border-slate-700 bg-slate-950 px-3.5 py-2.5 text-sm text-white placeholder-slate-500 focus:border-emerald-500 focus:outline-none"
              />
            </div>

            {loginError && (
              <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 p-3 text-xs text-rose-300">
                {loginError}
              </div>
            )}

            <button
              type="submit"
              disabled={isLoggingIn || !loginPassword.trim()}
              className="flex w-full items-center justify-center gap-2 rounded-xl bg-emerald-500 py-2.5 text-sm font-bold text-slate-950 shadow-lg hover:bg-emerald-400 disabled:opacity-40 transition"
            >
              {isLoggingIn ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin" />
                  Signing in...
                </>
              ) : (
                'Sign In'
              )}
            </button>
          </form>
        </div>
      </div>
    );
  }

  return (
    <div
      className={
        page === 'main'
          ? 'h-[100dvh] overflow-hidden bg-slate-950 text-slate-100 flex flex-col'
          : 'min-h-[100dvh] bg-slate-950 text-slate-100 flex flex-col'
      }
    >
      {/* Top Header Bar — Sticky on both Main & Settings (Desktop + Mobile) */}
      <header className="sticky top-0 shrink-0 z-30 border-b border-slate-800/90 bg-slate-950/95 backdrop-blur-md">
        <div className="mx-auto flex max-w-[1600px] items-center justify-between gap-3 px-4 py-3 sm:px-6 sm:py-3.5">
          {/* LEFT: Brand Logo */}
          <button
            type="button"
            onClick={handleRequestNavigateMain}
            className="flex items-center gap-2.5 text-left group shrink-0"
          >
            <div className="flex h-8 w-8 sm:h-9 sm:w-9 items-center justify-center rounded-xl bg-emerald-500 text-slate-950 shadow-md shadow-emerald-500/15 group-hover:bg-emerald-400 transition">
              <TrendingUp className="h-4 w-4 sm:h-5 sm:w-5 stroke-[2.5]" />
            </div>
            <div>
              <div className="text-base sm:text-lg font-black tracking-tight text-white leading-none">
                STONKS
              </div>
              <div className="mt-0.5 text-[10px] text-slate-400 hidden sm:block">
                Pre-Market News & AI Portfolio Advisor
              </div>
            </div>
          </button>

          {/* RIGHT: Currency Toggle + Run Briefing + 2-Page Switcher + Logout */}
          <div className="flex items-center gap-1.5 sm:gap-2.5 shrink-0">
            {/* Currency Switcher ($ | ฿) */}
            <div className="flex items-center rounded-xl border border-slate-800 bg-slate-900/90 p-1">
              <button
                type="button"
                onClick={() => handleToggleCurrency('USD')}
                title="Display in USD ($)"
                className={`flex h-8 w-8 sm:h-auto sm:w-auto items-center justify-center rounded-lg sm:px-2.5 sm:py-1 text-xs font-bold transition ${
                  currency === 'USD'
                    ? 'bg-emerald-500 text-slate-950 shadow-sm'
                    : 'text-slate-400 hover:text-white'
                }`}
              >
                <span className="hidden sm:inline mr-1">USD</span>$
              </button>
              <button
                type="button"
                onClick={() => handleToggleCurrency('THB')}
                title="Display in THB (฿)"
                className={`flex h-8 w-8 sm:h-auto sm:w-auto items-center justify-center rounded-lg sm:px-2.5 sm:py-1 text-xs font-bold transition ${
                  currency === 'THB'
                    ? 'bg-emerald-500 text-slate-950 shadow-sm'
                    : 'text-slate-400 hover:text-white'
                }`}
              >
                <span className="hidden sm:inline mr-1">THB</span>฿
              </button>
            </div>

            {/* Run Briefing Trigger */}
            <button
              type="button"
              onClick={handleOpenRunBriefingModal}
              disabled={effectiveRunningBriefing || holdings.length === 0}
              title={
                effectiveRunningBriefing
                  ? 'Daily briefing is currently running'
                  : 'Run AI portfolio briefing now (with optional news refresh)'
              }
              className="inline-flex h-10 w-10 sm:h-auto sm:w-auto items-center justify-center gap-1.5 rounded-xl bg-emerald-500/20 border border-emerald-500/40 sm:px-3.5 sm:py-2 text-xs font-bold text-emerald-300 hover:bg-emerald-500/30 disabled:opacity-40 transition"
            >
              {effectiveRunningBriefing ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <Zap className="h-4 w-4" />
              )}
              <span className="hidden md:inline">
                {effectiveRunningBriefing ? 'Running Briefing...' : 'Run Briefing'}
              </span>
            </button>

            {/* 2-Page Switcher (Main | Settings) */}
            <div className="flex items-center rounded-xl border border-slate-800 bg-slate-900/90 p-1">
              <button
                type="button"
                onClick={handleRequestNavigateMain}
                title="Main Dashboard"
                className={`inline-flex h-8 w-8 sm:h-auto sm:w-auto items-center justify-center gap-1.5 rounded-lg sm:px-3 sm:py-1 text-xs font-bold transition ${
                  page === 'main'
                    ? 'bg-slate-800 text-white shadow'
                    : 'text-slate-400 hover:text-slate-200'
                }`}
              >
                <LayoutDashboard className="h-4 w-4" />
                <span className="hidden sm:inline">Main</span>
              </button>
              <button
                type="button"
                onClick={() => setPage('settings')}
                title="Settings & Portfolio Manager"
                className={`inline-flex h-8 w-8 sm:h-auto sm:w-auto items-center justify-center gap-1.5 rounded-lg sm:px-3 sm:py-1 text-xs font-bold transition ${
                  page === 'settings'
                    ? 'bg-slate-800 text-white shadow'
                    : 'text-slate-400 hover:text-slate-200'
                }`}
              >
                <SettingsIcon className="h-4 w-4" />
                <span className="hidden sm:inline">Settings</span>
              </button>
            </div>

            {/* Logout Current Device Button (when Auth is enabled) */}
            {authEnabled && (
              <button
                type="button"
                onClick={handleLogoutCurrentDevice}
                title="Logout this device"
                className="inline-flex h-10 w-10 items-center justify-center rounded-xl border border-slate-800 bg-slate-900/90 text-slate-400 hover:border-rose-500/40 hover:text-rose-300 transition"
              >
                <LogOut className="h-4 w-4" />
              </button>
            )}
          </div>
        </div>
      </header>

      {/* Non-intrusive Floating Status / Conflict Toast */}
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

      {/* Main Content Area — Keep MainPage mounted so fold states, pages, searches & chat draft stay intact */}
      <main className={page === 'main' ? 'flex-1 min-h-0 flex flex-col overflow-hidden' : 'flex-1'}>
        <div
          className={
            page === 'main' ? 'flex-1 min-h-0 flex flex-col overflow-hidden' : 'hidden'
          }
        >
          <MainPage
            isVisible={page === 'main'}
            currency={currency}
            userTimezone={userTz}
            configuredModel={settings.ai_flagship_model}
            aiServerReady={settings.ai_server_ready ?? true}
            fx={fx}
            isLoadingPortfolio={isLoadingPortfolio}
            isLoadingBriefing={isLoadingBriefing}
            isLoadingNews={isLoadingNews}
            isRefreshingFx={isRefreshingFx}
            isRefreshingNews={effectiveRefreshingNews}
            onRefreshFx={() => fetchPortfolioData(true)}
            onRefreshNews={handleRefreshNews}
            summary={summary}
            holdings={holdings}
            watchlist={watchlist}
            newsFeed={newsFeed}
            latestSession={latestSession}
            recentSessions={recentSessions}
            scheduler={scheduler}
            isRunningBriefing={effectiveRunningBriefing}
            isBriefingRefreshingNews={effectiveBriefingRefreshingNews}
            activeBriefingTradingDate={serverBriefing.trading_date}
            liveWebChats={liveWebChats}
            liveSyncedSessionEvent={liveSyncedSessionEvent}
            onNavigateSettings={() => {
              setSettingsSection('portfolio');
              setPage('settings');
            }}
            onPortfolioChanged={() => fetchPortfolioData(false, false)}
            onSessionUpdated={(updated) => {
              if (!latestSession || updated.id === latestSession.id) {
                setLatestSession(updated);
              }
            }}
            onRefreshBriefing={() => fetchBriefingAndSettings(false)}
            onShowNotice={showAppNotice}
          />
        </div>
        {page === 'settings' && (
          <SettingsPage
            activeSection={settingsSection}
            onActiveSectionChange={setSettingsSection}
            holdingsPage={settingsHoldingsPage}
            onHoldingsPageChange={setSettingsHoldingsPage}
            holdingsSearch={settingsHoldingsSearch}
            onHoldingsSearchChange={setSettingsHoldingsSearch}
            currency={currency}
            fx={fx}
            summary={summary}
            isLoadingPortfolio={isLoadingPortfolio}
            holdings={holdings}
            watchlist={watchlist}
            authSessionsVersion={authSessionsVersion}
            recentTransactions={recentTransactions}
            settings={settings}
            scheduler={scheduler}
            supportedEvents={supportedEvents}
            registeredChannels={registeredChannels}
            coreSystemPrompt={coreSystemPrompt}
            onDirtyChange={setHasUnsavedSettings}
            onPortfolioChanged={async () => {
              await Promise.all([fetchPortfolioData(false, false), fetchNewsFeed(false)]);
            }}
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
      </main>

      {/* Focused 5-Minute Quick-Trade Modal Drawer */}
      {showLineQuickTradeModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/85 backdrop-blur-sm p-3 sm:p-4">
          <div className="w-full max-w-2xl rounded-2xl border border-emerald-500/40 bg-slate-900 p-4 sm:p-6 shadow-2xl space-y-4">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <Calculator className="h-5 w-5 text-emerald-400" />
                <h3 className="text-base font-bold text-white">
                  Quick Portfolio Update
                </h3>
              </div>
              <button
                type="button"
                onClick={() => setShowLineQuickTradeModal(false)}
                className="rounded-lg p-1 text-slate-400 hover:bg-slate-800 hover:text-white"
              >
                <X className="h-5 w-5" />
              </button>
            </div>
            <p className="text-xs text-slate-300">
              Authenticated via your 5-minute messaging plugin ticket. Search any US ticker below to log a trade and update your holdings.
            </p>
            <TransactionForm
              fxRate={fx.rate || 34.5}
              holdings={holdings}
              onSuccess={async () => {
                await fetchPortfolioData(false);
              }}
            />
            <div className="flex justify-end gap-2 pt-1">
              <button
                type="button"
                onClick={() => {
                  setShowLineQuickTradeModal(false);
                  setPage('settings');
                }}
                className="rounded-xl border border-slate-700 bg-slate-800 px-3.5 py-1.5 text-xs font-semibold text-slate-200 hover:bg-slate-700"
              >
                Open Full Settings & Override Table
              </button>
              <button
                type="button"
                onClick={() => setShowLineQuickTradeModal(false)}
                className="rounded-xl bg-emerald-500 px-4 py-1.5 text-xs font-bold text-slate-950 hover:bg-emerald-400"
              >
                Done
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Run Briefing Confirmation Modal (Overwrite Warning + Optional News Refresh) */}
      {showRunBriefingModal && (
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
                onClick={() => setShowRunBriefingModal(false)}
                className="rounded-lg p-1 text-slate-400 hover:bg-slate-800 hover:text-white transition"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            {existingTodaySession ? (
              <div className="rounded-xl border border-amber-500/40 bg-amber-500/10 p-3 text-xs text-amber-200 flex items-start gap-2.5 leading-relaxed">
                <AlertTriangle className="h-4 w-4 text-amber-400 shrink-0 mt-0.5" />
                <div>
                  A briefing session for{' '}
                  <strong className="font-mono text-amber-100">{currentTradingDate}</strong>{' '}
                  already exists. Running this will{' '}
                  <strong className="text-amber-100">
                    overwrite today's Daily Advice and reset today's chat history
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
                checked={briefingAlsoRefreshNews}
                onChange={(e) => setBriefingAlsoRefreshNews(e.target.checked)}
                className="mt-0.5 h-4 w-4 accent-emerald-500 shrink-0"
              />
              <div>
                <div className="text-xs font-bold text-white">
                  Also refresh news first
                </div>
                <p className="mt-0.5 text-[11px] text-slate-400 leading-snug">
                  Scrapes & AI-summarizes the latest headlines for your holdings first, then runs the briefing based on that refreshed news. Leave unchecked to reuse stored news.
                </p>
              </div>
            </label>

            <div className="flex items-center justify-end gap-2.5 pt-1">
              <button
                type="button"
                onClick={() => setShowRunBriefingModal(false)}
                className="rounded-xl border border-slate-700 bg-slate-800 px-4 py-2 text-xs font-bold text-slate-200 hover:bg-slate-700 transition"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={handleConfirmRunBriefing}
                className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-500 px-4 py-2 text-xs font-bold text-slate-950 hover:bg-emerald-400 transition"
              >
                <Zap className="h-3.5 w-3.5" />
                {briefingAlsoRefreshNews
                  ? 'Refresh News & Run Briefing'
                  : existingTodaySession
                  ? 'Overwrite & Run Briefing'
                  : 'Run Briefing'}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Unsaved Settings Changes Warning Modal */}
      {showUnsavedModal && (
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
                onClick={() => setShowUnsavedModal(false)}
                className="rounded-xl border border-slate-700 bg-slate-800 px-4 py-2 text-xs font-bold text-slate-200 hover:bg-slate-700 transition"
              >
                Stay on Settings
              </button>
              <button
                type="button"
                onClick={handleConfirmDiscardAndLeave}
                className="rounded-xl bg-rose-500 px-4 py-2 text-xs font-bold text-white hover:bg-rose-400 transition"
              >
                Discard & Leave
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
