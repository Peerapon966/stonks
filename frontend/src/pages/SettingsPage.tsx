import React, { Suspense, lazy, useEffect, useMemo, useRef, useState } from 'react';
import {
  Bell,
  Bot,
  Check,
  Clock,
  Loader2,
  Save,
  ShieldAlert,
} from 'lucide-react';
import {
  api,
  ApiValidationError,
  AppSettings,
  OpenRouterModel,
  RegisteredChannelItem,
  SchedulerStatus,
  SupportedEventItem,
} from '../api';
import { LoadingSpinner } from '../components/LoadingSpinner';

const AiAdvisorSection = lazy(() =>
  import('./settings/AiAdvisorSection').then((m) => ({ default: m.AiAdvisorSection }))
);
const ChannelsSection = lazy(() =>
  import('./settings/ChannelsSection').then((m) => ({ default: m.ChannelsSection }))
);
const ScheduleSection = lazy(() =>
  import('./settings/ScheduleSection').then((m) => ({ default: m.ScheduleSection }))
);
const SecurityAlertsSection = lazy(() =>
  import('./settings/SecurityAlertsSection').then((m) => ({ default: m.SecurityAlertsSection }))
);

const MODEL_ID_FORMAT_RE = /^[a-zA-Z0-9._-]+\/[a-zA-Z0-9._:@/-]+$/;
const FLEX_MODEL_ID_FORMAT_RE = /^[a-zA-Z0-9._:@/-]+$/;
const VALID_BASE_URL_RE = /^https?:\/\/[^\s/$.?#].[^\s]*$/i;
const LINE_USER_ID_RE = /^U[0-9a-fA-F]{32}$/;
const MAX_CUSTOM_PROMPT_LEN = 4000;

export type SettingsSectionId = 'ai' | 'channels' | 'general' | 'security';

const FIELD_TO_SECTION: Record<string, SettingsSectionId> = {
  ai_provider: 'ai',
  ai_custom_base_url: 'ai',
  ai_custom_api_key: 'ai',
  ai_flagship_model: 'ai',
  ai_news_model: 'ai',
  enable_reasoning: 'ai',
  investor_level: 'ai',
  custom_advisor_prompt: 'ai',
  line_enabled: 'channels',
  line_user_id: 'channels',
  user_timezone: 'general',
  market_schedules: 'general',
  money_plan_weekly_digest_enabled: 'general',
  money_plan_weekly_day: 'general',
  money_plan_weekly_hour: 'general',
  money_plan_weekly_minute: 'general',
  money_plan_timezone: 'general',
  event_notifications_enabled: 'security',
  event_channels: 'security',
  subscribed_events: 'security',
};

interface SettingsNavItem {
  id: SettingsSectionId;
  label: string;
  shortLabel: string;
  icon: React.FC<{ className?: string }>;
}

const SETTINGS_NAV_ITEMS: SettingsNavItem[] = [
  {
    id: 'ai',
    label: 'AI Advisor Model',
    shortLabel: 'AI Model',
    icon: Bot,
  },
  {
    id: 'channels',
    label: 'Notification Plugins',
    shortLabel: 'Plugins',
    icon: Bell,
  },
  {
    id: 'general',
    label: 'Timezone & Schedule',
    shortLabel: 'Schedule',
    icon: Clock,
  },
  {
    id: 'security',
    label: 'Security & Alerts',
    shortLabel: 'Security',
    icon: ShieldAlert,
  },
];

interface SettingsPageProps {
  activeSection: SettingsSectionId;
  onActiveSectionChange: (section: SettingsSectionId) => void;
  authSessionsVersion?: number;
  settings: AppSettings;
  scheduler: SchedulerStatus | null;
  supportedEvents: SupportedEventItem[];
  registeredChannels: RegisteredChannelItem[];
  coreSystemPrompt: string;
  onDirtyChange: (isDirty: boolean) => void;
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
  authSessionsVersion = 0,
  settings,
  scheduler,
  supportedEvents,
  registeredChannels,
  coreSystemPrompt,
  onDirtyChange,
  onSettingsChanged,
  onLoggedOutAll,
}) => {
  const [formSettings, setFormSettings] = useState<AppSettings>(settings);
  const [models, setModels] = useState<OpenRouterModel[]>([]);
  const [modelsProvider, setModelsProvider] = useState<string>('');
  const [loadingModels, setLoadingModels] = useState(false);
  const [isSavingSettings, setIsSavingSettings] = useState(false);
  const [settingsSavedMsg, setSettingsSavedMsg] = useState<string | null>(null);
  const [serverFieldErrors, setServerFieldErrors] = useState<Record<string, string>>({});
  const isDirtyRef = useRef(false);
  const modelsReqSeqRef = useRef(0);

  useEffect(() => {
    if (!isDirtyRef.current) {
      setFormSettings(settings);
      setServerFieldErrors({});
    }
  }, [settings]);

  useEffect(() => {
    setServerFieldErrors({});
  }, [formSettings]);

  const activeProvider = formSettings.ai_provider || 'openrouter';
  const activeCustomBaseUrl = (formSettings.ai_custom_base_url || '').trim();

  const loadModels = async (
    force = false,
    providerOverride?: string,
    baseUrlOverride?: string
  ) => {
    const prov = providerOverride || activeProvider;
    const baseUrl = baseUrlOverride ?? activeCustomBaseUrl;
    const reqId = ++modelsReqSeqRef.current;
    setLoadingModels(true);
    if (modelsProvider && modelsProvider !== prov) {
      setModels([]);
      setModelsProvider('');
    }
    try {
      const res = await api.getOpenRouterModels(
        force,
        prov,
        prov === 'custom' ? baseUrl : undefined
      );
      if (reqId !== modelsReqSeqRef.current) return;
      setModels(res.models || []);
      setModelsProvider(res.provider || prov);
    } catch (err) {
      if (reqId !== modelsReqSeqRef.current) return;
      console.error('Failed to load AI models:', err);
      setModels([]);
      setModelsProvider(prov);
    } finally {
      if (reqId === modelsReqSeqRef.current) {
        setLoadingModels(false);
      }
    }
  };

  useEffect(() => {
    if (activeProvider === 'custom' && !VALID_BASE_URL_RE.test(activeCustomBaseUrl)) {
      setModels([]);
      setModelsProvider('custom');
      return;
    }
    loadModels(false, activeProvider, activeCustomBaseUrl);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeProvider]);

  const hasUnsavedConfigChanges = useMemo(() => {
    const scalarKeys: (keyof AppSettings)[] = [
      'ai_provider',
      'ai_custom_base_url',
      'ai_flagship_model',
      'ai_news_model',
      'enable_reasoning',
      'investor_level',
      'custom_advisor_prompt',
      'line_user_id',
      'line_enabled',
      'user_timezone',
      'event_notifications_enabled',
      'money_plan_weekly_digest_enabled',
      'money_plan_weekly_day',
      'money_plan_weekly_hour',
      'money_plan_weekly_minute',
      'money_plan_timezone',
    ];
    const scalarChanged = scalarKeys.some(
      (k) => (formSettings[k] ?? '') !== (settings[k] ?? '')
    );
    const keyChanged =
      Boolean((formSettings.ai_custom_api_key || '').trim()) ||
      Boolean(formSettings.clear_ai_custom_api_key);
    const evChanged =
      JSON.stringify([...(formSettings.subscribed_events || [])].sort()) !==
      JSON.stringify([...(settings.subscribed_events || [])].sort());
    const chChanged =
      JSON.stringify([...(formSettings.event_channels || [])].sort()) !==
      JSON.stringify([...(settings.event_channels || [])].sort());
    const mktChanged =
      JSON.stringify(formSettings.market_schedules || {}) !==
      JSON.stringify(settings.market_schedules || {});
    return scalarChanged || keyChanged || evChanged || chChanged || mktChanged;
  }, [formSettings, settings]);

  const isDirty = hasUnsavedConfigChanges;
  isDirtyRef.current = isDirty;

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

  const modelIdSet = useMemo(
    () => (modelsProvider === activeProvider ? new Set(models.map((m) => m.id)) : new Set<string>()),
    [models, modelsProvider, activeProvider]
  );

  const clientValidationErrors = useMemo(() => {
    const errs: Record<string, string> = {};
    const prov = formSettings.ai_provider || 'openrouter';
    const isOpenRouter = prov === 'openrouter';
    const modelRe = isOpenRouter ? MODEL_ID_FORMAT_RE : FLEX_MODEL_ID_FORMAT_RE;

    const customUrl = (formSettings.ai_custom_base_url || '').trim();
    if (prov === 'custom') {
      if (!customUrl) {
        errs.ai_custom_base_url =
          'Base URL is required for a Custom OpenAI-compatible provider (e.g. https://api.example.com/v1).';
      } else if (!VALID_BASE_URL_RE.test(customUrl)) {
        errs.ai_custom_base_url = 'Base URL must start with https:// or http://.';
      }
    } else if (customUrl && !VALID_BASE_URL_RE.test(customUrl)) {
      errs.ai_custom_base_url = 'Base URL must start with https:// or http://.';
    }

    const flagship = (formSettings.ai_flagship_model || '').trim();
    if (!flagship) {
      errs.ai_flagship_model = 'Briefing & Chat model ID is required.';
    } else if (!modelRe.test(flagship)) {
      errs.ai_flagship_model = isOpenRouter
        ? "Invalid model ID format (expected 'provider/model-name', e.g. 'anthropic/claude-opus-4.6')."
        : 'Invalid model ID format (letters, numbers, ".", "_", "-", ":", "/", "@" only).';
    } else if (isOpenRouter && modelIdSet.size > 0 && !modelIdSet.has(flagship)) {
      errs.ai_flagship_model = `Model '${flagship}' was not found in OpenRouter's live catalog.`;
    }

    const newsModel = (formSettings.ai_news_model || '').trim();
    if (newsModel) {
      if (!modelRe.test(newsModel)) {
        errs.ai_news_model = isOpenRouter
          ? "Invalid model ID format (expected 'provider/model-name', or leave blank to reuse Briefing model)."
          : 'Invalid model ID format (or leave blank to reuse Briefing model).';
      } else if (isOpenRouter && modelIdSet.size > 0 && !modelIdSet.has(newsModel)) {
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
      onActiveSectionChange(targetTab);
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
      const payloadToSave: Partial<AppSettings> = { ...formSettings };
      if (!payloadToSave.ai_custom_api_key?.trim()) {
        delete payloadToSave.ai_custom_api_key;
      }
      if (!payloadToSave.clear_ai_custom_api_key) {
        delete payloadToSave.clear_ai_custom_api_key;
      }
      const res = await api.updateSettings(payloadToSave);
      isDirtyRef.current = false;
      setFormSettings(res.settings);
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
    } finally {
      setIsSavingSettings(false);
    }
  };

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

  const activeTz = formSettings.user_timezone || 'UTC';

  return (
    <div className="mx-auto max-w-6xl px-3.5 py-5 sm:px-6 pb-16">
      <div className="grid grid-cols-1 gap-6 md:grid-cols-12">
        {/* Sidebar Navigation */}
        <aside className="md:col-span-3">
          <div className="mb-2 hidden md:block px-2">
            <h1 className="text-sm font-bold uppercase tracking-wider text-slate-400">
              Settings
            </h1>
          </div>

          <nav className="flex gap-1.5 overflow-x-auto pb-2 md:hidden">
            {SETTINGS_NAV_ITEMS.map((item) => {
              const Icon = item.icon;
              const isActive = activeSection === item.id;
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => onActiveSectionChange(item.id)}
                  className={`inline-flex shrink-0 items-center gap-1.5 rounded-xl border px-3 py-2 text-xs font-bold transition ${
                    isActive
                      ? 'border-emerald-500/50 bg-emerald-500 text-slate-950 shadow'
                      : 'border-slate-800 bg-slate-900/80 text-slate-300 hover:text-white'
                  }`}
                >
                  <Icon className="h-3.5 w-3.5" />
                  <span>{item.shortLabel}</span>
                  {tabHasError[item.id] && (
                    <span className="h-2 w-2 rounded-full bg-rose-400 shrink-0" />
                  )}
                </button>
              );
            })}
          </nav>

          <nav className="hidden md:flex md:flex-col md:space-y-1">
            {SETTINGS_NAV_ITEMS.map((item) => {
              const Icon = item.icon;
              const isActive = activeSection === item.id;
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => onActiveSectionChange(item.id)}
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
                      <span className="h-2 w-2 rounded-full bg-rose-400 shrink-0" />
                    )}
                  </div>
                </button>
              );
            })}
          </nav>
        </aside>

        {/* Active Section Content */}
        <section className="md:col-span-9 space-y-6">
          <Suspense
            fallback={
              <div className="flex min-h-[260px] items-center justify-center rounded-2xl border border-slate-800 bg-slate-900/75">
                <LoadingSpinner label="Loading settings..." />
              </div>
            }
          >
          {activeSection === 'ai' && (
            <AiAdvisorSection
              formSettings={formSettings}
              savedSettings={settings}
              models={models}
              loadingModels={loadingModels}
              coreSystemPrompt={coreSystemPrompt}
              validationErrors={validationErrors}
              onChangeSettings={setFormSettings}
              onRefreshModels={() =>
                loadModels(true, activeProvider, activeCustomBaseUrl)
              }
              onSubmit={handleSaveSettings}
            />
          )}

          {activeSection === 'channels' && (
            <ChannelsSection
              formSettings={formSettings}
              pluginsToRender={pluginsToRender}
              validationErrors={validationErrors}
              hasValidationErrors={hasValidationErrors}
              onChangeSettings={setFormSettings}
              onSettingsChanged={onSettingsChanged}
              onServerFieldErrors={setServerFieldErrors}
              onFocusFirstErrorTab={focusFirstErrorTab}
              onSubmit={handleSaveSettings}
            />
          )}

          {activeSection === 'general' && (
            <ScheduleSection
              formSettings={formSettings}
              scheduler={scheduler}
              validationErrors={validationErrors}
              onChangeSettings={setFormSettings}
              onSubmit={handleSaveSettings}
            />
          )}

          {activeSection === 'security' && (
            <SecurityAlertsSection
              formSettings={formSettings}
              pluginsToRender={pluginsToRender}
              supportedEvents={supportedEvents}
              hasAnyChannelConfigured={hasAnyChannelConfigured}
              authSessionsVersion={authSessionsVersion}
              activeTz={activeTz}
              onChangeSettings={setFormSettings}
              onLoggedOutAll={onLoggedOutAll}
              onSubmit={handleSaveSettings}
            />
          )}
          </Suspense>
        </section>
      </div>

      {/* Floating Bottom Save Bar */}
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
                <span className="text-amber-300">Unsaved configuration changes</span>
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
