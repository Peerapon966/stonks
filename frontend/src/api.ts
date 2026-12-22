import type {
  AiKeyHealth, AiProviderId, AppSettings, AuthSessionItem, CfoChatMessage, ChatMessage, Currency, DailySession,
  EquitySnapshotPoint, FxInfo, HoldingItem, LedgerEventType, LiveServerEvent,
  ManualWealthBucketId, MoneyPlanDashboard, MoneyPlanDigest, MoneyPlanProfile,
  NetWorthSnapshot, NewsFeedResponse, OpenRouterModel, PortfolioSummary,
  RegisteredChannelItem, SchedulerStatus, ScoutFocus, SearchResultItem,
  SessionListItem, StrategyTag, SupportedEventItem, TaxWhatIfResult,
  TickerSearchResult, TrajectoryPoint, TransactionPreview, TransactionRecord, WatchlistItem,
  WealthAccount, WealthAssetType, WealthBucketId, WealthTransaction, WealthTxEventType,
} from './types';

export * from './types';
export * from './utils/format';

export class ApiHttpError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.name = 'ApiHttpError';
    this.status = status;
  }
}

export class ApiValidationError extends Error {
  fieldErrors: Record<string, string>;
  constructor(message: string, fieldErrors: Record<string, string>) {
    super(message);
    this.name = 'ApiValidationError';
    this.fieldErrors = fieldErrors;
  }
}

async function requestJson<T>(url: string, options?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    credentials: 'include',
    ...options,
    headers: { 'Content-Type': 'application/json', ...((options?.headers as Record<string, string>) || {}) },
  });
  if (res.status === 401 && !url.includes('/api/auth/login') && !url.includes('/api/auth/status')) {
    window.dispatchEvent(new CustomEvent('stonks:unauthorized'));
  }
  if (!res.ok) {
    let errMsg = `HTTP ${res.status}`;
    let fieldErrors: Record<string, string> | null = null;
    try {
      const errBody = await res.json();
      if (errBody?.detail && typeof errBody.detail === 'object') {
        errMsg = errBody.detail.message || errMsg;
        if (errBody.detail.field_errors && typeof errBody.detail.field_errors === 'object') fieldErrors = errBody.detail.field_errors;
      } else {
        errMsg = errBody.detail || errBody.error || errMsg;
      }
    } catch { /* ignore */ }
    if (fieldErrors) throw new ApiValidationError(errMsg, fieldErrors);
    throw new ApiHttpError(errMsg, res.status);
  }
  return res.json();
}

const sendJson = <T>(method: 'POST' | 'PUT' | 'DELETE', url: string, body?: unknown, signal?: AbortSignal) =>
  requestJson<T>(url, { method, ...(body !== undefined ? { body: JSON.stringify(body) } : {}), ...(signal ? { signal } : {}) });
const postJson = <T>(url: string, body?: unknown, signal?: AbortSignal) => sendJson<T>('POST', url, body, signal);
const putJson = <T>(url: string, body?: unknown) => sendJson<T>('PUT', url, body);
const delJson = <T>(url: string) => sendJson<T>('DELETE', url);

export interface PortfolioPayloadResponse {
  fx: FxInfo; summary: PortfolioSummary; holdings: HoldingItem[];
  watchlist?: WatchlistItem[]; equity_history?: EquitySnapshotPoint[]; recent_transactions?: TransactionRecord[];
}
export interface LedgerTransactionInput {
  side: Exclude<LedgerEventType, 'INIT'>; ticker?: string; shares?: number; price_usd?: number;
  amount_usd?: number; fee_usd?: number; strategy_tag?: StrategyTag; notes?: string;
}
export interface SettingsResponse {
  settings: AppSettings; scheduler: SchedulerStatus; supported_events?: SupportedEventItem[];
  registered_channels?: RegisteredChannelItem[]; core_system_prompt?: string;
}
export interface CreateWealthAccountPayload {
  bucket: ManualWealthBucketId; asset_type?: WealthAssetType; name: string; currency: Currency;
  balance: number; is_liquid?: boolean; notes?: string; initial_event_type?: 'INIT' | 'BUY'; tx_date?: string;
}
export type UpdateWealthAccountPayload = Partial<
  Pick<CreateWealthAccountPayload, 'bucket' | 'asset_type' | 'name' | 'currency' | 'balance' | 'is_liquid' | 'notes'>
