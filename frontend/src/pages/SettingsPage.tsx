import React, { Suspense, useEffect, useMemo, useRef, useState } from 'react';
import { Bell, Bot, Check, Clock, Loader2, Save, ShieldAlert } from '../components/icons';
import {
  AiKeyHealth,
  AiProviderId,
  api,
  ApiValidationError,
  AppSettings,
  lazyNamed,
  MAX_CUSTOM_PROMPT_LEN,
  OpenRouterModel,
  RegisteredChannelItem,
  sanitizeSettingsPayload,
  SchedulerStatus,
  SupportedEventItem,
} from '../api';
import { LoadingSpinner } from '../components/LoadingSpinner';

const AiAdvisorSection = lazyNamed(() => import('./settings/AiAdvisorSection'), 'AiAdvisorSection');
const ChannelsSection = lazyNamed(() => import('./settings/ChannelsSection'), 'ChannelsSection');
const ScheduleSection = lazyNamed(() => import('./settings/ScheduleSection'), 'ScheduleSection');
const SecurityAlertsSection = lazyNamed(
  () => import('./settings/SecurityAlertsSection'),
  'SecurityAlertsSection'
);

const MODEL_ID_FORMAT_RE = /^[a-zA-Z0-9._-]+\/[a-zA-Z0-9._:@/-]+$/;
const FLEX_MODEL_ID_FORMAT_RE = /^[a-zA-Z0-9._:@/-]+$/;
const VALID_BASE_URL_RE = /^https?:\/\/[^\s/$.?#].[^\s]*$/i;
const LINE_USER_ID_RE = /^U[0-9a-fA-F]{32}$/;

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

const SETTINGS_NAV_ITEMS: Array<{
  id: SettingsSectionId;
  label: string;
  shortLabel: string;
  icon: React.FC<{ className?: string }>;
}> = [
  { id: 'ai', label: 'AI Advisor Model', shortLabel: 'AI Model', icon: Bot },
  { id: 'channels', label: 'Notification Plugins', shortLabel: 'Plugins', icon: Bell },
  { id: 'general', label: 'Timezone & Schedule', shortLabel: 'Schedule', icon: Clock },
  { id: 'security', label: 'Security & Alerts', shortLabel: 'Security', icon: ShieldAlert },
];

const SCALAR_SETTING_KEYS: (keyof AppSettings)[] = [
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

interface SettingsPageProps {
  activeSection: SettingsSectionId;
  onActiveSectionChange: (section: SettingsSectionId) => void;
  authSessionsVersion?: number;
  settings: AppSettings;
  scheduler: SchedulerStatus | null;
  supportedEvents: SupportedEventItem[];
  registeredChannels: RegisteredChannelItem[];
  coreSystemPrompt: string;
  aiKeyHealth?: Partial<Record<AiProviderId, AiKeyHealth>>;
  onUpdateAiKeyHealth?: (provider: AiProviderId, result: AiKeyHealth | null) => void;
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
  aiKeyHealth,
  onUpdateAiKeyHealth,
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
      const res = await api.getOpenRouterModels(force, prov, prov === 'custom' ? baseUrl : undefined);
      if (reqId !== modelsReqSeqRef.current) return;
      setModels(res.models || []);
      setModelsProvider(res.provider || prov);
    } catch (err) {
      if (reqId !== modelsReqSeqRef.current) return;
      console.error('Failed to load AI models:', err);
      setModels([]);
      setModelsProvider(prov);
    } finally {
      if (reqId === modelsReqSeqRef.current) setLoadingModels(false);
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
    const sortedJson = (arr?: string[]) => JSON.stringify([...(arr || [])].sort());
    return (
      SCALAR_SETTING_KEYS.some((k) => (formSettings[k] ?? '') !== (settings[k] ?? '')) ||
      Boolean((formSettings.ai_custom_api_key || '').trim()) ||
      Boolean(formSettings.clear_ai_custom_api_key) ||
      sortedJson(formSettings.subscribed_events) !== sortedJson(settings.subscribed_events) ||
      sortedJson(formSettings.event_channels) !== sortedJson(settings.event_channels) ||
      JSON.stringify(formSettings.market_schedules || {}) !==
        JSON.stringify(settings.market_schedules || {})
    );
  }, [formSettings, settings]);

  isDirtyRef.current = hasUnsavedConfigChanges;

  useEffect(() => {
    onDirtyChange(hasUnsavedConfigChanges);
  }, [hasUnsavedConfigChanges, onDirtyChange]);

  useEffect(() => {
    const handleBeforeUnload = (e: BeforeUnloadEvent) => {
      if (hasUnsavedConfigChanges) {
        e.preventDefault();
        e.returnValue = '';
      }
    };
    window.addEventListener('beforeunload', handleBeforeUnload);
    return () => window.removeEventListener('beforeunload', handleBeforeUnload);
  }, [hasUnsavedConfigChanges]);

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
    if (prov === 'custom' && !customUrl) {
      errs.ai_custom_base_url =
        'Base URL is required for a Custom OpenAI-compatible provider (e.g. https://api.example.com/v1).';
    } else if (customUrl && !VALID_BASE_URL_RE.test(customUrl)) {
      errs.ai_custom_base_url = 'Base URL must start with https:// or http://.';
    }

    const validateModelId = (val: string, required: boolean) => {
      if (!val) return required ? 'Briefing & Chat model ID is required.' : '';
      if (!modelRe.test(val)) {
        return isOpenRouter
          ? required
            ? "Invalid model ID format (expected 'provider/model-name', e.g. 'anthropic/claude-opus-4.6')."
            : "Invalid model ID format (expected 'provider/model-name', or leave blank to reuse Briefing model)."
          : required
          ? 'Invalid model ID format (letters, numbers, ".", "_", "-", ":", "/", "@" only).'
          : 'Invalid model ID format (or leave blank to reuse Briefing model).';
      }
      if (isOpenRouter && modelIdSet.size > 0 && !modelIdSet.has(val)) {
        return `Model '${val}' was not found in OpenRouter's live catalog.`;
      }
      return '';
    };

    const flagErr = validateModelId((formSettings.ai_flagship_model || '').trim(), true);
    if (flagErr) errs.ai_flagship_model = flagErr;
    const newsErr = validateModelId((formSettings.ai_news_model || '').trim(), false);
    if (newsErr) errs.ai_news_model = newsErr;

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
      ai: aiKeyHealth?.[activeProvider as AiProviderId]?.ok === false,
      channels: false,
      general: false,
      security: false,
    };
    for (const fieldKey of errorKeys) {
      const sec = FIELD_TO_SECTION[fieldKey];
      if (sec) map[sec] = true;
    }
    return map;
  }, [errorKeys, aiKeyHealth, activeProvider]);

  const focusFirstErrorTab = (errs: Record<string, string>) => {
    const firstKey = Object.keys(errs)[0];
    const targetTab = firstKey ? FIELD_TO_SECTION[firstKey] : undefined;
    if (targetTab && targetTab !== activeSection) onActiveSectionChange(targetTab);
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
      const res = await api.updateSettings(sanitizeSettingsPayload(formSettings));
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

  const pluginsToRender: RegisteredChannelItem[] = useMemo(
    () =>
      registeredChannels.length > 0 && registeredChannels[0].fields
        ? registeredChannels
        : [
            {
              id: 'line',
              label: 'LINE Messaging API',
              description:
                'Push daily pre-market briefings, receive security/system alerts, and interact via Rich Menu or 2-way AI chat.',
              configured: Boolean(formSettings.line_enabled && formSettings.line_user_id.trim()),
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
          ],
    [registeredChannels, formSettings]
  );

  const hasAnyChannelConfigured =
    pluginsToRender.some((c) => c.configured) ||
    Boolean(formSettings.line_enabled && formSettings.line_user_id.trim());

  const renderNavItems = (mobile: boolean) =>
    SETTINGS_NAV_ITEMS.map(({ id, label, shortLabel, icon: Icon }) => {
      const isActive = activeSection === id;
      return (
        <button
          key={id}
          type="button"
          onClick={() => onActiveSectionChange(id)}
          className={
            mobile
              ? `inline-flex shrink-0 items-center gap-1.5 rounded-xl border px-3 py-2 text-xs font-bold transition ${
                  isActive
                    ? 'border-emerald-500/50 bg-emerald-500 text-slate-950 shadow'
                    : 'border-slate-800 bg-slate-900/80 text-slate-300 hover:text-white'
                }`
              : `group flex w-full items-center gap-3 rounded-xl border-l-4 px-3.5 py-2.5 text-left text-xs sm:text-sm font-semibold transition ${
                  isActive
                    ? 'border-emerald-400 bg-slate-800/90 text-white shadow-sm'
                    : 'border-transparent text-slate-400 hover:bg-slate-900/70 hover:text-slate-200'
                }`
          }
        >
          <Icon
            className={
              mobile
                ? 'h-3.5 w-3.5'
                : `h-4 w-4 shrink-0 ${
                    isActive ? 'text-emerald-400' : 'text-slate-500 group-hover:text-slate-300'
                  }`
            }
          />
          {mobile ? (
            <>
              <span>{shortLabel}</span>
              {tabHasError[id] && <span className="h-2 w-2 rounded-full bg-rose-400 shrink-0" />}
            </>
          ) : (
            <div className="min-w-0 flex-1 row-b">
              <div className="truncate">{label}</div>
              {tabHasError[id] && <span className="h-2 w-2 rounded-full bg-rose-400 shrink-0" />}
            </div>
          )}
        </button>
      );
    });

  return (
    <div className="mx-auto max-w-6xl px-3.5 py-5 sm:px-6 pb-16">
      <div className="grid grid-cols-1 gap-6 md:grid-cols-12">
        <aside className="md:col-span-3">
          <div className="mb-2 hidden md:block px-2">
            <h1 className="text-sm font-bold kicker">Settings</h1>
          </div>
          <nav className="flex gap-1.5 overflow-x-auto pb-2 md:hidden">{renderNavItems(true)}</nav>
          <nav className="hidden md:flex md:flex-col md:space-y-1">{renderNavItems(false)}</nav>
        </aside>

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
                aiKeyHealth={aiKeyHealth}
                onUpdateAiKeyHealth={onUpdateAiKeyHealth}
                onChangeSettings={setFormSettings}
                onRefreshModels={() => loadModels(true, activeProvider, activeCustomBaseUrl)}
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
                activeTz={formSettings.user_timezone || 'UTC'}
                onChangeSettings={setFormSettings}
                onLoggedOutAll={onLoggedOutAll}
                onSubmit={handleSaveSettings}
              />
            )}
          </Suspense>
        </section>
      </div>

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
                  Fix {errorKeys.length} validation error{errorKeys.length === 1 ? '' : 's'} before
                  saving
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
              <div className="row shrink-0">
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
                  className="iflex rounded-xl bg-emerald-500 px-4 py-1.5 text-xs font-bold text-slate-950 shadow hover:bg-emerald-400 disabled:opacity-40 disabled:cursor-not-allowed transition"
                >
                  {isSavingSettings ? (
                    <Loader2 className="ico-sm animate-spin" />
                  ) : (
                    <Save className="ico-sm" />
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
