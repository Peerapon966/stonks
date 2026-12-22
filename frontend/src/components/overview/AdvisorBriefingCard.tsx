import React, { useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  Bot,
  Compass,
  History,
  Loader2,
  Search,
  Sparkles,
  Trash2,
  X,
} from '../icons';
import {
  api,
  ApiHttpError,
  DailySession,
  formatDateTimeInTz,
  formatTimeInTz,
  isSessionChatReady,
  ScoutFocus,
  SearchResultItem,
  SessionListItem,
  WebSessionChatState,
} from '../../api';
import { ChatComposer } from '../ChatComposer';
import { ChatMessageImages } from '../ChatImageTray';
import { SearchInput } from '../FilterControls';
import { LoadingSpinner } from '../LoadingSpinner';
import { MarkdownRenderer } from '../MarkdownRenderer';
import { StyledSelect } from '../StyledSelect';

interface AdvisorBriefingCardProps {
  isVisible: boolean;
  userTimezone: string;
  configuredModel: string;
  aiServerReady: boolean;
  isLoadingBriefing: boolean;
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
  onSessionUpdated: (session: DailySession) => void;
  onRefreshBriefing?: () => Promise<void> | void;
  onShowNotice?: (tone: 'amber' | 'rose' | 'emerald', message: string) => void;
}

const SCOUT_PENDING_BY_FOCUS: Record<ScoutFocus, string> = {
  all: 'Scouting wider market (New Long-Term Core, VOO/ETF Diversifiers & 1–3M Setups)...',
  core: 'Scouting new Long-Term CORE compounders across sectors you do not own yet...',
  etf: 'Comparing VOO alternatives & diversifying Core ETFs for your portfolio...',
  trades: 'Scouting sector-diversified 1–3 month trade setups (Watchlist + Market Scan)...',
};

const DISCOVERY_PILLS: Array<{
  label: string;
  title: string;
  cls: string;
  focus?: ScoutFocus;
  prompt?: string;
}> = [
  {
    label: '🏛️ New Long-Term Holds',
    title: 'Discover durable long-term CORE compounders in sectors you do not own yet',
    cls: 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300 hover:bg-emerald-500/20',
    focus: 'core',
  },
  {
    label: '⚖️ VOO Alternatives & ETFs',
    title: 'Compare VOO against equal-weight, dividend, international & defensive ETFs',
    cls: 'border-indigo-500/30 bg-indigo-500/10 text-indigo-300 hover:bg-indigo-500/20',
    focus: 'etf',
  },
  {
    label: '🌐 How to Diversify My Port',
    title: 'Ask how to balance your portfolio across uncorrelated sectors and asset classes',
    cls: 'border-amber-500/30 bg-amber-500/10 text-amber-300 hover:bg-amber-500/20',
    prompt:
      "Analyze my portfolio's hidden overlap and missing sectors, and give me a practical step-by-step plan to diversify into stocks & ETFs outside what I already own.",
  },
  {
    label: '🚀 1–3M Setups',
    title: 'Scan sector-diversified 1–3 month swing & tactical setups',
    cls: 'border-sky-500/30 bg-sky-500/10 text-sky-300 hover:bg-sky-500/20',
    focus: 'trades',
  },
];