>;
export interface CreateWealthTransactionPayload {
  account_id: number; event_type: Exclude<WealthTxEventType, 'INIT'>; amount: number;
  remaining_balance?: number; tx_date?: string; notes?: string;
}
export interface MonthlyCheckInAccountInput { account_id: number; balance: number; notes?: string; }

export const api = {
  getAuthStatus: () => requestJson<{ auth_enabled: boolean; authenticated: boolean; session: AuthSessionItem | null }>('/api/auth/status'),
  login: (password: string) => postJson<{ ok: boolean; auth_enabled: boolean; authenticated: boolean; session?: AuthSessionItem }>('/api/auth/login', { password }),
  exchangeLineTicket: (ticket: string) => postJson<{ ok: boolean; authenticated: boolean; session?: AuthSessionItem }>('/api/auth/line-ticket', { ticket }),
  logout: () => postJson<{ ok: boolean }>('/api/auth/logout'),
  logoutAllDevices: () => postJson<{ ok: boolean; revoked_count: number }>('/api/auth/logout-all'),
  getAuthSessions: () => requestJson<{ auth_enabled: boolean; sessions: AuthSessionItem[] }>('/api/auth/sessions'),
  revokeAuthSession: (id: number) => delJson<{ revoked: boolean; sessions: AuthSessionItem[] }>(`/api/auth/sessions/${id}`),

  getPortfolio: (forceRefresh = false) => requestJson<PortfolioPayloadResponse & { recent_transactions: TransactionRecord[] }>(`/api/portfolio?force_refresh=${forceRefresh}`),
  searchTickers: (q: string) => requestJson<{ query: string; results: TickerSearchResult[] }>(`/api/portfolio/tickers/search?q=${encodeURIComponent(q)}`),
  previewTransaction: (payload: LedgerTransactionInput) => postJson<TransactionPreview>('/api/portfolio/transactions/preview', payload),
  submitTransaction: (payload: LedgerTransactionInput) => postJson<{ transaction_result: TransactionPreview; portfolio: PortfolioPayloadResponse; recent_transactions: TransactionRecord[] }>('/api/portfolio/transactions', payload),
  undoLastTransaction: () => delJson<{ undone_result: { undone_transaction: TransactionRecord; restored_cash_usd: number; is_cash_negative: boolean }; portfolio: PortfolioPayloadResponse; recent_transactions: TransactionRecord[] }>('/api/portfolio/transactions/last'),
  overrideHolding: (ticker: string, payload: { shares: number; avg_cost_usd?: number; net_cost_usd?: number; strategy_tag?: StrategyTag; notes?: string }) =>
    putJson<{ holding: HoldingItem; portfolio: PortfolioPayloadResponse }>(`/api/portfolio/holdings/${encodeURIComponent(ticker)}`, payload),
  deleteHolding: (ticker: string) => delJson<{ deleted: boolean; portfolio: PortfolioPayloadResponse }>(`/api/portfolio/holdings/${encodeURIComponent(ticker)}`),
  getWatchlist: () => requestJson<{ items: WatchlistItem[] }>('/api/portfolio/watchlist'),
  addWatchlistItem: (ticker: string, notes = '') => postJson<{ item: WatchlistItem; items: WatchlistItem[] }>('/api/portfolio/watchlist', { ticker, notes }),
  deleteWatchlistItem: (ticker: string) => delJson<{ deleted: boolean; items: WatchlistItem[] }>(`/api/portfolio/watchlist/${encodeURIComponent(ticker)}`),

  getNews: () => requestJson<NewsFeedResponse>('/api/news'),
  refreshNews: () => postJson<NewsFeedResponse>('/api/news/refresh'),

  getLatestBriefing: () => requestJson<{ latest_session: DailySession | null; recent_sessions: SessionListItem[]; current_trading_date?: string; scheduler: SchedulerStatus }>('/api/briefing/latest'),
  getSessionById: (id: number) => requestJson<{ session: DailySession }>(`/api/briefing/sessions/${id}`),
  searchBriefingAndChats: (q: string) => requestJson<{ query: string; results: SearchResultItem[] }>(`/api/briefing/search?q=${encodeURIComponent(q)}`),
  runBriefingNow: (sendNotification = true, refreshNews = false) =>
    postJson<{ session: DailySession; news?: NewsFeedResponse; notifications: Record<string, unknown>; recent_sessions: SessionListItem[]; current_trading_date?: string; scheduler: SchedulerStatus }>(`/api/briefing/run?send_notification=${sendNotification}&refresh_news=${refreshNews}`),

  sendChatMessage: (message: string, sessionId?: number, signal?: AbortSignal, requestId?: string, images?: string[]) =>
    postJson<{ session_id: number; user_message: ChatMessage; assistant_message: ChatMessage; session: DailySession }>('/api/chat', { message, images: images?.length ? images : undefined, session_id: sessionId, request_id: requestId }, signal),
  cancelChatMessage: (requestId: string) => postJson<{ ok: boolean; cancelled: boolean }>('/api/chat/cancel', { request_id: requestId }),
  scoutOpportunities: (sessionId?: number, signal?: AbortSignal, requestId?: string, focus: ScoutFocus = 'all') =>
    postJson<{ session_id: number; user_message: ChatMessage; assistant_message: ChatMessage; watchlist_count: number; scanned_count: number; session: DailySession }>('/api/chat/scout', { session_id: sessionId, request_id: requestId, focus }, signal),
  deleteChatTurn: (sessionId: number, messageId: number) => delJson<{ deleted_count: number; session: DailySession }>(`/api/chat/sessions/${sessionId}/messages/${messageId}`),

  getSettings: () => requestJson<SettingsResponse>('/api/settings'),
  updateSettings: (payload: Partial<AppSettings>) => putJson<SettingsResponse>('/api/settings', payload),
  getOpenRouterModels: (forceRefresh = false, provider?: string, baseUrl?: string) => {
    const p = new URLSearchParams({ force_refresh: String(forceRefresh) });
    if (provider) p.set('provider', provider);
    if (baseUrl) p.set('base_url', baseUrl);
    return requestJson<{ provider?: string; count: number; models: OpenRouterModel[] }>(`/api/settings/models?${p.toString()}`);
  },
  testAiProvider: (payload: { ai_provider: string; ai_custom_base_url?: string; ai_custom_api_key?: string; ai_flagship_model?: string; clear_ai_custom_api_key?: boolean }) =>
    postJson<{ ok: boolean; message?: string; error?: string; field?: string }>('/api/settings/test-ai', payload),
  testPluginNotification: (id: string) => postJson<{ ok: boolean; error?: string }>(`/api/settings/plugins/${encodeURIComponent(id)}/test`),
  generatePluginLinkCode: (id: string) => postJson<{ code: string; expires_at: string }>(`/api/settings/plugins/${encodeURIComponent(id)}/link-code`),

  getMoneyPlan: (forceRefresh = false) => requestJson<MoneyPlanDashboard>(`/api/money-plan?force_refresh=${forceRefresh}`),
  updateMoneyPlanProfile: (payload: Partial<MoneyPlanProfile>) => putJson<MoneyPlanDashboard>('/api/money-plan/profile', payload),
  createWealthAccount: (payload: CreateWealthAccountPayload) => postJson<{ account: WealthAccount; money_plan: MoneyPlanDashboard }>('/api/money-plan/accounts', payload),
  updateWealthAccount: (id: number, payload: UpdateWealthAccountPayload) => putJson<{ account: WealthAccount; money_plan: MoneyPlanDashboard }>(`/api/money-plan/accounts/${id}`, payload),
  deleteWealthAccount: (id: number) => delJson<{ deleted: boolean; money_plan: MoneyPlanDashboard }>(`/api/money-plan/accounts/${id}`),
  createWealthTransaction: (payload: CreateWealthTransactionPayload) => postJson<{ transaction: WealthTransaction; money_plan: MoneyPlanDashboard }>('/api/money-plan/transactions', payload),
  undoLastWealthTransaction: () => delJson<{ undone_transaction: WealthTransaction; money_plan: MoneyPlanDashboard }>('/api/money-plan/transactions/last'),
  submitMonthlyCheckIn: (payload: { accounts: MonthlyCheckInAccountInput[]; snapshot_date?: string }) => postJson<{ snapshot: NetWorthSnapshot; money_plan: MoneyPlanDashboard }>('/api/money-plan/checkin', payload),
  simulateTaxWhatIf: (payload: { candidate_pvd_employee_pct: number; candidate_pvd_employer_pct?: number; candidate_annual_rmf_thb?: number; candidate_annual_thai_esg_thb?: number; redirect_return_pct?: number; pvd_return_pct?: number }) =>
    postJson<TaxWhatIfResult>('/api/money-plan/tax-whatif', payload),
  simulateTrajectoryWhatIf: (payload: { start_balances: Record<WealthBucketId, number>; dca_by_bucket: Record<WealthBucketId, number>; auto_retirement_monthly_thb: number; annual_bonus_net_thb: number; extra_monthly_dca_thb: number; extra_annual_bonus_thb: number }) =>
    postJson<{ points: Omit<TrajectoryPoint, 'checkpoint_target_thb'>[] }>('/api/money-plan/trajectory-whatif', payload),
  runCfoReview: (sendLine = false) => postJson<{ digest: MoneyPlanDigest; line_notification: { ok: boolean; skipped?: boolean; error?: string }; money_plan: MoneyPlanDashboard }>(`/api/money-plan/cfo-review?send_line=${sendLine}`),
  getCfoChat: (limit = 60) => requestJson<{ messages: CfoChatMessage[] }>(`/api/money-plan/chat?limit=${limit}`),
  sendCfoChat: (message: string, images?: string[]) => postJson<{ user_message: CfoChatMessage; assistant_message: CfoChatMessage; messages: CfoChatMessage[] }>('/api/money-plan/chat', { message, images: images?.length ? images : undefined }),
  clearCfoChat: () => delJson<{ deleted: number; messages: CfoChatMessage[] }>('/api/money-plan/chat'),
};

