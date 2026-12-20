export type Currency = 'USD' | 'THB';
export type StrategyTag = 'core' | 'satellite' | 'trade';
export type LedgerEventType = 'INIT' | 'BUY' | 'SELL' | 'DEPOSIT' | 'WITHDRAW' | 'DIVIDEND';
export type AppTabId = 'money_plan' | 'overview' | 'news' | 'settings';

export * from './moneyPlanTypes';

export const STRATEGY_TAG_META: Record<
  StrategyTag,
  {
    id: StrategyTag;
    label: string;
    shortLabel: string;
    horizon: string;
    badgeClass: string;
    activeClass: string;
    barClass: string;
    dotClass: string;
    textClass: string;
  }
> = {
  core: {
    id: 'core',
    label: 'Core',
    shortLabel: 'CORE',
    horizon: 'Long-Term',
    badgeClass: 'bg-sky-500/15 text-sky-300 border-sky-500/35',
    activeClass: 'bg-sky-500/20 text-sky-200 border-sky-400/70 shadow-sm',
    barClass: 'bg-sky-400',
    dotClass: 'bg-sky-400',
    textClass: 'text-sky-400/90',
  },
  satellite: {
    id: 'satellite',
    label: 'Satellite',
    shortLabel: 'SATELLITE',
    horizon: 'Medium-Term',
    badgeClass: 'bg-violet-500/15 text-violet-300 border-violet-500/35',
    activeClass: 'bg-violet-500/20 text-violet-200 border-violet-400/70 shadow-sm',
    barClass: 'bg-violet-400',
    dotClass: 'bg-violet-400',
    textClass: 'text-violet-400/90',
  },
  trade: {
    id: 'trade',
    label: 'Trade',
    shortLabel: 'TRADE',
    horizon: 'Short-Term',
    badgeClass: 'bg-amber-500/15 text-amber-300 border-amber-500/35',
    activeClass: 'bg-amber-500/20 text-amber-200 border-amber-400/70 shadow-sm',
    barClass: 'bg-amber-400',
    dotClass: 'bg-amber-400',
    textClass: 'text-amber-400/90',
  },
};

export const STRATEGY_TAG_LIST: StrategyTag[] = ['core', 'satellite', 'trade'];

export function isValidStrategyTag(val: string | null | undefined): val is StrategyTag {
  return val === 'core' || val === 'satellite' || val === 'trade';
}

export interface WatchlistItem {
  ticker: string;
  notes: string;
  created_at: string;
  current_price_usd?: number;
  day_change_pct?: number;
  rsi_14?: number | null;
  tv_exchange?: string | null;
}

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
  tv_exchange?: string | null;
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
  beta?: number | null;
  sector?: string | null;
  next_earnings_date?: string | null;
  days_until_earnings?: number | null;
  forward_pe?: number | null;
  target_mean_price?: number | null;
  target_low_price?: number | null;
  target_high_price?: number | null;
  recommendation_key?: number | string | null;
}

