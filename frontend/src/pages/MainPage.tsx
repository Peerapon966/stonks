import React, { useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  Bot,
  ChevronDown,
  Compass,
  ExternalLink,
  History,
  Loader2,
  Lock,
  MessageSquare,
  RefreshCw,
  Search,
  Send,
  Sparkles,
  Square,
  Trash2,
  TrendingUp,
  Wallet,
  X,
} from 'lucide-react';
import {
  api,
  ApiHttpError,
  Currency,
  DailySession,
  formatDateTimeInTz,
  formatMoney,
  formatTimeInTz,
  FxInfo,
  HoldingItem,
  isSessionChatReady,
  isValidStrategyTag,
  NewsFeedResponse,
  PortfolioSummary,
  SchedulerStatus,
  SearchResultItem,
  SessionListItem,
  STRATEGY_TAG_LIST,
  STRATEGY_TAG_META,
  StrategyTag,
  TickerNewsSummary,
  WatchlistItem,
  WebSessionChatState,
} from '../api';
import { LoadingSpinner } from '../components/LoadingSpinner';
import { MarkdownRenderer, renderInline } from '../components/MarkdownRenderer';
import { PaginationBar } from '../components/PaginationBar';
import { StrategyQuickPicker } from '../components/StrategyQuickPicker';

const PORTFOLIO_PAGE_SIZE = 5;
const NEWS_PAGE_SIZE = 3;
const STORAGE_KEY_PORTFOLIO_EXPANDED = 'stonks_ui_portfolio_expanded';
const STORAGE_KEY_NEWS_EXPANDED = 'stonks_ui_news_expanded';

function readStoredBool(key: string, fallback: boolean): boolean {
  try {
    const raw = window.localStorage.getItem(key);
    if (raw === 'true') return true;
    if (raw === 'false') return false;
  } catch {
    // ignore storage errors
  }
  return fallback;
}

function writeStoredBool(key: string, value: boolean): void {
  try {
    window.localStorage.setItem(key, value ? 'true' : 'false');
  } catch {
    // ignore storage errors
  }
}

function matchesTickerQuery(ticker: string, rawQuery: string): boolean {
  const q = rawQuery.trim().toLowerCase();
  if (!q) return true;
  const tokens = q.split(/[\s,]+/).filter(Boolean);
  const sym = ticker.toLowerCase();
  return tokens.some((tok) => sym.includes(tok));
}

interface MainPageProps {
  isVisible?: boolean;
  currency: Currency;
  userTimezone: string;
  configuredModel: string;
  aiServerReady: boolean;
  fx: FxInfo;
  isLoadingPortfolio: boolean;
  isLoadingBriefing: boolean;
  isLoadingNews: boolean;
  isRefreshingFx: boolean;
  isRefreshingNews: boolean;
  onRefreshFx: () => void;
  onRefreshNews: () => Promise<void>;
  summary: PortfolioSummary | null;
  holdings: HoldingItem[];
  watchlist?: WatchlistItem[];
  newsFeed: NewsFeedResponse;
  latestSession: DailySession | null;
  recentSessions: SessionListItem[];
  scheduler: SchedulerStatus | null;
  isRunningBriefing: boolean;
  isBriefingRefreshingNews: boolean;
  activeBriefingTradingDate?: string | null;
  liveWebChats?: Record<number, WebSessionChatState>;
  liveSyncedSessionEvent?: {
    seq: number;
    completed_request_id: string | null;
    session: DailySession;
  } | null;
  onNavigateSettings: () => void;
  onPortfolioChanged?: () => Promise<void> | void;
  onSessionUpdated: (session: DailySession) => void;
  onRefreshBriefing?: () => Promise<void> | void;
  onShowNotice?: (tone: 'amber' | 'rose' | 'emerald', message: string) => void;
}

