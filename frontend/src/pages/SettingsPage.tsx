import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Bell,
  Bot,
  Briefcase,
  Calculator,
  Check,
  ChevronDown,
  Clock,
  Compass,
  Edit3,
  ExternalLink,
  Globe,
  KeyRound,
  Link2,
  Loader2,
  LogOut,
  Plus,
  RefreshCw,
  Save,
  Search,
  Send,
  ShieldAlert,
  ShieldCheck,
  Smartphone,
  Trash2,
  X,
} from 'lucide-react';
import {
  api,
  ApiValidationError,
  AppSettings,
  AuthSessionItem,
  Currency,
  formatDateTimeInTz,
  formatMoney,
  formatTimeInTz,
  FxInfo,
  HoldingItem,
  InvestorLevel,
  isValidStrategyTag,
  MarketScheduleConfig,
  MarketSchedulerStatus,
  OpenRouterModel,
  PortfolioSummary,
  RegisteredChannelItem,
  SchedulerStatus,
  STRATEGY_TAG_LIST,
  STRATEGY_TAG_META,
  StrategyTag,
  SupportedEventItem,
  TickerSearchResult,
  TransactionRecord,
  WatchlistItem,
} from '../api';
import { LoadingSpinner } from '../components/LoadingSpinner';
import { PaginationBar } from '../components/PaginationBar';
import { StrategyQuickPicker } from '../components/StrategyQuickPicker';
import { TransactionForm } from '../components/TransactionForm';

const SETTINGS_HOLDINGS_PAGE_SIZE = 10;
const MODEL_ID_FORMAT_RE = /^[a-zA-Z0-9._-]+\/[a-zA-Z0-9._:@/-]+$/;
const LINE_USER_ID_RE = /^U[0-9a-fA-F]{32}$/;
const MAX_CUSTOM_PROMPT_LEN = 4000;

const FIELD_TO_SECTION: Record<string, SettingsSectionId> = {
  ai_flagship_model: 'ai',
  ai_news_model: 'ai',
  enable_reasoning: 'ai',
  investor_level: 'ai',
  custom_advisor_prompt: 'ai',
  line_enabled: 'channels',
  line_user_id: 'channels',
  user_timezone: 'general',
  market_schedules: 'general',
  event_notifications_enabled: 'security',
  event_channels: 'security',
  subscribed_events: 'security',
};

const COMMON_TIMEZONES = [
  { value: 'UTC', label: 'UTC (Default — Coordinated Universal Time)' },
  { value: 'Asia/Bangkok', label: 'Asia/Bangkok (ICT — UTC+7)' },
  { value: 'Asia/Singapore', label: 'Asia/Singapore (SGT — UTC+8)' },
  { value: 'Asia/Tokyo', label: 'Asia/Tokyo (JST — UTC+9)' },
  { value: 'America/New_York', label: 'America/New_York (US Eastern — ET)' },
  { value: 'America/Chicago', label: 'America/Chicago (US Central — CT)' },
  { value: 'America/Los_Angeles', label: 'America/Los_Angeles (US Pacific — PT)' },
  { value: 'Europe/London', label: 'Europe/London (GMT / BST)' },
  { value: 'Europe/Berlin', label: 'Europe/Berlin (CET / CEST)' },
  { value: 'Australia/Sydney', label: 'Australia/Sydney (AEST / AEDT)' },
];

const INVESTOR_LEVEL_OPTIONS: {
  id: InvestorLevel;
  label: string;
  hint: string;
}[] = [
  {
    id: 'beginner',
    label: 'Beginner',
    hint: 'Plain everyday language — no raw Wall Street jargon like RSI or SMA.',
  },
  {
    id: 'intermediate',
    label: 'Intermediate',
    hint: 'Balanced investing terms with quick plain-English explanations.',
  },
  {
    id: 'pro',
    label: 'Pro / Technical',
    hint: 'Full depth: RSI, SMAs, valuation multiples, macro yields & Bull/Bear analysis.',
  },
];

export type SettingsSectionId = 'portfolio' | 'ai' | 'channels' | 'general' | 'security';

interface SettingsNavItem {
  id: SettingsSectionId;
  label: string;
  shortLabel: string;
  description: string;
  icon: React.FC<{ className?: string }>;
}

const SETTINGS_NAV_ITEMS: SettingsNavItem[] = [
  {
    id: 'portfolio',
    label: 'Portfolio & Trades',
    shortLabel: 'Portfolio',
    description: 'Log BUY/SELL transactions and override holdings',
    icon: Briefcase,
  },
  {
    id: 'ai',
    label: 'AI Advisor Model',
    shortLabel: 'AI Model',
    description: 'Select frontier reasoning model & thinking preferences',
    icon: Bot,
  },
  {
    id: 'channels',
    label: 'Notification Plugins',
    shortLabel: 'Plugins',
    description: 'Link your personal messaging account for daily briefings',
    icon: Bell,
  },
  {
    id: 'general',
    label: 'Timezone & Schedule',
    shortLabel: 'Timezone',
    description: 'Localize timestamps to your timezone',
    icon: Clock,
  },
  {
    id: 'security',
    label: 'Security & Alerts',
    shortLabel: 'Security',
    description: 'Event notification subscriptions & active device sessions',
    icon: ShieldCheck,
  },
];

interface SettingsPageProps {
  activeSection: SettingsSectionId;
  onActiveSectionChange: (section: SettingsSectionId) => void;
  holdingsPage: number;
  onHoldingsPageChange: React.Dispatch<React.SetStateAction<number>>;
  holdingsSearch: string;
  onHoldingsSearchChange: (query: string) => void;
  currency: Currency;
  fx: FxInfo;
  summary?: PortfolioSummary | null;
  isLoadingPortfolio?: boolean;
  holdings: HoldingItem[];
  watchlist?: WatchlistItem[];
  authSessionsVersion?: number;
  recentTransactions: TransactionRecord[];
  settings: AppSettings;
  scheduler: SchedulerStatus | null;
  supportedEvents: SupportedEventItem[];
  registeredChannels: RegisteredChannelItem[];
  coreSystemPrompt: string;
  onDirtyChange: (isDirty: boolean) => void;
  onPortfolioChanged: () => Promise<void>;
  onSettingsChanged: (
    newSettings: AppSettings,
    newScheduler: SchedulerStatus,
    events?: SupportedEventItem[],
    channels?: RegisteredChannelItem[]
  ) => void;
  onLoggedOutAll: () => void;
}