export interface HoldingItem {
  id: number;
  ticker: string;
  shares: number;
  avg_cost_usd: number;
  net_cost_usd: number;
  strategy_tag: StrategyTag | '';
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

export interface BucketAllocationEntry {
  count: number;
  market_value_usd: number;
  weight_pct: number;
  unrealized_pnl_usd?: number;
  realized_pnl_usd?: number;
  total_pnl_usd?: number;
}

export interface ClosedTradeStats {
  closed_count: number;
  win_count: number;
  loss_count: number;
  win_rate_pct: number | null;
  avg_win_usd: number;
  avg_loss_usd: number;
}

export interface PortfolioXray {
  held_tickers: string[];
  pillar_weights: Record<string, number>;
  oversized_positions: Array<[string, number, string]>;
  cap_weighted_index_syms: string[];
  cap_weighted_index_weight_pct: number;
  sp500_overlap_giants_held: string[];
  direct_tech_growth_weight_pct: number;
  lookthrough_tech_growth_pct: number;
  missing_pillars: string[];
  underweight_pillars: string[];
  cash_pct_of_capital: number;
}

export interface PortfolioSummary {
  total_market_value_usd: number;
  total_market_value_thb: number;
  total_net_cost_usd: number;
  total_net_cost_thb: number;
  total_unrealized_pnl_usd: number;
  total_unrealized_pnl_thb: number;
  total_unrealized_pnl_pct: number;
  realized_pnl_usd?: number;
  realized_pnl_thb?: number;
  dividends_usd?: number;
  dividends_thb?: number;
  all_time_pnl_usd?: number;
  all_time_pnl_thb?: number;
  all_time_return_pct?: number;
  net_contributed_capital_usd?: number;
  net_contributed_capital_thb?: number;
  total_day_change_usd: number;
  total_day_change_thb: number;
  total_day_change_pct: number;
  holding_count: number;
  bucket_allocation?: Record<StrategyTag, BucketAllocationEntry>;
  closed_trade_stats?: ClosedTradeStats;
  available_cash_usd?: number;
  available_cash_thb?: number;
  is_cash_negative?: boolean;
  cash_deficit_usd?: number;
  cash_deficit_thb?: number;
  total_capital_usd?: number;
  total_capital_thb?: number;
  cash_pct_of_capital?: number;
  can_undo_last_transaction?: boolean;
  xray?: PortfolioXray;
}

export interface EquitySnapshotPoint {
  trading_date: string;
  total_capital_usd: number;
  market_value_usd: number;
  cash_usd: number;
  net_contributed_usd: number;
  unrealized_pnl_usd: number;
  realized_pnl_usd: number;
  dividends_usd: number;
  all_time_pnl_usd: number;
  all_time_return_pct: number;
  voo_price_usd?: number | null;
}

export interface TransactionRecord {
  id: number;
  event_type?: LedgerEventType;
  ticker: string;
  side: LedgerEventType;
  shares: number;
  price_usd: number;
  amount_usd?: number;
  fee_usd?: number;
  cash_delta_usd?: number;
  resulting_cash_usd?: number;
  resulting_shares: number;
  resulting_avg_cost_usd: number;
  avg_cost_at_sale_usd?: number;
  realized_pnl_usd?: number;
  strategy_tag?: StrategyTag | '';
  notes?: string;
  created_at: string;
}

export interface TransactionPreview {
  event_type: LedgerEventType;
  side: LedgerEventType;
  ticker: string;
  transaction_shares: number;
  transaction_price_usd: number;
  amount_usd: number;
  fee_usd: number;
  cash_delta_usd: number;
  old_cash_usd: number;
  new_cash_usd: number;
  is_cash_negative: boolean;
  old_shares: number;
  old_avg_cost_usd: number;
  old_net_cost_usd: number;
  new_shares: number;
  new_avg_cost_usd: number;
  new_net_cost_usd: number;
  avg_cost_at_sale_usd: number;
  realized_pnl_usd: number;
  existing_strategy_tag?: string;
  strategy_tag?: string;
  is_new_holding?: boolean;
}

export interface TransactionModalPreset {
  mode: 'stock' | 'cash';
  side?: 'BUY' | 'SELL' | 'DEPOSIT' | 'WITHDRAW' | 'DIVIDEND';
  ticker?: string;
  amountUsd?: number;
  notes?: string;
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

export type ScoutFocus = 'all' | 'core' | 'etf' | 'trades';

export interface ChatMessage {
  id: number;
  session_id: number;
  role: 'user' | 'assistant';
  channel: 'web' | 'line';
  content: string;
  images?: string[];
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

export interface MoneyPlanDigestScheduleStatus {
  enabled: boolean;
  day_of_week: string;
  day_label: string;
  hour: number;
  minute: number;
  timezone: string;
  schedule_label: string;
  next_run_iso: string | null;
  next_run_localized: string | null;
  next_run_digest_tz: string | null;
}

export type UsMarketSessionState = 'open' | 'pre_market' | 'after_hours' | 'closed';

export interface UsMarketStatus {
  market: string;
  state: UsMarketSessionState;
  is_open: boolean;
  label: string;
  reason: string;
  holiday_name: string | null;
  ny_date: string;
  ny_time: string;
  closes_at_iso: string | null;
  next_open_iso: string | null;
}

export interface SchedulerStatus {
  enabled: boolean;
  minutes_before_open: number;
  user_timezone: string;
  ny_cron_time: string;
  next_run_ny: string | null;
  next_run_localized: string | null;
  next_run_iso: string | null;
  market_status?: UsMarketStatus;
  markets?: MarketSchedulerStatus[];
  money_plan_digest?: MoneyPlanDigestScheduleStatus;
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
export type AiProviderId = 'openrouter' | 'opencode' | 'custom';

export interface AiProviderKeyStatus {
  active: boolean;
  has_saved_override: boolean;
  has_server_key: boolean;
}

export interface AiProviderModelPair {
  flagship: string;
  news: string;
}

export interface AppSettings {
  ai_provider?: AiProviderId;
  ai_custom_base_url?: string;
  ai_custom_api_key?: string;
  clear_ai_custom_api_key?: boolean;
  ai_custom_api_key_set?: boolean;
  ai_provider_key_status?: Record<AiProviderId, AiProviderKeyStatus>;
  ai_provider_models?: Record<AiProviderId, AiProviderModelPair>;
  openrouter_server_ready?: boolean;
  opencode_server_ready?: boolean;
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
  money_plan_weekly_digest_enabled?: boolean;
  money_plan_weekly_day?: string;
  money_plan_weekly_hour?: number;
  money_plan_weekly_minute?: number;
  money_plan_timezone?: string;
}

export interface OpenRouterModel {
  id: string;
  name: string;
  context_length: number;
  prompt_price_per_m: number;
  completion_price_per_m: number;
  supports_reasoning: boolean;
  supports_vision?: boolean;
  is_priority: boolean;
}

export interface WebSessionChatState {
  session_id: number;
  active_request_id: string | null;
  active_mode?: 'chat' | 'scout' | string | null;
  queued_request_ids: string[];
  scouting_prep?: boolean;
  scouting_active?: boolean;
}

export interface LiveBriefingState {
  running: boolean;
  trading_date: string | null;
  refresh_news: boolean;
  source: string | null;
}

export type LiveServerEvent =
  | {
      type: 'snapshot';
      briefing: LiveBriefingState;
      news_refreshing: boolean;
      cfo_review_running?: boolean;
      web_chats: Record<string, WebSessionChatState>;
    }
  | ({ type: 'briefing_status' } & LiveBriefingState)
  | {
      type: 'briefing_completed';
      trading_date: string;
      source: string;
      refreshed_news: boolean;
      session_id: number | null;
    }
  | { type: 'news_status'; running: boolean }
  | { type: 'news_completed'; count?: number }
  | ({ type: 'chat_state' } & WebSessionChatState)
  | {
      type: 'chat_session_updated';
      session_id: number;
      reason: 'turn_committed' | 'turn_deleted' | string;
      completed_request_id: string | null;
      session: DailySession;
    }
  | {
      type: 'portfolio_updated';
      reason?: string;
      ticker?: string;
    }
  | {
      type: 'money_plan_updated';
      reason?: string;
      account_id?: number;
      snapshot_date?: string;
      digest_id?: number;
      digest_type?: string;
    }
  | {
      type: 'money_plan_digest_status';
      running: boolean;
      source?: string | null;
    }
  | {
      type: 'cfo_chat_updated';
      reason?: string;
      channel?: string;
      messages?: import('./moneyPlanTypes').CfoChatMessage[];
    }
  | {
      type: 'settings_updated';
      settings: AppSettings;
      scheduler: SchedulerStatus;
    }
  | {
      type: 'auth_sessions_changed';
      reason?: string;
      revoked_session_id?: number | null;
      revoked_all?: boolean;
    };
