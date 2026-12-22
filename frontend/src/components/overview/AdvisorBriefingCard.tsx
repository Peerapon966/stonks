import { useEffect, useRef, useState } from 'preact/hooks';
import { AlertTriangle, Bot, Compass, History, Loader2, Search, Sparkles, Trash2, X } from '../icons';
import {
  api, ApiHttpError, DailySession, formatDateTimeInTz, formatTimeInTz,
  isSessionChatReady, ScoutFocus, SearchResultItem, SessionListItem, WebSessionChatState,
} from '../../api';
import { ChatComposer } from '../ChatComposer';
import { ChatMessageImages } from '../ChatImageTray';
import { SearchInput } from '../FilterControls';
import { LoadingSpinner } from '../LoadingSpinner';
import { MarkdownRenderer } from '../MarkdownRenderer';
import { StyledSelect } from '../StyledSelect';

interface AdvisorBriefingCardProps {
  isVisible: boolean; userTimezone: string; configuredModel: string; aiServerReady: boolean;
  isLoadingBriefing: boolean; latestSession: DailySession | null; recentSessions: SessionListItem[];
  isRunningBriefing: boolean; isBriefingRefreshingNews: boolean; activeBriefingTradingDate?: string | null;
  liveWebChats?: Record<number, WebSessionChatState>;
  liveSyncedSessionEvent?: { seq: number; completed_request_id: string | null; session: DailySession } | null;
  onSessionUpdated: (session: DailySession) => void;
  onRefreshBriefing?: () => Promise<void> | void;
  onShowNotice?: (tone: 'amber' | 'rose' | 'emerald', message: string) => void;
}

const SCOUT_PENDING: Record<ScoutFocus, string> = {
  all: 'Scouting wider market (New Long-Term Core, VOO/ETF Diversifiers & 1–3M Setups)...',
  core: 'Scouting new Long-Term CORE compounders across sectors you do not own yet...',
  etf: 'Comparing VOO alternatives & diversifying Core ETFs for your portfolio...',
  trades: 'Scouting sector-diversified 1–3 month trade setups (Watchlist + Market Scan)...',
};

