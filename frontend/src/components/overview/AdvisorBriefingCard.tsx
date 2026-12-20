import React, { useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  Bot,
  ChevronDown,
  Compass,
  History,
  ImagePlus,
  Loader2,
  Search,
  Send,
  Sparkles,
  Square,
  Trash2,
  X,
} from 'lucide-react';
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
import {
  appendCompressedImages,
  extractClipboardImageFiles,
  MAX_CHAT_IMAGES,
} from '../../utils/chatImages';
import { ChatAttachmentStrip, ChatMessageImages } from '../ChatImageTray';
import { LoadingSpinner } from '../LoadingSpinner';
import { MarkdownRenderer } from '../MarkdownRenderer';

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
  const [pendingUserMessage, setPendingUserMessage] = useState<string | null>(null);
  const [pendingUserImages, setPendingUserImages] = useState<string[]>([]);
  const [isSendingChat, setIsSendingChat] = useState(false);
  const [isScoutingIdeas, setIsScoutingIdeas] = useState(false);
  const [activeChatReqId, setActiveChatReqId] = useState<string | null>(null);
  const [deletingMsgId, setDeletingMsgId] = useState<number | null>(null);
  const [chatError, setChatError] = useState<string | null>(null);

  const fileInputRef = useRef<HTMLInputElement>(null);

  const abortControllerRef = useRef<AbortController | null>(null);
  const activeChatRequestIdRef = useRef<string | null>(null);
  const userCancelledChatRef = useRef(false);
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
  }, [activeSession?.id, isLoadingBriefing, loadingSession, isRunningBriefing]);

  useEffect(() => {
    const justBecameVisible = isVisible && !prevVisibleRef.current;
    prevVisibleRef.current = isVisible;
    if (!justBecameVisible) return;
    const frame = requestAnimationFrame(() => {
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
      api.cancelChatMessage(reqId).catch(() => {});
    }
    if (abortControllerRef.current) {
      abortControllerRef.current.abort();
      abortControllerRef.current = null;
    }
  };

  const handleAttachFiles = async (files: FileList | File[] | null) => {
    const { images, warning } = await appendCompressedImages(attachedImages, files);
    setAttachedImages(images);
    if (warning) setChatError(warning);
  };

  const handlePasteImages = async (e: React.ClipboardEvent<HTMLTextAreaElement>) => {
    const pasted = extractClipboardImageFiles(e.clipboardData);
    if (pasted.length > 0) {
      e.preventDefault();
      await handleAttachFiles(pasted);
    }
  };

  const submitChatText = async (
    rawText: string,
    restoreInputOnFail = true,
    rawImages: string[] = []
  ) => {
    const text = rawText.trim();
    const imagesToSend = rawImages;
    if ((!text && imagesToSend.length === 0) || isSendingChat || !chatReady || !activeSession) {
      return;
    }

    const controller = new AbortController();
    const reqId =
      typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
        ? crypto.randomUUID()
        : `chat-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
    abortControllerRef.current = controller;
    activeChatRequestIdRef.current = reqId;
    setActiveChatReqId(reqId);
    userCancelledChatRef.current = false;

    if (restoreInputOnFail) {
      setChatInput('');
      setAttachedImages([]);
    }
    setPendingUserMessage(
      text ||
        (imagesToSend.length === 1
          ? 'Attached chart/image'
          : `Attached ${imagesToSend.length} images`)
    );
    setPendingUserImages(imagesToSend);
    setChatError(null);
    setIsSendingChat(true);

    setTimeout(() => {
      chatEndRef.current?.scrollIntoView({ behavior: 'smooth' });
    }, 50);

    try {
      const res = await api.sendChatMessage(
        text,
        activeSession.id,
        controller.signal,
        reqId,
        imagesToSend
      );
      setPendingUserMessage(null);
      setPendingUserImages([]);
      setActiveSession(res.session);
      onSessionUpdated(res.session);
      setTimeout(() => {
        chatEndRef.current?.scrollIntoView({ behavior: 'smooth' });
      }, 80);
    } catch (err: unknown) {
      setPendingUserMessage(null);
      setPendingUserImages([]);
      if (restoreInputOnFail) {
        setChatInput(text);
        setAttachedImages(imagesToSend);
      }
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

  const handleSendChat = async (e: React.FormEvent) => {
    e.preventDefault();
    await submitChatText(chatInput, true, attachedImages);
  };

  const handleScoutIdeas = async (focus: ScoutFocus = 'all') => {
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

    const pendingByFocus: Record<ScoutFocus, string> = {
      all: 'Scouting wider market (New Long-Term Core, VOO/ETF Diversifiers & 1–3M Setups)...',
      core: 'Scouting new Long-Term CORE compounders across sectors you do not own yet...',
      etf: 'Comparing VOO alternatives & diversifying Core ETFs for your portfolio...',
      trades: 'Scouting sector-diversified 1–3 month trade setups (Watchlist + Market Scan)...',
    };
    setPendingUserMessage(pendingByFocus[focus]);
    setChatError(null);
    setIsSendingChat(true);
    setIsScoutingIdeas(true);

    setTimeout(() => {
      chatEndRef.current?.scrollIntoView({ behavior: 'smooth' });
    }, 50);

    try {
      const res = await api.scoutOpportunities(activeSession.id, controller.signal, reqId, focus);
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

  return (
    <div className="flex flex-1 min-h-0 flex-col rounded-2xl border border-slate-800/90 bg-slate-900/80 shadow-xl overflow-hidden">
      {/* Header + 7-Day Session Picker & Collapsible Search */}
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

          <div className="flex items-center gap-1.5 shrink-0">
            <button
              type="button"
              onClick={() => handleScoutIdeas('all')}
              disabled={
                !chatReady ||
                isSendingChat ||
                effectiveScoutingIdeas ||
                isBriefingOnCurrentView
              }
              title={
                effectiveScoutingIdeas
                  ? 'Market Scout is currently running'
                  : 'Scout wider market: new Long-Term Core holds, VOO/ETF diversifiers & 1–3M setups'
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

      {/* Chat Stream */}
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
                  AI Advisor is ready (
                  <code className="text-emerald-300 font-mono">{configuredModel}</code>
                  ). Log your holdings via <strong>+ Transaction</strong> and click{' '}
                  <strong>Run Briefing</strong> to generate today&apos;s strategic advice.
                </p>
              ) : (
                <p className="text-xs text-slate-400">
                  AI advisor is not configured on the server yet. Contact your server administrator to enable AI briefings and chat.
                </p>
              )}

              <div className="mt-3 flex items-center gap-1.5 rounded-lg bg-slate-900/90 px-2.5 py-1.5 text-[11px] text-slate-400 border border-slate-800">
                <AlertTriangle className="h-3.5 w-3.5 text-amber-400 shrink-0" />
                <span>
                  For informational &amp; decision-support purposes only — you are in full control of your trades.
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
                {msg.role === 'user' && <ChatMessageImages images={msg.images} />}
                {msg.role === 'assistant' ? (
                  <MarkdownRenderer content={msg.content} />
                ) : (
                  <p className="select-text whitespace-pre-wrap">{msg.content}</p>
                )}
              </div>
            ))}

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
                <ChatMessageImages images={pendingUserImages} />
                <p className="select-text whitespace-pre-wrap opacity-85">
                  {pendingUserMessage}
                </p>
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
                      ? 'Scouting wider market (Core holds, ETF diversifiers & setups)...'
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
                        ? `Scouting wider market opportunities in another session (+${otherQueuedCount} queued)...`
                        : 'Scouting wider market opportunities in another session...'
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

      {/* Pinned Bottom Discovery Quick-Pills & Chat Input */}
      <form
        onSubmit={handleSendChat}
        className="shrink-0 border-t border-slate-800 bg-slate-950 p-3 space-y-2"
      >
        {chatReady && !isBriefingOnCurrentView && (
          <div className="flex items-center gap-1.5 overflow-x-auto pb-0.5 text-[11px]">
            <button
              type="button"
              disabled={isSendingChat || effectiveScoutingIdeas}
              onClick={() => handleScoutIdeas('core')}
              className="shrink-0 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-1 font-medium text-emerald-300 hover:bg-emerald-500/20 disabled:opacity-40 transition"
              title="Discover durable long-term CORE compounders in sectors you do not own yet"
            >
              🏛️ New Long-Term Holds
            </button>
            <button
              type="button"
              disabled={isSendingChat || effectiveScoutingIdeas}
              onClick={() => handleScoutIdeas('etf')}
              className="shrink-0 rounded-full border border-indigo-500/30 bg-indigo-500/10 px-2.5 py-1 font-medium text-indigo-300 hover:bg-indigo-500/20 disabled:opacity-40 transition"
              title="Compare VOO against equal-weight, dividend, international & defensive ETFs"
            >
              ⚖️ VOO Alternatives &amp; ETFs
            </button>
            <button
              type="button"
              disabled={isSendingChat || effectiveScoutingIdeas}
              onClick={() =>
                submitChatText(
                  "Analyze my portfolio's hidden overlap and missing sectors, and give me a practical step-by-step plan to diversify into stocks & ETFs outside what I already own.",
                  false
                )
              }
              className="shrink-0 rounded-full border border-amber-500/30 bg-amber-500/10 px-2.5 py-1 font-medium text-amber-300 hover:bg-amber-500/20 disabled:opacity-40 transition"
              title="Ask how to balance your portfolio across uncorrelated sectors and asset classes"
            >
              🌐 How to Diversify My Port
            </button>
            <button
              type="button"
              disabled={isSendingChat || effectiveScoutingIdeas}
              onClick={() => handleScoutIdeas('trades')}
              className="shrink-0 rounded-full border border-sky-500/30 bg-sky-500/10 px-2.5 py-1 font-medium text-sky-300 hover:bg-sky-500/20 disabled:opacity-40 transition"
              title="Scan sector-diversified 1–3 month swing & tactical setups"
            >
              🚀 1–3M Setups
            </button>
          </div>
        )}
        <ChatAttachmentStrip
          images={attachedImages}
          disabled={!chatReady || isSendingChat || isBriefingOnCurrentView}
          onRemove={(idx) =>
            setAttachedImages((prev) => prev.filter((_, i) => i !== idx))
          }
        />
        <div className="rounded-xl border border-slate-700/80 bg-slate-900 focus-within:border-emerald-500 transition overflow-hidden">
          <input
            ref={fileInputRef}
            type="file"
            accept="image/png,image/jpeg,image/webp,image/gif"
            multiple
            className="hidden"
            onChange={(e) => {
              void handleAttachFiles(e.target.files);
              e.target.value = '';
            }}
          />
          <textarea
            rows={2}
            disabled={!chatReady || isSendingChat || isBriefingOnCurrentView}
            value={chatInput}
            onChange={(e) => setChatInput(e.target.value)}
            onPaste={(e) => void handlePasteImages(e)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault();
                handleSendChat(e);
              }
            }}
            placeholder={
              chatReady
                ? 'Ask about any stock, how to diversify, or paste a TradingView chart screenshot... (Enter to send)'
                : 'Chat is locked until daily AI advice has been generated.'
            }
            className="block w-full resize-none bg-transparent px-3 pt-2.5 pb-1.5 text-xs sm:text-sm text-white placeholder-slate-500 focus:outline-none disabled:cursor-not-allowed disabled:opacity-50"
          />
          <div className="flex items-center justify-between gap-2 border-t border-slate-800/80 px-2.5 py-1.5">
            <button
              type="button"
              disabled={
                !chatReady ||
                isSendingChat ||
                isBriefingOnCurrentView ||
                attachedImages.length >= MAX_CHAT_IMAGES
              }
              onClick={() => fileInputRef.current?.click()}
              title="Attach chart screenshot or image (or paste with Ctrl+V)"
              className="inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-[11px] font-semibold text-slate-300 hover:bg-slate-800 hover:text-emerald-300 disabled:opacity-35 disabled:cursor-not-allowed transition"
            >
              <ImagePlus className="h-3.5 w-3.5 shrink-0" />
              <span>
                {attachedImages.length > 0
                  ? `Image (${attachedImages.length}/${MAX_CHAT_IMAGES})`
                  : 'Image'}
              </span>
            </button>
            {isSendingChat ? (
              <button
                type="button"
                onClick={handleCancelChat}
                className="inline-flex h-8 items-center justify-center gap-1.5 rounded-lg bg-rose-500 px-3.5 text-xs font-bold text-white hover:bg-rose-400 transition"
                title="Cancel"
                aria-label="Cancel"
              >
                <Square className="h-3 w-3 fill-current" />
                <span>Stop</span>
              </button>
            ) : (
              <button
                type="submit"
                disabled={!chatReady || (!chatInput.trim() && attachedImages.length === 0)}
                className="inline-flex h-8 items-center justify-center gap-1.5 rounded-lg bg-emerald-500 px-3.5 text-xs font-bold text-slate-950 hover:bg-emerald-400 disabled:opacity-35 disabled:cursor-not-allowed transition"
                title={chatReady ? 'Send message' : 'Generate AI advice first to enable chat'}
              >
                <span>Send</span>
                <Send className="h-3.5 w-3.5" />
              </button>
            )}
          </div>
        </div>
      </form>
    </div>
  );
};
