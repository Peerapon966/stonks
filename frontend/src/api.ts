import {
  AppSettings,
  AuthSessionItem,
  CfoChatMessage,
  ChatMessage,
  DailySession,
  EquitySnapshotPoint,
  FxInfo,
  HoldingItem,
  LedgerEventType,
  LiveServerEvent,
  ManualWealthBucketId,
  MoneyPlanDashboard,
  MoneyPlanDigest,
  MoneyPlanProfile,
  NetWorthSnapshot,
  NewsFeedResponse,
  OpenRouterModel,
  PortfolioSummary,
  RegisteredChannelItem,
  SchedulerStatus,
  ScoutFocus,
  SearchResultItem,
  SessionListItem,
  StrategyTag,
  SupportedEventItem,
  TaxWhatIfResult,
  TickerSearchResult,
  TransactionPreview,
  TransactionRecord,
  WatchlistItem,
  WealthAccount,
  WealthAssetType,
  WealthTransaction,
  WealthTxEventType,
} from './types';

export * from './types';
export * from './utils/format';

const TOKEN_STORAGE_KEY = 'stonks_auth_token';

// Session auth relies on HttpOnly cookies (credentials: 'include'); never persist bearer tokens in localStorage.
export function setStoredAuthToken(_token: string | null) {
  try {
    localStorage.removeItem(TOKEN_STORAGE_KEY);
  } catch {
    // ignore storage errors
  }
}

export function getStoredAuthToken(): string | null {
  return null;
}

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
  const token = getStoredAuthToken();
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...((options?.headers as Record<string, string>) || {}),
  };
  if (token && !headers['Authorization']) {
    headers['Authorization'] = `Bearer ${token}`;
  }

  const res = await fetch(url, {
    credentials: 'include',
    ...options,
    headers,
  });

  if (
    res.status === 401 &&
    !url.includes('/api/auth/login') &&
    !url.includes('/api/auth/status')
  ) {
    setStoredAuthToken(null);
    window.dispatchEvent(new CustomEvent('stonks:unauthorized'));
  }

  if (!res.ok) {
    let errMsg = `HTTP ${res.status}`;
    let fieldErrors: Record<string, string> | null = null;
    try {
      const errBody = await res.json();
      if (errBody?.detail && typeof errBody.detail === 'object') {
        errMsg = errBody.detail.message || errMsg;
        if (errBody.detail.field_errors && typeof errBody.detail.field_errors === 'object') {
          fieldErrors = errBody.detail.field_errors;
        }
      } else {
        errMsg = errBody.detail || errBody.error || errMsg;
      }
    } catch {
      // ignore
    }
    if (fieldErrors) {
      throw new ApiValidationError(errMsg, fieldErrors);
    }
    throw new ApiHttpError(errMsg, res.status);
  }
  return res.json();
}

export interface PortfolioPayloadResponse {
  fx: FxInfo;
  summary: PortfolioSummary;
  holdings: HoldingItem[];
  watchlist?: WatchlistItem[];
  equity_history?: EquitySnapshotPoint[];
  recent_transactions?: TransactionRecord[];
}

export interface LedgerTransactionInput {
  side: Exclude<LedgerEventType, 'INIT'>;
  ticker?: string;
  shares?: number;
  price_usd?: number;
  amount_usd?: number;
  fee_usd?: number;
  strategy_tag?: StrategyTag;
  notes?: string;
}

