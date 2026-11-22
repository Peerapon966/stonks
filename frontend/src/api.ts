export type Currency = 'USD' | 'THB';

export interface FxInfo {
  rate: number;
  updated_at: string | null;
  source: string;
}

export interface TickerSearchResult {
  symbol: string;
  name: string;
  exchange: string;
  type: string;
}

export interface TickerQuant {
  ticker: string;
  price: number;
  prev_close: number;
  change_1d_usd: number;
  change_1d_pct: number;
  change_5d_pct?: number | null;
  change_1m_pct?: number | null;
  high_52w?: number | null;
  low_52w?: number | null;
  pct_from_52w_high?: number | null;
  sma_50?: number | null;
  sma_200?: number | null;
  rsi_14?: number | null;
  rel_volume?: number | null;
  next_earnings_date?: string | null;
  days_until_earnings?: number | null;
  forward_pe?: number | null;
  target_mean_price?: number | null;
  target_low_price?: number | null;
  target_high_price?: number | null;
  recommendation_key?: string | null;
}

export interface HoldingItem {
  id: number;
  ticker: string;
  shares: number;
  avg_cost_usd: number;
  net_cost_usd: number;
  notes: string;
  updated_at: string;
  current_price_usd: number;
  day_change_usd: number;
  day_change_pct: number;
  market_value_usd: number;
  unrealized_pnl_usd: number;
  unrealized_pnl_pct: number;
  weight_pct: number;
  quant?: TickerQuant;
}

export interface PortfolioSummary {
  total_market_value_usd: number;
  total_market_value_thb: number;
  total_net_cost_usd: number;
  total_net_cost_thb: number;
  total_unrealized_pnl_usd: number;
  total_unrealized_pnl_thb: number;
  total_unrealized_pnl_pct: number;
  total_day_change_usd: number;
  total_day_change_thb: number;
  total_day_change_pct: number;
  holding_count: number;
}

export interface TransactionRecord {
  id: number;
  ticker: string;
  side: 'BUY' | 'SELL';
  shares: number;
  price_usd: number;
  resulting_shares: number;
  resulting_avg_cost_usd: number;
  created_at: string;
}

export interface TransactionPreview {
  ticker: string;
  side: 'BUY' | 'SELL';
  transaction_shares: number;
  transaction_price_usd: number;
  old_shares: number;
  old_avg_cost_usd: number;
  old_net_cost_usd: number;
  new_shares: number;
  new_avg_cost_usd: number;
  new_net_cost_usd: number;
}

export interface NewsReference {
  title: string;
  source: string;
  url: string;
}

export interface TickerNewsSummary {
  ticker: string;
  sentiment: 'BULLISH' | 'BEARISH' | 'NEUTRAL' | 'MIXED' | string;
  summary_bullets: string[];
  key_takeaway?: string;
  references: NewsReference[];
  updated_at?: string | null;
}

export interface NewsFeedResponse {
  updated_at: string | null;
  model_used: string;
  items: TickerNewsSummary[];
}

export interface ChatMessage {
  id: number;
  session_id: number;
  role: 'user' | 'assistant';
  channel: 'web' | 'line';
  content: string;
  created_at: string;
}

export interface DailySession {
  id: number;
  trading_date: string;
  created_at: string;
  usd_thb_rate_at_gen: number;
  macro_snapshot: Record<string, { label: string; price: number; change_1d_pct: number }>;
  portfolio_snapshot: HoldingItem[];
  ticker_summaries: TickerNewsSummary[];
  overall_advice_markdown: string;
  model_used: string;
  chat_ready?: boolean;
  messages: ChatMessage[];
}

export interface SessionListItem {
  id: number;
  trading_date: string;
  created_at: string;
  model_used: string;
  overall_advice_preview: string;
  message_count: number;
}

export interface SearchResultItem {
  session_id: number;
  trading_date: string;
  created_at: string;
  model_used: string;
  advice_snippet: string;
  matching_messages: ChatMessage[];
}

export interface MarketScheduleConfig {
  enabled: boolean;
  offset_minutes: number;
}