const DISCOVERY_PILLS: Array<{ label: string; title: string; cls: string; focus?: ScoutFocus; prompt?: string }> = [
  { label: '🏛️ New Long-Term Holds', title: 'Discover durable long-term CORE compounders in sectors you do not own yet', cls: 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300 hover:bg-emerald-500/20', focus: 'core' },
  { label: '⚖️ VOO Alternatives & ETFs', title: 'Compare VOO against equal-weight, dividend, international & defensive ETFs', cls: 'border-indigo-500/30 bg-indigo-500/10 text-indigo-300 hover:bg-indigo-500/20', focus: 'etf' },
  { label: '🌐 How to Diversify My Port', title: 'Ask how to balance your portfolio across uncorrelated sectors and asset classes', cls: 'border-amber-500/30 bg-amber-500/10 text-amber-300 hover:bg-amber-500/20', prompt: "Analyze my portfolio's hidden overlap and missing sectors, and give me a practical step-by-step plan to diversify into stocks & ETFs outside what I already own." },
  { label: '🚀 1–3M Setups', title: 'Scan sector-diversified 1–3 month swing & tactical setups', cls: 'border-sky-500/30 bg-sky-500/10 text-sky-300 hover:bg-sky-500/20', focus: 'trades' },
];

const makeReqId = (p: string) =>
  typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function' ? crypto.randomUUID() : `${p}-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;

export const AdvisorBriefingCard = ({
  isVisible, userTimezone, configuredModel, aiServerReady, isLoadingBriefing, latestSession,
  recentSessions, isRunningBriefing, isBriefingRefreshingNews, activeBriefingTradingDate = null,
  liveWebChats = {}, liveSyncedSessionEvent = null, onSessionUpdated, onRefreshBriefing, onShowNotice,
}: AdvisorBriefingCardProps) => {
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

  const abortRef = useRef<AbortController | null>(null);
  const reqIdRef = useRef<string | null>(null);
  const cancelledRef = useRef(false);
  const scrollRef = useRef<HTMLDivElement>(null);
  const scrollStateRef = useRef({ top: 0, atBottom: true });
  const pendingBottomRef = useRef(true);
  const prevVisibleRef = useRef(isVisible);
  const chatEndRef = useRef<HTMLDivElement>(null);
  const prevLatestIdRef = useRef<number | null>(null);

  const scrollToEnd = (ms = 50) => setTimeout(() => chatEndRef.current?.scrollIntoView({ behavior: 'smooth' }), ms);

  useEffect(() => {
    if (!latestSession) { setActiveSession(null); prevLatestIdRef.current = null; return; }
    const isNew = prevLatestIdRef.current !== latestSession.id;
    prevLatestIdRef.current = latestSession.id;
    if (!activeSession || activeSession.id === latestSession.id || isNew) setActiveSession(latestSession);
  }, [latestSession]);

  useEffect(() => {
    if (!liveSyncedSessionEvent || !activeSession || liveSyncedSessionEvent.session.id !== activeSession.id ||
      (liveSyncedSessionEvent.completed_request_id && liveSyncedSessionEvent.completed_request_id === reqIdRef.current)) return;
    setActiveSession(liveSyncedSessionEvent.session);
    if (scrollStateRef.current.atBottom || isSendingChat) scrollToEnd(60);
  }, [liveSyncedSessionEvent?.seq]);

  useEffect(() => {
    if (isLoadingBriefing || loadingSession || isRunningBriefing || !activeSession) return;
    if (!isVisible) { pendingBottomRef.current = true; return; }
    pendingBottomRef.current = false;
    const f = requestAnimationFrame(() => {
      const el = scrollRef.current;
      if (el) { el.scrollTop = el.scrollHeight; scrollStateRef.current = { top: el.scrollTop, atBottom: true }; }
    });
    return () => cancelAnimationFrame(f);
  }, [activeSession?.id, isLoadingBriefing, loadingSession, isRunningBriefing]);

  useEffect(() => {
    const became = isVisible && !prevVisibleRef.current;
    prevVisibleRef.current = isVisible;
    if (!became) return;
    const f = requestAnimationFrame(() => {
      const el = scrollRef.current;
      if (!el) return;
      if (pendingBottomRef.current || scrollStateRef.current.atBottom) { el.scrollTop = el.scrollHeight; pendingBottomRef.current = false; }
      else el.scrollTop = scrollStateRef.current.top;
    });
    return () => cancelAnimationFrame(f);
  }, [isVisible]);

  const chatReady = isSessionChatReady(activeSession);

  const handleSelectSession = async (sessionId: number) => {
    setLoadingSession(true); setSearchResults(null);
    try { setActiveSession((await api.getSessionById(sessionId)).session); } catch { /* ignore */ }
    finally { setLoadingSession(false); }
  };

  const handleSearch = async (e: Event) => {
    e.preventDefault();
    if (!searchQuery.trim()) return setSearchResults(null);
    setIsSearching(true);
    try { setSearchResults((await api.searchBriefingAndChats(searchQuery.trim())).results); } catch { /* ignore */ }
    finally { setIsSearching(false); }
  };

  const handleCancelChat = () => {
    cancelledRef.current = true;
    const id = reqIdRef.current;
    reqIdRef.current = null; setActiveChatReqId(null);
    if (id) api.cancelChatMessage(id).catch(() => {});
    abortRef.current?.abort(); abortRef.current = null;
  };

  const runChatRequest = async (opts: {
    prefix: string; pendingText: string; pendingImages?: string[]; isScout?: boolean;
    onErrorRestore?: () => void; failSuffix: string; fallbackErr: string;
    execute: (signal: AbortSignal, reqId: string) => Promise<{ session: DailySession }>;
  }) => {
    const ctrl = new AbortController(), reqId = makeReqId(opts.prefix);
    abortRef.current = ctrl; reqIdRef.current = reqId; setActiveChatReqId(reqId);
    cancelledRef.current = false; setPendingUser({ text: opts.pendingText, images: opts.pendingImages ?? [] });
    setChatError(null); setIsSendingChat(true); if (opts.isScout) setIsScoutingIdeas(true);
    scrollToEnd(50);
    try {
      const res = await opts.execute(ctrl.signal, reqId);
      setPendingUser(null); setActiveSession(res.session); onSessionUpdated(res.session); scrollToEnd(80);
    } catch (err) {
      setPendingUser(null); opts.onErrorRestore?.();
      const isAbort = cancelledRef.current || ctrl.signal.aborted || (err instanceof Error && err.name === 'AbortError');
      if (!isAbort) {
        if (err instanceof ApiHttpError && err.status === 409) {
          if (opts.isScout && err.message.toLowerCase().includes('already running')) { onShowNotice?.('amber', err.message); return; }
          onRefreshBriefing?.();
        }
        setChatError(err instanceof Error ? `${err.message} (${opts.failSuffix})` : opts.fallbackErr);
      }
    } finally {
      abortRef.current = null; reqIdRef.current = null; setActiveChatReqId(null);
      cancelledRef.current = false; setIsSendingChat(false); if (opts.isScout) setIsScoutingIdeas(false);
    }
  };

  const submitChatText = async (rawText: string, restoreOnFail = true, rawImages: string[] = []) => {
    const text = rawText.trim();
    if ((!text && rawImages.length === 0) || isSendingChat || !chatReady || !activeSession) return;
    if (restoreOnFail) { setChatInput(''); setAttachedImages([]); }
    const sid = activeSession.id;
    await runChatRequest({
      prefix: 'chat', pendingText: text || (rawImages.length === 1 ? 'Attached chart/image' : `Attached ${rawImages.length} images`),
      pendingImages: rawImages, onErrorRestore: restoreOnFail ? () => { setChatInput(text); setAttachedImages(rawImages); } : undefined,
      failSuffix: 'Message was not saved to history', fallbackErr: 'Failed to send message (not saved to history)',
      execute: (sig, rid) => api.sendChatMessage(text, sid, sig, rid, rawImages),
    });
  };

  const handleScoutIdeas = async (focus: ScoutFocus = 'all') => {
    if (isSendingChat || !chatReady || !activeSession) return;
    if (liveWebChats[activeSession.id]?.scouting_active) { onShowNotice?.('amber', 'Opportunity Scout is already running in another session — syncing live here.'); return; }
    const sid = activeSession.id;
    await runChatRequest({
      prefix: 'scout', pendingText: SCOUT_PENDING[focus], isScout: true,
      failSuffix: 'Opportunity scan was not saved', fallbackErr: 'Failed to scout opportunities',
      execute: (sig, rid) => api.scoutOpportunities(sid, sig, rid, focus),
    });
  };

  const handleDeleteTurn = async (msgId: number) => {
    if (!activeSession || deletingMsgId !== null) return;
    setDeletingMsgId(msgId); setChatError(null);
    try { const res = await api.deleteChatTurn(activeSession.id, msgId); setActiveSession(res.session); onSessionUpdated(res.session); }
    catch (err) { setChatError(err instanceof Error ? err.message : 'Failed to remove message turn'); }
    finally { setDeletingMsgId(null); }
  };

  const isBriefingOnCurrent = isRunningBriefing && (!activeSession || !latestSession || activeSession.id === latestSession.id || !activeBriefingTradingDate || activeSession.trading_date === activeBriefingTradingDate);
  const curChat = activeSession ? liveWebChats[activeSession.id] : undefined;
  const effScouting = isScoutingIdeas || Boolean(curChat?.scouting_active);
  const myQueueIdx = isSendingChat && activeChatReqId && curChat ? curChat.queued_request_ids.indexOf(activeChatReqId) : -1;
  const otherScouting = !isSendingChat && Boolean(curChat?.active_mode === 'scout' || curChat?.scouting_active || curChat?.scouting_prep);
  const otherReplying = !isSendingChat && Boolean(curChat?.active_request_id || otherScouting);
  const otherQueued = curChat?.queued_request_ids.length ?? 0;

  useEffect(() => {
    if (!otherReplying || !scrollStateRef.current.atBottom) return;
    const t = scrollToEnd(40);
    return () => clearTimeout(t);
  }, [otherReplying]);

  const rawModel = (activeSession?.model_used || '').trim();
  const displayModel = isLoadingBriefing && !activeSession ? 'Loading...' : !aiServerReady ? 'No API key'
    : rawModel && !/no api key|quantitative-fallback/i.test(rawModel) ? rawModel : configuredModel || 'Ready';
  const composerDisabled = !chatReady || isBriefingOnCurrent;

  return (
    <div className="flex flex-1 min-h-0 flex-col card shadow-xl overflow-hidden">
      <div className="shrink-0 border-b border-slate-800 bg-slate-950/80 px-3.5 py-2.5">
        <div className="row-b">
          <div className="row gap-2.5 min-w-0">
            <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-emerald-500/15 border border-emerald-500/30 text-emerald-400"><Bot className="h-4 w-4" /></div>
            <div className="min-w-0">
              <h2 className="text-xs sm:text-sm font-bold text-white truncate">AI Portfolio Advisor</h2>
              <p className="t11 text-slate-400 truncate"><span className="select-text text-emerald-300 font-mono">{displayModel}</span></p>
            </div>
          </div>

          <div className="row-sm shrink-0">
            <button
              type="button" onClick={() => handleScoutIdeas('all')} disabled={composerDisabled || isSendingChat || effScouting}
              title={effScouting ? 'Market Scout is currently running' : 'Scout wider market: new Long-Term Core holds, VOO/ETF diversifiers & 1–3M setups'}
              className="iflex rounded-lg border border-sky-500/40 bg-sky-500/15 px-2.5 py-1.5 text-xs font-semibold text-sky-300 hover:bg-sky-500/25 disabled:opacity-40 transition"
            >
              {effScouting ? <Loader2 className="ico-sm animate-spin" /> : <Compass className="ico-sm" />}
              <span className="hidden sm:inline">{effScouting ? 'Scouting...' : 'Scout Ideas'}</span>
            </button>

            {recentSessions.length > 0 && (
              <div className="row-sm">
                <History className="ico-sm text-slate-400 hidden sm:inline shrink-0" />
                <StyledSelect
                  aria-label="Select 7-day chat session" value={activeSession?.id || ''}
                  onChange={(e) => handleSelectSession(Number(e.currentTarget.value))}
                  className="cursor-pointer btn-dark pl-3 pr-8 py-1.5 text-xs font-medium text-slate-200 hover:border-slate-600 focus:border-emerald-500 focus:outline-none transition"
                >
                  {recentSessions.slice(0, 7).map((s, i) => <option key={s.id} value={s.id} className="bg-slate-900 text-slate-200">{i === 0 ? `Latest (${s.trading_date})` : s.trading_date}</option>)}
                </StyledSelect>
              </div>
            )}

            <button
              type="button" onClick={() => { setShowSearchBar((p) => !p); if (showSearchBar) setSearchResults(null); }}
              title="Search past 7 days of advice & chat"
              className={`rounded-lg border p-1.5 text-xs transition ${showSearchBar ? 'border-emerald-500/50 bg-emerald-500/15 text-emerald-300' : 'border-slate-800 bg-slate-900 text-slate-400 hover:text-white'}`}
            >
              <Search className="h-4 w-4" />
            </button>
          </div>
        </div>

        {showSearchBar && (
          <form onSubmit={handleSearch} className="mt-2.5 row-sm">
            <SearchInput
              value={searchQuery} onChange={(v) => { setSearchQuery(v); if (!v.trim()) setSearchResults(null); }} onClear={() => setSearchResults(null)}
              placeholder="Search past 7 days of advice & chat..." className="relative flex-1"
              inputClassName="w-full rounded-lg border border-slate-800 bg-slate-900/90 pl-8 pr-7 py-1.5 text-xs text-slate-200 placeholder-slate-500 focus:border-emerald-500/60 focus:outline-none"
            />
            <button type="submit" disabled={isSearching} className="inline-flex min-w-[52px] items-center justify-center rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-700 disabled:opacity-60 transition">
              {isSearching ? <LoadingSpinner size="sm" inline /> : 'Find'}
            </button>
          </form>
        )}

        {searchResults !== null && (
          <div className="mt-2 max-h-44 overflow-y-auto rounded-xl border border-slate-700 bg-slate-900 p-2 shadow-xl space-y-1.5">
            <div className="flex items-center justify-between px-1 t11 text-slate-400">
              <span>Matched sessions in last 7 days</span>
              <button type="button" onClick={() => setSearchResults(null)} className="text-slate-400 hover:text-white">Close</button>
            </div>
            {searchResults.length === 0 ? (
              <div className="py-2 text-center text-xs text-slate-500">No matching advice or chat found.</div>
            ) : searchResults.map((item) => (
              <button key={item.session_id} type="button" onClick={() => handleSelectSession(item.session_id)} className="w-full box-sm bg-slate-950/80 p-2 text-left hover:border-emerald-500/50 transition">
                <div className="flex items-center justify-between text-xs font-bold text-emerald-300"><span>{item.trading_date}</span><span className="t10 text-slate-400">Open ↗</span></div>
                <p className="mt-0.5 line-clamp-2 t11 text-slate-300">{item.advice_snippet}</p>
              </button>
            ))}
          </div>
        )}
      </div>

      <div
        ref={scrollRef}
        onScroll={(e) => {
          const el = e.currentTarget;
          if (el.clientHeight > 0) scrollStateRef.current = { top: el.scrollTop, atBottom: el.scrollHeight - el.scrollTop - el.clientHeight <= 32 };
        }}
        className="flex-1 min-h-0 overflow-y-auto p-3.5 sm:p-4 space-y-3"
      >
        {isLoadingBriefing || loadingSession ? (
          <LoadingSpinner label="Loading advisor session & chat..." className="py-16" />
        ) : isBriefingOnCurrent ? (
          <LoadingSpinner
            label={isBriefingRefreshingNews ? 'Refreshing news, then generating briefing...' : 'Generating daily portfolio briefing...'}
            sublabel={isBriefingRefreshingNews ? 'Step 1: Latest headlines → Step 2: AI portfolio advice' : 'Using your live holdings & stored news'}
            className="py-16"
          />
        ) : (
          <>
            <div className="mr-2 rounded-xl border border-emerald-500/25 bg-slate-950/80 p-3.5 text-xs sm:text-sm text-slate-200">
              <div className="mb-2 flex items-center justify-between t10 text-slate-400">
                <span className="iflex font-bold uppercase tracking-wider text-emerald-400"><Sparkles className="ico-sm" />Stonks AI • Daily Advice</span>
                {activeSession && <span>{formatDateTimeInTz(activeSession.created_at, userTimezone)}</span>}
              </div>
              {activeSession?.overall_advice_markdown ? (
                <MarkdownRenderer content={activeSession.overall_advice_markdown} />
              ) : aiServerReady ? (
                <p className="text-xs text-slate-400">AI Advisor is ready (<code className="text-emerald-300 font-mono">{configuredModel}</code>). Log your holdings via <strong>+ Transaction</strong> and click <strong>Run Briefing</strong> to generate today&apos;s strategic advice.</p>
              ) : (
                <p className="text-xs text-slate-400">AI advisor is not configured on the server yet. Contact your server administrator to enable AI briefings and chat.</p>
              )}
              <div className="mt-3 row-sm rounded-lg bg-slate-900/90 px-2.5 py-1.5 t11 text-slate-400 border border-slate-800">
                <AlertTriangle className="ico-sm text-amber-400 shrink-0" />
                <span>For informational &amp; decision-support purposes only — you are in full control of your trades.</span>
              </div>
            </div>

            {(activeSession?.messages || []).map((msg) => (
              <div key={msg.id} className={`group rounded-xl p-3 text-xs sm:text-sm ${msg.role === 'user' ? 'ml-5 bg-emerald-500/15 border border-emerald-500/30 text-slate-100' : 'mr-2 bg-slate-950/80 border border-slate-800 text-slate-200'}`}>
                <div className="mb-1 flex items-center justify-between t10 text-slate-400">
                  <span className="font-bold uppercase tracking-wider">{msg.role === 'user' ? 'You' : 'Stonks AI'}</span>
                  <div className="row-sm">
                    <span>{formatTimeInTz(msg.created_at, userTimezone)}</span>
                    <button type="button" disabled={deletingMsgId === msg.id} onClick={() => handleDeleteTurn(msg.id)} title="Remove this question & reply from chat history" className="ml-1 rounded p-0.5 text-slate-500 hover:bg-rose-500/20 hover:text-rose-300 transition">
                      {deletingMsgId === msg.id ? <Loader2 className="h-3 w-3 animate-spin" /> : <Trash2 className="h-3 w-3" />}
                    </button>
                  </div>
                </div>
                {msg.role === 'user' && <ChatMessageImages images={msg.images} />}
                {msg.role === 'assistant' ? <MarkdownRenderer content={msg.content} /> : <p className="select-text whitespace-pre-wrap">{msg.content}</p>}
              </div>
            ))}

            {pendingUser && (
              <div className={`ml-5 rounded-xl border border-dashed p-3 text-xs sm:text-sm text-slate-200 ${myQueueIdx >= 0 ? 'bg-amber-500/10 border-amber-500/45' : 'bg-emerald-500/10 border-emerald-500/40'}`}>
                <div className={`mb-1 t10 font-bold uppercase tracking-wider ${myQueueIdx >= 0 ? 'text-amber-300' : 'text-emerald-300'}`}>
                  {myQueueIdx >= 0 ? `You • Queued (#${myQueueIdx + 1})` : 'You (Sending...)'}
                </div>
                <ChatMessageImages images={pendingUser.images} />
                <p className="select-text whitespace-pre-wrap opacity-85">{pendingUser.text}</p>
              </div>
            )}

            {(isSendingChat || otherReplying) && (
              <div className={`mr-2 flex items-center rounded-xl border bg-slate-950/85 p-3 text-xs text-slate-300 ${isSendingChat ? (myQueueIdx >= 0 ? 'border-amber-500/35' : 'border-emerald-500/25') : 'border-sky-500/30'}`}>
                <LoadingSpinner
                  size="sm" inline
                  label={
                    isSendingChat
                      ? myQueueIdx >= 0 ? (myQueueIdx === 0 ? 'Queued (#1) — waiting for current reply to finish...' : `Queued (#${myQueueIdx + 1} in line) — waiting for earlier replies...`)
                        : isScoutingIdeas ? 'Scouting wider market (Core holds, ETF diversifiers & setups)...' : 'Advisor is thinking...'
                      : `${otherScouting ? 'Scouting wider market opportunities in another session' : 'Advisor is replying in another session'}${otherQueued > 0 ? ` (+${otherQueued} queued)` : ''}...`
                  }
                />
              </div>
            )}

            {chatError && (
              <div className="select-text rounded-lg border border-rose-500/40 bg-rose-500/10 p-2.5 text-xs text-rose-300 row-b">
                <span>{chatError}</span>
                <button type="button" onClick={() => setChatError(null)} className="text-rose-300 hover:text-white"><X className="ico-sm" /></button>
              </div>
            )}
            <div ref={chatEndRef} />
          </>
        )}
      </div>

      <ChatComposer
        value={chatInput} onChange={setChatInput} images={attachedImages} onImagesChange={setAttachedImages}
        onSend={() => void submitChatText(chatInput, true, attachedImages)} onCancel={handleCancelChat}
        isSending={isSendingChat} disabled={composerDisabled}
        placeholder={chatReady ? 'Ask about any stock, how to diversify, or paste a TradingView chart screenshot... (Enter to send)' : 'Chat is locked until daily AI advice has been generated.'}
        sendTitle={chatReady ? 'Send message' : 'Generate AI advice first to enable chat'}
        textareaClassName="text-xs sm:text-sm" formClassName="shrink-0 border-t border-slate-800 bg-slate-950 p-3 space-y-2"
        boxClassName="rounded-xl border border-slate-700 bg-slate-900 focus-within:border-emerald-500 transition overflow-hidden"
        onImageWarning={setChatError}
        topSlot={!composerDisabled ? (
          <div className="row-sm overflow-x-auto pb-0.5 t11">
            {DISCOVERY_PILLS.map((p) => (
              <button key={p.label} type="button" disabled={isSendingChat || effScouting} onClick={() => p.focus ? handleScoutIdeas(p.focus) : submitChatText(p.prompt!, false)} title={p.title} className={`shrink-0 rounded-full border px-2.5 py-1 font-medium disabled:opacity-40 transition ${p.cls}`}>
                {p.label}
              </button>
            ))}
          </div>
        ) : null}
      />
    </div>
  );
};