const makeReqId = (prefix: string) =>
  typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
    ? crypto.randomUUID()
    : `${prefix}-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;

export const AdvisorBriefingCard: React.FC<AdvisorBriefingCardProps> = ({
  isVisible,
  userTimezone,
  configuredModel,
  aiServerReady,
  isLoadingBriefing,
  latestSession,
  recentSessions,
  isRunningBriefing,
  isBriefingRefreshingNews,
  activeBriefingTradingDate = null,
  liveWebChats = {},
  liveSyncedSessionEvent = null,
  onSessionUpdated,
  onRefreshBriefing,
  onShowNotice,
}) => {
  const [activeSession, setActiveSession] = useState<DailySession | null>(latestSession);
  const [loadingSession, setLoadingSession] = useState(false);
  const [showSearchBar, setShowSearchBar] = useState(false);
  const [searchQuery, setSearchQuery] = useState('');
  const [searchResults, setSearchResults] = useState<SearchResultItem[] | null>(null);
  const [isSearching, setIsSearching] = useState(false);
  const [chatInput, setChatInput] = useState('');
  const [attachedImages, setAttachedImages] = useState<string[]>([]);
  const [pendingUser, setPendingUser] = useState<{ text: string; images: string[] } | null>(null);
  const [isSendingChat, setIsSendingChat] = useState(false);
  const [isScoutingIdeas, setIsScoutingIdeas] = useState(false);
  const [activeChatReqId, setActiveChatReqId] = useState<string | null>(null);
  const [deletingMsgId, setDeletingMsgId] = useState<number | null>(null);
  const [chatError, setChatError] = useState<string | null>(null);

  const abortControllerRef = useRef<AbortController | null>(null);
  const activeChatRequestIdRef = useRef<string | null>(null);
  const userCancelledChatRef = useRef(false);
  const chatScrollRef = useRef<HTMLDivElement>(null);
  const chatScrollStateRef = useRef({ top: 0, atBottom: true });
  const pendingChatScrollBottomRef = useRef(true);
  const prevVisibleRef = useRef(isVisible);
  const chatEndRef = useRef<HTMLDivElement>(null);
  const prevLatestIdRef = useRef<number | null>(null);

  const scrollToEnd = (delayMs = 50) =>
    setTimeout(() => chatEndRef.current?.scrollIntoView({ behavior: 'smooth' }), delayMs);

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

  useEffect(() => {
    if (
      !liveSyncedSessionEvent ||
      !activeSession ||
      liveSyncedSessionEvent.session.id !== activeSession.id ||
      (liveSyncedSessionEvent.completed_request_id &&
        liveSyncedSessionEvent.completed_request_id === activeChatRequestIdRef.current)
    ) {
      return;
    }
    setActiveSession(liveSyncedSessionEvent.session);
    if (chatScrollStateRef.current.atBottom || isSendingChat) scrollToEnd(60);
  }, [liveSyncedSessionEvent?.seq]);

  useEffect(() => {
    if (isLoadingBriefing || loadingSession || isRunningBriefing || !activeSession) return;
    if (!isVisible) {
      pendingChatScrollBottomRef.current = true;
      return;
    }
    pendingChatScrollBottomRef.current = false;
    const frame = requestAnimationFrame(() => {
      const el = chatScrollRef.current;
      if (el) {
        el.scrollTop = el.scrollHeight;
        chatScrollStateRef.current = { top: el.scrollTop, atBottom: true };
      }
    });
    return () => cancelAnimationFrame(frame);
  }, [activeSession?.id, isLoadingBriefing, loadingSession, isRunningBriefing]);

  useEffect(() => {
    const justBecameVisible = isVisible && !prevVisibleRef.current;
    prevVisibleRef.current = isVisible;
    if (!justBecameVisible) return;
    const frame = requestAnimationFrame(() => {
      const el = chatScrollRef.current;
      if (!el) return;
      if (pendingChatScrollBottomRef.current || chatScrollStateRef.current.atBottom) {
        el.scrollTop = el.scrollHeight;
        pendingChatScrollBottomRef.current = false;
      } else {
        el.scrollTop = chatScrollStateRef.current.top;
      }
    });
    return () => cancelAnimationFrame(frame);
  }, [isVisible]);

  const chatReady = isSessionChatReady(activeSession);

  const handleSelectSession = async (sessionId: number) => {
    setLoadingSession(true);
    setSearchResults(null);
    try {
      setActiveSession((await api.getSessionById(sessionId)).session);
    } catch (err) {
      console.error('Failed to load session:', err);
    } finally {
      setLoadingSession(false);
    }
  };

  const handleSearch = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!searchQuery.trim()) return setSearchResults(null);
    setIsSearching(true);
    try {
      setSearchResults((await api.searchBriefingAndChats(searchQuery.trim())).results);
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
    if (reqId) api.cancelChatMessage(reqId).catch(() => {});
    abortControllerRef.current?.abort();
    abortControllerRef.current = null;
  };

  const runChatRequest = async (opts: {
    prefix: string;
    pendingText: string;
    pendingImages?: string[];
    isScout?: boolean;
    onErrorRestore?: () => void;
    failSuffix: string;
    fallbackErr: string;
    execute: (signal: AbortSignal, reqId: string) => Promise<{ session: DailySession }>;
  }) => {
    const controller = new AbortController();
    const reqId = makeReqId(opts.prefix);
    abortControllerRef.current = controller;
    activeChatRequestIdRef.current = reqId;
    setActiveChatReqId(reqId);
    userCancelledChatRef.current = false;
    setPendingUser({ text: opts.pendingText, images: opts.pendingImages ?? [] });
    setChatError(null);
    setIsSendingChat(true);
    if (opts.isScout) setIsScoutingIdeas(true);
    scrollToEnd(50);

    try {
      const res = await opts.execute(controller.signal, reqId);
      setPendingUser(null);
      setActiveSession(res.session);
      onSessionUpdated(res.session);
      scrollToEnd(80);
    } catch (err: unknown) {
      setPendingUser(null);
      opts.onErrorRestore?.();
      const isAbort =
        userCancelledChatRef.current ||
        controller.signal.aborted ||
        (err instanceof Error && err.name === 'AbortError');
      if (!isAbort) {
        if (err instanceof ApiHttpError && err.status === 409) {
          if (opts.isScout && err.message.toLowerCase().includes('already running')) {
            onShowNotice?.('amber', err.message);
            return;
          }
          onRefreshBriefing?.();
        }
        setChatError(err instanceof Error ? `${err.message} (${opts.failSuffix})` : opts.fallbackErr);
      }
    } finally {
      abortControllerRef.current = null;
      activeChatRequestIdRef.current = null;
      setActiveChatReqId(null);
      userCancelledChatRef.current = false;
      setIsSendingChat(false);
      if (opts.isScout) setIsScoutingIdeas(false);
    }
  };

  const submitChatText = async (rawText: string, restoreInputOnFail = true, rawImages: string[] = []) => {
    const text = rawText.trim();
    if ((!text && rawImages.length === 0) || isSendingChat || !chatReady || !activeSession) return;
    if (restoreInputOnFail) {
      setChatInput('');
      setAttachedImages([]);
    }
    const sessionId = activeSession.id;
    await runChatRequest({
      prefix: 'chat',
      pendingText:
        text || (rawImages.length === 1 ? 'Attached chart/image' : `Attached ${rawImages.length} images`),
      pendingImages: rawImages,
      onErrorRestore: restoreInputOnFail
        ? () => {
            setChatInput(text);
            setAttachedImages(rawImages);
          }
        : undefined,
      failSuffix: 'Message was not saved to history',
      fallbackErr: 'Failed to send message (not saved to history)',
      execute: (signal, reqId) => api.sendChatMessage(text, sessionId, signal, reqId, rawImages),
    });
  };

  const handleScoutIdeas = async (focus: ScoutFocus = 'all') => {
    if (isSendingChat || !chatReady || !activeSession) return;
    if (liveWebChats[activeSession.id]?.scouting_active) {
      onShowNotice?.('amber', 'Opportunity Scout is already running in another session — syncing live here.');
      return;
    }
    const sessionId = activeSession.id;
    await runChatRequest({
      prefix: 'scout',
      pendingText: SCOUT_PENDING_BY_FOCUS[focus],
      isScout: true,
      failSuffix: 'Opportunity scan was not saved',
      fallbackErr: 'Failed to scout opportunities',
      execute: (signal, reqId) => api.scoutOpportunities(sessionId, signal, reqId, focus),
    });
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

  const isBriefingOnCurrentView =
    isRunningBriefing &&
    (!activeSession ||
      !latestSession ||
      activeSession.id === latestSession.id ||
      !activeBriefingTradingDate ||
      activeSession.trading_date === activeBriefingTradingDate);

  const curChat = activeSession ? liveWebChats[activeSession.id] : undefined;
  const effectiveScoutingIdeas = isScoutingIdeas || Boolean(curChat?.scouting_active);
  const myQueueIndex =
    isSendingChat && activeChatReqId && curChat ? curChat.queued_request_ids.indexOf(activeChatReqId) : -1;
  const otherSessionIsScouting =
    !isSendingChat && Boolean(curChat?.active_mode === 'scout' || curChat?.scouting_active || curChat?.scouting_prep);
  const otherSessionReplying = !isSendingChat && Boolean(curChat?.active_request_id || otherSessionIsScouting);
  const otherQueuedCount = curChat?.queued_request_ids.length ?? 0;

  useEffect(() => {
    if (!otherSessionReplying || !chatScrollStateRef.current.atBottom) return;
    const timer = scrollToEnd(40);
    return () => clearTimeout(timer);
  }, [otherSessionReplying]);

  const rawModel = (activeSession?.model_used || '').trim();
  const displayModelName =
    isLoadingBriefing && !activeSession
      ? 'Loading...'
      : !aiServerReady
      ? 'No API key'
      : rawModel && !/no api key|quantitative-fallback/i.test(rawModel)
      ? rawModel
      : configuredModel || 'Ready';

  const composerDisabled = !chatReady || isBriefingOnCurrentView;

  return (
    <div className="flex flex-1 min-h-0 flex-col rounded-2xl border border-slate-800/90 bg-slate-900/80 shadow-xl overflow-hidden">
      <div className="shrink-0 border-b border-slate-800 bg-slate-950/90 px-3.5 py-2.5">
        <div className="row-b">
          <div className="row gap-2.5 min-w-0">
            <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-emerald-500/15 border border-emerald-500/30 text-emerald-400">
              <Bot className="h-4 w-4" />
            </div>
            <div className="min-w-0">
              <h2 className="text-xs sm:text-sm font-bold text-white truncate">AI Portfolio Advisor</h2>
              <p className="t11 text-slate-400 truncate">
                <span className="select-text text-emerald-300 font-mono">{displayModelName}</span>
              </p>
            </div>
          </div>

          <div className="flex items-center gap-1.5 shrink-0">
            <button
              type="button"
              onClick={() => handleScoutIdeas('all')}
              disabled={composerDisabled || isSendingChat || effectiveScoutingIdeas}
              title={
                effectiveScoutingIdeas
                  ? 'Market Scout is currently running'
                  : 'Scout wider market: new Long-Term Core holds, VOO/ETF diversifiers & 1–3M setups'
              }
              className="iflex rounded-lg border border-sky-500/40 bg-sky-500/15 px-2.5 py-1.5 text-xs font-semibold text-sky-300 hover:bg-sky-500/25 disabled:opacity-40 transition"
            >
              {effectiveScoutingIdeas ? (
                <Loader2 className="ico-sm animate-spin" />
              ) : (
                <Compass className="ico-sm" />
              )}
              <span className="hidden sm:inline">
                {effectiveScoutingIdeas ? 'Scouting...' : 'Scout Ideas'}
              </span>
            </button>

            {recentSessions.length > 0 && (
              <div className="flex items-center gap-1.5">
                <History className="ico-sm text-slate-400 hidden sm:inline shrink-0" />
                <StyledSelect
                  aria-label="Select 7-day chat session"
                  value={activeSession?.id || ''}
                  onChange={(e) => handleSelectSession(Number(e.target.value))}
                  className="cursor-pointer btn-dark pl-3 pr-8 py-1.5 text-xs font-medium text-slate-200 hover:border-slate-600 focus:border-emerald-500 focus:outline-none transition"
                >
                  {recentSessions.slice(0, 7).map((s, idx) => (
                    <option key={s.id} value={s.id} className="bg-slate-900 text-slate-200">
                      {idx === 0 ? `Latest (${s.trading_date})` : s.trading_date}
                    </option>
                  ))}
                </StyledSelect>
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

        {showSearchBar && (
          <form onSubmit={handleSearch} className="mt-2.5 flex items-center gap-1.5">
            <SearchInput
              value={searchQuery}
              onChange={(v) => {
                setSearchQuery(v);
                if (!v.trim()) setSearchResults(null);
              }}
              onClear={() => setSearchResults(null)}
              placeholder="Search past 7 days of advice & chat..."
              className="relative flex-1"
              inputClassName="w-full rounded-lg border border-slate-800 bg-slate-900/90 pl-8 pr-7 py-1.5 text-xs text-slate-200 placeholder-slate-500 focus:border-emerald-500/60 focus:outline-none"
            />
            <button
              type="submit"
              disabled={isSearching}
              className="inline-flex min-w-[52px] items-center justify-center rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-700 disabled:opacity-60 transition"
            >
              {isSearching ? <LoadingSpinner size="sm" inline /> : 'Find'}
            </button>
          </form>
        )}

        {searchResults !== null && (
          <div className="mt-2 max-h-44 overflow-y-auto rounded-xl border border-slate-700 bg-slate-900 p-2 shadow-xl space-y-1.5">
            <div className="flex items-center justify-between px-1 t11 text-slate-400">
              <span>Matched sessions in last 7 days</span>
              <button type="button" onClick={() => setSearchResults(null)} className="text-slate-400 hover:text-white">
                Close
              </button>
            </div>
            {searchResults.length === 0 ? (
              <div className="py-2 text-center text-xs text-slate-500">No matching advice or chat found.</div>
            ) : (
              searchResults.map((item) => (
                <button
                  key={item.session_id}
                  type="button"
                  onClick={() => handleSelectSession(item.session_id)}
                  className="w-full box-sm bg-slate-950/80 p-2 text-left hover:border-emerald-500/50 transition"
                >
                  <div className="flex items-center justify-between text-xs font-bold text-emerald-300">
                    <span>{item.trading_date}</span>
                    <span className="t10 text-slate-400">Open ↗</span>
                  </div>
                  <p className="mt-0.5 line-clamp-2 t11 text-slate-300">{item.advice_snippet}</p>
                </button>
              ))
            )}
          </div>
        )}
      </div>

      <div
        ref={chatScrollRef}
        onScroll={(e) => {
          const el = e.currentTarget;
          if (el.clientHeight > 0) {
            chatScrollStateRef.current = {
              top: el.scrollTop,
              atBottom: el.scrollHeight - el.scrollTop - el.clientHeight <= 32,
            };
          }
        }}
        className="flex-1 min-h-0 overflow-y-auto p-3.5 sm:p-4 space-y-3"
      >
        {isLoadingBriefing || loadingSession ? (
          <LoadingSpinner label="Loading advisor session & chat..." className="py-16" />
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
            <div className="mr-2 rounded-xl border border-emerald-500/25 bg-slate-950/90 p-3.5 text-xs sm:text-sm text-slate-200">
              <div className="mb-2 flex items-center justify-between t10 text-slate-400">
                <span className="iflex font-bold uppercase tracking-wider text-emerald-400">
                  <Sparkles className="ico-sm" />
                  Stonks AI • Daily Advice
                </span>
                {activeSession && <span>{formatDateTimeInTz(activeSession.created_at, userTimezone)}</span>}
              </div>

              {activeSession?.overall_advice_markdown ? (
                <MarkdownRenderer content={activeSession.overall_advice_markdown} />
              ) : aiServerReady ? (
                <p className="text-xs text-slate-400">
                  AI Advisor is ready (<code className="text-emerald-300 font-mono">{configuredModel}</code>).
                  Log your holdings via <strong>+ Transaction</strong> and click{' '}
                  <strong>Run Briefing</strong> to generate today&apos;s strategic advice.
                </p>
              ) : (
                <p className="text-xs text-slate-400">
                  AI advisor is not configured on the server yet. Contact your server administrator
                  to enable AI briefings and chat.
                </p>
              )}

              <div className="mt-3 flex items-center gap-1.5 rounded-lg bg-slate-900/90 px-2.5 py-1.5 t11 text-slate-400 border border-slate-800">
                <AlertTriangle className="ico-sm text-amber-400 shrink-0" />
                <span>
                  For informational &amp; decision-support purposes only — you are in full control of
                  your trades.
                </span>
              </div>
            </div>

            {(activeSession?.messages || []).map((msg) => (
              <div
                key={msg.id}
                className={`group rounded-xl p-3 text-xs sm:text-sm ${
                  msg.role === 'user'
                    ? 'ml-5 bg-emerald-500/15 border border-emerald-500/30 text-slate-100'
                    : 'mr-2 bg-slate-950/90 border border-slate-800 text-slate-200'
                }`}
              >
                <div className="mb-1 flex items-center justify-between t10 text-slate-400">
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
                      {deletingMsgId === msg.id ? <Loader2 className="h-3 w-3 animate-spin" /> : <Trash2 className="h-3 w-3" />}
                    </button>
                  </div>
                </div>
                {msg.role === 'user' && <ChatMessageImages images={msg.images} />}
                {msg.role === 'assistant' ? (
                  <MarkdownRenderer content={msg.content} />
                ) : (
                  <p className="select-text whitespace-pre-wrap">{msg.content}</p>
                )}
              </div>
            ))}

            {pendingUser && (
              <div
                className={`ml-5 rounded-xl border border-dashed p-3 text-xs sm:text-sm text-slate-200 ${
                  myQueueIndex >= 0
                    ? 'bg-amber-500/10 border-amber-500/45'
                    : 'bg-emerald-500/10 border-emerald-500/40'
                }`}
              >
                <div className={`mb-1 t10 font-bold uppercase tracking-wider ${myQueueIndex >= 0 ? 'text-amber-300' : 'text-emerald-300'}`}>
                  {myQueueIndex >= 0 ? `You • Queued (#${myQueueIndex + 1})` : 'You (Sending...)'}
                </div>
                <ChatMessageImages images={pendingUser.images} />
                <p className="select-text whitespace-pre-wrap opacity-85">{pendingUser.text}</p>
              </div>
            )}

            {(isSendingChat || otherSessionReplying) && (
              <div
                className={`mr-2 flex items-center rounded-xl border bg-slate-950/85 p-3 text-xs text-slate-300 ${
                  isSendingChat
                    ? myQueueIndex >= 0
                      ? 'border-amber-500/35'
                      : 'border-emerald-500/25'
                    : 'border-sky-500/30'
                }`}
              >
                <LoadingSpinner
                  size="sm"
                  inline
                  label={
                    isSendingChat
                      ? myQueueIndex >= 0
                        ? myQueueIndex === 0
                          ? 'Queued (#1) — waiting for current reply to finish...'
                          : `Queued (#${myQueueIndex + 1} in line) — waiting for earlier replies...`
                        : isScoutingIdeas
                        ? 'Scouting wider market (Core holds, ETF diversifiers & setups)...'
                        : 'Advisor is thinking...'
                      : `${
                          otherSessionIsScouting
                            ? 'Scouting wider market opportunities in another session'
                            : 'Advisor is replying in another session'
                        }${otherQueuedCount > 0 ? ` (+${otherQueuedCount} queued)` : ''}...`
                  }
                />
              </div>
            )}

            {chatError && (
              <div className="select-text rounded-lg border border-rose-500/40 bg-rose-500/10 p-2.5 text-xs text-rose-300 row-b">
                <span>{chatError}</span>
                <button type="button" onClick={() => setChatError(null)} className="text-rose-300 hover:text-white">
                  <X className="ico-sm" />
                </button>
              </div>
            )}
            <div ref={chatEndRef} />
          </>
        )}
      </div>

      <ChatComposer
        value={chatInput}
        onChange={setChatInput}
        images={attachedImages}
        onImagesChange={setAttachedImages}
        onSend={() => void submitChatText(chatInput, true, attachedImages)}
        onCancel={handleCancelChat}
        isSending={isSendingChat}
        disabled={composerDisabled}
        placeholder={
          chatReady
            ? 'Ask about any stock, how to diversify, or paste a TradingView chart screenshot... (Enter to send)'
            : 'Chat is locked until daily AI advice has been generated.'
        }
        sendTitle={chatReady ? 'Send message' : 'Generate AI advice first to enable chat'}
        textareaClassName="text-xs sm:text-sm"
        formClassName="shrink-0 border-t border-slate-800 bg-slate-950 p-3 space-y-2"
        boxClassName="rounded-xl border border-slate-700/80 bg-slate-900 focus-within:border-emerald-500 transition overflow-hidden"
        onImageWarning={setChatError}
        topSlot={
          !composerDisabled ? (
            <div className="flex items-center gap-1.5 overflow-x-auto pb-0.5 t11">
              {DISCOVERY_PILLS.map((pill) => (
                <button
                  key={pill.label}
                  type="button"
                  disabled={isSendingChat || effectiveScoutingIdeas}
                  onClick={() =>
                    pill.focus ? handleScoutIdeas(pill.focus) : submitChatText(pill.prompt!, false)
                  }
                  title={pill.title}
                  className={`shrink-0 rounded-full border px-2.5 py-1 font-medium disabled:opacity-40 transition ${pill.cls}`}
                >
                  {pill.label}
                </button>
              ))}
            </div>
          ) : null
        }
      />
    </div>
  );
};