export interface MarketSchedulerStatus {
  id: string;
  name: string;
  market_timezone: string;
  open_time_local: string;
  enabled: boolean;
  offset_minutes: number;
  wraps_previous_day: boolean;
  day_of_week: string;
  trigger_market_time: string;
  next_market_open_iso: string | null;
  next_market_open_localized: string | null;
  next_run_iso: string | null;
  next_run_localized: string | null;
  next_run_market_tz: string | null;
}

export interface SchedulerStatus {
  enabled: boolean;
  minutes_before_open: number;
  user_timezone: string;
  ny_cron_time: string;
  next_run_ny: string | null;
  next_run_localized: string | null;
  next_run_iso: string | null;
  markets?: MarketSchedulerStatus[];
}

export interface SupportedEventItem {
  id: string;
  label: string;
  description: string;
}

export interface PluginConfigField {
  key: keyof AppSettings | string;
  label: string;
  type: 'text' | 'password' | 'url';
  placeholder?: string;
}

export interface RegisteredChannelItem {
  id: string;
  label: string;
  description?: string;
  configured: boolean;
  server_ready?: boolean;
  enabled_setting_key?: keyof AppSettings | string;
  commands_hint?: string[];
  supports_account_link_code?: boolean;
  link_command_prefix?: string;
  fields?: PluginConfigField[];
}

export interface AuthSessionItem {
  id: number;
  device_name: string;
  ip_address: string;
  created_at: string;
  last_seen_at: string;
  expires_at: string;
  is_current?: boolean;
}

export type InvestorLevel = 'beginner' | 'intermediate' | 'pro';

export interface AppSettings {
  ai_flagship_model: string;
  ai_news_model: string;
  enable_reasoning: boolean;
  investor_level: InvestorLevel;
  custom_advisor_prompt: string;
  line_user_id: string;
  line_enabled: boolean;
  display_currency: Currency;
  user_timezone: string;
  market_schedules: Record<string, MarketScheduleConfig>;
  event_notifications_enabled: boolean;
  event_channels: string[];
  subscribed_events: string[];
  ai_server_ready?: boolean;
  line_link_code?: string;
  line_link_code_expires_at?: string;
}

export interface OpenRouterModel {
  id: string;
  name: string;
  context_length: number;
  prompt_price_per_m: number;
  completion_price_per_m: number;
  supports_reasoning: boolean;
  is_priority: boolean;
}

const TOKEN_STORAGE_KEY = 'stonk_auth_token';

export function setStoredAuthToken(token: string | null) {
  if (token) {
    localStorage.setItem(TOKEN_STORAGE_KEY, token);
  } else {
    localStorage.removeItem(TOKEN_STORAGE_KEY);
  }
}