export const MainPage: React.FC<MainPageProps> = ({
  isVisible = true,
  currency,
  userTimezone,
  configuredModel,
  aiServerReady,
  fx,
  isLoadingPortfolio,
  isLoadingBriefing,
  isLoadingNews,
  isRefreshingFx,
  isRefreshingNews,
  onRefreshFx,
  onRefreshNews,
  summary,
  holdings,
  watchlist = [],
  newsFeed,
  latestSession,
  recentSessions,
  scheduler,
  isRunningBriefing,
  isBriefingRefreshingNews,
  activeBriefingTradingDate = null,
  liveWebChats = {},
  liveSyncedSessionEvent = null,
  onNavigateSettings,
  onPortfolioChanged,
  onSessionUpdated,
  onRefreshBriefing,
  onShowNotice,
}) => {
  const [mobileTab, setMobileTab] = useState<'port_news' | 'advice_chat'>('port_news');
  const [portfolioExpanded, setPortfolioExpanded] = useState(() =>
    readStoredBool(STORAGE_KEY_PORTFOLIO_EXPANDED, true)
  );
  const [newsExpanded, setNewsExpanded] = useState(() =>
    readStoredBool(STORAGE_KEY_NEWS_EXPANDED, true)
  );
  const [portfolioPage, setPortfolioPage] = useState(1);
  const [newsPage, setNewsPage] = useState(1);
  const [portfolioTickerSearch, setPortfolioTickerSearch] = useState('');
  const [portfolioTagFilter, setPortfolioTagFilter] = useState<'all' | StrategyTag>('all');
  const [newsTickerSearch, setNewsTickerSearch] = useState('');
  const [activeSession, setActiveSession] = useState<DailySession | null>(latestSession);
  const [loadingSession, setLoadingSession] = useState(false);

  // Persist section fold preferences across reloads
  useEffect(() => {
    writeStoredBool(STORAGE_KEY_PORTFOLIO_EXPANDED, portfolioExpanded);
  }, [portfolioExpanded]);

  useEffect(() => {
    writeStoredBool(STORAGE_KEY_NEWS_EXPANDED, newsExpanded);
  }, [newsExpanded]);

  // 7-day search state (Web only) — collapsible to keep top clean
  const [showSearchBar, setShowSearchBar] = useState(false);
  const [searchQuery, setSearchQuery] = useState('');
  const [searchResults, setSearchResults] = useState<SearchResultItem[] | null>(null);
  const [isSearching, setIsSearching] = useState(false);

  // Chat state + cancellation + Opportunity Scout
  const [chatInput, setChatInput] = useState('');
  const [pendingUserMessage, setPendingUserMessage] = useState<string | null>(null);
  const [isSendingChat, setIsSendingChat] = useState(false);
  const [isScoutingIdeas, setIsScoutingIdeas] = useState(false);
  const [activeChatReqId, setActiveChatReqId] = useState<string | null>(null);
  const [deletingMsgId, setDeletingMsgId] = useState<number | null>(null);
  const [chatError, setChatError] = useState<string | null>(null);
  const abortControllerRef = useRef<AbortController | null>(null);
  const activeChatRequestIdRef = useRef<string | null>(null);
  const userCancelledChatRef = useRef(false);
  const leftPaneScrollRef = useRef<HTMLDivElement>(null);
  const leftPaneScrollTopRef = useRef(0);
  const chatScrollRef = useRef<HTMLDivElement>(null);
  const chatScrollStateRef = useRef<{ top: number; atBottom: boolean }>({
    top: 0,
    atBottom: true,
  });
  const pendingChatScrollBottomRef = useRef(true);
  const prevVisibleRef = useRef(isVisible);
  const chatEndRef = useRef<HTMLDivElement>(null);

  const prevLatestIdRef = useRef<number | null>(null);

  useEffect(() => {
    if (!latestSession) {
      setActiveSession(null);
      prevLatestIdRef.current = null;
      return;
    }
    const isNewLatest = prevLatestIdRef.current !== latestSession.id;
    prevLatestIdRef.current = latestSession.id;
    if (!activeSession || activeSession.id === latestSession.id || isNewLatest) {
      setActiveSession(latestSession);
    }
  }, [latestSession]);

  // Apply live cross-session chat commits/deletes pushed via SSE (without duplicating our own in-flight HTTP response)
  useEffect(() => {
    if (!liveSyncedSessionEvent || !activeSession) return;
    if (liveSyncedSessionEvent.session.id !== activeSession.id) return;
    if (
      liveSyncedSessionEvent.completed_request_id &&
      liveSyncedSessionEvent.completed_request_id === activeChatRequestIdRef.current
    ) {
      return;
    }
    setActiveSession(liveSyncedSessionEvent.session);
    if (chatScrollStateRef.current.atBottom || isSendingChat) {
      setTimeout(() => {
        chatEndRef.current?.scrollIntoView({ behavior: 'smooth' });
      }, 60);
    }
  }, [liveSyncedSessionEvent?.seq]);

  // Start chat scrolled to the latest (bottom) message on initial load, session switch, or mobile Chat tab open
  useEffect(() => {
    if (isLoadingBriefing || loadingSession || isRunningBriefing || !activeSession) return;
    if (!isVisible) {
      pendingChatScrollBottomRef.current = true;
      return;
    }
    pendingChatScrollBottomRef.current = false;
    const frame = requestAnimationFrame(() => {
      if (chatScrollRef.current) {
        chatScrollRef.current.scrollTop = chatScrollRef.current.scrollHeight;
        chatScrollStateRef.current = {
          top: chatScrollRef.current.scrollTop,
          atBottom: true,
        };
      }
    });
    return () => cancelAnimationFrame(frame);
  }, [activeSession?.id, isLoadingBriefing, loadingSession, isRunningBriefing, mobileTab]);

  // Restore scroll positions when returning from Settings -> Main (browsers reset scrollTop on display: none)
  useEffect(() => {
    const justBecameVisible = isVisible && !prevVisibleRef.current;
    prevVisibleRef.current = isVisible;
    if (!justBecameVisible) return;
    const frame = requestAnimationFrame(() => {
      if (leftPaneScrollRef.current) {
        leftPaneScrollRef.current.scrollTop = leftPaneScrollTopRef.current;
      }
      if (chatScrollRef.current) {
        if (pendingChatScrollBottomRef.current || chatScrollStateRef.current.atBottom) {
          chatScrollRef.current.scrollTop = chatScrollRef.current.scrollHeight;
          pendingChatScrollBottomRef.current = false;
        } else {
          chatScrollRef.current.scrollTop = chatScrollStateRef.current.top;
        }
      }
    });
    return () => cancelAnimationFrame(frame);
  }, [isVisible]);

  // Also restore left-pane scroll position when switching back to Portfolio & News tab on mobile
  useEffect(() => {
    if (!isVisible || mobileTab !== 'port_news') return;
    const frame = requestAnimationFrame(() => {
      if (leftPaneScrollRef.current) {
        leftPaneScrollRef.current.scrollTop = leftPaneScrollTopRef.current;
      }
    });
    return () => cancelAnimationFrame(frame);
  }, [mobileTab, isVisible]);

  const chatReady = isSessionChatReady(activeSession);

  const handleSelectSession = async (sessionId: number) => {
    setLoadingSession(true);
    setSearchResults(null);
    try {
      const res = await api.getSessionById(sessionId);
      setActiveSession(res.session);
    } catch (err) {
      console.error('Failed to load session:', err);
    } finally {
      setLoadingSession(false);
    }
  };

  const handleSearch = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!searchQuery.trim()) {
      setSearchResults(null);
      return;
    }
    setIsSearching(true);
    try {
      const res = await api.searchBriefingAndChats(searchQuery.trim());
      setSearchResults(res.results);
    } catch (err) {
      console.error('Search error:', err);
    } finally {
      setIsSearching(false);
    }
  };

  const handleCancelChat = () => {
    userCancelledChatRef.current = true;
    const reqId = activeChatRequestIdRef.current;
    activeChatRequestIdRef.current = null;
    setActiveChatReqId(null);
    if (reqId) {
      api.cancelChatMessage(reqId).catch(() => {
        // Ignore network errors on explicit cancel signal
      });
    }
    if (abortControllerRef.current) {
      abortControllerRef.current.abort();
      abortControllerRef.current = null;
    }
  };

  const handleSendChat = async (e: React.FormEvent) => {
    e.preventDefault();
    const text = chatInput.trim();
    if (!text || isSendingChat || !chatReady || !activeSession) return;

    const controller = new AbortController();
    const reqId =
      typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
        ? crypto.randomUUID()
        : `chat-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
    abortControllerRef.current = controller;
    activeChatRequestIdRef.current = reqId;
    setActiveChatReqId(reqId);
    userCancelledChatRef.current = false;

    setChatInput('');
    setPendingUserMessage(text);
    setChatError(null);
    setIsSendingChat(true);

    setTimeout(() => {
      chatEndRef.current?.scrollIntoView({ behavior: 'smooth' });
    }, 50);

    try {
      const res = await api.sendChatMessage(text, activeSession.id, controller.signal, reqId);
      setPendingUserMessage(null);
      setActiveSession(res.session);
      onSessionUpdated(res.session);
      setTimeout(() => {
        chatEndRef.current?.scrollIntoView({ behavior: 'smooth' });
      }, 80);
    } catch (err: unknown) {
      setPendingUserMessage(null);
      setChatInput(text);
      const isAbort =
        userCancelledChatRef.current ||
        controller.signal.aborted ||
        (err instanceof Error && err.name === 'AbortError');
      if (!isAbort) {
        if (err instanceof ApiHttpError && err.status === 409) {
          onRefreshBriefing?.();
        }
        setChatError(
          err instanceof Error
            ? `${err.message} (Message was not saved to history)`
            : 'Failed to send message (not saved to history)'
        );
      }
    } finally {
      abortControllerRef.current = null;
      activeChatRequestIdRef.current = null;
      setActiveChatReqId(null);
      userCancelledChatRef.current = false;
      setIsSendingChat(false);
    }
  };

  const handleScoutIdeas = async () => {
    if (isSendingChat || !chatReady || !activeSession) return;
    if (liveWebChats[activeSession.id]?.scouting_active) {
      onShowNotice?.(
        'amber',
        'Opportunity Scout is already running in another session — syncing live here.'
      );
      return;
    }

    const controller = new AbortController();
    const reqId =
      typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
        ? crypto.randomUUID()
        : `scout-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
    abortControllerRef.current = controller;
    activeChatRequestIdRef.current = reqId;
    setActiveChatReqId(reqId);
    userCancelledChatRef.current = false;

    setPendingUserMessage('Scout 1–3 month trade opportunities (Watchlist + US Market Scan)...');
    setChatError(null);
    setIsSendingChat(true);
    setIsScoutingIdeas(true);

    setTimeout(() => {
      chatEndRef.current?.scrollIntoView({ behavior: 'smooth' });
    }, 50);

    try {
      const res = await api.scoutOpportunities(activeSession.id, controller.signal, reqId);
      setPendingUserMessage(null);
      setActiveSession(res.session);
      onSessionUpdated(res.session);
      setTimeout(() => {
        chatEndRef.current?.scrollIntoView({ behavior: 'smooth' });
      }, 80);
    } catch (err: unknown) {
      setPendingUserMessage(null);
      const isAbort =
        userCancelledChatRef.current ||
        controller.signal.aborted ||
        (err instanceof Error && err.name === 'AbortError');
      if (!isAbort) {
        if (err instanceof ApiHttpError && err.status === 409) {
          if (err.message.toLowerCase().includes('already running')) {
            onShowNotice?.('amber', err.message);
            return;
          }
          onRefreshBriefing?.();
        }
        setChatError(
          err instanceof Error
            ? `${err.message} (Opportunity scan was not saved)`
            : 'Failed to scout opportunities'
        );
      }
    } finally {
      abortControllerRef.current = null;
      activeChatRequestIdRef.current = null;
      setActiveChatReqId(null);
      userCancelledChatRef.current = false;
      setIsSendingChat(false);
      setIsScoutingIdeas(false);
    }
  };

  const handleDeleteChatTurn = async (messageId: number) => {
    if (!activeSession || deletingMsgId !== null) return;
    setDeletingMsgId(messageId);
    setChatError(null);
    try {
      const res = await api.deleteChatTurn(activeSession.id, messageId);
      setActiveSession(res.session);
      onSessionUpdated(res.session);
    } catch (err: unknown) {
      setChatError(err instanceof Error ? err.message : 'Failed to remove message turn');
    } finally {
      setDeletingMsgId(null);
    }
  };

  const fxRate = fx.rate || 34.5;
  const newsSummaries: TickerNewsSummary[] = newsFeed.items || [];
  const newsBusy = isRefreshingNews || isBriefingRefreshingNews;

  const isViewingLatestOrEmpty =
    !activeSession || !latestSession || activeSession.id === latestSession.id;
  const isBriefingOnCurrentView =
    isRunningBriefing &&
    (isViewingLatestOrEmpty ||
      !activeBriefingTradingDate ||
      activeSession?.trading_date === activeBriefingTradingDate);

  const currentSessionChatState = activeSession ? liveWebChats[activeSession.id] : undefined;
  const effectiveScoutingIdeas =
    isScoutingIdeas || Boolean(currentSessionChatState?.scouting_active);
  const myQueueIndex =
    isSendingChat && activeChatReqId && currentSessionChatState
      ? currentSessionChatState.queued_request_ids.indexOf(activeChatReqId)
      : -1;
  const otherSessionReplying =
    !isSendingChat &&
    Boolean(
      currentSessionChatState?.active_request_id ||
        currentSessionChatState?.scouting_active ||
        currentSessionChatState?.scouting_prep
    );
  const otherSessionIsScouting =
    !isSendingChat &&
    Boolean(
      currentSessionChatState?.active_mode === 'scout' ||
        currentSessionChatState?.scouting_active ||
        currentSessionChatState?.scouting_prep
    );
  const otherQueuedCount = currentSessionChatState?.queued_request_ids.length ?? 0;

  useEffect(() => {
    if (otherSessionReplying && chatScrollStateRef.current.atBottom) {
      const timer = setTimeout(() => {
        chatEndRef.current?.scrollIntoView({ behavior: 'smooth' });
      }, 40);
      return () => clearTimeout(timer);
    }
  }, [otherSessionReplying]);

  const holdingTagByTicker = new Map<string, StrategyTag>();
  for (const h of holdings) {
    if (isValidStrategyTag(h.strategy_tag)) {
      holdingTagByTicker.set(h.ticker.toUpperCase(), h.strategy_tag);
    }
  }

  const bucketStats = (() => {
    const stats: Record<StrategyTag, { count: number; weightPct: number }> = {
      core: { count: 0, weightPct: 0 },
      satellite: { count: 0, weightPct: 0 },
      trade: { count: 0, weightPct: 0 },
    };
    for (const h of holdings) {
      if (isValidStrategyTag(h.strategy_tag)) {
        stats[h.strategy_tag].count += 1;
        stats[h.strategy_tag].weightPct += h.weight_pct || 0;
      }
    }
    return stats;
  })();

  const filteredHoldings = holdings.filter((h) => {
    if (portfolioTagFilter !== 'all' && h.strategy_tag !== portfolioTagFilter) {
      return false;
    }
    return matchesTickerQuery(h.ticker, portfolioTickerSearch);
  });
  const filteredNews = newsSummaries.filter((item) =>
    matchesTickerQuery(item.ticker, newsTickerSearch)
  );

  // Reset to page 1 when search query or strategy filter changes
  useEffect(() => {
    setPortfolioPage(1);
  }, [portfolioTickerSearch, portfolioTagFilter]);

  useEffect(() => {
    setNewsPage(1);
  }, [newsTickerSearch]);

  // Auto-clamp pagination pages if filtered list shrinks
  useEffect(() => {
    const maxPortPage = Math.max(1, Math.ceil(filteredHoldings.length / PORTFOLIO_PAGE_SIZE));
    setPortfolioPage((prev) => Math.min(prev, maxPortPage));
  }, [filteredHoldings.length]);

  useEffect(() => {
    const maxNewsPage = Math.max(1, Math.ceil(filteredNews.length / NEWS_PAGE_SIZE));
    setNewsPage((prev) => Math.min(prev, maxNewsPage));
  }, [filteredNews.length]);

  const paginatedHoldings = filteredHoldings.slice(
    (portfolioPage - 1) * PORTFOLIO_PAGE_SIZE,
    portfolioPage * PORTFOLIO_PAGE_SIZE
  );
  const paginatedNews = filteredNews.slice(
    (newsPage - 1) * NEWS_PAGE_SIZE,
    newsPage * NEWS_PAGE_SIZE
  );

  const displayModelName = (() => {
    if (isLoadingBriefing && !activeSession) return 'Loading...';
    if (!aiServerReady) return 'No API key';
    const raw = (activeSession?.model_used || '').trim();
    if (
      raw &&
      !raw.toLowerCase().includes('no api key') &&
      !raw.toLowerCase().includes('quantitative-fallback')
    ) {
      return raw;
    }
    return configuredModel || 'Ready';
  })();

  const getSentimentBadge = (sentiment: string) => {
    const s = (sentiment || 'NEUTRAL').toUpperCase();
    if (s.includes('BULL')) {
      return 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30';
    }
    if (s.includes('BEAR')) {
      return 'bg-rose-500/15 text-rose-300 border-rose-500/30';
    }
    if (s.includes('MIX')) {
      return 'bg-amber-500/15 text-amber-300 border-amber-500/30';
    }
    return 'bg-slate-800 text-slate-300 border-slate-700';
  };

  return (
    <div className="mx-auto flex w-full max-w-[1600px] flex-1 min-h-0 flex-col overflow-hidden px-3.5 pt-3.5 pb-3 sm:px-6 sm:py-5">
      {/* Mobile Segmented Switcher (< 1024px) — Breathable spacing */}
      <div className="mb-3.5 flex shrink-0 rounded-xl border border-slate-800 bg-slate-900/90 p-1 lg:hidden">
        <button
          type="button"
          onClick={() => setMobileTab('port_news')}
          className={`flex flex-1 items-center justify-center gap-2 rounded-lg py-2 text-xs font-semibold transition ${
            mobileTab === 'port_news'
              ? 'bg-emerald-500 text-slate-950 shadow'
              : 'text-slate-400 hover:text-slate-200'
          }`}
        >
          <Wallet className="h-4 w-4" />
          Portfolio & News
        </button>
        <button
          type="button"
          onClick={() => setMobileTab('advice_chat')}
          className={`flex flex-1 items-center justify-center gap-2 rounded-lg py-2 text-xs font-semibold transition ${
            mobileTab === 'advice_chat'
              ? 'bg-emerald-500 text-slate-950 shadow'
              : 'text-slate-400 hover:text-slate-200'
          }`}
        >
          <Sparkles className="h-4 w-4" />
          AI Advice & Chat
        </button>
      </div>

      {/* Main 2-Column Split Grid on Desktop / Single Active Pane on Mobile */}
      <div className="flex-1 min-h-0 grid grid-cols-1 gap-5 lg:grid-cols-12 overflow-hidden">
        {/* =============================================================== */}
        {/* LEFT COLUMN (7 cols): PORTFOLIO + TODAY'S NEWS SUMMARIES        */}
        {/* =============================================================== */}
        <div
          ref={leftPaneScrollRef}
          onScroll={(e) => {
            if (e.currentTarget.clientHeight > 0) {
              leftPaneScrollTopRef.current = e.currentTarget.scrollTop;
            }
          }}
          className={`h-full min-h-0 overflow-y-auto pr-0.5 space-y-5 pb-4 lg:col-span-7 ${
            mobileTab === 'advice_chat' ? 'hidden lg:block' : 'block'
          }`}
        >
          {/* 1. Portfolio Summary Cards (Foldable + Paginated) */}
          <div className="rounded-2xl border border-slate-800/90 bg-slate-900/70 p-4 sm:p-5 shadow-lg">
            <div
              className={`flex flex-wrap items-center justify-between gap-2.5 ${
                portfolioExpanded ? 'mb-4' : ''
              }`}
            >
              <div className="min-w-0">
                <button
                  type="button"
                  onClick={() => setPortfolioExpanded((prev) => !prev)}
                  aria-expanded={portfolioExpanded}
                  className="group flex items-center gap-2 text-left"
                >
                  <ChevronDown
                    className={`h-4 w-4 shrink-0 text-slate-400 transition-transform duration-200 group-hover:text-emerald-400 ${
                      portfolioExpanded ? '' : '-rotate-90'
                    }`}
                  />
                  <Wallet className="h-4 w-4 shrink-0 text-emerald-400" />
                  <h2 className="text-base font-bold text-white group-hover:text-emerald-200 transition">
                    Portfolio Overview
                  </h2>
                  {!portfolioExpanded && summary && !isLoadingPortfolio && (
                    <span className="ml-1 inline-flex items-center gap-1.5 rounded-md border border-slate-800 bg-slate-950/90 px-2 py-0.5 font-mono text-[11px] font-semibold text-slate-200">
                      <span>{formatMoney(summary.total_market_value_usd, currency, fxRate)}</span>
                      <span
                        className={
                          summary.total_unrealized_pnl_pct >= 0
                            ? 'text-emerald-400'
                            : 'text-rose-400'
                        }
                      >
                        {summary.total_unrealized_pnl_pct >= 0 ? '+' : ''}
                        {summary.total_unrealized_pnl_pct.toFixed(2)}%
                      </span>
                    </span>
                  )}
                </button>
                {portfolioExpanded && (
                  <div className="mt-0.5 pl-6 flex items-center gap-1.5 text-xs text-slate-400">
                    <span>US Market (NYSE/NASDAQ) • 1 USD = {fxRate.toFixed(2)} THB</span>
                    <button
                      type="button"
                      onClick={onRefreshFx}
                      disabled={isRefreshingFx}
                      title={`Refresh FX & Quotes (${
                        fx.updated_at
                          ? `Last: ${formatTimeInTz(fx.updated_at, userTimezone)} ${userTimezone}`
                          : 'Updates every 2m'
                      })`}
                      className="inline-flex items-center justify-center rounded-md border border-slate-800 bg-slate-950/80 p-1 text-slate-400 hover:border-emerald-500/40 hover:text-emerald-400 transition"
                    >
                      <RefreshCw
                        className={`h-3 w-3 ${
                          isRefreshingFx ? 'animate-spin text-emerald-400' : ''
                        }`}
                      />
                    </button>
                  </div>
                )}
              </div>
              <button
                type="button"
                onClick={onNavigateSettings}
                className="rounded-lg border border-slate-700 bg-slate-800/80 px-3 py-1.5 text-xs font-medium text-slate-200 hover:border-emerald-500/50 hover:text-emerald-300 transition"
              >
                + Log Trade / Edit Port
              </button>
            </div>

            {portfolioExpanded && (isLoadingPortfolio ? (
              <LoadingSpinner
                label="Loading portfolio & live quotes..."
                className="py-10"
              />
            ) : (
              <>
                {summary ? (
                  <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                    <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3">
                      <div className="text-[11px] font-medium uppercase tracking-wider text-slate-400">
                        Market Value
                      </div>
                      <div className="mt-1 text-lg sm:text-xl font-bold text-white">
                        {formatMoney(summary.total_market_value_usd, currency, fxRate)}
                      </div>
                      <div className="mt-0.5 text-[11px] text-slate-500">
                        {currency === 'USD'
                          ? `฿${summary.total_market_value_thb.toLocaleString(undefined, { maximumFractionDigits: 0 })}`
                          : `$${summary.total_market_value_usd.toLocaleString(undefined, { minimumFractionDigits: 2 })}`}
                      </div>
                    </div>

                    <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3">
                      <div className="text-[11px] font-medium uppercase tracking-wider text-slate-400">
                        Net Cost Basis
                      </div>
                      <div className="mt-1 text-lg sm:text-xl font-bold text-slate-200">
                        {formatMoney(summary.total_net_cost_usd, currency, fxRate)}
                      </div>
                      <div className="mt-0.5 text-[11px] text-slate-500">
                        {summary.holding_count} active stonk{summary.holding_count === 1 ? '' : 's'}
                      </div>
                    </div>

                    <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3">
                      <div className="text-[11px] font-medium uppercase tracking-wider text-slate-400">
                        Unrealized P&L
                      </div>
                      <div
                        className={`mt-1 text-lg sm:text-xl font-bold flex items-center gap-1 ${
                          summary.total_unrealized_pnl_usd >= 0 ? 'text-emerald-400' : 'text-rose-400'
                        }`}
                      >
                        {summary.total_unrealized_pnl_usd >= 0 ? '+' : ''}
                        {formatMoney(summary.total_unrealized_pnl_usd, currency, fxRate)}
                      </div>
                      <div
                        className={`mt-0.5 text-xs font-semibold ${
                          summary.total_unrealized_pnl_pct >= 0 ? 'text-emerald-400/90' : 'text-rose-400/90'
                        }`}
                      >
                        {summary.total_unrealized_pnl_pct >= 0 ? '+' : ''}
                        {summary.total_unrealized_pnl_pct.toFixed(2)}%
                      </div>
                    </div>

                    <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3">
                      <div className="text-[11px] font-medium uppercase tracking-wider text-slate-400">
                        1D Change
                      </div>
                      <div
                        className={`mt-1 text-lg sm:text-xl font-bold ${
                          summary.total_day_change_usd >= 0 ? 'text-emerald-400' : 'text-rose-400'
                        }`}
                      >
                        {summary.total_day_change_usd >= 0 ? '+' : ''}
                        {formatMoney(summary.total_day_change_usd, currency, fxRate)}
                      </div>
                      <div
                        className={`mt-0.5 text-xs font-semibold ${
                          summary.total_day_change_pct >= 0 ? 'text-emerald-400/90' : 'text-rose-400/90'
                        }`}
                      >
                        {summary.total_day_change_pct >= 0 ? '+' : ''}
                        {summary.total_day_change_pct.toFixed(2)}% today
                      </div>
                    </div>
                  </div>
                ) : null}

                {/* Available Cash / Dry Powder Strip */}
                {summary && (
                  <div className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-800/90 bg-slate-950/60 px-3 py-2 text-xs">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                        Dry Powder (Cash):
                      </span>
                      <span className="select-text font-mono font-bold text-white">
                        {formatMoney(summary.available_cash_usd ?? 0, currency, fxRate)}
                      </span>
                      <span
                        className={`rounded-md border px-1.5 py-0.5 font-mono text-[10px] font-semibold ${
                          (summary.cash_pct_of_capital ?? 0) < 5
                            ? 'border-amber-500/35 bg-amber-500/10 text-amber-300'
                            : (summary.cash_pct_of_capital ?? 0) <= 15
                            ? 'border-emerald-500/35 bg-emerald-500/10 text-emerald-300'
                            : 'border-sky-500/35 bg-sky-500/10 text-sky-300'
                        }`}
                      >
                        {(summary.cash_pct_of_capital ?? 0).toFixed(1)}% of capital
                      </span>
                      {(summary.available_cash_usd ?? 0) > 0 && (
                        <span className="hidden sm:inline text-[11px] text-slate-500">
                          • Total Capital:{' '}
                          <span className="font-mono text-slate-300">
                            {formatMoney(
                              summary.total_capital_usd ?? summary.total_market_value_usd,
                              currency,
                              fxRate
                            )}
                          </span>
                        </span>
                      )}
                    </div>
                    <button
                      type="button"
                      onClick={onNavigateSettings}
                      className="text-[11px] font-semibold text-emerald-400 hover:text-emerald-300 transition"
                    >
                      Edit Cash
                    </button>
                  </div>
                )}

                {/* Watchlist Strip (Replaces Macro Pulse — Live Prices & 1-Click TradingView Links) */}
                <div className="mt-3.5 flex flex-wrap items-center gap-2 border-t border-slate-800/80 pt-3">
                  <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-400 mr-0.5">
                    Watchlist:
                  </span>
                  {watchlist.length === 0 ? (
                    <button
                      type="button"
                      onClick={onNavigateSettings}
                      className="text-xs text-slate-500 hover:text-sky-300 transition"
                    >
                      No tickers yet — <span className="underline text-sky-400">add in Settings</span>
                    </button>
                  ) : (
                    <>
                      {watchlist.map((w) => {
                        const pct = w.day_change_pct ?? 0;
                        const hasPrice = (w.current_price_usd ?? 0) > 0;
                        const tipParts = [
                          w.notes ? w.notes : null,
                          w.rsi_14 != null ? `RSI ${w.rsi_14}` : null,
                          `Open ${w.ticker} chart on TradingView`,
                        ].filter(Boolean);
                        return (
                          <a
                            key={w.ticker}
                            href={`https://www.tradingview.com/symbols/${encodeURIComponent(w.ticker)}/`}
                            target="_blank"
                            rel="noopener noreferrer"
                            title={tipParts.join(' • ')}
                            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-800 bg-slate-950/80 px-2.5 py-1 text-xs hover:border-sky-500/45 transition"
                          >
                            <span className="font-bold text-sky-300">{w.ticker}</span>
                            {hasPrice && (
                              <>
                                <span className="font-mono text-slate-300">
                                  {formatMoney(w.current_price_usd!, currency, fxRate)}
                                </span>
                                <span
                                  className={`font-mono font-semibold ${
                                    pct >= 0 ? 'text-emerald-400' : 'text-rose-400'
                                  }`}
                                >
                                  {pct >= 0 ? '+' : ''}
                                  {pct.toFixed(2)}%
                                </span>
                              </>
                            )}
                          </a>
                        );
                      })}
                      <button
                        type="button"
                        onClick={onNavigateSettings}
                        className="ml-auto text-[11px] font-semibold text-slate-500 hover:text-sky-300 transition"
                      >
                        Edit
                      </button>
                    </>
                  )}
                </div>

                {/* Holdings Table */}
                {holdings.length === 0 ? (
                  <div className="mt-5 rounded-xl border border-dashed border-slate-700 bg-slate-950/40 p-6 text-center">
                    <p className="text-sm text-slate-300 font-medium">
                      Your portfolio is currently empty.
                    </p>
                    <p className="mt-1 text-xs text-slate-400">
                      Add your US stock holdings or log your transactions in Settings to start generating daily pre-market briefings.
                    </p>
                    <button
                      type="button"
                      onClick={onNavigateSettings}
                      className="mt-3 inline-flex items-center gap-1.5 rounded-lg bg-emerald-500 px-4 py-2 text-xs font-bold text-slate-950 hover:bg-emerald-400 transition"
                    >
                      Go to Settings & Add Stonks
                    </button>
                  </div>
                ) : (
                  <div>
                    {/* Strategy Bucket Mix & Filter Pills + Quick Ticker Search */}
                    <div className="mt-4 flex flex-wrap items-center gap-1.5">
                      <button
                        type="button"
                        onClick={() => setPortfolioTagFilter('all')}
                        className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-[11px] font-semibold transition ${
                          portfolioTagFilter === 'all'
                            ? 'border-emerald-500/60 bg-emerald-500/15 text-emerald-200'
                            : 'border-slate-800 bg-slate-950/80 text-slate-400 hover:border-slate-700 hover:text-slate-200'
                        }`}
                      >
                        <span>All</span>
                        <span className="font-mono opacity-75">({holdings.length})</span>
                      </button>
                      {STRATEGY_TAG_LIST.map((tagId) => {
                        const meta = STRATEGY_TAG_META[tagId];
                        const st = bucketStats[tagId];
                        const isActive = portfolioTagFilter === tagId;
                        return (
                          <button
                            key={tagId}
                            type="button"
                            onClick={() =>
                              setPortfolioTagFilter((prev) => (prev === tagId ? 'all' : tagId))
                            }
                            title={`${meta.label} (${meta.horizon}) — click to filter`}
                            className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 text-[11px] font-semibold transition ${
                              isActive
                                ? meta.activeClass
                                : 'border-slate-800 bg-slate-950/80 text-slate-400 hover:border-slate-700 hover:text-slate-200'
                            }`}
                          >
                            <span>{meta.label}</span>
                            <span className="font-mono text-[10px] opacity-85">
                              {st.weightPct.toFixed(0)}%
                            </span>
                            <span className="font-mono text-[10px] opacity-60">
                              ({st.count})
                            </span>
                          </button>
                        );
                      })}
                    </div>

                    <div className="mt-2.5 relative">
                      <Search className="pointer-events-none absolute left-2.5 top-2.5 h-3.5 w-3.5 text-slate-500" />
                      <input
                        type="text"
                        value={portfolioTickerSearch}
                        onChange={(e) => setPortfolioTickerSearch(e.target.value)}
                        placeholder="Search holding by ticker (e.g. MELI, ORCL)..."
                        aria-label="Search portfolio by ticker"
                        className="w-full rounded-lg border border-slate-800 bg-slate-950/90 pl-8 pr-8 py-1.5 text-xs text-slate-200 placeholder-slate-500 focus:border-emerald-500/60 focus:outline-none"
                      />
                      {portfolioTickerSearch && (
                        <button
                          type="button"
                          onClick={() => setPortfolioTickerSearch('')}
                          aria-label="Clear portfolio search"
                          className="absolute right-2 top-2 text-slate-500 hover:text-slate-200 transition"
                        >
                          <X className="h-3.5 w-3.5" />
                        </button>
                      )}
                    </div>

                    {filteredHoldings.length === 0 ? (
                      <div className="mt-3 rounded-xl border border-dashed border-slate-800 bg-slate-950/40 p-5 text-center text-xs text-slate-400">
                        No holdings matched your filter
                        {portfolioTickerSearch.trim() ? (
                          <>
                            {' '}
                            <span className="font-mono text-slate-200">
                              "{portfolioTickerSearch.trim()}"
                            </span>
                          </>
                        ) : null}
                        .{' '}
                        <button
                          type="button"
                          onClick={() => {
                            setPortfolioTickerSearch('');
                            setPortfolioTagFilter('all');
                          }}
                          className="text-emerald-400 underline hover:text-emerald-300"
                        >
                          Reset filters
                        </button>
                      </div>
                    ) : (
                      <>
                        <div className="mt-3 overflow-x-auto">
                          <table className="w-full text-left border-collapse">
                      <thead>
                        <tr className="border-b border-slate-800 text-[11px] uppercase tracking-wider text-slate-400">
                          <th className="py-2.5 pr-3">Ticker</th>
                          <th className="py-2.5 px-2 text-right">Shares</th>
                          <th className="py-2.5 px-2 text-right">Avg Cost</th>
                          <th className="py-2.5 px-2 text-right">Price (1D)</th>
                          <th className="py-2.5 px-2 text-right">Net Value</th>
                          <th className="py-2.5 pl-2 text-right">Net P&L</th>
                        </tr>
                      </thead>
                      <tbody className="select-text divide-y divide-slate-800/60 text-xs sm:text-sm">
                        {paginatedHoldings.map((h) => {
                          const q = h.quant;
                          const tagMeta = isValidStrategyTag(h.strategy_tag)
                            ? STRATEGY_TAG_META[h.strategy_tag]
                            : null;
                          const hasEarningsSoon =
                            q?.days_until_earnings != null &&
                            q.days_until_earnings >= 0 &&
                            q.days_until_earnings <= 14;
                          const rsiColor =
                            q?.rsi_14 != null && q.rsi_14 >= 70
                              ? 'text-rose-400 font-semibold'
                              : q?.rsi_14 != null && q.rsi_14 <= 30
                              ? 'text-emerald-400 font-semibold'
                              : 'text-slate-500';
                          return (
                            <tr key={h.ticker} className="hover:bg-slate-800/30 transition">
                              <td className="py-2.5 pr-3">
                                <div className="flex items-stretch gap-2.5">
                                  <span
                                    title={tagMeta ? `${tagMeta.label} (${tagMeta.horizon})` : undefined}
                                    className={`w-[3px] shrink-0 rounded-full ${
                                      tagMeta ? tagMeta.barClass : 'bg-slate-700'
                                    }`}
                                  />
                                  <div className="min-w-0">
                                    <div className="flex items-baseline gap-2">
                                      <a
                                        href={`https://www.tradingview.com/symbols/${encodeURIComponent(h.ticker)}/`}
                                        target="_blank"
                                        rel="noopener noreferrer"
                                        title={`Open ${h.ticker} chart on TradingView`}
                                        className="font-bold text-white hover:text-emerald-300 transition"
                                      >
                                        {h.ticker}
                                      </a>
                                      <span className="font-mono text-[11px] text-slate-400">
                                        {h.weight_pct.toFixed(1)}%
                                      </span>
                                    </div>
                                    <div className="mt-0.5 flex flex-wrap items-center gap-x-1.5 text-[11px] leading-tight">
                                      <StrategyQuickPicker
                                        compact
                                        holding={h}
                                        onUpdated={() => onPortfolioChanged?.()}
                                        onError={(msg) => onShowNotice?.('rose', msg)}
                                      />
                                      {q?.rsi_14 != null && (
                                        <>
                                          <span className="text-slate-700">·</span>
                                          <span className={rsiColor}>RSI {q.rsi_14}</span>
                                        </>
                                      )}
                                      {hasEarningsSoon && (
                                        <>
                                          <span className="text-slate-700">·</span>
                                          <span className="font-medium text-amber-400">
                                            Earn {q!.days_until_earnings}d
                                          </span>
                                        </>
                                      )}
                                    </div>
                                  </div>
                                </div>
                              </td>
                              <td className="py-2.5 px-2 text-right font-mono text-slate-200">
                                {h.shares.toLocaleString(undefined, { maximumFractionDigits: 4 })}
                              </td>
                              <td className="py-2.5 px-2 text-right font-mono text-slate-300">
                                {formatMoney(h.avg_cost_usd, currency, fxRate)}
                              </td>
                              <td className="py-2.5 px-2 text-right font-mono">
                                <div className="text-slate-100">
                                  {formatMoney(h.current_price_usd, currency, fxRate)}
                                </div>
                                <div
                                  className={`text-[11px] ${
                                    h.day_change_pct >= 0 ? 'text-emerald-400' : 'text-rose-400'
                                  }`}
                                >
                                  {h.day_change_pct >= 0 ? '+' : ''}
                                  {h.day_change_pct.toFixed(2)}%
                                </div>
                              </td>
                              <td className="py-3 px-2 text-right font-mono font-semibold text-white">
                                {formatMoney(h.market_value_usd, currency, fxRate)}
                              </td>
                              <td className="py-3 pl-2 text-right font-mono">
                                <div
                                  className={`font-semibold ${
                                    h.unrealized_pnl_usd >= 0 ? 'text-emerald-400' : 'text-rose-400'
                                  }`}
                                >
                                  {h.unrealized_pnl_usd >= 0 ? '+' : ''}
                                  {formatMoney(h.unrealized_pnl_usd, currency, fxRate)}
                                </div>
                                <div
                                  className={`text-[11px] ${
                                    h.unrealized_pnl_pct >= 0
                                      ? 'text-emerald-400/80'
                                      : 'text-rose-400/80'
                                  }`}
                                >
                                  {h.unrealized_pnl_pct >= 0 ? '+' : ''}
                                  {h.unrealized_pnl_pct.toFixed(2)}%
                                </div>
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                        </div>
                        <PaginationBar
                          page={portfolioPage}
                          totalItems={filteredHoldings.length}
                          pageSize={PORTFOLIO_PAGE_SIZE}
                          onPageChange={setPortfolioPage}
                          itemLabel="stocks"
                        />
                      </>
                    )}
                  </div>
                )}
              </>
            ))}
          </div>

          {/* 2. Independent Stonks News Summaries & Source References (Foldable + Paginated) */}
          <div className="rounded-2xl border border-slate-800/90 bg-slate-900/70 p-4 sm:p-5 shadow-lg">
            <div
              className={`flex flex-wrap items-center justify-between gap-2.5 ${
                newsExpanded ? 'mb-4' : ''
              }`}
            >
              <div className="min-w-0">
                <button
                  type="button"
                  onClick={() => setNewsExpanded((prev) => !prev)}
                  aria-expanded={newsExpanded}
                  className="group flex items-center gap-2 text-left"
                >
                  <ChevronDown
                    className={`h-4 w-4 shrink-0 text-slate-400 transition-transform duration-200 group-hover:text-emerald-400 ${
                      newsExpanded ? '' : '-rotate-90'
                    }`}
                  />
                  <TrendingUp className="h-4 w-4 shrink-0 text-emerald-400" />
                  <h2 className="text-base font-bold text-white group-hover:text-emerald-200 transition">
                    Targeted Stonks News & References
                  </h2>
                  {!newsExpanded && newsSummaries.length > 0 && (
                    <span className="ml-1 rounded-md border border-slate-800 bg-slate-950/90 px-2 py-0.5 font-mono text-[11px] font-semibold text-slate-300">
                      {newsSummaries.length} {newsSummaries.length === 1 ? 'stock' : 'stocks'}
                    </span>
                  )}
                </button>
                {newsExpanded && (
                  <p className="mt-0.5 pl-6 text-xs text-slate-400">
                    {newsFeed.updated_at
                      ? `Updated: ${formatDateTimeInTz(newsFeed.updated_at, userTimezone)}`
                      : scheduler?.next_run_iso
                      ? `Next auto-run: ${formatDateTimeInTz(scheduler.next_run_iso, userTimezone)}`
                      : 'Click "Refresh News" to fetch & summarize headlines for your holdings'}
                  </p>
                )}
              </div>
              <button
                type="button"
                onClick={() => {
                  setNewsExpanded(true);
                  onRefreshNews();
                }}
                disabled={newsBusy || holdings.length === 0}
                className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-500/20 border border-emerald-500/40 px-3 py-1.5 text-xs font-semibold text-emerald-300 hover:bg-emerald-500/30 disabled:opacity-50 transition"
              >
                {newsBusy ? (
                  <>
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    Refreshing...
                  </>
                ) : (
                  <>
                    <RefreshCw className="h-3.5 w-3.5" />
                    Refresh News
                  </>
                )}
              </button>
            </div>

            {newsExpanded && (newsBusy ? (
              <div className="rounded-xl border border-slate-800/80 bg-slate-950/50 py-10">
                <LoadingSpinner
                  label="Fetching & summarizing latest headlines..."
                  sublabel="Updates news only — does not alter your briefing or chat"
                />
              </div>
            ) : isLoadingNews ? (
              <div className="rounded-xl border border-slate-800/80 bg-slate-950/50 py-10">
                <LoadingSpinner label="Loading news..." />
              </div>
            ) : newsSummaries.length === 0 ? (
              <div className="rounded-xl border border-dashed border-slate-800 bg-slate-950/50 p-7 text-center">
                <p className="text-sm font-medium text-slate-300">
                  No news fetched yet.
                </p>
                <p className="mt-1 text-xs text-slate-400">
                  Click <strong>Refresh News</strong> above to fetch and summarize the latest headlines for your holdings, or let the pre-market schedule run automatically.
                </p>
              </div>
            ) : (
              <div>
                {/* Quick Ticker Search for News */}
                <div className="mb-3 relative">
                  <Search className="pointer-events-none absolute left-2.5 top-2.5 h-3.5 w-3.5 text-slate-500" />
                  <input
                    type="text"
                    value={newsTickerSearch}
                    onChange={(e) => setNewsTickerSearch(e.target.value)}
                    placeholder="Search news by ticker (e.g. AMZN, GOOGL)..."
                    aria-label="Search news by ticker"
                    className="w-full rounded-lg border border-slate-800 bg-slate-950/90 pl-8 pr-8 py-1.5 text-xs text-slate-200 placeholder-slate-500 focus:border-emerald-500/60 focus:outline-none"
                  />
                  {newsTickerSearch && (
                    <button
                      type="button"
                      onClick={() => setNewsTickerSearch('')}
                      aria-label="Clear news search"
                      className="absolute right-2 top-2 text-slate-500 hover:text-slate-200 transition"
                    >
                      <X className="h-3.5 w-3.5" />
                    </button>
                  )}
                </div>

                {filteredNews.length === 0 ? (
                  <div className="rounded-xl border border-dashed border-slate-800 bg-slate-950/40 p-5 text-center text-xs text-slate-400">
                    No news matched{' '}
                    <span className="font-mono text-slate-200">
                      "{newsTickerSearch.trim()}"
                    </span>
                    .{' '}
                    <button
                      type="button"
                      onClick={() => setNewsTickerSearch('')}
                      className="text-emerald-400 underline hover:text-emerald-300"
                    >
                      Clear search
                    </button>
                  </div>
                ) : (
                  <>
                    <div className="space-y-4">
                      {paginatedNews.map((item) => {
                        const newsTag = holdingTagByTicker.get(item.ticker.toUpperCase());
                        return (
                  <div
                    key={item.ticker}
                    className="rounded-xl border border-slate-800 bg-slate-950/75 p-4 transition hover:border-slate-700"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="rounded-lg bg-slate-800 px-2.5 py-1 text-sm font-extrabold text-white">
                          {item.ticker}
                        </span>
                        {newsTag && (
                          <span
                            title={`${STRATEGY_TAG_META[newsTag].label} (${STRATEGY_TAG_META[newsTag].horizon})`}
                            className={`inline-flex items-center gap-1.5 text-[11px] font-semibold ${STRATEGY_TAG_META[newsTag].textClass}`}
                          >
                            <span
                              className={`h-1.5 w-1.5 rounded-full ${STRATEGY_TAG_META[newsTag].dotClass}`}
                            />
                            {STRATEGY_TAG_META[newsTag].label}
                          </span>
                        )}
                        <span
                          className={`rounded-md border px-2 py-0.5 text-[11px] font-bold uppercase tracking-wide ${getSentimentBadge(
                            item.sentiment
                          )}`}
                        >
                          {item.sentiment || 'NEUTRAL'}
                        </span>
                      </div>
                      {item.key_takeaway && (
                        <span className="select-text text-xs font-medium text-emerald-300/90">
                          {renderInline(item.key_takeaway)}
                        </span>
                      )}
                    </div>

                    <ul className="select-text mt-3 space-y-1.5 text-xs sm:text-sm text-slate-300">
                      {(item.summary_bullets || []).map((bullet, bIdx) => (
                        <li key={bIdx} className="flex items-start gap-2">
                          <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-emerald-400" />
                          <span className="flex-1 leading-relaxed">{renderInline(bullet)}</span>
                        </li>
                      ))}
                    </ul>

                    {item.references && item.references.length > 0 && (
                      <div className="mt-3.5 border-t border-slate-800/80 pt-2.5">
                        <div className="mb-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                          Source References:
                        </div>
                        <div className="flex flex-wrap gap-1.5">
                          {item.references.map((ref, rIdx) => (
                            <a
                              key={rIdx}
                              href={ref.url}
                              target="_blank"
                              rel="noopener noreferrer"
                              title={ref.title}
                              className="inline-flex max-w-full items-center gap-1 rounded-md border border-slate-800 bg-slate-900/90 px-2.5 py-1 text-xs text-slate-300 hover:border-emerald-500/50 hover:text-emerald-300 transition"
                            >
                              <span className="font-semibold text-emerald-400 shrink-0">
                                {ref.source}:
                              </span>
                              <span className="truncate max-w-[200px] sm:max-w-[280px]">
                                {ref.title}
                              </span>
                              <ExternalLink className="h-3 w-3 shrink-0 opacity-75" />
                            </a>
                          ))}
                        </div>
                      </div>
                    )}
                    </div>
                        );
                      })}
                    </div>
                    <PaginationBar
                      page={newsPage}
                      totalItems={filteredNews.length}
                      pageSize={NEWS_PAGE_SIZE}
                      onPageChange={setNewsPage}
                      itemLabel="stocks"
                    />
                  </>
                )}
              </div>
            ))}
          </div>
        </div>

        {/* =============================================================== */}
        {/* RIGHT COLUMN (5 cols): SINGLE-SCROLL AI ADVICE + PINNED CHAT    */}
        {/* =============================================================== */}
        <div
          className={`h-full min-h-0 min-w-0 flex flex-col lg:col-span-5 ${
            mobileTab === 'port_news' ? 'hidden lg:flex' : 'flex'
          }`}
        >
          <div className="flex flex-1 min-h-0 flex-col rounded-2xl border border-slate-800/90 bg-slate-900/80 shadow-xl overflow-hidden">
            {/* 1. AI Advisor Header + 7-Day Session Picker & Collapsible Search (shrink-0) */}
            <div className="shrink-0 border-b border-slate-800 bg-slate-950/90 px-3.5 py-2.5">
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-2.5 min-w-0">
                  <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-emerald-500/15 border border-emerald-500/30 text-emerald-400">
                    <Bot className="h-4 w-4" />
                  </div>
                  <div className="min-w-0">
                    <h2 className="text-xs sm:text-sm font-bold text-white truncate">
                      AI Portfolio Advisor
                    </h2>
                    <p className="text-[11px] text-slate-400 truncate">
                      <span className="select-text text-emerald-300 font-mono">
                        {displayModelName}
                      </span>
                    </p>
                  </div>
                </div>

                {/* Right Controls: Scout Ideas + 7-Day Session Selector + Search Toggle */}
                <div className="flex items-center gap-1.5 shrink-0">
                  <button
                    type="button"
                    onClick={handleScoutIdeas}
                    disabled={
                      !chatReady ||
                      isSendingChat ||
                      effectiveScoutingIdeas ||
                      isBriefingOnCurrentView
                    }
                    title={
                      effectiveScoutingIdeas
                        ? 'Opportunity Scout is currently running'
                        : 'Scout 1–3 month trade opportunities from your Watchlist + US market scan'
                    }
                    className="inline-flex items-center gap-1.5 rounded-lg border border-sky-500/40 bg-sky-500/15 px-2.5 py-1.5 text-xs font-semibold text-sky-300 hover:bg-sky-500/25 disabled:opacity-40 transition"
                  >
                    {effectiveScoutingIdeas ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <Compass className="h-3.5 w-3.5" />
                    )}
                    <span className="hidden sm:inline">
                      {effectiveScoutingIdeas ? 'Scouting...' : 'Scout Ideas'}
                    </span>
                  </button>
                  {recentSessions.length > 0 && (
                    <div className="flex items-center gap-1.5">
                      <History className="h-3.5 w-3.5 text-slate-400 hidden sm:inline shrink-0" />
                      <div className="relative">
                        <select
                          aria-label="Select 7-day chat session"
                          value={activeSession?.id || ''}
                          onChange={(e) => handleSelectSession(Number(e.target.value))}
                          className="appearance-none cursor-pointer rounded-lg border border-slate-700 bg-slate-900 pl-3 pr-8 py-1.5 text-xs font-medium text-slate-200 hover:border-slate-600 focus:border-emerald-500 focus:outline-none transition"
                        >
                          {recentSessions.slice(0, 7).map((s, idx) => (
                            <option key={s.id} value={s.id} className="bg-slate-900 text-slate-200">
                              {idx === 0 ? `Latest (${s.trading_date})` : s.trading_date}
                            </option>
                          ))}
                        </select>
                        <ChevronDown className="pointer-events-none absolute right-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
                      </div>
                    </div>
                  )}

                  <button
                    type="button"
                    onClick={() => {
                      setShowSearchBar((prev) => !prev);
                      if (showSearchBar) setSearchResults(null);
                    }}
                    title="Search past 7 days of advice & chat"
                    className={`rounded-lg border p-1.5 text-xs transition ${
                      showSearchBar
                        ? 'border-emerald-500/50 bg-emerald-500/15 text-emerald-300'
                        : 'border-slate-800 bg-slate-900 text-slate-400 hover:text-white'
                    }`}
                  >
                    <Search className="h-4 w-4" />
                  </button>
                </div>
              </div>

              {/* Expandable 7-Day Search Bar */}
              {showSearchBar && (
                <form onSubmit={handleSearch} className="mt-2.5 flex items-center gap-1.5">
                  <div className="relative flex-1">
                    <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-slate-500" />
                    <input
                      type="text"
                      value={searchQuery}
                      onChange={(e) => {
                        setSearchQuery(e.target.value);
                        if (!e.target.value.trim()) setSearchResults(null);
                      }}
                      placeholder="Search past 7 days of advice & chat..."
                      className="w-full rounded-lg border border-slate-800 bg-slate-900/90 pl-8 pr-7 py-1.5 text-xs text-slate-200 placeholder-slate-500 focus:border-emerald-500/60 focus:outline-none"
                    />
                    {searchQuery && (
                      <button
                        type="button"
                        onClick={() => {
                          setSearchQuery('');
                          setSearchResults(null);
                        }}
                        className="absolute right-2 top-1.5 text-slate-500 hover:text-slate-300"
                      >
                        <X className="h-3.5 w-3.5" />
                      </button>
                    )}
                  </div>
                  <button
                    type="submit"
                    disabled={isSearching}
                    className="inline-flex min-w-[52px] items-center justify-center rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-700 disabled:opacity-60 transition"
                  >
                    {isSearching ? <LoadingSpinner size="sm" inline /> : 'Find'}
                  </button>
                </form>
              )}

              {/* Search Results Overlay */}
              {searchResults !== null && (
                <div className="mt-2 max-h-44 overflow-y-auto rounded-xl border border-slate-700 bg-slate-900 p-2 shadow-xl space-y-1.5">
                  <div className="flex items-center justify-between px-1 text-[11px] text-slate-400">
                    <span>Matched sessions in last 7 days</span>
                    <button
                      type="button"
                      onClick={() => setSearchResults(null)}
                      className="text-slate-400 hover:text-white"
                    >
                      Close
                    </button>
                  </div>
                  {searchResults.length === 0 ? (
                    <div className="py-2 text-center text-xs text-slate-500">
                      No matching advice or chat found.
                    </div>
                  ) : (
                    searchResults.map((item) => (
                      <button
                        key={item.session_id}
                        type="button"
                        onClick={() => handleSelectSession(item.session_id)}
                        className="w-full rounded-lg border border-slate-800 bg-slate-950/80 p-2 text-left hover:border-emerald-500/50 transition"
                      >
                        <div className="flex items-center justify-between text-xs font-bold text-emerald-300">
                          <span>{item.trading_date}</span>
                          <span className="text-[10px] text-slate-400">Open ↗</span>
                        </div>
                        <p className="mt-0.5 line-clamp-2 text-[11px] text-slate-300">
                          {item.advice_snippet}
                        </p>
                      </button>
                    ))
                  )}
                </div>
              )}
            </div>

            {/* 2. Single Unified Chat Stream: Opening Daily Advice Message + Follow-Up Turns */}
            <div
              ref={chatScrollRef}
              onScroll={(e) => {
                const el = e.currentTarget;
                if (el.clientHeight <= 0) return;
                const distFromBottom = el.scrollHeight - el.scrollTop - el.clientHeight;
                chatScrollStateRef.current = {
                  top: el.scrollTop,
                  atBottom: distFromBottom <= 32,
                };
              }}
              className="flex-1 min-h-0 overflow-y-auto p-3.5 sm:p-4 space-y-3"
            >
              {isLoadingBriefing || loadingSession ? (
                <LoadingSpinner
                  label="Loading advisor session & chat..."
                  className="py-16"
                />
              ) : isBriefingOnCurrentView ? (
                <LoadingSpinner
                  label={
                    isBriefingRefreshingNews
                      ? 'Refreshing news, then generating briefing...'
                      : 'Generating daily portfolio briefing...'
                  }
                  sublabel={
                    isBriefingRefreshingNews
                      ? 'Step 1: Latest headlines → Step 2: AI portfolio advice'
                      : 'Using your live holdings & stored news'
                  }
                  className="py-16"
                />
              ) : (
                <>
                  {/* Opening AI Message in the Chat Stream (Daily Strategic Advice) */}
                  <div className="mr-2 rounded-xl border border-emerald-500/25 bg-slate-950/90 p-3.5 text-xs sm:text-sm text-slate-200">
                    <div className="mb-2 flex items-center justify-between text-[10px] text-slate-400">
                      <span className="inline-flex items-center gap-1.5 font-bold uppercase tracking-wider text-emerald-400">
                        <Sparkles className="h-3.5 w-3.5" />
                        Stonks AI • Daily Advice
                      </span>
                      {activeSession && (
                        <span>{formatDateTimeInTz(activeSession.created_at, userTimezone)}</span>
                      )}
                    </div>

                    {activeSession?.overall_advice_markdown ? (
                      <MarkdownRenderer content={activeSession.overall_advice_markdown} />
                    ) : aiServerReady ? (
                      <p className="text-xs text-slate-400">
                        AI Advisor is ready (<code className="text-emerald-300 font-mono">{configuredModel}</code>). Add your holdings in <strong>Settings</strong> (if empty) and click <strong>Run Briefing</strong> to generate today's news summary and strategic advice.
                      </p>
                    ) : (
                      <p className="text-xs text-slate-400">
                        AI advisor is not configured on the server yet. Contact your server administrator to enable AI briefings and chat.
                      </p>
                    )}

                    <div className="mt-3 flex items-center gap-1.5 rounded-lg bg-slate-900/90 px-2.5 py-1.5 text-[11px] text-slate-400 border border-slate-800">
                      <AlertTriangle className="h-3.5 w-3.5 text-amber-400 shrink-0" />
                      <span>
                        For informational & decision-support purposes only — you are in full control of your trades.
                      </span>
                    </div>
                  </div>

                  {/* Follow-Up Conversation Messages in the Same Stream */}
                  {(activeSession?.messages || []).map((msg) => (
                    <div
                      key={msg.id}
                      className={`group rounded-xl p-3 text-xs sm:text-sm ${
                        msg.role === 'user'
                          ? 'ml-5 bg-emerald-500/15 border border-emerald-500/30 text-slate-100'
                          : 'mr-2 bg-slate-950/90 border border-slate-800 text-slate-200'
                      }`}
                    >
                      <div className="mb-1 flex items-center justify-between text-[10px] text-slate-400">
                        <span className="font-bold uppercase tracking-wider">
                          {msg.role === 'user' ? 'You' : 'Stonks AI'}
                        </span>
                        <div className="flex items-center gap-1.5">
                          <span>{formatTimeInTz(msg.created_at, userTimezone)}</span>
                          <button
                            type="button"
                            disabled={deletingMsgId === msg.id}
                            onClick={() => handleDeleteChatTurn(msg.id)}
                            title="Remove this question & reply from chat history"
                            className="ml-1 rounded p-0.5 text-slate-500 hover:bg-rose-500/20 hover:text-rose-300 transition"
                          >
                            {deletingMsgId === msg.id ? (
                              <Loader2 className="h-3 w-3 animate-spin" />
                            ) : (
                              <Trash2 className="h-3 w-3" />
                            )}
                          </button>
                        </div>
                      </div>
                      {msg.role === 'assistant' ? (
                        <MarkdownRenderer content={msg.content} />
                      ) : (
                        <p className="select-text whitespace-pre-wrap">{msg.content}</p>
                      )}
                    </div>
                  ))}

                  {/* Pending Message Bubble */}
                  {pendingUserMessage && (
                    <div
                      className={`ml-5 rounded-xl border border-dashed p-3 text-xs sm:text-sm text-slate-200 ${
                        myQueueIndex >= 0
                          ? 'bg-amber-500/10 border-amber-500/45'
                          : 'bg-emerald-500/10 border-emerald-500/40'
                      }`}
                    >
                      <div
                        className={`mb-1 flex items-center justify-between text-[10px] ${
                          myQueueIndex >= 0 ? 'text-amber-300' : 'text-emerald-300'
                        }`}
                      >
                        <span className="font-bold uppercase tracking-wider">
                          {myQueueIndex >= 0
                            ? `You • Queued (#${myQueueIndex + 1})`
                            : 'You (Sending...)'}
                        </span>
                      </div>
                      <p className="select-text whitespace-pre-wrap opacity-85">{pendingUserMessage}</p>
                    </div>
                  )}

                  {isSendingChat && (
                    <div
                      className={`mr-2 flex items-center rounded-xl border bg-slate-950/85 p-3 text-xs text-slate-300 ${
                        myQueueIndex >= 0 ? 'border-amber-500/35' : 'border-emerald-500/25'
                      }`}
                    >
                      <LoadingSpinner
                        size="sm"
                        inline
                        label={
                          myQueueIndex >= 0
                            ? myQueueIndex === 0
                              ? 'Queued (#1) — waiting for current reply to finish...'
                              : `Queued (#${myQueueIndex + 1} in line) — waiting for earlier replies...`
                            : isScoutingIdeas
                            ? 'Scouting live market setups & drafting ideas...'
                            : 'Advisor is thinking...'
                        }
                      />
                    </div>
                  )}

                  {otherSessionReplying && (
                    <div className="mr-2 flex items-center rounded-xl border border-sky-500/30 bg-slate-950/85 p-3 text-xs text-slate-300">
                      <LoadingSpinner
                        size="sm"
                        inline
                        label={
                          otherSessionIsScouting
                            ? otherQueuedCount > 0
                              ? `Scouting 1–3 month trade setups in another session (+${otherQueuedCount} queued)...`
                              : 'Scouting 1–3 month trade setups in another session...'
                            : otherQueuedCount > 0
                            ? `Advisor is replying in another session (+${otherQueuedCount} queued)...`
                            : 'Advisor is replying in another session...'
                        }
                      />
                    </div>
                  )}

                  {chatError && (
                    <div className="select-text rounded-lg border border-rose-500/40 bg-rose-500/10 p-2.5 text-xs text-rose-300 flex items-center justify-between gap-2">
                      <span>{chatError}</span>
                      <button
                        type="button"
                        onClick={() => setChatError(null)}
                        className="text-rose-300 hover:text-white"
                      >
                        <X className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  )}
                  <div ref={chatEndRef} />
                </>
              )}
            </div>

            {/* 3. Always-Pinned Bottom Chat Input Box (shrink-0) */}
            <form
              onSubmit={handleSendChat}
              className="shrink-0 border-t border-slate-800 bg-slate-950 p-3"
            >
              <div className="flex items-end gap-2">
                <textarea
                  rows={2}
                  disabled={!chatReady || isSendingChat || isBriefingOnCurrentView}
                  value={chatInput}
                  onChange={(e) => setChatInput(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' && !e.shiftKey) {
                      e.preventDefault();
                      handleSendChat(e);
                    }
                  }}
                  placeholder={
                    chatReady
                      ? 'Ask about this advice, news refs, or position risk... (Enter to send)'
                      : 'Chat is locked until daily AI advice has been generated.'
                  }
                  className="flex-1 resize-none rounded-xl border border-slate-700/80 bg-slate-900 px-3 py-2 text-xs sm:text-sm text-white placeholder-slate-500 focus:border-emerald-500 focus:outline-none disabled:cursor-not-allowed disabled:opacity-50"
                />
                {isSendingChat ? (
                  <button
                    type="button"
                    onClick={handleCancelChat}
                    className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-rose-500 text-white hover:bg-rose-400 transition"
                    title="Cancel"
                    aria-label="Cancel"
                  >
                    <Square className="h-3.5 w-3.5 fill-current" />
                  </button>
                ) : (
                  <button
                    type="submit"
                    disabled={!chatReady || !chatInput.trim()}
                    className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-emerald-500 text-slate-950 hover:bg-emerald-400 disabled:opacity-35 disabled:cursor-not-allowed transition"
                    title={chatReady ? 'Send message' : 'Generate AI advice first to enable chat'}
                  >
                    <Send className="h-4 w-4" />
                  </button>
                )}
              </div>
            </form>
          </div>
        </div>
      </div>
    </div>
  );
};