export async function probeAiProviderKey(
  provider: AiProviderId,
  payload: { ai_custom_base_url?: string; ai_custom_api_key?: string; ai_flagship_model?: string; clear_ai_custom_api_key?: boolean }
): Promise<AiKeyHealth> {
  try {
    const res = await api.testAiProvider({ ai_provider: provider, ...payload });
    return {
      ok: Boolean(res.ok),
      text: res.ok ? res.message || 'API key verified.' : res.error || 'API key verification failed.',
    };
  } catch (err) {
    return { ok: false, text: err instanceof Error ? err.message : 'Failed to test API key.' };
  }
}

export function connectLiveEvents(onEvent: (evt: LiveServerEvent, isReconnect: boolean) => void): () => void {
  let stopped = false, hasConnectedOnce = false, reconnectAttempt = 0;
  let ws: WebSocket | null = null;
  let retryTimer: ReturnType<typeof setTimeout> | null = null;
  let pingTimer: ReturnType<typeof setInterval> | null = null;

  const clearTimers = () => {
    if (retryTimer) { clearTimeout(retryTimer); retryTimer = null; }
    if (pingTimer) { clearInterval(pingTimer); pingTimer = null; }
  };
  const stopUnauthorized = () => {
    stopped = true; clearTimers();
    window.dispatchEvent(new CustomEvent('stonks:unauthorized'));
  };

  const connect = () => {
    if (stopped) return;
    clearTimers();
    const wsProto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const socket = new WebSocket(`${wsProto}//${window.location.host}/api/ws`);
    ws = socket;
    let isReconnect = hasConnectedOnce;

    socket.onopen = () => {
      isReconnect = hasConnectedOnce; hasConnectedOnce = true; reconnectAttempt = 0;
      if (pingTimer) clearInterval(pingTimer);
      pingTimer = setInterval(() => {
        if (socket.readyState === WebSocket.OPEN) { try { socket.send('ping'); } catch { /* ignore */ } }
      }, 25_000);
    };
    socket.onmessage = (ev) => {
      if (typeof ev.data !== 'string') return;
      try {
        const parsed = JSON.parse(ev.data) as { type?: string };
        if (!parsed?.type || parsed.type === 'ping' || parsed.type === 'pong') return;
        if (parsed.type === 'auth_revoked') { stopUnauthorized(); socket.close(); return; }
        onEvent(parsed as LiveServerEvent, isReconnect);
      } catch { /* ignore */ }
    };
    socket.onclose = (ev) => {
      if (ws === socket) ws = null;
      if (pingTimer) { clearInterval(pingTimer); pingTimer = null; }
      if (ev.code === 4401) { stopUnauthorized(); return; }
      if (!stopped) {
        const delay = Math.min(30_000, 1500 * Math.pow(2, reconnectAttempt)) + Math.floor(Math.random() * 600);
        reconnectAttempt = Math.min(reconnectAttempt + 1, 6);
        retryTimer = setTimeout(() => { retryTimer = null; connect(); }, delay);
      }
    };
    socket.onerror = () => {};
  };

  const onVis = () => { if (document.visibilityState === 'visible' && !stopped && (!ws || ws.readyState === WebSocket.CLOSED)) connect(); };
  document.addEventListener('visibilitychange', onVis);
  connect();
  return () => {
    stopped = true;
    document.removeEventListener('visibilitychange', onVis);
    clearTimers();
    if (ws) { try { ws.close(); } catch { /* ignore */ } ws = null; }
  };
}