export function getStoredAuthToken(): string | null {
  return localStorage.getItem(TOKEN_STORAGE_KEY);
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

  if (res.status === 401 && !url.includes('/api/auth/login') && !url.includes('/api/auth/status')) {
    setStoredAuthToken(null);
    window.dispatchEvent(new CustomEvent('stonk:unauthorized'));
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
    throw new Error(errMsg);
  }
  return res.json();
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
    const res = await requestJson<{ ok: boolean; revoked_count: number }>('/api/auth/logout-all', {
      method: 'POST',
    });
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

  // Portfolio & Ticker Search
  getPortfolio: (forceRefresh = false) =>
    requestJson<{
      fx: FxInfo;
      summary: PortfolioSummary;
      holdings: HoldingItem[];
      recent_transactions: TransactionRecord[];
    }>(`/api/portfolio?force_refresh=${forceRefresh}`),

  getFxRate: (forceRefresh = false) =>
    requestJson<FxInfo>(`/api/portfolio/fx?force_refresh=${forceRefresh}`),

  searchTickers: (q: string) =>
    requestJson<{ query: string; results: TickerSearchResult[] }>(
      `/api/portfolio/tickers/search?q=${encodeURIComponent(q)}`
    ),

  previewTransaction: (payload: {
    ticker: string;
    side: 'BUY' | 'SELL';
    shares: number;
    price_usd: number;
  }) =>
    requestJson<TransactionPreview>('/api/portfolio/transactions/preview', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  submitTransaction: (payload: {
    ticker: string;
    side: 'BUY' | 'SELL';
    shares: number;
    price_usd: number;
    notes?: string;
  }) =>
    requestJson<{
      transaction_result: TransactionPreview;
      portfolio: { fx: FxInfo; summary: PortfolioSummary; holdings: HoldingItem[] };
      recent_transactions: TransactionRecord[];
    }>('/api/portfolio/transactions', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  overrideHolding: (
    ticker: string,
    payload: {
      shares: number;
      avg_cost_usd?: number;
      net_cost_usd?: number;
      notes?: string;
    }
  ) =>
    requestJson<{
      holding: HoldingItem;
      portfolio: { fx: FxInfo; summary: PortfolioSummary; holdings: HoldingItem[] };
    }>(`/api/portfolio/holdings/${encodeURIComponent(ticker)}`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    }),

  deleteHolding: (ticker: string) =>
    requestJson<{
      deleted: boolean;
      portfolio: { fx: FxInfo; summary: PortfolioSummary; holdings: HoldingItem[] };
    }>(`/api/portfolio/holdings/${encodeURIComponent(ticker)}`, {
      method: 'DELETE',
    }),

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
    }>(
      `/api/briefing/run?send_notification=${sendNotification}&refresh_news=${refreshNews}`,
      {
        method: 'POST',
      }
    ),

  // Web Chat
  sendChatMessage: (
    message: string,
    sessionId?: number,
    signal?: AbortSignal,
    requestId?: string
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

  deleteChatTurn: (sessionId: number, messageId: number) =>
    requestJson<{
      deleted_count: number;
      session: DailySession;
    }>(`/api/chat/sessions/${sessionId}/messages/${messageId}`, {
      method: 'DELETE',
    }),

  // Settings, Models, LINE Plugin & Link Code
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

  getOpenRouterModels: (forceRefresh = false) =>
    requestJson<{ count: number; models: OpenRouterModel[] }>(
      `/api/settings/models?force_refresh=${forceRefresh}`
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

  testLineNotification: () =>
    requestJson<{ ok: boolean; error?: string }>('/api/settings/line/test', {
      method: 'POST',
    }),

  generateLineLinkCode: () =>
    requestJson<{ code: string; expires_at: string }>('/api/settings/line/link-code', {
      method: 'POST',
    }),
};

export function formatMoney(amountUsd: number, currency: Currency, fxRate: number): string {
  const val = currency === 'THB' ? amountUsd * fxRate : amountUsd;
  const symbol = currency === 'THB' ? '฿' : '$';
  return `${symbol}${val.toLocaleString(undefined, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
}

export function formatTimeInTz(
  isoString: string | null | undefined,
  timeZone: string = 'UTC'
): string {
  if (!isoString) return '';
  try {
    return new Intl.DateTimeFormat('en-GB', {
      hour: '2-digit',
      minute: '2-digit',
      hour12: false,
      timeZone: timeZone || 'UTC',
    }).format(new Date(isoString));
  } catch {
    return new Date(isoString).toISOString().slice(11, 16);
  }
}

export function formatDateTimeInTz(
  isoString: string | null | undefined,
  timeZone: string = 'UTC'
): string {
  if (!isoString) return '';
  const tz = timeZone || 'UTC';
  try {
    const formatted = new Intl.DateTimeFormat('en-CA', {
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
      hour12: false,
      timeZone: tz,
    }).format(new Date(isoString));
    return `${formatted} (${tz})`;
  } catch {
    return `${new Date(isoString).toISOString().slice(0, 16).replace('T', ' ')} (UTC)`;
  }
}

export function isSessionChatReady(session: DailySession | null | undefined): boolean {
  if (!session) return false;
  if (typeof session.chat_ready === 'boolean') return session.chat_ready;
  const advice = (session.overall_advice_markdown || '').trim();
  const model = (session.model_used || '').trim().toLowerCase();
  if (!advice || !model) return false;
  if (model.includes('no api key') || model.includes('quantitative-fallback') || model.endsWith('(error)')) {
    return false;
  }
  return true;
}