export const api = {
  // Auth & Device Session Management
  getAuthStatus: () =>
    requestJson<{
      auth_enabled: boolean;
      authenticated: boolean;
      session: AuthSessionItem | null;
    }>('/api/auth/status'),

  login: async (password: string) => {
    const res = await requestJson<{
      ok: boolean;
      auth_enabled: boolean;
      authenticated: boolean;
      token?: string;
      session?: AuthSessionItem;
    }>('/api/auth/login', {
      method: 'POST',
      body: JSON.stringify({ password }),
    });
    if (res.token) setStoredAuthToken(res.token);
    return res;
  },

  exchangeLineTicket: async (ticket: string) => {
    const res = await requestJson<{
      ok: boolean;
      authenticated: boolean;
      token?: string;
      session?: AuthSessionItem;
    }>('/api/auth/line-ticket', {
      method: 'POST',
      body: JSON.stringify({ ticket }),
    });
    if (res.token) setStoredAuthToken(res.token);
    return res;
  },

  logout: async () => {
    const res = await requestJson<{ ok: boolean }>('/api/auth/logout', {
      method: 'POST',
    });
    setStoredAuthToken(null);
    return res;
  },

  logoutAllDevices: async () => {
    const res = await requestJson<{ ok: boolean; revoked_count: number }>(
      '/api/auth/logout-all',
      { method: 'POST' }
    );
    setStoredAuthToken(null);
    return res;
  },

  getAuthSessions: () =>
    requestJson<{ auth_enabled: boolean; sessions: AuthSessionItem[] }>('/api/auth/sessions'),

  revokeAuthSession: (sessionId: number) =>
    requestJson<{ revoked: boolean; sessions: AuthSessionItem[] }>(
      `/api/auth/sessions/${sessionId}`,
      { method: 'DELETE' }
    ),

  // Portfolio, Cash & Asset Ledger
  getPortfolio: (forceRefresh = false) =>
    requestJson<PortfolioPayloadResponse & { recent_transactions: TransactionRecord[] }>(
      `/api/portfolio?force_refresh=${forceRefresh}`
    ),

  searchTickers: (q: string) =>
    requestJson<{ query: string; results: TickerSearchResult[] }>(
      `/api/portfolio/tickers/search?q=${encodeURIComponent(q)}`
    ),

  previewTransaction: (payload: LedgerTransactionInput) =>
    requestJson<TransactionPreview>('/api/portfolio/transactions/preview', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  submitTransaction: (payload: LedgerTransactionInput) =>
    requestJson<{
      transaction_result: TransactionPreview;
      portfolio: PortfolioPayloadResponse;
      recent_transactions: TransactionRecord[];
    }>('/api/portfolio/transactions', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  undoLastTransaction: () =>
    requestJson<{
      undone_result: {
        undone_transaction: TransactionRecord;
        restored_cash_usd: number;
        is_cash_negative: boolean;
      };
      portfolio: PortfolioPayloadResponse;
      recent_transactions: TransactionRecord[];
    }>('/api/portfolio/transactions/last', {
      method: 'DELETE',
    }),

  overrideHolding: (
    ticker: string,
    payload: {
      shares: number;
      avg_cost_usd?: number;
      net_cost_usd?: number;
      strategy_tag?: StrategyTag;
      notes?: string;
    }
  ) =>
    requestJson<{
      holding: HoldingItem;
      portfolio: PortfolioPayloadResponse;
    }>(`/api/portfolio/holdings/${encodeURIComponent(ticker)}`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    }),

  deleteHolding: (ticker: string) =>
    requestJson<{
      deleted: boolean;
      portfolio: PortfolioPayloadResponse;
    }>(`/api/portfolio/holdings/${encodeURIComponent(ticker)}`, {
      method: 'DELETE',
    }),

  // Watchlist ("Radar")
  getWatchlist: () => requestJson<{ items: WatchlistItem[] }>('/api/portfolio/watchlist'),

  addWatchlistItem: (ticker: string, notes = '') =>
    requestJson<{ item: WatchlistItem; items: WatchlistItem[] }>('/api/portfolio/watchlist', {
      method: 'POST',
      body: JSON.stringify({ ticker, notes }),
    }),

  deleteWatchlistItem: (ticker: string) =>
    requestJson<{ deleted: boolean; items: WatchlistItem[] }>(
      `/api/portfolio/watchlist/${encodeURIComponent(ticker)}`,
      { method: 'DELETE' }
    ),

  // Independent News Feed
  getNews: () => requestJson<NewsFeedResponse>('/api/news'),

  refreshNews: () =>
    requestJson<NewsFeedResponse>('/api/news/refresh', {
      method: 'POST',
    }),

  // Briefing & 7-Day Web Sessions
  getLatestBriefing: () =>
    requestJson<{
      latest_session: DailySession | null;
      recent_sessions: SessionListItem[];
      current_trading_date?: string;
      scheduler: SchedulerStatus;
    }>('/api/briefing/latest'),

  getSessionById: (sessionId: number) =>
    requestJson<{ session: DailySession }>(`/api/briefing/sessions/${sessionId}`),

  searchBriefingAndChats: (q: string) =>
    requestJson<{ query: string; results: SearchResultItem[] }>(
      `/api/briefing/search?q=${encodeURIComponent(q)}`
    ),

  runBriefingNow: (sendNotification = true, refreshNews = false) =>
    requestJson<{
      session: DailySession;
      news?: NewsFeedResponse;
      notifications: Record<string, unknown>;
      recent_sessions: SessionListItem[];
      current_trading_date?: string;
      scheduler: SchedulerStatus;
    }>(`/api/briefing/run?send_notification=${sendNotification}&refresh_news=${refreshNews}`, {
      method: 'POST',
    }),

  // Web Chat
  sendChatMessage: (
    message: string,
    sessionId?: number,
    signal?: AbortSignal,
    requestId?: string,
    images?: string[]
  ) =>
    requestJson<{
      session_id: number;
      user_message: ChatMessage;
      assistant_message: ChatMessage;
      session: DailySession;
    }>('/api/chat', {
      method: 'POST',
      body: JSON.stringify({
        message,
        images: images && images.length > 0 ? images : undefined,
        session_id: sessionId,
        request_id: requestId,
      }),
      signal,
    }),

  cancelChatMessage: (requestId: string) =>
    requestJson<{ ok: boolean; cancelled: boolean }>('/api/chat/cancel', {
      method: 'POST',
      body: JSON.stringify({ request_id: requestId }),
    }),

  scoutOpportunities: (
    sessionId?: number,
    signal?: AbortSignal,
    requestId?: string,
    focus: ScoutFocus = 'all'
  ) =>
    requestJson<{
      session_id: number;
      user_message: ChatMessage;
      assistant_message: ChatMessage;
      watchlist_count: number;
      scanned_count: number;
      session: DailySession;
    }>('/api/chat/scout', {
      method: 'POST',
      body: JSON.stringify({
        session_id: sessionId,
        request_id: requestId,
        focus,
      }),
      signal,
    }),

  deleteChatTurn: (sessionId: number, messageId: number) =>
    requestJson<{
      deleted_count: number;
      session: DailySession;
    }>(`/api/chat/sessions/${sessionId}/messages/${messageId}`, {
      method: 'DELETE',
    }),

  // Settings, Models & Notification Plugins
  getSettings: () =>
    requestJson<{
      settings: AppSettings;
      scheduler: SchedulerStatus;
      supported_events?: SupportedEventItem[];
      registered_channels?: RegisteredChannelItem[];
      core_system_prompt?: string;
    }>('/api/settings'),

  updateSettings: (payload: Partial<AppSettings>) =>
    requestJson<{
      settings: AppSettings;
      scheduler: SchedulerStatus;
      supported_events?: SupportedEventItem[];
      registered_channels?: RegisteredChannelItem[];
      core_system_prompt?: string;
    }>('/api/settings', {
      method: 'PUT',
      body: JSON.stringify(payload),
    }),

  getOpenRouterModels: (
    forceRefresh = false,
    provider?: string,
    baseUrl?: string
  ) => {
    const params = new URLSearchParams({ force_refresh: String(forceRefresh) });
    if (provider) params.set('provider', provider);
    if (baseUrl) params.set('base_url', baseUrl);
    return requestJson<{ provider?: string; count: number; models: OpenRouterModel[] }>(
      `/api/settings/models?${params.toString()}`
    );
  },

  testAiProvider: (payload: {
    ai_provider: string;
    ai_custom_base_url?: string;
    ai_custom_api_key?: string;
    ai_flagship_model?: string;
  }) =>
    requestJson<{ ok: boolean; message?: string; error?: string; field?: string }>(
      '/api/settings/test-ai',
      {
        method: 'POST',
        body: JSON.stringify(payload),
      }
    ),

  testPluginNotification: (pluginId: string) =>
    requestJson<{ ok: boolean; error?: string }>(
      `/api/settings/plugins/${encodeURIComponent(pluginId)}/test`,
      { method: 'POST' }
    ),

  generatePluginLinkCode: (pluginId: string) =>
    requestJson<{ code: string; expires_at: string }>(
      `/api/settings/plugins/${encodeURIComponent(pluginId)}/link-code`,
      { method: 'POST' }
    ),

  // Money Plan & Personal CFO
  getMoneyPlan: (forceRefresh = false) =>
    requestJson<MoneyPlanDashboard>(`/api/money-plan?force_refresh=${forceRefresh}`),

  updateMoneyPlanProfile: (payload: Partial<MoneyPlanProfile>) =>
    requestJson<MoneyPlanDashboard>('/api/money-plan/profile', {
      method: 'PUT',
      body: JSON.stringify(payload),
    }),

  createWealthAccount: (payload: {
    bucket: ManualWealthBucketId;
    asset_type?: WealthAssetType;
    name: string;
    currency: 'THB' | 'USD';
    balance: number;
    is_liquid?: boolean;
    notes?: string;
    initial_event_type?: 'INIT' | 'BUY';
    tx_date?: string;
  }) =>
    requestJson<{ account: WealthAccount; money_plan: MoneyPlanDashboard }>(
      '/api/money-plan/accounts',
      {
        method: 'POST',
        body: JSON.stringify(payload),
      }
    ),

  updateWealthAccount: (
    accountId: number,
    payload: Partial<{
      bucket: ManualWealthBucketId;
      asset_type: WealthAssetType;
      name: string;
      currency: 'THB' | 'USD';
      balance: number;
      is_liquid: boolean;
      notes: string;
    }>
  ) =>
    requestJson<{ account: WealthAccount; money_plan: MoneyPlanDashboard }>(
      `/api/money-plan/accounts/${accountId}`,
      {
        method: 'PUT',
        body: JSON.stringify(payload),
      }
    ),

  deleteWealthAccount: (accountId: number) =>
    requestJson<{ deleted: boolean; money_plan: MoneyPlanDashboard }>(
      `/api/money-plan/accounts/${accountId}`,
      { method: 'DELETE' }
    ),

  createWealthTransaction: (payload: {
    account_id: number;
    event_type: Exclude<WealthTxEventType, 'INIT'>;
    amount: number;
    remaining_balance?: number;
    tx_date?: string;
    notes?: string;
  }) =>
    requestJson<{ transaction: WealthTransaction; money_plan: MoneyPlanDashboard }>(
      '/api/money-plan/transactions',
      {
        method: 'POST',
        body: JSON.stringify(payload),
      }
    ),

  undoLastWealthTransaction: () =>
    requestJson<{ undone_transaction: WealthTransaction; money_plan: MoneyPlanDashboard }>(
      '/api/money-plan/transactions/last',
      { method: 'DELETE' }
    ),

  submitMonthlyCheckIn: (payload: {
    accounts: Array<{ account_id: number; balance: number; notes?: string }>;
    snapshot_date?: string;
  }) =>
    requestJson<{ snapshot: NetWorthSnapshot; money_plan: MoneyPlanDashboard }>(
      '/api/money-plan/checkin',
      {
        method: 'POST',
        body: JSON.stringify(payload),
      }
    ),

  simulateTaxWhatIf: (payload: {
    candidate_pvd_employee_pct: number;
    candidate_pvd_employer_pct?: number;
    candidate_annual_rmf_thb?: number;
    candidate_annual_thai_esg_thb?: number;
    redirect_return_pct?: number;
    pvd_return_pct?: number;
  }) =>
    requestJson<TaxWhatIfResult>('/api/money-plan/tax-whatif', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  runCfoReview: (sendLine = false) =>
    requestJson<{
      digest: MoneyPlanDigest;
      line_notification: { ok: boolean; skipped?: boolean; error?: string };
      money_plan: MoneyPlanDashboard;
    }>(`/api/money-plan/cfo-review?send_line=${sendLine}`, {
      method: 'POST',
    }),

  getCfoChat: (limit = 60) =>
    requestJson<{ messages: CfoChatMessage[] }>(`/api/money-plan/chat?limit=${limit}`),

  sendCfoChat: (message: string, images?: string[]) =>
    requestJson<{
      user_message: CfoChatMessage;
      assistant_message: CfoChatMessage;
      messages: CfoChatMessage[];
    }>('/api/money-plan/chat', {
      method: 'POST',
      body: JSON.stringify({
        message,
        images: images && images.length > 0 ? images : undefined,
      }),
    }),

  clearCfoChat: () =>
    requestJson<{ deleted: number; messages: CfoChatMessage[] }>('/api/money-plan/chat', {
      method: 'DELETE',
    }),
};

export function connectLiveEvents(
  onEvent: (evt: LiveServerEvent, isReconnect: boolean) => void
): () => void {
  let stopped = false;
  let hasConnectedOnce = false;
  let reconnectAttempt = 0;
  let ws: WebSocket | null = null;
  let retryTimer: ReturnType<typeof setTimeout> | null = null;
  let pingTimer: ReturnType<typeof setInterval> | null = null;

  const clearTimers = () => {
    if (retryTimer) {
      clearTimeout(retryTimer);
      retryTimer = null;
    }
    if (pingTimer) {
      clearInterval(pingTimer);
      pingTimer = null;
    }
  };

  const connect = () => {
    if (stopped) return;
    clearTimers();

    const wsProto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    // Auth uses HttpOnly session cookie automatically on same-origin WS handshake (no ?token= leak in logs)
    const socket = new WebSocket(`${wsProto}//${window.location.host}/api/ws`);
    ws = socket;
    let isReconnectAttempt = hasConnectedOnce;

    socket.onopen = () => {
      isReconnectAttempt = hasConnectedOnce;
      hasConnectedOnce = true;
      reconnectAttempt = 0;
      if (pingTimer) clearInterval(pingTimer);
      pingTimer = setInterval(() => {
        if (socket.readyState === WebSocket.OPEN) {
          try {
            socket.send('ping');
          } catch {
            // ignore
          }
        }
      }, 25_000);
    };

    socket.onmessage = (ev) => {
      if (typeof ev.data !== 'string') return;
      try {
        const parsed = JSON.parse(ev.data) as { type?: string };
        if (!parsed || !parsed.type || parsed.type === 'ping' || parsed.type === 'pong') {
          return;
        }
        if (parsed.type === 'auth_revoked') {
          stopped = true;
          clearTimers();
          setStoredAuthToken(null);
          window.dispatchEvent(new CustomEvent('stonks:unauthorized'));
          socket.close();
          return;
        }
        onEvent(parsed as LiveServerEvent, isReconnectAttempt);
      } catch {
        // ignore malformed frame
      }
    };

    socket.onclose = (ev) => {
      if (ws === socket) {
        ws = null;
      }
      if (pingTimer) {
        clearInterval(pingTimer);
        pingTimer = null;
      }
      if (ev.code === 4401) {
        stopped = true;
        clearTimers();
        setStoredAuthToken(null);
        window.dispatchEvent(new CustomEvent('stonks:unauthorized'));
        return;
      }
      if (!stopped) {
        // Exponential backoff with jitter (1.5s -> 3s -> 6s -> 12s -> 24s -> max 30s)
        const baseMs = Math.min(30_000, 1500 * Math.pow(2, reconnectAttempt));
        const jitterMs = Math.floor(Math.random() * 600);
        reconnectAttempt = Math.min(reconnectAttempt + 1, 6);
        retryTimer = setTimeout(() => {
          retryTimer = null;
          connect();
        }, baseMs + jitterMs);
      }
    };

    socket.onerror = () => {
      // onclose handles reconnect
    };
  };

  const handleVisibilityChange = () => {
    if (
      document.visibilityState === 'visible' &&
      !stopped &&
      (!ws || ws.readyState === WebSocket.CLOSED)
    ) {
      connect();
    }
  };
  document.addEventListener('visibilitychange', handleVisibilityChange);

  connect();

  return () => {
    stopped = true;
    document.removeEventListener('visibilitychange', handleVisibilityChange);
    clearTimers();
    if (ws) {
      try {
        ws.close();
      } catch {
        // ignore
      }
      ws = null;
    }
  };
}