export const SettingsPage: React.FC<SettingsPageProps> = ({
  activeSection,
  onActiveSectionChange,
  holdingsPage,
  onHoldingsPageChange,
  holdingsSearch,
  onHoldingsSearchChange,
  currency,
  fx,
  summary = null,
  isLoadingPortfolio = false,
  holdings,
  watchlist: watchlistProp,
  authSessionsVersion = 0,
  recentTransactions,
  settings,
  scheduler,
  supportedEvents,
  registeredChannels,
  coreSystemPrompt,
  onDirtyChange,
  onPortfolioChanged,
  onSettingsChanged,
  onLoggedOutAll,
}) => {
  const setActiveSection = onActiveSectionChange;
  const setHoldingsPage = onHoldingsPageChange;
  const handleHoldingsSearchChange = (value: string) => {
    onHoldingsSearchChange(value);
    setHoldingsPage(1);
  };
  const fxRate = fx.rate || 34.5;

  // Pending transaction input tracker
  const [hasPendingTxInput, setHasPendingTxInput] = useState(false);

  // Available Cash / Dry Powder state (instant save on Tab 1)
  const [cashInputUsd, setCashInputUsd] = useState<string>(() =>
    String(summary?.available_cash_usd ?? 0)
  );
  const [isSavingCash, setIsSavingCash] = useState(false);
  const [cashFeedback, setCashFeedback] = useState<{ ok: boolean; msg: string } | null>(null);

  useEffect(() => {
    if (summary?.available_cash_usd !== undefined) {
      setCashInputUsd(String(summary.available_cash_usd));
    }
  }, [summary?.available_cash_usd]);

  const handleSaveCash = async (e: React.FormEvent) => {
    e.preventDefault();
    const parsed = parseFloat(cashInputUsd);
    if (isNaN(parsed) || !isFinite(parsed) || parsed < 0 || parsed > 1_000_000_000) {
      setCashFeedback({ ok: false, msg: 'Enter a valid cash balance ($0 or greater).' });
      return;
    }
    setIsSavingCash(true);
    setCashFeedback(null);
    try {
      const res = await api.updateAvailableCash(parsed);
      setCashInputUsd(String(res.available_cash_usd));
      setCashFeedback({ ok: true, msg: 'Dry powder updated!' });
      setTimeout(() => setCashFeedback(null), 3500);
      await onPortfolioChanged();
    } catch (err: unknown) {
      setCashFeedback({
        ok: false,
        msg: err instanceof Error ? err.message : 'Failed to update cash balance.',
      });
    } finally {
      setIsSavingCash(false);
    }
  };

  // Watchlist ("Radar") state — searchable ticker autocomplete for Scout Ideas & Overview strip
  const [watchlist, setWatchlist] = useState<WatchlistItem[]>(() => watchlistProp || []);
  const [watchTickerInput, setWatchTickerInput] = useState('');
  const [watchNoteInput, setWatchNoteInput] = useState('');
  const [isSavingWatch, setIsSavingWatch] = useState(false);
  const [watchError, setWatchError] = useState<string | null>(null);
  const [watchSuggestions, setWatchSuggestions] = useState<TickerSearchResult[]>([]);
  const [showWatchSuggestions, setShowWatchSuggestions] = useState(false);
  const [isSearchingWatchTicker, setIsSearchingWatchTicker] = useState(false);
  const watchDropdownRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (watchlistProp) {
      setWatchlist(watchlistProp);
    }
  }, [watchlistProp]);

  useEffect(() => {
    let active = true;
    api
      .getWatchlist()
      .then((res) => {
        if (active) setWatchlist(res.items || []);
      })
      .catch(() => {
        // ignore
      });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    const handleClickOutside = (e: MouseEvent) => {
      if (
        watchDropdownRef.current &&
        !watchDropdownRef.current.contains(e.target as Node)
      ) {
        setShowWatchSuggestions(false);
      }
    };
    document.addEventListener('mousedown', handleClickOutside);
    return () => document.removeEventListener('mousedown', handleClickOutside);
  }, []);

  useEffect(() => {
    if (!showWatchSuggestions) return;
    const timer = setTimeout(async () => {
      setIsSearchingWatchTicker(true);
      try {
        const res = await api.searchTickers(watchTickerInput.trim());
        setWatchSuggestions(res.results || []);
      } catch {
        setWatchSuggestions([]);
      } finally {
        setIsSearchingWatchTicker(false);
      }
    }, 220);
    return () => clearTimeout(timer);
  }, [watchTickerInput, showWatchSuggestions]);

  const handleAddWatchlistItem = async (e: React.FormEvent) => {
    e.preventDefault();
    const sym = watchTickerInput.trim().toUpperCase();
    if (!sym) return;
    setIsSavingWatch(true);
    setWatchError(null);
    setShowWatchSuggestions(false);
    try {
      const res = await api.addWatchlistItem(sym, watchNoteInput.trim());
      setWatchlist(res.items || []);
      setWatchTickerInput('');
      setWatchNoteInput('');
      await onPortfolioChanged();
    } catch (err: unknown) {
      setWatchError(err instanceof Error ? err.message : 'Failed to add ticker to watchlist.');
    } finally {
      setIsSavingWatch(false);
    }
  };

  const handleRemoveWatchlistItem = async (ticker: string) => {
    setWatchError(null);
    try {
      const res = await api.deleteWatchlistItem(ticker);
      setWatchlist(res.items || []);
      await onPortfolioChanged();
    } catch (err: unknown) {
      setWatchError(err instanceof Error ? err.message : 'Failed to remove ticker.');
    }
  };

  // -------------------------------------------------------------------------
  // Direct Manual Override State
  // -------------------------------------------------------------------------
  const [editingTicker, setEditingTicker] = useState<string | null>(null);
  const [editShares, setEditShares] = useState('');
  const [editAvgCost, setEditAvgCost] = useState('');
  const [editNetCost, setEditNetCost] = useState('');
  const [editStrategyTag, setEditStrategyTag] = useState<StrategyTag | ''>('');
  const [editNotes, setEditNotes] = useState('');
  const [overrideError, setOverrideError] = useState<string | null>(null);
  const [isSavingOverride, setIsSavingOverride] = useState(false);
  const [holdingsTagFilter, setHoldingsTagFilter] = useState<'all' | StrategyTag>('all');

  const filteredSettingsHoldings = useMemo(() => {
    const q = holdingsSearch.trim().toLowerCase();
    const tokens = q ? q.split(/[\s,]+/).filter(Boolean) : [];
    return holdings.filter((h) => {
      if (holdingsTagFilter !== 'all' && h.strategy_tag !== holdingsTagFilter) {
        return false;
      }
      if (tokens.length === 0) return true;
      return tokens.some((tok) => h.ticker.toLowerCase().includes(tok));
    });
  }, [holdings, holdingsSearch, holdingsTagFilter]);

  useEffect(() => {
    const maxPage = Math.max(
      1,
      Math.ceil(filteredSettingsHoldings.length / SETTINGS_HOLDINGS_PAGE_SIZE)
    );
    setHoldingsPage((prev) => Math.min(prev, maxPage));
  }, [filteredSettingsHoldings.length, setHoldingsPage]);

  const paginatedSettingsHoldings = filteredSettingsHoldings.slice(
    (holdingsPage - 1) * SETTINGS_HOLDINGS_PAGE_SIZE,
    holdingsPage * SETTINGS_HOLDINGS_PAGE_SIZE
  );

  const startEditingHolding = (h: HoldingItem) => {
    setEditingTicker(h.ticker);
    setEditShares(String(h.shares));
    setEditAvgCost(String(h.avg_cost_usd));
    setEditNetCost(String(h.net_cost_usd));
    setEditStrategyTag(isValidStrategyTag(h.strategy_tag) ? h.strategy_tag : '');
    setEditNotes(h.notes || '');
    setOverrideError(null);
  };

  const handleEditSharesChange = (val: string) => {
    setEditShares(val);
    const s = parseFloat(val);
    const avg = parseFloat(editAvgCost);
    if (!isNaN(s) && s > 0 && !isNaN(avg) && avg >= 0) {
      setEditNetCost((s * avg).toFixed(4));
    }
  };

  const handleEditAvgChange = (val: string) => {
    setEditAvgCost(val);
    const s = parseFloat(editShares);
    const avg = parseFloat(val);
    if (!isNaN(s) && s > 0 && !isNaN(avg) && avg >= 0) {
      setEditNetCost((s * avg).toFixed(4));
    }
  };

  const handleEditNetChange = (val: string) => {
    setEditNetCost(val);
    const s = parseFloat(editShares);
    const net = parseFloat(val);
    if (!isNaN(s) && s > 0 && !isNaN(net) && net >= 0) {
      setEditAvgCost((net / s).toFixed(6));
    }
  };

  const saveDirectOverride = async (ticker: string) => {
    const s = parseFloat(editShares);
    const avg = parseFloat(editAvgCost);
    if (isNaN(s) || s < 0 || isNaN(avg) || avg < 0) return;
    if (s > 0 && !editStrategyTag) {
      setOverrideError('Please pick a Strategy Tag (Core, Satellite, or Trade) before saving.');
      return;
    }

    setIsSavingOverride(true);
    setOverrideError(null);
    try {
      await api.overrideHolding(ticker, {
        shares: s,
        avg_cost_usd: avg,
        strategy_tag: editStrategyTag || undefined,
        notes: editNotes,
      });
      setEditingTicker(null);
      await onPortfolioChanged();
    } catch (err: unknown) {
      setOverrideError(err instanceof Error ? err.message : 'Failed to update holding.');
      console.error('Failed to override holding:', err);
    } finally {
      setIsSavingOverride(false);
    }
  };

  const handleDeleteHolding = async (ticker: string) => {
    try {
      await api.deleteHolding(ticker);
      await onPortfolioChanged();
    } catch (err) {
      console.error('Failed to delete holding:', err);
    }
  };

  // -------------------------------------------------------------------------
  // App Settings, OpenRouter Models, LINE Link Code & Event Subscriptions
  // -------------------------------------------------------------------------
  const [formSettings, setFormSettings] = useState<AppSettings>(settings);
  const [models, setModels] = useState<OpenRouterModel[]>([]);
  const [loadingModels, setLoadingModels] = useState(false);
  const [modelSearch, setModelSearch] = useState('');
  const [activeModelTarget, setActiveModelTarget] = useState<'briefing' | 'news'>('briefing');
  const [isSavingSettings, setIsSavingSettings] = useState(false);
  const [settingsSavedMsg, setSettingsSavedMsg] = useState<string | null>(null);
  const [serverFieldErrors, setServerFieldErrors] = useState<Record<string, string>>({});
  const [testingPluginId, setTestingPluginId] = useState<string | null>(null);
  const [pluginTestResults, setPluginTestResults] = useState<
    Record<string, { ok: boolean; msg: string }>
  >({});
  const [pluginLinkCodes, setPluginLinkCodes] = useState<
    Record<string, { code: string; expires_at: string }>
  >({});
  const [generatingLinkPluginId, setGeneratingLinkPluginId] = useState<string | null>(null);

  // Active Device Sessions State
  const [authSessions, setAuthSessions] = useState<AuthSessionItem[]>([]);
  const [authEnabled, setAuthEnabled] = useState(false);
  const [loadingSessions, setLoadingSessions] = useState(false);
  const [revokingId, setRevokingId] = useState<number | null>(null);

  useEffect(() => {
    setFormSettings(settings);
    setServerFieldErrors({});
  }, [settings]);

  // Clear stale server-side validation errors whenever the user edits formSettings
  useEffect(() => {
    setServerFieldErrors({});
  }, [formSettings]);

  const loadDeviceSessions = useCallback(async () => {
    setLoadingSessions(true);
    try {
      const res = await api.getAuthSessions();
      setAuthEnabled(res.auth_enabled);
      setAuthSessions(res.sessions || []);
    } catch {
      // ignore
    } finally {
      setLoadingSessions(false);
    }
  }, []);

  useEffect(() => {
    if (activeSection === 'security') {
      loadDeviceSessions();
    }
  }, [activeSection, authSessionsVersion, loadDeviceSessions]);

  const hasUnsavedConfigChanges = useMemo(() => {
    const scalarKeys: (keyof AppSettings)[] = [
      'ai_flagship_model',
      'ai_news_model',
      'enable_reasoning',
      'investor_level',
      'custom_advisor_prompt',
      'line_user_id',
      'line_enabled',
      'user_timezone',
      'event_notifications_enabled',
    ];
    const scalarChanged = scalarKeys.some((k) => formSettings[k] !== settings[k]);
    const evChanged =
      JSON.stringify([...(formSettings.subscribed_events || [])].sort()) !==
      JSON.stringify([...(settings.subscribed_events || [])].sort());
    const chChanged =
      JSON.stringify([...(formSettings.event_channels || [])].sort()) !==
      JSON.stringify([...(settings.event_channels || [])].sort());
    const mktChanged =
      JSON.stringify(formSettings.market_schedules || {}) !==
      JSON.stringify(settings.market_schedules || {});
    return scalarChanged || evChanged || chChanged || mktChanged;
  }, [formSettings, settings]);

  const updateMarketSchedule = (
    marketId: string,
    patch: Partial<MarketScheduleConfig>
  ) => {
    const currentAll = formSettings.market_schedules || {
      US: { enabled: true, offset_minutes: 30 },
    };
    const currentMkt = currentAll[marketId] || { enabled: true, offset_minutes: 30 };
    const nextOffset =
      patch.offset_minutes !== undefined
        ? Math.min(1435, Math.max(0, Math.round(patch.offset_minutes / 5) * 5))
        : currentMkt.offset_minutes;
    setFormSettings({
      ...formSettings,
      market_schedules: {
        ...currentAll,
        [marketId]: {
          ...currentMkt,
          ...patch,
          offset_minutes: nextOffset,
        },
      },
    });
  };

  const isDirty = useMemo(() => {
    return hasUnsavedConfigChanges || editingTicker !== null || hasPendingTxInput;
  }, [hasUnsavedConfigChanges, editingTicker, hasPendingTxInput]);

  useEffect(() => {
    onDirtyChange(isDirty);
  }, [isDirty, onDirtyChange]);

  useEffect(() => {
    const handleBeforeUnload = (e: BeforeUnloadEvent) => {
      if (isDirty) {
        e.preventDefault();
        e.returnValue = '';
      }
    };
    window.addEventListener('beforeunload', handleBeforeUnload);
    return () => window.removeEventListener('beforeunload', handleBeforeUnload);
  }, [isDirty]);

  const loadModels = async (force = false) => {
    setLoadingModels(true);
    try {
      const res = await api.getOpenRouterModels(force);
      setModels(res.models || []);
    } catch (err) {
      console.error('Failed to load OpenRouter models:', err);
    } finally {
      setLoadingModels(false);
    }
  };

  useEffect(() => {
    loadModels(false);
  }, []);

  const filteredModels = useMemo(() => {
    const q = modelSearch.trim().toLowerCase();
    if (!q) return models.slice(0, 80);
    return models
      .filter((m) => m.id.toLowerCase().includes(q) || m.name.toLowerCase().includes(q))
      .slice(0, 80);
  }, [models, modelSearch]);

  const modelIdSet = useMemo(() => new Set(models.map((m) => m.id)), [models]);

  // Real-time frontend validation mirroring backend PUT /api/settings rules
  const clientValidationErrors = useMemo(() => {
    const errs: Record<string, string> = {};

    const flagship = (formSettings.ai_flagship_model || '').trim();
    if (!flagship) {
      errs.ai_flagship_model = 'Briefing & Chat model ID is required.';
    } else if (!MODEL_ID_FORMAT_RE.test(flagship)) {
      errs.ai_flagship_model =
        "Invalid model ID format (expected 'provider/model-name', e.g. 'anthropic/claude-opus-4.6').";
    } else if (modelIdSet.size > 0 && !modelIdSet.has(flagship)) {
      errs.ai_flagship_model = `Model '${flagship}' was not found in OpenRouter's live catalog.`;
    }

    const newsModel = (formSettings.ai_news_model || '').trim();
    if (newsModel) {
      if (!MODEL_ID_FORMAT_RE.test(newsModel)) {
        errs.ai_news_model =
          "Invalid model ID format (expected 'provider/model-name', or leave blank to reuse Briefing model).";
      } else if (modelIdSet.size > 0 && !modelIdSet.has(newsModel)) {
        errs.ai_news_model = `Model '${newsModel}' was not found in OpenRouter's live catalog.`;
      }
    }

    if ((formSettings.custom_advisor_prompt || '').length > MAX_CUSTOM_PROMPT_LEN) {
      errs.custom_advisor_prompt = `Additional instructions cannot exceed ${MAX_CUSTOM_PROMPT_LEN.toLocaleString()} characters.`;
    }

    const lineUid = (formSettings.line_user_id || '').trim();
    if (formSettings.line_enabled && !lineUid) {
      errs.line_user_id =
        'LINE User ID is required when LINE is enabled (use the 6-digit Link Code or disable LINE).';
    } else if (lineUid && !LINE_USER_ID_RE.test(lineUid)) {
      errs.line_user_id =
        "Invalid LINE User ID format (must start with 'U' followed by 32 hex characters).";
    }

    if (!(formSettings.user_timezone || '').trim()) {
      errs.user_timezone = 'Display timezone is required.';
    }

    return errs;
  }, [formSettings, modelIdSet]);

  const validationErrors = useMemo(
    () => ({ ...serverFieldErrors, ...clientValidationErrors }),
    [serverFieldErrors, clientValidationErrors]
  );

  const errorKeys = Object.keys(validationErrors);
  const hasValidationErrors = errorKeys.length > 0;

  const tabHasError = useMemo(() => {
    const map: Record<SettingsSectionId, boolean> = {
      portfolio: false,
      ai: false,
      channels: false,
      general: false,
      security: false,
    };
    for (const fieldKey of Object.keys(validationErrors)) {
      const sec = FIELD_TO_SECTION[fieldKey];
      if (sec) map[sec] = true;
    }
    return map;
  }, [validationErrors]);

  const focusFirstErrorTab = (errs: Record<string, string>) => {
    const firstKey = Object.keys(errs)[0];
    const targetTab = firstKey ? FIELD_TO_SECTION[firstKey] : undefined;
    if (targetTab && targetTab !== activeSection) {
      setActiveSection(targetTab);
    }
  };

  const handleSaveSettings = async (e?: React.FormEvent) => {
    if (e) e.preventDefault();
    if (Object.keys(clientValidationErrors).length > 0) {
      focusFirstErrorTab(clientValidationErrors);
      return;
    }
    setIsSavingSettings(true);
    setSettingsSavedMsg(null);
    setServerFieldErrors({});
    try {
      // Cash is managed independently via PUT /api/portfolio/cash on Tab 1
      const payloadToSave = { ...formSettings } as Record<string, unknown>;
      delete payloadToSave.available_cash_usd;
      const res = await api.updateSettings(payloadToSave as Partial<AppSettings>);
      onSettingsChanged(
        res.settings,
        res.scheduler,
        res.supported_events,
        res.registered_channels
      );
      setSettingsSavedMsg('Settings saved!');
      setTimeout(() => setSettingsSavedMsg(null), 4000);
    } catch (err: unknown) {
      if (err instanceof ApiValidationError) {
        setServerFieldErrors(err.fieldErrors);
        focusFirstErrorTab(err.fieldErrors);
      } else {
        setServerFieldErrors({
          _form: err instanceof Error ? err.message : 'Failed to save settings.',
        });
      }
      console.error('Failed to save settings:', err);
    } finally {
      setIsSavingSettings(false);
    }
  };

  const handleTestPlugin = async (pluginId: string) => {
    if (hasValidationErrors) {
      const pluginErr =
        validationErrors.line_user_id ||
        validationErrors.line_enabled ||
        Object.values(validationErrors)[0];
      setPluginTestResults((prev) => ({
        ...prev,
        [pluginId]: { ok: false, msg: pluginErr || 'Fix validation errors before testing.' },
      }));
      focusFirstErrorTab(validationErrors);
      return;
    }
    setTestingPluginId(pluginId);
    setPluginTestResults((prev) => {
      const next = { ...prev };
      delete next[pluginId];
      return next;
    });
    try {
      const payloadToSave = { ...formSettings } as Record<string, unknown>;
      delete payloadToSave.available_cash_usd;
      const saved = await api.updateSettings(payloadToSave as Partial<AppSettings>);
      onSettingsChanged(
        saved.settings,
        saved.scheduler,
        saved.supported_events,
        saved.registered_channels
      );
      const res = await api.testPluginNotification(pluginId);
      if (res.ok) {
        setPluginTestResults((prev) => ({
          ...prev,
          [pluginId]: { ok: true, msg: 'Test notification sent successfully!' },
        }));
      } else {
        setPluginTestResults((prev) => ({
          ...prev,
          [pluginId]: { ok: false, msg: res.error || 'Plugin push failed.' },
        }));
      }
    } catch (err: unknown) {
      if (err instanceof ApiValidationError) {
        setServerFieldErrors(err.fieldErrors);
      }
      setPluginTestResults((prev) => ({
        ...prev,
        [pluginId]: {
          ok: false,
          msg: err instanceof Error ? err.message : 'Failed to test plugin',
        },
      }));
    } finally {
      setTestingPluginId(null);
    }
  };

  const handleGeneratePluginLinkCode = async (pluginId: string) => {
    setGeneratingLinkPluginId(pluginId);
    try {
      const res = await api.generatePluginLinkCode(pluginId);
      setPluginLinkCodes((prev) => ({ ...prev, [pluginId]: res }));
    } catch (err) {
      console.error('Failed to generate link code:', err);
    } finally {
      setGeneratingLinkPluginId(null);
    }
  };

  const toggleEventSubscription = (eventId: string) => {
    const current = formSettings.subscribed_events || [];
    const next = current.includes(eventId)
      ? current.filter((x) => x !== eventId)
      : [...current, eventId];
    setFormSettings({ ...formSettings, subscribed_events: next });
  };

  const toggleEventChannel = (channelId: string) => {
    const current = formSettings.event_channels || [];
    const next = current.includes(channelId)
      ? current.filter((x) => x !== channelId)
      : [...current, channelId];
    setFormSettings({ ...formSettings, event_channels: next });
  };

  const handleRevokeSession = async (sessionId: number, isCurrent?: boolean) => {
    setRevokingId(sessionId);
    try {
      if (isCurrent) {
        await api.logout();
        onLoggedOutAll();
        return;
      }
      const res = await api.revokeAuthSession(sessionId);
      setAuthSessions(res.sessions || []);
    } catch (err) {
      console.error('Failed to revoke session:', err);
    } finally {
      setRevokingId(null);
    }
  };

  const handleLogoutAllDevices = async () => {
    try {
      await api.logoutAllDevices();
      onLoggedOutAll();
    } catch (err) {
      console.error('Failed to logout all devices:', err);
    }
  };

  const activeTz = formSettings.user_timezone || 'UTC';

  const pluginsToRender: RegisteredChannelItem[] = useMemo(() => {
    if (registeredChannels.length > 0 && registeredChannels[0].fields) {
      return registeredChannels;
    }
    return [
      {
        id: 'line',
        label: 'LINE Messaging API',
        description:
          'Push daily pre-market briefings, receive security/system alerts, and interact via Rich Menu or 2-way AI chat.',
        configured: Boolean(
          formSettings.line_enabled && formSettings.line_user_id.trim()
        ),
        server_ready: true,
        enabled_setting_key: 'line_enabled',
        commands_hint: ['!port', '!advice', '!trade', '!run'],
        supports_account_link_code: true,
        link_command_prefix: 'LINK',
        fields: [
          {
            key: 'line_user_id',
            label: 'Your LINE User ID (U...)',
            type: 'text',
            placeholder: 'Uxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx (or use 6-Digit Link Code)',
          },
        ],
      },
    ];
  }, [registeredChannels, formSettings]);

  const hasAnyChannelConfigured =
    pluginsToRender.some((c) => c.configured) ||
    Boolean(formSettings.line_enabled && formSettings.line_user_id.trim());

  return (
    <div className="mx-auto max-w-6xl px-3.5 py-5 sm:px-6 pb-16">
      <div className="grid grid-cols-1 gap-6 md:grid-cols-12">
        {/* =============================================================== */}
        {/* LEFT SIDEBAR MENU (GitHub-style Vertical Nav on Desktop,        */}
        {/* Horizontal Scrollable Pill Strip on Mobile)                     */}
        {/* =============================================================== */}
        <aside className="md:col-span-3">
          <div className="mb-2 hidden md:block px-2">
            <h1 className="text-sm font-bold uppercase tracking-wider text-slate-400">
              Settings
            </h1>
          </div>

          {/* Mobile Horizontal Tab Bar (< 768px) */}
          <nav className="flex gap-1.5 overflow-x-auto pb-2 md:hidden">
            {SETTINGS_NAV_ITEMS.map((item) => {
              const Icon = item.icon;
              const isActive = activeSection === item.id;
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => setActiveSection(item.id)}
                  className={`inline-flex shrink-0 items-center gap-1.5 rounded-xl border px-3 py-2 text-xs font-bold transition ${
                    isActive
                      ? 'border-emerald-500/50 bg-emerald-500 text-slate-950 shadow'
                      : 'border-slate-800 bg-slate-900/80 text-slate-300 hover:text-white'
                  }`}
                >
                  <Icon className="h-3.5 w-3.5" />
                  <span>{item.shortLabel}</span>
                  {tabHasError[item.id] && (
                    <span
                      className="h-2 w-2 rounded-full bg-rose-400 shrink-0"
                      title="Has validation error"
                    />
                  )}
                </button>
              );
            })}
          </nav>

          {/* Desktop Vertical Sidebar Menu (>= 768px) */}
          <nav className="hidden md:flex md:flex-col md:space-y-1">
            {SETTINGS_NAV_ITEMS.map((item) => {
              const Icon = item.icon;
              const isActive = activeSection === item.id;
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => setActiveSection(item.id)}
                  className={`group flex w-full items-center gap-3 rounded-xl border-l-4 px-3.5 py-2.5 text-left text-xs sm:text-sm font-semibold transition ${
                    isActive
                      ? 'border-emerald-400 bg-slate-800/90 text-white shadow-sm'
                      : 'border-transparent text-slate-400 hover:bg-slate-900/70 hover:text-slate-200'
                  }`}
                >
                  <Icon
                    className={`h-4 w-4 shrink-0 ${
                      isActive ? 'text-emerald-400' : 'text-slate-500 group-hover:text-slate-300'
                    }`}
                  />
                  <div className="min-w-0 flex-1 flex items-center justify-between gap-2">
                    <div className="truncate">{item.label}</div>
                    {tabHasError[item.id] && (
                      <span
                        className="h-2 w-2 rounded-full bg-rose-400 shrink-0"
                        title="Has validation error"
                      />
                    )}
                  </div>
                </button>
              );
            })}
          </nav>
        </aside>

        {/* =============================================================== */}
        {/* RIGHT CONTENT PANE (Selected Setting Category Only)             */}
        {/* =============================================================== */}
        <section className="md:col-span-9 space-y-6">
          {/* ------------------------------------------------------------- */}
          {/* TAB 1: PORTFOLIO & TRADES                                     */}
          {/* ------------------------------------------------------------- */}
          {activeSection === 'portfolio' && (
            <div className="rounded-2xl border border-slate-800 bg-slate-900/75 p-4 sm:p-6 shadow-xl">
              <div className="mb-4">
                <h2 className="text-base sm:text-lg font-bold text-white flex items-center gap-2">
                  <Calculator className="h-5 w-5 text-emerald-400" />
                  Portfolio & Trades
                </h2>
                <p className="text-xs text-slate-400 mt-0.5">
                  Search any US stock ticker and log a BUY/SELL trade to automatically calculate your new net shares, average price per share, and net cost — or edit any value directly below.
                </p>
              </div>

              <TransactionForm
                fxRate={fxRate}
                holdings={holdings}
                onSuccess={onPortfolioChanged}
                onPendingInputChange={setHasPendingTxInput}
              />

              {/* Available Cash / Dry Powder Card (Instant Save) */}
              <form
                onSubmit={handleSaveCash}
                className="mt-4 rounded-xl border border-slate-800 bg-slate-950/75 p-4 flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between"
              >
                <div className="flex-1 min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <label className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                      Available Cash / Dry Powder (USD)
                    </label>
                    {summary && (
                      <span className="rounded border border-slate-800 bg-slate-900 px-1.5 py-0.5 font-mono text-[10px] text-slate-300">
                        {(summary.cash_pct_of_capital ?? 0).toFixed(1)}% of total capital
                      </span>
                    )}
                  </div>
                  <p className="mt-0.5 text-[11px] text-slate-500">
                    Kept separate from stock P&amp;L. Tells the AI whether to deploy cash on dips (5–15% target reserve) or rotate existing positions.
                  </p>
                  <div className="mt-2 flex flex-wrap items-center gap-2.5">
                    <div className="relative w-44">
                      <span className="pointer-events-none absolute left-3 top-2 font-mono text-xs text-slate-500">
                        $
                      </span>
                      <input
                        type="number"
                        step="any"
                        min="0"
                        value={cashInputUsd}
                        onChange={(e) => {
                          setCashInputUsd(e.target.value);
                          setCashFeedback(null);
                        }}
                        placeholder="0.00"
                        className="h-9 w-full rounded-lg border border-slate-700/90 bg-slate-900 pl-7 pr-3 font-mono text-xs sm:text-sm text-white placeholder-slate-500 focus:border-emerald-500 focus:outline-none"
                      />
                    </div>
                    {!isNaN(parseFloat(cashInputUsd)) && parseFloat(cashInputUsd) >= 0 && (
                      <span className="font-mono text-xs text-slate-400">
                        ≈ ฿
                        {(parseFloat(cashInputUsd) * fxRate).toLocaleString(undefined, {
                          maximumFractionDigits: 0,
                        })}
                      </span>
                    )}
                  </div>
                  {cashFeedback && (
                    <div
                      className={`mt-1.5 text-[11px] font-medium ${
                        cashFeedback.ok ? 'text-emerald-400' : 'text-rose-400'
                      }`}
                    >
                      {cashFeedback.msg}
                    </div>
                  )}
                </div>
                <button
                  type="submit"
                  disabled={isSavingCash}
                  className="inline-flex h-9 shrink-0 items-center justify-center gap-1.5 rounded-lg border border-emerald-500/40 bg-emerald-500/15 px-3.5 text-xs font-bold text-emerald-300 hover:bg-emerald-500/25 disabled:opacity-40 transition"
                >
                  {isSavingCash ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <Check className="h-3.5 w-3.5" />
                  )}
                  <span>Save Cash</span>
                </button>
              </form>

              {/* Lightweight Watchlist ("Radar") Card for On-Demand Scout Ideas */}
              <div className="mt-4 rounded-xl border border-slate-800 bg-slate-950/75 p-4 space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <div className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-300">
                      <Compass className="h-3.5 w-3.5 text-sky-400" />
                      Watchlist / Opportunity Radar ({watchlist.length}/20)
                    </div>
                    <p className="mt-0.5 text-[11px] text-slate-500">
                      Tickers you&apos;re keeping an eye on. Checked alongside the market scanner whenever you click <strong>Scout Ideas</strong> in AI Chat.
                    </p>
                  </div>
                </div>

                <form
                  onSubmit={handleAddWatchlistItem}
                  className="flex flex-col gap-2 sm:flex-row sm:items-center"
                >
                  <div className="relative w-full sm:w-44" ref={watchDropdownRef}>
                    <input
                      type="text"
                      value={watchTickerInput}
                      onFocus={() => setShowWatchSuggestions(true)}
                      onChange={(e) => {
                        setWatchTickerInput(e.target.value.toUpperCase());
                        setShowWatchSuggestions(true);
                        setWatchError(null);
                      }}
                      placeholder="Search ticker (e.g. NVDA)"
                      maxLength={15}
                      className="h-9 w-full rounded-lg border border-slate-700/90 bg-slate-900 pl-3 pr-8 font-mono text-xs font-bold uppercase text-white placeholder:font-normal placeholder:normal-case placeholder-slate-500 focus:border-sky-500 focus:outline-none"
                    />
                    {isSearchingWatchTicker ? (
                      <Loader2 className="pointer-events-none absolute right-2.5 top-2.5 h-4 w-4 animate-spin text-sky-400" />
                    ) : (
                      <Search className="pointer-events-none absolute right-2.5 top-2.5 h-3.5 w-3.5 text-slate-500" />
                    )}

                    {showWatchSuggestions && watchSuggestions.length > 0 && (
                      <div className="absolute left-0 top-full z-40 mt-1.5 w-72 max-h-60 overflow-y-auto rounded-xl border border-slate-700 bg-slate-900 p-1.5 shadow-2xl">
                        {watchSuggestions.map((item) => (
                          <button
                            key={`${item.symbol}-${item.exchange}`}
                            type="button"
                            onClick={() => {
                              setWatchTickerInput(item.symbol);
                              setShowWatchSuggestions(false);
                              setWatchError(null);
                            }}
                            className="flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-left text-xs hover:bg-slate-800 transition"
                          >
                            <div className="min-w-0">
                              <div className="font-mono font-bold text-sky-300">
                                {item.symbol}
                              </div>
                              <div className="truncate text-[11px] text-slate-300">
                                {item.name}
                              </div>
                            </div>
                            <span className="shrink-0 rounded bg-slate-800 px-1.5 py-0.5 text-[10px] font-mono text-slate-400">
                              {item.exchange}
                            </span>
                          </button>
                        ))}
                      </div>
                    )}
                  </div>
                  <input
                    type="text"
                    value={watchNoteInput}
                    onChange={(e) => setWatchNoteInput(e.target.value)}
                    placeholder="Optional note (e.g. wait for pullback under $130)"
                    maxLength={300}
                    className="h-9 flex-1 rounded-lg border border-slate-700/90 bg-slate-900 px-3 text-xs text-white placeholder-slate-500 focus:border-sky-500 focus:outline-none"
                  />
                  <button
                    type="submit"
                    disabled={isSavingWatch || !watchTickerInput.trim()}
                    className="inline-flex h-9 shrink-0 items-center justify-center gap-1.5 rounded-lg border border-sky-500/40 bg-sky-500/15 px-3.5 text-xs font-bold text-sky-300 hover:bg-sky-500/25 disabled:opacity-40 transition"
                  >
                    {isSavingWatch ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <Plus className="h-3.5 w-3.5" />
                    )}
                    <span>Add</span>
                  </button>
                </form>

                {watchError && (
                  <div className="text-[11px] font-medium text-rose-400">{watchError}</div>
                )}

                {watchlist.length === 0 ? (
                  <div className="rounded-lg border border-dashed border-slate-800/90 px-3 py-2.5 text-[11px] text-slate-500">
                    No watchlist tickers yet — Scout Ideas will still scan liquid US leaders automatically, or add your own names above.
                  </div>
                ) : (
                  <div className="flex flex-wrap gap-2">
                    {watchlist.map((w) => (
                      <div
                        key={w.ticker}
                        className="inline-flex items-center gap-2 rounded-lg border border-slate-800 bg-slate-900/90 px-2.5 py-1.5 text-xs"
                      >
                        <a
                          href={`https://www.tradingview.com/symbols/${encodeURIComponent(w.ticker)}/`}
                          target="_blank"
                          rel="noopener noreferrer"
                          title={`Open ${w.ticker} chart on TradingView`}
                          className="inline-flex items-center gap-1 font-mono font-bold text-sky-300 hover:text-sky-200 transition"
                        >
                          {w.ticker}
                          <ExternalLink className="h-2.5 w-2.5 opacity-70" />
                        </a>
                        {w.notes && (
                          <span className="max-w-[200px] truncate text-[11px] text-slate-400">
                            {w.notes}
                          </span>
                        )}
                        <button
                          type="button"
                          onClick={() => handleRemoveWatchlistItem(w.ticker)}
                          title={`Remove ${w.ticker}`}
                          className="text-slate-500 hover:text-rose-400 transition"
                        >
                          <X className="h-3 w-3" />
                        </button>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {/* Direct Manual Override Holdings Table */}
              <div className="mt-6">
                <div className="mb-2 flex items-center justify-between">
                  <h3 className="text-xs font-bold uppercase tracking-wider text-slate-400">
                    Current Holdings — Click a Strategy badge to switch in 1 click, or &quot;Edit&quot; to adjust Shares, Cost &amp; Notes
                  </h3>
                </div>

                {overrideError && (
                  <div className="mb-3 rounded-lg border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-xs text-rose-300">
                    {overrideError}
                  </div>
                )}

                {isLoadingPortfolio ? (
                  <div className="rounded-xl border border-slate-800/80 bg-slate-950/40 py-8">
                    <LoadingSpinner label="Loading holdings..." />
                  </div>
                ) : holdings.length === 0 ? (
                  <div className="rounded-xl border border-dashed border-slate-800 p-6 text-center text-xs text-slate-500">
                    No holdings yet. Use the transaction form above to add your first stock.
                  </div>
                ) : (
                  <div>
                    <div className="mb-2.5 flex flex-wrap items-center gap-1.5">
                      <button
                        type="button"
                        onClick={() => {
                          setHoldingsTagFilter('all');
                          setHoldingsPage(1);
                        }}
                        className={`rounded-lg border px-2.5 py-1 text-[11px] font-semibold transition ${
                          holdingsTagFilter === 'all'
                            ? 'border-emerald-500/60 bg-emerald-500/15 text-emerald-200'
                            : 'border-slate-800 bg-slate-950/80 text-slate-400 hover:border-slate-700 hover:text-slate-200'
                        }`}
                      >
                        All ({holdings.length})
                      </button>
                      {STRATEGY_TAG_LIST.map((tagId) => {
                        const meta = STRATEGY_TAG_META[tagId];
                        const count = holdings.filter((h) => h.strategy_tag === tagId).length;
                        const isActive = holdingsTagFilter === tagId;
                        return (
                          <button
                            key={tagId}
                            type="button"
                            onClick={() => {
                              setHoldingsTagFilter((prev) => (prev === tagId ? 'all' : tagId));
                              setHoldingsPage(1);
                            }}
                            className={`rounded-lg border px-2.5 py-1 text-[11px] font-semibold transition ${
                              isActive
                                ? meta.activeClass
                                : 'border-slate-800 bg-slate-950/80 text-slate-400 hover:border-slate-700 hover:text-slate-200'
                            }`}
                          >
                            {meta.label} ({count})
                          </button>
                        );
                      })}
                    </div>

                    <div className="mb-3 relative">
                      <Search className="pointer-events-none absolute left-2.5 top-2.5 h-3.5 w-3.5 text-slate-500" />
                      <input
                        type="text"
                        value={holdingsSearch}
                        onChange={(e) => handleHoldingsSearchChange(e.target.value)}
                        placeholder="Search holding by ticker (e.g. MELI, ORCL)..."
                        aria-label="Search holdings by ticker"
                        className="w-full rounded-lg border border-slate-800 bg-slate-950/90 pl-8 pr-8 py-1.5 text-xs text-slate-200 placeholder-slate-500 focus:border-emerald-500/60 focus:outline-none"
                      />
                      {holdingsSearch && (
                        <button
                          type="button"
                          onClick={() => handleHoldingsSearchChange('')}
                          aria-label="Clear holdings search"
                          className="absolute right-2 top-2 text-slate-500 hover:text-slate-200 transition"
                        >
                          <X className="h-3.5 w-3.5" />
                        </button>
                      )}
                    </div>

                    {filteredSettingsHoldings.length === 0 ? (
                      <div className="rounded-xl border border-dashed border-slate-800 p-5 text-center text-xs text-slate-400">
                        No holdings matched your filter
                        {holdingsSearch.trim() ? (
                          <>
                            {' '}
                            <span className="font-mono text-slate-200">
                              "{holdingsSearch.trim()}"
                            </span>
                          </>
                        ) : null}
                        .{' '}
                        <button
                          type="button"
                          onClick={() => {
                            handleHoldingsSearchChange('');
                            setHoldingsTagFilter('all');
                          }}
                          className="text-emerald-400 underline hover:text-emerald-300"
                        >
                          Reset filters
                        </button>
                      </div>
                    ) : (
                      <>
                        <div className="overflow-x-auto">
                          <table className="w-full text-left border-collapse">
                            <thead>
                              <tr className="border-b border-slate-800 text-[11px] uppercase tracking-wider text-slate-400">
                                <th className="py-2.5 pr-2">Ticker</th>
                                <th className="py-2.5 px-2">Strategy</th>
                                <th className="py-2.5 px-2 text-right">Shares</th>
                                <th className="py-2.5 px-2 text-right">Avg Price</th>
                                <th className="py-2.5 px-2 text-right">Net Cost</th>
                                <th className="py-2.5 pl-2 text-right">Actions</th>
                              </tr>
                            </thead>
                            <tbody className="select-text divide-y divide-slate-800/70 text-xs sm:text-sm">
                              {paginatedSettingsHoldings.map((h) => {
                                const isEditing = editingTicker === h.ticker;
                                const handleEditKeyDown = (
                                  e: React.KeyboardEvent<HTMLInputElement>
                                ) => {
                                  if (e.key === 'Enter') {
                                    e.preventDefault();
                                    void saveDirectOverride(h.ticker);
                                  } else if (e.key === 'Escape') {
                                    e.preventDefault();
                                    setEditingTicker(null);
                                  }
                                };

                                if (isEditing) {
                                  return (
                                    <tr key={h.ticker}>
                                      <td colSpan={6} className="py-2.5">
                                        <div className="rounded-xl border border-emerald-500/45 bg-slate-900/90 p-3 sm:p-3.5 shadow-lg space-y-3">
                                          {/* Top Row: Ticker + Strategy Buttons + Save/Cancel right in plain sight */}
                                          <div className="flex flex-wrap items-center justify-between gap-2">
                                            <div className="flex flex-wrap items-center gap-2.5">
                                              <span className="rounded-lg bg-slate-950 px-2.5 py-1 text-sm font-bold text-white border border-slate-800">
                                                {h.ticker}
                                              </span>
                                              <div className="inline-flex items-center gap-1">
                                                {STRATEGY_TAG_LIST.map((tagId) => {
                                                  const meta = STRATEGY_TAG_META[tagId];
                                                  const selected = editStrategyTag === tagId;
                                                  return (
                                                    <button
                                                      key={tagId}
                                                      type="button"
                                                      onClick={() => {
                                                        setEditStrategyTag(tagId);
                                                        setOverrideError(null);
                                                      }}
                                                      title={`${meta.label} (${meta.horizon})`}
                                                      className={`rounded-lg border px-2.5 py-1 text-xs font-bold transition ${
                                                        selected
                                                          ? meta.activeClass
                                                          : 'border-slate-700/90 bg-slate-950 text-slate-400 hover:border-slate-600 hover:text-slate-200'
                                                      }`}
                                                    >
                                                      {meta.label}
                                                    </button>
                                                  );
                                                })}
                                              </div>
                                            </div>

                                            <div className="flex items-center gap-1.5 ml-auto">
                                              <button
                                                type="button"
                                                disabled={isSavingOverride}
                                                onClick={() => saveDirectOverride(h.ticker)}
                                                className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-500 px-3 py-1.5 text-xs font-bold text-slate-950 hover:bg-emerald-400 disabled:opacity-50 transition"
                                              >
                                                {isSavingOverride ? (
                                                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                                                ) : (
                                                  <Check className="h-3.5 w-3.5 stroke-[2.5]" />
                                                )}
                                                Save
                                              </button>
                                              <button
                                                type="button"
                                                disabled={isSavingOverride}
                                                onClick={() => setEditingTicker(null)}
                                                className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-800 px-2.5 py-1.5 text-xs font-medium text-slate-300 hover:text-white transition"
                                              >
                                                <X className="h-3.5 w-3.5" />
                                                Cancel
                                              </button>
                                            </div>
                                          </div>

                                          {/* Middle Row: 3-column numeric inputs (zero horizontal overflow) */}
                                          <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-3">
                                            <div>
                                              <label className="mb-1 block text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                                                Shares
                                              </label>
                                              <input
                                                type="number"
                                                step="any"
                                                value={editShares}
                                                onKeyDown={handleEditKeyDown}
                                                onChange={(e) =>
                                                  handleEditSharesChange(e.target.value)
                                                }
                                                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 font-mono text-xs text-white focus:border-emerald-500 focus:outline-none"
                                              />
                                            </div>

                                            <div>
                                              <label className="mb-1 block text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                                                Avg Price (USD)
                                              </label>
                                              <div className="relative">
                                                <span className="pointer-events-none absolute left-2.5 top-1.5 font-mono text-xs text-slate-500">
                                                  $
                                                </span>
                                                <input
                                                  type="number"
                                                  step="any"
                                                  value={editAvgCost}
                                                  onKeyDown={handleEditKeyDown}
                                                  onChange={(e) =>
                                                    handleEditAvgChange(e.target.value)
                                                  }
                                                  className="w-full rounded-lg border border-slate-700 bg-slate-950 pl-6 pr-2.5 py-1.5 font-mono text-xs text-white focus:border-emerald-500 focus:outline-none"
                                                />
                                              </div>
                                            </div>

                                            <div>
                                              <label className="mb-1 block text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                                                Net Cost (USD)
                                              </label>
                                              <div className="relative">
                                                <span className="pointer-events-none absolute left-2.5 top-1.5 font-mono text-xs text-slate-500">
                                                  $
                                                </span>
                                                <input
                                                  type="number"
                                                  step="any"
                                                  value={editNetCost}
                                                  onKeyDown={handleEditKeyDown}
                                                  onChange={(e) =>
                                                    handleEditNetChange(e.target.value)
                                                  }
                                                  className="w-full rounded-lg border border-slate-700 bg-slate-950 pl-6 pr-2.5 py-1.5 font-mono text-xs text-white focus:border-emerald-500 focus:outline-none"
                                                />
                                              </div>
                                            </div>
                                          </div>

                                          {/* Bottom Row: Full-width optional Strategy Note */}
                                          <div>
                                            <label className="mb-1 block text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                                              Strategy Note for AI Advisor (Optional)
                                            </label>
                                            <input
                                              type="text"
                                              value={editNotes}
                                              onKeyDown={handleEditKeyDown}
                                              onChange={(e) => setEditNotes(e.target.value)}
                                              placeholder="e.g. Accumulate on dips, trim above target, exit before earnings..."
                                              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-white placeholder-slate-500 focus:border-emerald-500 focus:outline-none"
                                            />
                                          </div>
                                        </div>
                                      </td>
                                    </tr>
                                  );
                                }

                                return (
                                  <tr key={h.ticker} className="hover:bg-slate-800/25">
                                    <td className="py-3 pr-2">
                                      <div className="font-bold text-white">{h.ticker}</div>
                                      {h.notes ? (
                                        <div
                                          title={h.notes}
                                          className="mt-0.5 max-w-[190px] truncate text-[11px] text-slate-400"
                                        >
                                          {h.notes}
                                        </div>
                                      ) : null}
                                    </td>
                                    <td className="py-3 px-2 whitespace-nowrap">
                                      <StrategyQuickPicker
                                        holding={h}
                                        onUpdated={onPortfolioChanged}
                                        onError={(msg) => setOverrideError(msg)}
                                      />
                                    </td>
                                    <td className="py-3 px-2 text-right font-mono text-slate-200 whitespace-nowrap">
                                      {h.shares}
                                    </td>
                                    <td className="py-3 px-2 text-right font-mono text-slate-300 whitespace-nowrap">
                                      ${h.avg_cost_usd.toFixed(4)}
                                    </td>
                                    <td className="py-3 px-2 text-right font-mono whitespace-nowrap">
                                      <div className="text-white font-semibold">
                                        {formatMoney(h.net_cost_usd, currency, fxRate)}
                                      </div>
                                      <div className="text-slate-500 text-[11px]">
                                        {formatMoney(
                                          h.net_cost_usd,
                                          currency === 'USD' ? 'THB' : 'USD',
                                          fxRate
                                        )}
                                      </div>
                                    </td>
                                    <td className="py-3 pl-2 text-right whitespace-nowrap">
                                      <div className="inline-flex items-center gap-1.5">
                                        <button
                                          type="button"
                                          onClick={() => startEditingHolding(h)}
                                          className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-800/80 px-2.5 py-1 text-xs text-slate-200 hover:border-emerald-500/50 hover:text-emerald-300 transition"
                                        >
                                          <Edit3 className="h-3.5 w-3.5" />
                                          Edit
                                        </button>
                                        <button
                                          type="button"
                                          onClick={() => handleDeleteHolding(h.ticker)}
                                          className="inline-flex items-center rounded-lg border border-slate-800 bg-slate-900 p-1.5 text-slate-400 hover:border-rose-500/40 hover:text-rose-400 transition"
                                          title="Delete holding"
                                        >
                                          <Trash2 className="h-3.5 w-3.5" />
                                        </button>
                                      </div>
                                    </td>
                                  </tr>
                                );
                              })}
                            </tbody>
                          </table>
                        </div>
                        <PaginationBar
                          page={holdingsPage}
                          totalItems={filteredSettingsHoldings.length}
                          pageSize={SETTINGS_HOLDINGS_PAGE_SIZE}
                          onPageChange={setHoldingsPage}
                          itemLabel="holdings"
                        />
                      </>
                    )}
                  </div>
                )}
              </div>

              {/* Recent Transaction Log */}
              {recentTransactions.length > 0 && (
                <details className="mt-4 rounded-xl border border-slate-800/80 bg-slate-950/50 p-3">
                  <summary className="cursor-pointer text-xs font-semibold text-slate-400 hover:text-slate-200">
                    Recent Transactions History
                  </summary>
                  <div className="select-text mt-2 max-h-40 overflow-y-auto divide-y divide-slate-800/60 text-xs">
                    {recentTransactions.map((tx) => (
                      <div key={tx.id} className="flex items-center justify-between py-1.5">
                        <div className="flex items-center gap-2">
                          <span
                            className={`rounded px-1.5 py-0.2 text-[10px] font-bold ${
                              tx.side === 'BUY'
                                ? 'bg-emerald-500/20 text-emerald-300'
                                : 'bg-rose-500/20 text-rose-300'
                            }`}
                          >
                            {tx.side}
                          </span>
                          <span className="font-bold text-white">{tx.ticker}</span>
                          <span className="font-mono text-slate-300">
                            {tx.shares} sh @ ${tx.price_usd.toFixed(2)}
                          </span>
                        </div>
                        <div className="text-slate-400 font-mono text-[11px]">
                          Result: {tx.resulting_shares} sh (avg $
                          {tx.resulting_avg_cost_usd.toFixed(2)}) •{' '}
                          {formatDateTimeInTz(tx.created_at, activeTz)}
                        </div>
                      </div>
                    ))}
                  </div>
                </details>
              )}
            </div>
          )}

          {/* ------------------------------------------------------------- */}
          {/* TAB 2: AI ADVISOR MODEL (User Preferences Only)               */}
          {/* ------------------------------------------------------------- */}
          {activeSection === 'ai' && (
            <form
              onSubmit={handleSaveSettings}
              className="rounded-2xl border border-slate-800 bg-slate-900/75 p-4 sm:p-6 shadow-xl space-y-5"
            >
              <div>
                <h2 className="text-base sm:text-lg font-bold text-white flex items-center gap-2">
                  <Bot className="h-5 w-5 text-emerald-400" />
                  AI Advisor Model Preferences
                </h2>
                <p className="text-xs text-slate-400 mt-0.5">
                  Select which frontier reasoning model analyzes your portfolio and powers your daily briefings and chats.
                </p>
              </div>

              <div className="space-y-3">
                {/* Two clean model fields: Briefing & Chat + News Summarizer */}
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  {/* Briefing & Chat Model */}
                  <div
                    onClick={() => setActiveModelTarget('briefing')}
                    className={`rounded-xl border p-3 transition cursor-pointer ${
                      activeModelTarget === 'briefing'
                        ? 'border-emerald-500/60 bg-emerald-500/5'
                        : 'border-slate-800 bg-slate-950/60 hover:border-slate-700'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2 mb-1.5">
                      <label className="text-xs font-bold text-slate-200">
                        Briefing & Chat Model
                      </label>
                      {activeModelTarget === 'briefing' && (
                        <span className="rounded bg-emerald-500/20 px-1.5 py-0.5 text-[10px] font-bold text-emerald-300">
                          Picking below
                        </span>
                      )}
                    </div>
                    <input
                      type="text"
                      value={formSettings.ai_flagship_model}
                      onFocus={() => setActiveModelTarget('briefing')}
                      onChange={(e) =>
                        setFormSettings({ ...formSettings, ai_flagship_model: e.target.value })
                      }
                      placeholder="e.g. anthropic/claude-opus-4.6"
                      className={`w-full rounded-lg border bg-slate-950 px-2.5 py-1.5 text-xs font-mono text-emerald-300 placeholder-slate-500 focus:outline-none ${
                        validationErrors.ai_flagship_model
                          ? 'border-rose-500/80 focus:border-rose-400'
                          : 'border-slate-700 focus:border-emerald-400'
                      }`}
                    />
                    {validationErrors.ai_flagship_model ? (
                      <p className="mt-1 text-[11px] font-medium text-rose-400">
                        {validationErrors.ai_flagship_model}
                      </p>
                    ) : (
                      <p className="mt-1 text-[10px] text-slate-500">
                        Used for daily portfolio advice & interactive chat.
                      </p>
                    )}
                  </div>

                  {/* News Summarizer Model */}
                  <div
                    onClick={() => setActiveModelTarget('news')}
                    className={`rounded-xl border p-3 transition cursor-pointer ${
                      activeModelTarget === 'news'
                        ? 'border-emerald-500/60 bg-emerald-500/5'
                        : 'border-slate-800 bg-slate-950/60 hover:border-slate-700'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2 mb-1.5">
                      <label className="text-xs font-bold text-slate-200">
                        News Summarizer Model
                      </label>
                      <div className="flex items-center gap-1.5">
                        {formSettings.ai_news_model && (
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              setFormSettings({ ...formSettings, ai_news_model: '' });
                            }}
                            className="text-[10px] text-slate-400 hover:text-rose-300 underline"
                          >
                            Use same
                          </button>
                        )}
                        {activeModelTarget === 'news' && (
                          <span className="rounded bg-emerald-500/20 px-1.5 py-0.5 text-[10px] font-bold text-emerald-300">
                            Picking below
                          </span>
                        )}
                      </div>
                    </div>
                    <input
                      type="text"
                      value={formSettings.ai_news_model || ''}
                      onFocus={() => setActiveModelTarget('news')}
                      onChange={(e) =>
                        setFormSettings({ ...formSettings, ai_news_model: e.target.value })
                      }
                      placeholder="Same as Briefing & Chat (default)"
                      className={`w-full rounded-lg border bg-slate-950 px-2.5 py-1.5 text-xs font-mono text-emerald-300 placeholder-slate-500 focus:outline-none ${
                        validationErrors.ai_news_model
                          ? 'border-rose-500/80 focus:border-rose-400'
                          : 'border-slate-700 focus:border-emerald-400'
                      }`}
                    />
                    {validationErrors.ai_news_model ? (
                      <p className="mt-1 text-[11px] font-medium text-rose-400">
                        {validationErrors.ai_news_model}
                      </p>
                    ) : (
                      <p className="mt-1 text-[10px] text-slate-500">
                        Optional fast/cheap model for Refresh News. Leave blank to reuse Briefing model.
                      </p>
                    )}
                  </div>
                </div>

                {/* Shared Searchable Live OpenRouter Catalog Picker */}
                <div className="rounded-xl border border-slate-800 bg-slate-950/90 p-2.5">
                  <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                    <span className="text-[11px] text-slate-400">
                      Click a model to set{' '}
                      <strong className="text-emerald-300">
                        {activeModelTarget === 'briefing'
                          ? 'Briefing & Chat Model'
                          : 'News Summarizer Model'}
                      </strong>
                    </span>
                    <button
                      type="button"
                      onClick={() => loadModels(true)}
                      className="inline-flex items-center gap-1 text-[11px] text-emerald-400 hover:text-emerald-300"
                    >
                      <RefreshCw className={`h-3 w-3 ${loadingModels ? 'animate-spin' : ''}`} />
                      Refresh Live Catalog
                    </button>
                  </div>
                  <div className="relative mb-2">
                    <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-slate-500" />
                    <input
                      type="text"
                      value={modelSearch}
                      onChange={(e) => setModelSearch(e.target.value)}
                      placeholder="Filter live models (e.g. claude, gemini, flash, gpt, deepseek, free)..."
                      className="w-full rounded-lg border border-slate-800 bg-slate-900 pl-8 pr-3 py-1.5 text-xs text-slate-200 placeholder-slate-500 focus:border-emerald-500/60 focus:outline-none"
                    />
                  </div>
                  <div className="max-h-64 overflow-y-auto space-y-1">
                    {loadingModels && filteredModels.length === 0 ? (
                      <LoadingSpinner
                        size="sm"
                        label="Loading live OpenRouter models..."
                        className="py-8"
                      />
                    ) : filteredModels.length === 0 ? (
                      <div className="py-6 text-center text-xs text-slate-500">
                        No models matched your search.
                      </div>
                    ) : (
                      filteredModels.map((m) => {
                        const isBriefingSelected = formSettings.ai_flagship_model === m.id;
                        const isNewsSelected = (formSettings.ai_news_model || '') === m.id;
                        const isTargetSelected =
                          activeModelTarget === 'briefing'
                            ? isBriefingSelected
                            : isNewsSelected;
                        return (
                          <button
                            key={m.id}
                            type="button"
                            onClick={() =>
                              setFormSettings(
                                activeModelTarget === 'briefing'
                                  ? { ...formSettings, ai_flagship_model: m.id }
                                  : { ...formSettings, ai_news_model: m.id }
                              )
                            }
                            className={`w-full flex items-center justify-between rounded-lg px-2.5 py-1.5 text-left text-xs transition ${
                              isTargetSelected
                                ? 'bg-emerald-500/20 border border-emerald-500/40 text-white'
                                : 'hover:bg-slate-900 text-slate-300'
                            }`}
                          >
                            <div className="min-w-0 pr-2">
                              <div className="flex items-center gap-1.5">
                                <span className="font-mono font-semibold text-slate-100 truncate">
                                  {m.id}
                                </span>
                                {isBriefingSelected && (
                                  <span className="shrink-0 rounded bg-emerald-500/20 px-1 py-0.2 text-[9px] font-bold uppercase text-emerald-300">
                                    Brief
                                  </span>
                                )}
                                {isNewsSelected && (
                                  <span className="shrink-0 rounded bg-sky-500/20 px-1 py-0.2 text-[9px] font-bold uppercase text-sky-300">
                                    News
                                  </span>
                                )}
                              </div>
                              <div className="text-[10px] text-slate-400 truncate">{m.name}</div>
                            </div>
                            <div className="shrink-0 text-right font-mono text-[10px] text-slate-400">
                              <div>In: ${m.prompt_price_per_m}/M</div>
                              <div>Out: ${m.completion_price_per_m}/M</div>
                            </div>
                          </button>
                        );
                      })
                    )}
                  </div>
                </div>
              </div>

              <div className="flex items-center justify-between rounded-xl border border-slate-800 bg-slate-950/70 p-3">
                <div>
                  <div className="text-xs font-semibold text-white">
                    Enable Extended Thinking / High Reasoning
                  </div>
                  <div className="text-[11px] text-slate-400">
                    Instructs reasoning-capable frontier models to stress-test Bull vs. Bear scenarios before advising.
                  </div>
                </div>
                <input
                  type="checkbox"
                  checked={formSettings.enable_reasoning}
                  onChange={(e) =>
                    setFormSettings({ ...formSettings, enable_reasoning: e.target.checked })
                  }
                  className="h-4 w-4 accent-emerald-500"
                />
              </div>

              {/* Investor Competency Level (Advice Tone & Depth) */}
              <div className="space-y-2 border-t border-slate-800/80 pt-4">
                <div>
                  <label className="block text-xs font-bold uppercase tracking-wider text-slate-300">
                    Investment Experience Level
                  </label>
                  <p className="text-[11px] text-slate-400 mt-0.5">
                    Controls how simply or technically the AI explains news, daily advice, and chat answers.
                  </p>
                </div>
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                  {INVESTOR_LEVEL_OPTIONS.map((opt) => {
                    const active = (formSettings.investor_level || 'beginner') === opt.id;
                    return (
                      <button
                        key={opt.id}
                        type="button"
                        onClick={() =>
                          setFormSettings({ ...formSettings, investor_level: opt.id })
                        }
                        className={`rounded-xl border p-3 text-left transition ${
                          active
                            ? 'border-emerald-500/60 bg-emerald-500/15 text-white'
                            : 'border-slate-800 bg-slate-950/70 text-slate-300 hover:border-slate-700 hover:text-white'
                        }`}
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-xs font-bold">{opt.label}</span>
                          {active && <Check className="h-3.5 w-3.5 text-emerald-400 shrink-0" />}
                        </div>
                        <p className="mt-1 text-[11px] leading-snug text-slate-400">
                          {opt.hint}
                        </p>
                      </button>
                    );
                  })}
                </div>
              </div>

              {/* User Additional Prompt (Packed with Server Core System Prompt) */}
              <div className="space-y-2 border-t border-slate-800/80 pt-4">
                <div>
                  <label className="block text-xs font-bold uppercase tracking-wider text-slate-300">
                    Your Additional Prompt / Advisor Instructions
                  </label>
                  <p className="text-[11px] text-slate-400 mt-0.5">
                    Packed together with the server's core prompt for every daily briefing and chat (tone, language, investment horizon, risk tolerance, metrics you care about).
                  </p>
                </div>
                <textarea
                  rows={4}
                  value={formSettings.custom_advisor_prompt || ''}
                  onChange={(e) =>
                    setFormSettings({
                      ...formSettings,
                      custom_advisor_prompt: e.target.value,
                    })
                  }
                  placeholder="e.g. Answer concisely in casual English (or Thai). I am a 3–5 year long-term growth investor—focus on revenue durability, FCF margins, and earnings catalysts rather than short-term day trading."
                  className={`w-full rounded-xl border bg-slate-950 px-3 py-2.5 text-xs sm:text-sm text-white placeholder-slate-500 focus:outline-none ${
                    validationErrors.custom_advisor_prompt
                      ? 'border-rose-500/80 focus:border-rose-400'
                      : 'border-slate-700 focus:border-emerald-500'
                  }`}
                />
                {validationErrors.custom_advisor_prompt ? (
                  <p className="text-[11px] font-medium text-rose-400">
                    {validationErrors.custom_advisor_prompt}
                  </p>
                ) : (formSettings.custom_advisor_prompt || '').length > 3000 ? (
                  <p className="text-[11px] text-slate-400 text-right font-mono">
                    {(formSettings.custom_advisor_prompt || '').length.toLocaleString()} /{' '}
                    {MAX_CUSTOM_PROMPT_LEN.toLocaleString()}
                  </p>
                ) : null}

                {/* Read-Only Viewer for Server-Owned Core Prompt */}
                {coreSystemPrompt && (
                  <details className="rounded-xl border border-slate-800/80 bg-slate-950/60 p-3">
                    <summary className="cursor-pointer text-xs font-semibold text-slate-400 hover:text-slate-200 flex items-center justify-between">
                      <span>Inspect Server Core System Prompt (Read-Only)</span>
                    </summary>
                    <p className="mt-2 text-[11px] text-slate-500">
                      Managed strictly on the server so the structured JSON schema (including OPEN vs. HOLIDAY detection) cannot be accidentally broken.
                    </p>
                    <pre className="mt-2 max-h-64 overflow-auto whitespace-pre-wrap rounded-lg border border-slate-800 bg-slate-900/90 p-3 font-mono text-[11px] text-slate-300 leading-relaxed">
                      {coreSystemPrompt}
                    </pre>
                  </details>
                )}
              </div>
            </form>
          )}

          {/* ------------------------------------------------------------- */}
          {/* TAB 3: NOTIFICATION PLUGINS (User Account Linking Only)       */}
          {/* ------------------------------------------------------------- */}
          {activeSection === 'channels' && (
            <form
              onSubmit={handleSaveSettings}
              className="rounded-2xl border border-slate-800 bg-slate-900/75 p-4 sm:p-6 shadow-xl space-y-5"
            >
              <div>
                <h2 className="text-base sm:text-lg font-bold text-white flex items-center gap-2">
                  <Bell className="h-5 w-5 text-emerald-400" />
                  Notification & Messaging Plugins
                </h2>
                <p className="text-xs text-slate-400 mt-0.5">
                  Link your personal messaging account to receive daily pre-market briefings, security alerts, and interactive bot commands.
                </p>
              </div>

              {/* Dynamic List of Registered Notification Plugins */}
              <div className="space-y-4">
                {pluginsToRender.map((plugin) => {
                  const enabledKey = (plugin.enabled_setting_key || 'line_enabled') as keyof AppSettings;
                  const isPluginEnabled = Boolean(formSettings[enabledKey]);
                  const testRes = pluginTestResults[plugin.id];
                  const linkCode = pluginLinkCodes[plugin.id];

                  return (
                    <div
                      key={plugin.id}
                      className="rounded-xl border border-slate-800 bg-slate-950/80 p-4 space-y-4"
                    >
                      <div className="space-y-2 border-b border-slate-800/80 pb-3">
                        <div className="flex items-center justify-between gap-3">
                          <span className="text-sm font-bold text-white">
                            {plugin.label}
                          </span>
                          <label className="inline-flex shrink-0 cursor-pointer items-center gap-2 text-xs font-semibold text-slate-300">
                            <input
                              type="checkbox"
                              checked={isPluginEnabled}
                              onChange={(e) =>
                                setFormSettings({
                                  ...formSettings,
                                  [enabledKey]: e.target.checked,
                                })
                              }
                              className="h-4 w-4 accent-emerald-500"
                            />
                            Enabled
                          </label>
                        </div>

                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="whitespace-nowrap rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] uppercase text-slate-400">
                            plugin: {plugin.id}
                          </span>
                          {plugin.server_ready === false && (
                            <span className="rounded bg-amber-500/15 border border-amber-500/30 px-2 py-0.5 text-[10px] font-bold text-amber-300">
                              Bot Not Configured on Server
                            </span>
                          )}
                        </div>

                        {plugin.description && (
                          <p className="text-xs text-slate-400 leading-relaxed">
                            {plugin.description}
                          </p>
                        )}
                      </div>

                      {/* Dynamic User Fields from Plugin Manifest */}
                      <div className="space-y-3">
                        {(plugin.fields || []).map((field) => {
                          const fKey = field.key as keyof AppSettings;
                          const val = String(formSettings[fKey] ?? '');
                          const isUserIdField = field.key.toLowerCase().includes('user_id');

                          return (
                            <div key={field.key}>
                              <div className="flex flex-wrap items-center justify-between gap-1.5 mb-1">
                                <label className="block text-xs font-semibold text-slate-300">
                                  {field.label}
                                </label>
                                {isUserIdField && plugin.supports_account_link_code && (
                                  <button
                                    type="button"
                                    disabled={generatingLinkPluginId === plugin.id}
                                    onClick={() => handleGeneratePluginLinkCode(plugin.id)}
                                    className="inline-flex items-center gap-1 text-[11px] text-emerald-400 hover:text-emerald-300"
                                  >
                                    <Link2 className="h-3 w-3" />
                                    Get 6-Digit Link Code
                                  </button>
                                )}
                              </div>
                              <input
                                type={field.type}
                                value={val}
                                onChange={(e) =>
                                  setFormSettings({
                                    ...formSettings,
                                    [fKey]: e.target.value,
                                  })
                                }
                                placeholder={field.placeholder || ''}
                                className={`w-full rounded-lg border bg-slate-900 px-3 py-2 text-xs sm:text-sm font-mono text-white placeholder-slate-500 focus:outline-none ${
                                  validationErrors[field.key]
                                    ? 'border-rose-500/80 focus:border-rose-400'
                                    : 'border-slate-700 focus:border-emerald-500'
                                }`}
                              />
                              {validationErrors[field.key] && (
                                <p className="mt-1 text-[11px] font-medium text-rose-400">
                                  {validationErrors[field.key]}
                                </p>
                              )}
                            </div>
                          );
                        })}
                      </div>

                      {linkCode && (
                        <div className="rounded-xl border border-emerald-500/40 bg-emerald-500/10 p-3 text-xs text-emerald-200">
                          <div className="font-bold text-emerald-300">
                            1-Step Account Linking Code (Valid 10m):
                          </div>
                          <p className="mt-1">
                            Send{' '}
                            <code className="rounded bg-slate-950 px-2 py-0.5 font-mono font-bold text-white">
                              {plugin.link_command_prefix || 'LINK'} {linkCode.code}
                            </code>{' '}
                            to the official bot from your personal account to automatically link your User ID.
                          </p>
                        </div>
                      )}

                      {/* Bot Command Triggers & Test Notification Footer */}
                      <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-800/90 bg-slate-900/70 p-3">
                        <div className="text-xs text-slate-400">
                          {plugin.commands_hint && plugin.commands_hint.length > 0 && (
                            <div>
                              Available Bot Commands:{' '}
                              {plugin.commands_hint.map((cmd, idx) => (
                                <React.Fragment key={cmd}>
                                  {idx > 0 && ', '}
                                  <code className="text-slate-200 font-mono">{cmd}</code>
                                </React.Fragment>
                              ))}
                            </div>
                          )}
                        </div>
                        <button
                          type="button"
                          disabled={testingPluginId === plugin.id}
                          onClick={() => handleTestPlugin(plugin.id)}
                          className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-500/40 bg-emerald-500/15 px-3 py-1.5 text-xs font-semibold text-emerald-300 hover:bg-emerald-500/25 disabled:opacity-50 transition"
                        >
                          {testingPluginId === plugin.id ? (
                            <Loader2 className="h-3.5 w-3.5 animate-spin" />
                          ) : (
                            <Send className="h-3.5 w-3.5" />
                          )}
                          Send Test Notification
                        </button>
                      </div>

                      {testRes && (
                        <div
                          className={`rounded-lg border p-2.5 text-xs ${
                            testRes.ok
                              ? 'border-emerald-500/40 bg-emerald-500/10 text-emerald-300'
                              : 'border-rose-500/40 bg-rose-500/10 text-rose-300'
                          }`}
                        >
                          {testRes.msg}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            </form>
          )}

          {/* ------------------------------------------------------------- */}
          {/* TAB 4: TIMEZONE & PER-MARKET BRIEFING SCHEDULE                */}
          {/* ------------------------------------------------------------- */}
          {activeSection === 'general' && (
            <form
              onSubmit={handleSaveSettings}
              className="rounded-2xl border border-slate-800 bg-slate-900/75 p-4 sm:p-6 shadow-xl space-y-6"
            >
              <div>
                <h2 className="text-base sm:text-lg font-bold text-white flex items-center gap-2">
                  <Clock className="h-5 w-5 text-emerald-400" />
                  Timezone & Pre-Market Briefing Schedule
                </h2>
                <p className="text-xs text-slate-400 mt-0.5">
                  Pick your display timezone (defaults to UTC) and configure how far before market open your daily pre-market briefing should kick off (from 0m up to 23h 55m, in 5-minute steps).
                </p>
              </div>

              {/* 1. Display Timezone Selector */}
              <div className="rounded-xl border border-slate-800 bg-slate-950/75 p-4">
                <label className="block text-xs font-bold uppercase tracking-wider text-slate-300 mb-1.5 flex items-center gap-1.5">
                  <Globe className="h-4 w-4 text-emerald-400" />
                  Display Timezone (Default: UTC)
                </label>
                <div className="relative">
                  <select
                    value={formSettings.user_timezone || 'UTC'}
                    onChange={(e) =>
                      setFormSettings({ ...formSettings, user_timezone: e.target.value })
                    }
                    className="appearance-none cursor-pointer h-10 w-full rounded-xl border border-slate-700 bg-slate-900 pl-3 pr-9 text-xs sm:text-sm text-white focus:border-emerald-500 focus:outline-none"
                  >
                    {COMMON_TIMEZONES.map((tz) => (
                      <option key={tz.value} value={tz.value} className="bg-slate-900 text-white">
                        {tz.label}
                      </option>
                    ))}
                  </select>
                  <ChevronDown className="pointer-events-none absolute right-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
                </div>
                {validationErrors.user_timezone && (
                  <p className="mt-1.5 text-[11px] font-medium text-rose-400">
                    {validationErrors.user_timezone}
                  </p>
                )}
              </div>

              {validationErrors.market_schedules && (
                <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 p-3 text-xs text-rose-300">
                  {validationErrors.market_schedules}
                </div>
              )}

              {/* 2. Per-Market Briefing Schedule Cards */}
              <div className="space-y-4">
                {(
                  scheduler?.markets && scheduler.markets.length > 0
                    ? scheduler.markets
                    : ([
                        {
                          id: 'US',
                          name: 'US Market (NYSE / NASDAQ)',
                          market_timezone: 'America/New_York',
                          open_time_local: '09:30',
                          enabled: true,
                          offset_minutes: 30,
                          wraps_previous_day: false,
                          day_of_week: 'mon-fri',
                          trigger_market_time: '09:00 America/New_York (Mon–Fri)',
                          next_market_open_iso: null,
                          next_market_open_localized: null,
                          next_run_iso: scheduler?.next_run_iso || null,
                          next_run_localized: scheduler?.next_run_localized || null,
                          next_run_market_tz: scheduler?.next_run_ny || null,
                        },
                      ] as MarketSchedulerStatus[])
                ).map((mkt) => {
                  const cfg = (formSettings.market_schedules &&
                    formSettings.market_schedules[mkt.id]) || {
                    enabled: mkt.enabled,
                    offset_minutes: mkt.offset_minutes,
                  };
                  const totalOffsetMins = Math.min(
                    1435,
                    Math.max(0, Math.round((cfg.offset_minutes ?? 30) / 5) * 5)
                  );
                  const offsetHours = Math.floor(totalOffsetMins / 60);
                  const offsetRemMins = totalOffsetMins % 60;

                  // Compute live market-local trigger time & day wrap-around
                  const [openHStr, openMStr] = (mkt.open_time_local || '09:30').split(':');
                  const openTotalMins =
                    (parseInt(openHStr, 10) || 9) * 60 + (parseInt(openMStr, 10) || 30);
                  const diffMins = openTotalMins - totalOffsetMins;
                  const wrapsPrevDay = diffMins < 0;
                  const wrappedTotal = wrapsPrevDay ? diffMins + 1440 : diffMins;
                  const trigH = String(Math.floor(wrappedTotal / 60)).padStart(2, '0');
                  const trigM = String(wrappedTotal % 60).padStart(2, '0');

                  // Compute live localized kickoff time from next_market_open_iso + offset + user_timezone
                  let previewOpenLocalTime = mkt.open_time_local;
                  let previewKickoffLocalTime = `${trigH}:${trigM}`;
                  let previewKickoffFull = '';
                  if (mkt.next_market_open_iso) {
                    const openMs = Date.parse(mkt.next_market_open_iso);
                    if (!isNaN(openMs)) {
                      let kickoffMs = openMs - totalOffsetMins * 60_000;
                      // If the computed kickoff for the very next open already passed, advance by 24h for preview
                      const nowMs = Date.now();
                      while (kickoffMs <= nowMs) {
                        kickoffMs += 24 * 3600 * 1000;
                      }
                      const openIso = new Date(openMs).toISOString();
                      const kickoffIso = new Date(kickoffMs).toISOString();
                      previewOpenLocalTime = formatTimeInTz(openIso, activeTz);
                      previewKickoffLocalTime = formatTimeInTz(kickoffIso, activeTz);
                      previewKickoffFull = formatDateTimeInTz(kickoffIso, activeTz);
                    }
                  }

                  return (
                    <div
                      key={mkt.id}
                      className="rounded-xl border border-slate-800 bg-slate-950/75 p-4 space-y-4"
                    >
                      {/* Clean Header */}
                      <div className="flex items-center justify-between gap-2">
                        <div>
                          <div className="text-sm font-bold text-white">{mkt.name}</div>
                          <div className="text-xs text-slate-400">
                            Market opens at{' '}
                            <span className="font-mono text-slate-200">
                              {previewOpenLocalTime}
                            </span>{' '}
                            ({activeTz})
                          </div>
                        </div>

                        <label className="inline-flex items-center gap-2 text-xs font-semibold text-slate-300 cursor-pointer shrink-0">
                          <input
                            type="checkbox"
                            checked={cfg.enabled}
                            onChange={(e) =>
                              updateMarketSchedule(mkt.id, { enabled: e.target.checked })
                            }
                            className="h-4 w-4 accent-emerald-500"
                          />
                          Auto-Run
                        </label>
                      </div>

                      {/* Single Compact Inline Row: [Run X h Y m before open] -> [21:00] */}
                      <div
                        className={`flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-800/90 bg-slate-900/60 px-3.5 py-3 transition ${
                          !cfg.enabled ? 'opacity-45 pointer-events-none' : ''
                        }`}
                      >
                        <div className="flex flex-wrap items-center gap-2 text-xs sm:text-sm text-slate-300">
                          <span>Run</span>
                          <div className="relative">
                            <select
                              aria-label="Hours before market open"
                              value={offsetHours}
                              onChange={(e) =>
                                updateMarketSchedule(mkt.id, {
                                  offset_minutes:
                                    Number(e.target.value) * 60 + offsetRemMins,
                                })
                              }
                              className="appearance-none cursor-pointer h-9 rounded-lg border border-slate-700 bg-slate-950 pl-3 pr-7 font-mono text-xs sm:text-sm text-white focus:border-emerald-500 focus:outline-none"
                            >
                              {Array.from({ length: 24 }, (_, h) => (
                                <option key={h} value={h} className="bg-slate-950 text-white">
                                  {h}h
                                </option>
                              ))}
                            </select>
                            <ChevronDown className="pointer-events-none absolute right-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
                          </div>
                          <div className="relative">
                            <select
                              aria-label="Minutes before market open"
                              value={offsetRemMins}
                              onChange={(e) =>
                                updateMarketSchedule(mkt.id, {
                                  offset_minutes:
                                    offsetHours * 60 + Number(e.target.value),
                                })
                              }
                              className="appearance-none cursor-pointer h-9 rounded-lg border border-slate-700 bg-slate-950 pl-3 pr-7 font-mono text-xs sm:text-sm text-white focus:border-emerald-500 focus:outline-none"
                            >
                              {Array.from({ length: 12 }, (_, idx) => {
                                const m = idx * 5;
                                return (
                                  <option key={m} value={m} className="bg-slate-950 text-white">
                                    {String(m).padStart(2, '0')}m
                                  </option>
                                );
                              })}
                            </select>
                            <ChevronDown className="pointer-events-none absolute right-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
                          </div>
                          <span className="text-slate-400">before open</span>
                        </div>

                        <div className="flex items-center gap-2">
                          <span className="text-xs text-slate-500">→</span>
                          <span className="rounded-lg border border-emerald-500/35 bg-emerald-500/15 px-3 py-1 font-mono text-sm font-bold text-emerald-300">
                            {previewKickoffLocalTime}
                          </span>
                        </div>
                      </div>

                      {/* Subtle 1-Line Next Run Footer */}
                      {cfg.enabled && previewKickoffFull && (
                        <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-400">
                          <span>
                            Next run:{' '}
                            <strong className="font-mono text-slate-200">
                              {previewKickoffFull}
                            </strong>
                          </span>
                          <span className="text-slate-500">
                            {wrapsPrevDay ? 'Sun–Thu (prev day)' : 'Mon–Fri'} • Auto DST & US Holidays
                          </span>
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            </form>
          )}

          {/* ------------------------------------------------------------- */}
          {/* TAB 5: SECURITY & ALERTS                                      */}
          {/* ------------------------------------------------------------- */}
          {activeSection === 'security' && (
            <div className="space-y-6">
              {/* Sub-card A: Event Notification Subscriptions */}
              <form
                onSubmit={handleSaveSettings}
                className="rounded-2xl border border-slate-800 bg-slate-900/75 p-4 sm:p-6 shadow-xl space-y-4"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <h2 className="text-base sm:text-lg font-bold text-white flex items-center gap-2">
                      <ShieldAlert className="h-5 w-5 text-emerald-400" />
                      Security & System Event Notification Subscriptions
                    </h2>
                    <p className="text-xs text-slate-400 mt-0.5">
                      Choose which security and portfolio events trigger real-time push alerts to your linked notification channels.
                    </p>
                  </div>
                  <label className="inline-flex items-center gap-2 text-xs font-semibold text-slate-300">
                    <input
                      type="checkbox"
                      disabled={!hasAnyChannelConfigured}
                      checked={formSettings.event_notifications_enabled && hasAnyChannelConfigured}
                      onChange={(e) =>
                        setFormSettings({
                          ...formSettings,
                          event_notifications_enabled: e.target.checked,
                        })
                      }
                      className="h-4 w-4 accent-emerald-500 disabled:opacity-40"
                    />
                    Enable Event Alerts
                  </label>
                </div>

                {!hasAnyChannelConfigured && (
                  <div className="rounded-xl border border-amber-500/30 bg-amber-500/10 p-3 text-xs text-amber-300">
                    ⚠️ At least 1 notification plugin must be configured and enabled in the <strong>Notification Plugins</strong> tab before event subscriptions can send alerts.
                  </div>
                )}

                <div>
                  <div className="text-xs font-semibold text-slate-300 mb-2">
                    Target Notification Plugins (Multi-Select):
                  </div>
                  <div className="flex flex-wrap gap-2">
                    {pluginsToRender.map((ch) => {
                      const selected = (formSettings.event_channels || []).includes(ch.id);
                      return (
                        <label
                          key={ch.id}
                          className={`inline-flex items-center gap-2 rounded-xl border px-3 py-2 text-xs font-medium cursor-pointer transition ${
                            selected
                              ? 'border-emerald-500/50 bg-emerald-500/15 text-white'
                              : 'border-slate-800 bg-slate-950/70 text-slate-400'
                          } ${!hasAnyChannelConfigured ? 'opacity-50 pointer-events-none' : ''}`}
                        >
                          <input
                            type="checkbox"
                            checked={selected}
                            onChange={() => toggleEventChannel(ch.id)}
                            className="h-3.5 w-3.5 accent-emerald-500"
                          />
                          <span>{ch.label}</span>
                        </label>
                      );
                    })}
                  </div>
                </div>

                <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
                  {supportedEvents.map((ev) => {
                    const checked = (formSettings.subscribed_events || []).includes(ev.id);
                    return (
                      <label
                        key={ev.id}
                        className={`flex items-start gap-2.5 rounded-xl border p-3 text-xs cursor-pointer transition ${
                          checked
                            ? 'border-emerald-500/40 bg-slate-950/90 text-slate-100'
                            : 'border-slate-800 bg-slate-950/40 text-slate-400'
                        } ${
                          !hasAnyChannelConfigured || !formSettings.event_notifications_enabled
                            ? 'opacity-50 pointer-events-none'
                            : ''
                        }`}
                      >
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={() => toggleEventSubscription(ev.id)}
                          className="mt-0.5 h-4 w-4 accent-emerald-500 shrink-0"
                        />
                        <div>
                          <div className="font-bold text-white">{ev.label}</div>
                          <div className="mt-0.5 text-[11px] text-slate-400 leading-snug">
                            {ev.description}
                          </div>
                        </div>
                      </label>
                    );
                  })}
                </div>
              </form>

              {/* Sub-card B: Active Device Sessions & Revocation */}
              <div className="rounded-2xl border border-slate-800 bg-slate-900/75 p-4 sm:p-6 shadow-xl space-y-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <h2 className="text-base font-bold text-white flex items-center gap-2">
                      <ShieldCheck className="h-5 w-5 text-emerald-400" />
                      Active Device Sessions & Token Revocation
                    </h2>
                    <p className="text-xs text-slate-400 mt-0.5">
                      Access password is managed on the server. Changing the password automatically signs out all active devices.
                    </p>
                  </div>

                  {authSessions.length > 0 && (
                    <button
                      type="button"
                      onClick={handleLogoutAllDevices}
                      className="inline-flex items-center gap-1.5 rounded-xl bg-rose-500/20 border border-rose-500/40 px-3.5 py-2 text-xs font-bold text-rose-300 hover:bg-rose-500/30 transition"
                    >
                      <LogOut className="h-3.5 w-3.5" />
                      Logout All Devices ({authSessions.length})
                    </button>
                  )}
                </div>

                {!authEnabled ? (
                  <div className="rounded-xl border border-dashed border-slate-800 bg-slate-950/60 p-4 text-xs text-slate-400 flex items-center gap-2.5">
                    <KeyRound className="h-4 w-4 text-amber-400 shrink-0" />
                    <span>
                      <strong>Password Protection Not Enabled:</strong> Once password sign-in is enabled on the server, active device sessions and remote sign-out controls will appear here.
                    </span>
                  </div>
                ) : loadingSessions ? (
                  <LoadingSpinner
                    size="sm"
                    label="Loading active device sessions..."
                    className="py-6"
                  />
                ) : (
                  <div className="divide-y divide-slate-800/70 rounded-xl border border-slate-800 bg-slate-950/80">
                    {authSessions.map((sess) => (
                      <div
                        key={sess.id}
                        className="flex flex-wrap items-center justify-between gap-2 p-3 text-xs"
                      >
                        <div className="flex items-center gap-2.5">
                          <Smartphone className="h-4 w-4 text-emerald-400 shrink-0" />
                          <div>
                            <div className="font-bold text-white flex items-center gap-2">
                              <span>{sess.device_name}</span>
                              {sess.is_current && (
                                <span className="rounded bg-emerald-500/20 border border-emerald-500/30 px-1.5 py-0.2 text-[10px] font-bold text-emerald-300">
                                  Current Device
                                </span>
                              )}
                            </div>
                            <div className="select-text text-[11px] text-slate-400 font-mono">
                              IP: {sess.ip_address} • Last Active:{' '}
                              {formatDateTimeInTz(sess.last_seen_at, activeTz)} • Expires:{' '}
                              {formatDateTimeInTz(sess.expires_at, activeTz)}
                            </div>
                          </div>
                        </div>
                        <button
                          type="button"
                          disabled={revokingId === sess.id}
                          onClick={() => handleRevokeSession(sess.id, sess.is_current)}
                          className="inline-flex items-center gap-1 rounded-lg border border-rose-500/40 bg-rose-500/10 px-2.5 py-1 text-xs font-semibold text-rose-300 hover:bg-rose-500/20 transition"
                        >
                          {revokingId === sess.id ? (
                            <Loader2 className="h-3 w-3 animate-spin" />
                          ) : (
                            <Trash2 className="h-3 w-3" />
                          )}
                          {sess.is_current ? 'Logout' : 'Revoke'}
                        </button>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          )}
        </section>
      </div>

      {/* Single Floating Bottom Save Bar — Overlays at bottom without shifting page layout */}
      {(hasUnsavedConfigChanges || settingsSavedMsg || hasValidationErrors) && (
        <div className="fixed bottom-4 inset-x-3.5 sm:left-1/2 sm:right-auto sm:-translate-x-1/2 sm:w-full sm:max-w-lg z-40">
          <div
            className={`flex items-center justify-between gap-3 rounded-2xl border bg-slate-900/95 px-4 py-3 shadow-2xl backdrop-blur-md ${
              hasValidationErrors ? 'border-rose-500/60' : 'border-slate-700/90'
            }`}
          >
            <div className="min-w-0 text-xs font-semibold">
              {hasValidationErrors ? (
                <button
                  type="button"
                  onClick={() => focusFirstErrorTab(validationErrors)}
                  className="text-left text-rose-300 hover:text-rose-200 transition"
                >
                  Fix {errorKeys.length} validation error{errorKeys.length === 1 ? '' : 's'} before saving
                </button>
              ) : settingsSavedMsg ? (
                <span className="flex items-center gap-1.5 text-emerald-400">
                  <Check className="h-4 w-4 shrink-0" />
                  {settingsSavedMsg}
                </span>
              ) : (
                <span className="text-amber-300">
                  Unsaved configuration changes
                </span>
              )}
            </div>

            {(hasUnsavedConfigChanges || hasValidationErrors) && (
              <div className="flex items-center gap-2 shrink-0">
                <button
                  type="button"
                  onClick={() => {
                    setFormSettings(settings);
                    setServerFieldErrors({});
                  }}
                  className="rounded-xl border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-semibold text-slate-300 hover:bg-slate-700 hover:text-white transition"
                >
                  Reset
                </button>
                <button
                  type="button"
                  disabled={isSavingSettings || hasValidationErrors}
                  onClick={() => handleSaveSettings()}
                  className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-500 px-4 py-1.5 text-xs font-bold text-slate-950 shadow hover:bg-emerald-400 disabled:opacity-40 disabled:cursor-not-allowed transition"
                >
                  {isSavingSettings ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <Save className="h-3.5 w-3.5" />
                  )}
                  Save Changes
                </button>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
};
