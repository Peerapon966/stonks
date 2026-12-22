import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertCircle,
  Bot,
  Check,
  CheckCircle2,
  Eye,
  KeyRound,
  Loader2,
  Pencil,
  RefreshCw,
  Server,
} from '../../components/icons';
import {
  AiKeyHealth,
  AiProviderId,
  AiProviderModelPair,
  api,
  AppSettings,
  InvestorLevel,
  MAX_CUSTOM_PROMPT_LEN,
  OpenRouterModel,
} from '../../api';
import { SearchInput } from '../../components/FilterControls';
import { LoadingSpinner } from '../../components/LoadingSpinner';

interface ProviderOption {
  id: AiProviderId;
  label: string;
  endpointHint: string;
  endpointLabel: string;
  endpointUrl: string;
  keyLabel: string;
  keyPlaceholder: string;
  modelPlaceholder: string;
  defaultFlagship: string;
  description: string;
}

const AI_PROVIDER_OPTIONS: ProviderOption[] = [
  {
    id: 'openrouter',
    label: 'OpenRouter',
    endpointHint: 'openrouter.ai/api/v1',
    endpointLabel: 'OpenRouter Endpoint',
    endpointUrl: 'https://openrouter.ai/api/v1',
    keyLabel: 'OpenRouter API Key',
    keyPlaceholder: 'Paste your OpenRouter API key (sk-or-...)...',
    modelPlaceholder: 'e.g. anthropic/claude-opus-4.6',
    defaultFlagship: 'anthropic/claude-opus-4.6',
    description: '200+ models (Claude, Gemini, GPT, DeepSeek, Nemotron) via one key.',
  },
  {
    id: 'opencode',
    label: 'OpenCode Zen',
    endpointHint: 'opencode.ai/zen/v1',
    endpointLabel: 'OpenCode Zen Endpoint',
    endpointUrl: 'https://opencode.ai/zen/v1',
    keyLabel: 'OpenCode API Key',
    keyPlaceholder: 'Paste your OpenCode Console API key...',
    modelPlaceholder: 'e.g. glm-5.3-flash or glm-5.3',
    defaultFlagship: 'glm-5.3-flash',
    description: 'GLM-5.3-Flash (Vision + 1M context), GLM-5.4 & Zen catalog.',
  },
  {
    id: 'custom',
    label: 'Custom OpenAI API',
    endpointHint: 'Any /v1 endpoint',
    endpointLabel: 'Custom OpenAI-Compatible Base URL',
    endpointUrl: '',
    keyLabel: 'Provider API Key',
    keyPlaceholder: 'Paste your provider API key...',
    modelPlaceholder: 'e.g. glm-5.3-flash',
    defaultFlagship: '',
    description: 'Bring your own OpenAI-compatible provider (Z.ai, DeepSeek, vLLM, Ollama).',
  },
];

const PROVIDER_BY_ID = Object.fromEntries(
  AI_PROVIDER_OPTIONS.map((o) => [o.id, o])
) as Record<AiProviderId, ProviderOption>;

const INVESTOR_LEVEL_OPTIONS: Array<{ id: InvestorLevel; label: string; description: string }> = [
  { id: 'beginner', label: 'Beginner', description: 'Plain everyday language — no raw Wall Street jargon like RSI or SMA.' },
  { id: 'intermediate', label: 'Intermediate', description: 'Balanced investing terms with quick plain-English explanations.' },
  { id: 'pro', label: 'Pro / Technical', description: 'Full depth: RSI, SMAs, valuation multiples, macro yields & Bull/Bear analysis.' },
];

const fieldBorder = (hasErr?: string, okFocus = 'focus:border-emerald-400') =>
  hasErr ? 'border-rose-500/80 focus:border-rose-400' : `border-slate-700 ${okFocus}`;

const ChoiceCard: React.FC<{
  active: boolean;
  title: string;
  subMono?: string;
  description: string;
  dotTitle?: string;
  dotClass?: string;
  onClick: () => void;
}> = ({ active, title, subMono, description, dotTitle, dotClass = 'bg-emerald-400', onClick }) => (
  <button
    type="button"
    onClick={onClick}
    className={`rounded-xl border p-3 text-left transition ${
      active
        ? 'border-emerald-500/60 bg-emerald-500/15 text-white'
        : 'border-slate-800 bg-slate-950/70 text-slate-300 hover:border-slate-700 hover:text-white'
    }`}
  >
    <div className="row-b">
      <span className="text-xs font-bold">{title}</span>
      <div className="flex items-center gap-1.5 shrink-0">
        {dotTitle && <span className={`h-2 w-2 rounded-full ${dotClass}`} title={dotTitle} />}
        {active && <Check className="ico-sm text-emerald-400 shrink-0" />}
      </div>
    </div>
    {subMono && <div className="mt-0.5 font-mono t10 text-emerald-300/80 truncate">{subMono}</div>}
    <p className="mt-1 t11 leading-snug text-slate-400">{description}</p>
  </button>
);

const ModelTargetCard: React.FC<{
  title: string;
  isActive: boolean;
  value: string;
  placeholder: string;
  hint: string;
  error?: string;
  onFocusSelect: () => void;
  onChange: (val: string) => void;
  extraAction?: React.ReactNode;
}> = ({ title, isActive, value, placeholder, hint, error, onFocusSelect, onChange, extraAction }) => (
  <div
    onClick={onFocusSelect}
    className={`rounded-xl border p-3 transition cursor-pointer ${
      isActive ? 'border-emerald-500/60 bg-emerald-500/5' : 'border-slate-800 bg-slate-950/60 hover:border-slate-700'
    }`}
  >
    <div className="row-b mb-1.5">
      <label className="text-xs font-bold text-slate-200">{title}</label>
      <div className="flex items-center gap-1.5">
        {extraAction}
        {isActive && (
          <span className="rounded bg-emerald-500/20 px-1.5 py-0.5 t10 font-bold text-emerald-300">
            Picking below
          </span>
        )}
      </div>
    </div>
    <input
      type="text"
      value={value}
      onFocus={onFocusSelect}
      onChange={(e) => onChange(e.target.value)}
      placeholder={placeholder}
      className={`w-full rounded-lg border bg-slate-950 px-2.5 py-1.5 text-xs font-mono text-emerald-300 placeholder-slate-500 focus:outline-none ${fieldBorder(error)}`}
    />
    {error ? (
      <p className="mt-1 t11 font-medium text-rose-400">{error}</p>
    ) : (
      <p className="mt-1 t10 text-slate-500">{hint}</p>
    )}
  </div>
);

interface AiAdvisorSectionProps {
  formSettings: AppSettings;
  savedSettings: AppSettings;
  models: OpenRouterModel[];
  loadingModels: boolean;
  coreSystemPrompt: string;
  validationErrors: Record<string, string>;
  aiKeyHealth?: Partial<Record<AiProviderId, AiKeyHealth>>;
  onUpdateAiKeyHealth?: (provider: AiProviderId, result: AiKeyHealth | null) => void;
  onChangeSettings: (next: AppSettings) => void;
  onRefreshModels: () => void;
  onSubmit: (e: React.FormEvent) => void;
}

export const AiAdvisorSection: React.FC<AiAdvisorSectionProps> = ({
  formSettings,
  savedSettings,
  models,
  loadingModels,
  coreSystemPrompt,
  validationErrors,
  aiKeyHealth,
  onUpdateAiKeyHealth,
  onChangeSettings,
  onRefreshModels,
  onSubmit,
}) => {
  const [modelSearch, setModelSearch] = useState('');
  const [activeModelTarget, setActiveModelTarget] = useState<'briefing' | 'news'>('briefing');
  const [isEditingKey, setIsEditingKey] = useState(false);
  const [isTestingKey, setIsTestingKey] = useState(false);
  const [checkingProviders, setCheckingProviders] = useState<Partial<Record<AiProviderId, boolean>>>({});
  const [keyTestResult, setKeyTestResult] = useState<AiKeyHealth | null>(null);
  const inFlightProvidersRef = useRef<Set<AiProviderId>>(new Set());

  const filteredModels = useMemo(() => {
    const q = modelSearch.trim().toLowerCase();
    return (q ? models.filter((m) => m.id.toLowerCase().includes(q) || m.name.toLowerCase().includes(q)) : models).slice(0, 80);
  }, [models, modelSearch]);

  const activeProvider: AiProviderId = formSettings.ai_provider || 'openrouter';
  const provMeta = PROVIDER_BY_ID[activeProvider];
  const providerKeyStatus = formSettings.ai_provider_key_status?.[activeProvider];
  const hasSavedOverride =
    Boolean(providerKeyStatus?.has_saved_override ?? formSettings.ai_custom_api_key_set) &&
    !formSettings.clear_ai_custom_api_key;
  const hasServerKey = Boolean(
    providerKeyStatus?.has_server_key ??
      (activeProvider === 'openrouter'
        ? formSettings.openrouter_server_ready
        : activeProvider === 'opencode'
        ? formSettings.opencode_server_ready
        : false)
  );
  const isKeyActive = hasSavedOverride || hasServerKey;
  const typedKey = (formSettings.ai_custom_api_key || '').trim();
  const showKeyInput = !isKeyActive || isEditingKey || Boolean(validationErrors.ai_custom_api_key);
  const savedProviderHealth =
    !typedKey && !formSettings.clear_ai_custom_api_key ? aiKeyHealth?.[activeProvider] : undefined;
  const effectiveKeyResult = keyTestResult ?? savedProviderHealth ?? null;
  const isInvalidKey = effectiveKeyResult?.ok === false;
  const isVerifiedKey = effectiveKeyResult?.ok === true;
  const isCheckingKey = isTestingKey || Boolean(checkingProviders[activeProvider]);

  useEffect(() => {
    setIsEditingKey(false);
    setKeyTestResult(null);
  }, [activeProvider, formSettings.ai_provider_key_status]);

  useEffect(() => {
    const customUrl = (formSettings.ai_custom_base_url || '').trim();
    for (const opt of AI_PROVIDER_OPTIONS) {
      const pid = opt.id;
      const configured = Boolean(formSettings.ai_provider_key_status?.[pid]?.active);
      if (
        !configured ||
        aiKeyHealth?.[pid] ||
        inFlightProvidersRef.current.has(pid) ||
        (pid === 'custom' && !customUrl)
      ) {
        continue;
      }
      inFlightProvidersRef.current.add(pid);
      setCheckingProviders((prev) => ({ ...prev, [pid]: true }));
      const modelHint =
        (formSettings.ai_provider_models?.[pid]?.flagship ||
          (pid === activeProvider ? formSettings.ai_flagship_model : '') ||
          '').trim() || undefined;
      api
        .testAiProvider({
          ai_provider: pid,
          ai_custom_base_url: pid === 'custom' ? customUrl : '',
          ai_flagship_model: modelHint,
        })
        .then((res) => {
          onUpdateAiKeyHealth?.(pid, {
            ok: Boolean(res.ok),
            text: res.ok ? res.message || 'API key verified.' : res.error || 'API key verification failed.',
          });
        })
        .catch(() => {
          // Ignore transient background check errors; manual Test key remains available
        })
        .finally(() => {
          inFlightProvidersRef.current.delete(pid);
          setCheckingProviders((prev) => ({ ...prev, [pid]: false }));
        });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [formSettings.ai_provider_key_status, aiKeyHealth]);

  const handleTestKey = async () => {
    if (isTestingKey) return;
    setIsTestingKey(true);
    setKeyTestResult(null);
    try {
      const res = await api.testAiProvider({
        ai_provider: activeProvider,
        ai_custom_base_url: formSettings.ai_custom_base_url || '',
        ai_custom_api_key: typedKey || undefined,
        ai_flagship_model: (formSettings.ai_flagship_model || '').trim() || undefined,
        clear_ai_custom_api_key: Boolean(formSettings.clear_ai_custom_api_key) || undefined,
      });
      const result: AiKeyHealth = {
        ok: Boolean(res.ok),
        text: res.ok ? res.message || 'API key verified.' : res.error || 'API key verification failed.',
      };
      setKeyTestResult(result);
      if (!typedKey && !formSettings.clear_ai_custom_api_key) onUpdateAiKeyHealth?.(activeProvider, result);
    } catch (err) {
      setKeyTestResult({ ok: false, text: err instanceof Error ? err.message : 'Failed to test API key.' });
    } finally {
      setIsTestingKey(false);
    }
  };

  const buildUpdatedProviderModelsMap = (
    provider: AiProviderId,
    flagship: string,
    news: string
  ): Record<AiProviderId, AiProviderModelPair> => {
    const pick = (p: AiProviderId) =>
      formSettings.ai_provider_models?.[p] || savedSettings.ai_provider_models?.[p] || { flagship: '', news: '' };
    return { openrouter: pick('openrouter'), opencode: pick('opencode'), custom: pick('custom'), [provider]: { flagship, news } };
  };

  const handleModelFieldsChange = (nextFlagship: string, nextNews: string) =>
    onChangeSettings({
      ...formSettings,
      ai_flagship_model: nextFlagship,
      ai_news_model: nextNews,
      ai_provider_models: buildUpdatedProviderModelsMap(activeProvider, nextFlagship, nextNews),
    });

  useEffect(() => {
    if (activeProvider === 'custom' && !(formSettings.ai_flagship_model || '').trim() && models.length > 0) {
      handleModelFieldsChange(models[0].id, formSettings.ai_news_model || '');
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeProvider, models]);

  const handleSelectProvider = (nextProvider: AiProviderId) => {
    if (nextProvider === activeProvider) return;
    const updatedMap = buildUpdatedProviderModelsMap(
      activeProvider,
      formSettings.ai_flagship_model || '',
      formSettings.ai_news_model || ''
    );
    const remembered =
      updatedMap[nextProvider]?.flagship || updatedMap[nextProvider]?.news
        ? updatedMap[nextProvider]
        : savedSettings.ai_provider_models?.[nextProvider];
    let nextFlagship = remembered?.flagship || '';
    let nextNews = remembered?.news || '';
    if (!nextFlagship) {
      if (nextProvider === (savedSettings.ai_provider || 'openrouter') && savedSettings.ai_flagship_model) {
        nextFlagship = savedSettings.ai_flagship_model;
        nextNews = savedSettings.ai_news_model || '';
      } else {
        nextFlagship = PROVIDER_BY_ID[nextProvider].defaultFlagship;
      }
    }
    setModelSearch('');
    setIsEditingKey(false);
    setKeyTestResult(null);
    onChangeSettings({
      ...formSettings,
      ai_provider: nextProvider,
      ai_custom_api_key: '',
      clear_ai_custom_api_key: false,
      ai_flagship_model: nextFlagship,
      ai_news_model: nextNews,
      ai_provider_models: { ...updatedMap, [nextProvider]: { flagship: nextFlagship, news: nextNews } },
    });
  };

  return (
    <form
      onSubmit={onSubmit}
      className="rounded-2xl border border-slate-800 bg-slate-900/75 p-4 sm:p-6 shadow-xl space-y-5"
    >
      <div>
        <h2 className="text-base sm:text-lg font-bold text-white row">
          <Bot className="h-5 w-5 text-emerald-400" />
          AI Advisor Provider &amp; Models
        </h2>
        <p className="text-xs text-slate-400 mt-0.5">
          Choose your AI provider and reasoning/vision model for daily briefings, Money Plan reviews,
          and interactive chat.
        </p>
      </div>

      <div className="space-y-3">
        <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-3">
          {AI_PROVIDER_OPTIONS.map((opt) => {
            const provHealth = aiKeyHealth?.[opt.id];
            const provActive = Boolean(formSettings.ai_provider_key_status?.[opt.id]?.active);
            const dotTitle =
              provHealth?.ok === false
                ? 'Invalid API key'
                : provHealth?.ok === true
                ? 'API key verified'
                : provActive
                ? 'Verifying API key...'
                : undefined;
            const dotClass =
              provHealth?.ok === false
                ? 'bg-rose-500'
                : provHealth?.ok === true
                ? 'bg-emerald-400'
                : 'bg-slate-400 animate-pulse';
            return (
              <ChoiceCard
                key={opt.id}
                active={activeProvider === opt.id}
                title={opt.label}
                subMono={opt.endpointHint}
                description={opt.description}
                dotTitle={dotTitle}
                dotClass={dotClass}
                onClick={() => handleSelectProvider(opt.id)}
              />
            );
          })}
        </div>

        <div className={`box bg-slate-950/75 p-3.5 space-y-3 ${isInvalidKey ? 'border-rose-500/45' : ''}`}>
          {activeProvider === 'custom' ? (
            <div>
              <label className="mb-1 flex items-center gap-1.5 text-xs font-bold text-slate-200">
                <Server className="ico-sm text-sky-400" />
                {provMeta.endpointLabel}
              </label>
              <input
                type="url"
                value={formSettings.ai_custom_base_url || ''}
                onChange={(e) => {
                  setKeyTestResult(null);
                  onChangeSettings({ ...formSettings, ai_custom_base_url: e.target.value });
                }}
                placeholder="https://api.example.com/v1"
                className={`w-full rounded-lg border bg-slate-950 px-3 py-2 text-xs font-mono text-sky-300 placeholder-slate-500 focus:outline-none ${fieldBorder(
                  validationErrors.ai_custom_base_url,
                  'focus:border-sky-400'
                )}`}
              />
              {validationErrors.ai_custom_base_url ? (
                <p className="mt-1 t11 font-medium text-rose-400">{validationErrors.ai_custom_base_url}</p>
              ) : (
                <p className="mt-1 t10 text-slate-500">
                  Enter the base URL ending in <code className="text-slate-300">/v1</code> (Stonks calls{' '}
                  <code className="text-slate-300">/chat/completions</code> and <code className="text-slate-300">/models</code>).
                </p>
              )}
            </div>
          ) : (
            <div className="row-bw text-xs">
              <span className="iflex font-semibold text-slate-200">
                <Server className="ico-sm text-emerald-400" />
                {provMeta.endpointLabel}
              </span>
              <code className="rounded bg-slate-900 px-2 py-0.5 font-mono t11 text-emerald-300 border border-slate-800">
                {provMeta.endpointUrl}
              </code>
            </div>
          )}

          <div className="border-t border-slate-800/80 pt-3 space-y-2.5">
            <div className="row-bw">
              <div className="row">
                <KeyRound className="ico-sm text-amber-400 shrink-0" />
                <span className="text-xs font-bold text-slate-200">{provMeta.keyLabel}</span>
                {isCheckingKey ? (
                  <span className="inline-flex items-center gap-1 rounded-full border border-slate-700 bg-slate-800/80 px-2 py-0.5 t10 font-bold text-slate-300">
                    <Loader2 className="h-2.5 w-2.5 animate-spin" />
                    Checking...
                  </span>
                ) : isInvalidKey ? (
                  <span className="inline-flex items-center gap-1 rounded-full border border-rose-500/45 bg-rose-500/15 px-2 py-0.5 t10 font-bold text-rose-300">
                    <AlertCircle className="h-3 w-3 text-rose-400" />
                    Invalid key
                  </span>
                ) : isVerifiedKey ? (
                  <span className="inline-flex items-center gap-1 rounded-full border border-emerald-500/35 bg-emerald-500/15 px-2 py-0.5 t10 font-bold text-emerald-300">
                    <CheckCircle2 className="h-3 w-3 text-emerald-400" />
                    Verified
                  </span>
                ) : isKeyActive ? (
                  <span className="inline-flex items-center gap-1 rounded-full border border-emerald-500/35 bg-emerald-500/15 px-2 py-0.5 t10 font-bold text-emerald-300">
                    <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" />
                    Active
                  </span>
                ) : (
                  <span className="rounded-full border border-amber-500/35 bg-amber-500/15 px-2 py-0.5 t10 font-bold text-amber-300">
                    Not set
                  </span>
                )}
              </div>

              <div className="row-w">
                {(isKeyActive || Boolean((formSettings.ai_custom_api_key || '').trim())) && (
                  <button
                    type="button"
                    disabled={isTestingKey}
                    onClick={handleTestKey}
                    className="iflex btn-dark px-2.5 py-1 t11 font-semibold text-slate-200 hover:border-emerald-500/50 hover:text-emerald-300 disabled:opacity-50 transition"
                  >
                    {isTestingKey ? <Loader2 className="h-3 w-3 animate-spin" /> : <CheckCircle2 className="h-3 w-3 text-emerald-400" />}
                    <span>{isTestingKey ? 'Testing...' : 'Test key'}</span>
                  </button>
                )}
                {isKeyActive && !showKeyInput && (
                  <button
                    type="button"
                    onClick={() => {
                      setIsEditingKey(true);
                      setKeyTestResult(null);
                    }}
                    className="iflex btn-dark px-2.5 py-1 t11 font-semibold text-slate-200 hover:border-slate-500 hover:text-white transition"
                  >
                    <Pencil className="h-3 w-3" />
                    <span>Edit key</span>
                  </button>
                )}
              </div>
            </div>

            {showKeyInput && (
              <div className="space-y-2">
                <input
                  type="password"
                  autoComplete="off"
                  value={formSettings.ai_custom_api_key || ''}
                  onChange={(e) => {
                    setKeyTestResult(null);
                    onChangeSettings({ ...formSettings, ai_custom_api_key: e.target.value, clear_ai_custom_api_key: false });
                  }}
                  placeholder={provMeta.keyPlaceholder}
                  className={`w-full rounded-lg border bg-slate-950 px-3 py-2 text-xs font-mono text-white placeholder-slate-500 focus:outline-none ${fieldBorder(
                    validationErrors.ai_custom_api_key
                  )}`}
                />
                {validationErrors.ai_custom_api_key && (
                  <p className="t11 font-medium text-rose-400">{validationErrors.ai_custom_api_key}</p>
                )}
                <div className="row-bw t11">
                  <span className="t10 text-slate-500">
                    Verified automatically before saving — stored securely on your private server.
                  </span>
                  <div className="flex items-center gap-3">
                    {hasSavedOverride && (
                      <button
                        type="button"
                        onClick={() => {
                          setKeyTestResult(null);
                          setIsEditingKey(false);
                          onChangeSettings({ ...formSettings, ai_custom_api_key: '', clear_ai_custom_api_key: true });
                        }}
                        className="text-rose-400 hover:text-rose-300 underline"
                      >
                        {hasServerKey ? 'Revert to server key' : 'Remove key'}
                      </button>
                    )}
                    {isKeyActive && (
                      <button
                        type="button"
                        onClick={() => {
                          setIsEditingKey(false);
                          setKeyTestResult(null);
                          onChangeSettings({ ...formSettings, ai_custom_api_key: '', clear_ai_custom_api_key: false });
                        }}
                        className="text-slate-400 hover:text-slate-200 underline"
                      >
                        Cancel
                      </button>
                    )}
                  </div>
                </div>
              </div>
            )}

            {(keyTestResult || isInvalidKey) && effectiveKeyResult && (
              <div
                className={`flex items-start gap-2 rounded-lg border px-2.5 py-2 t11 ${
                  effectiveKeyResult.ok
                    ? 'border-emerald-500/35 bg-emerald-500/10 text-emerald-200'
                    : 'border-rose-500/40 bg-rose-500/10 text-rose-200'
                }`}
              >
                {effectiveKeyResult.ok ? (
                  <CheckCircle2 className="ico-sm text-emerald-400 shrink-0 mt-0.5" />
                ) : (
                  <AlertCircle className="ico-sm text-rose-400 shrink-0 mt-0.5" />
                )}
                <div className="space-y-0.5">
                  <div>{effectiveKeyResult.text}</div>
                  {!effectiveKeyResult.ok && hasServerKey && !hasSavedOverride && !typedKey && (
                    <div className="t10 text-rose-300/80">
                      Configured via server <code className="font-mono">.env</code> &mdash; update <code className="font-mono">.env</code> or click &ldquo;Edit key&rdquo; to override.
                    </div>
                  )}
                </div>
              </div>
            )}
          </div>
        </div>
      </div>

      <div className="space-y-3">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <ModelTargetCard
            title="Briefing & Chat Model"
            isActive={activeModelTarget === 'briefing'}
            value={formSettings.ai_flagship_model}
            placeholder={provMeta.modelPlaceholder}
            hint="Used for daily portfolio advice, Money Plan CFO & interactive chat."
            error={validationErrors.ai_flagship_model}
            onFocusSelect={() => setActiveModelTarget('briefing')}
            onChange={(val) => handleModelFieldsChange(val, formSettings.ai_news_model || '')}
          />
          <ModelTargetCard
            title="News Summarizer Model"
            isActive={activeModelTarget === 'news'}
            value={formSettings.ai_news_model || ''}
            placeholder="Same as Briefing & Chat (default)"
            hint="Optional fast/cheap model for Refresh News. Leave blank to reuse Briefing model."
            error={validationErrors.ai_news_model}
            onFocusSelect={() => setActiveModelTarget('news')}
            onChange={(val) => handleModelFieldsChange(formSettings.ai_flagship_model, val)}
            extraAction={
              formSettings.ai_news_model ? (
                <button
                  type="button"
                  onClick={(e) => {
                    e.stopPropagation();
                    handleModelFieldsChange(formSettings.ai_flagship_model, '');
                  }}
                  className="t10 text-slate-400 hover:text-rose-300 underline"
                >
                  Use same
                </button>
              ) : undefined
            }
          />
        </div>

        <div className="box bg-slate-950/90 p-2.5">
          <div className="mb-2 row-bw">
            <span className="t11 text-slate-400">
              Click a model to set{' '}
              <strong className="text-emerald-300">
                {activeModelTarget === 'briefing' ? 'Briefing & Chat Model' : 'News Summarizer Model'}
              </strong>
            </span>
            <button
              type="button"
              onClick={onRefreshModels}
              className="inline-flex items-center gap-1 t11 text-emerald-400 hover:text-emerald-300"
            >
              <RefreshCw className={`h-3 w-3 ${loadingModels ? 'animate-spin' : ''}`} />
              Refresh Live Catalog
            </button>
          </div>

          <SearchInput
            value={modelSearch}
            onChange={setModelSearch}
            placeholder={
              activeProvider === 'opencode'
                ? 'Filter OpenCode Zen models (e.g. glm, flash, free)...'
                : 'Filter live models (e.g. claude, gemini, glm, gpt, deepseek, free)...'
            }
            className="relative mb-2"
            inputClassName="w-full rounded-lg border border-slate-800 bg-slate-900 pl-8 pr-7 py-1.5 text-xs text-slate-200 placeholder-slate-500 focus:border-emerald-500/60 focus:outline-none"
          />

          <div className="max-h-64 overflow-y-auto space-y-1">
            {loadingModels && filteredModels.length === 0 ? (
              <LoadingSpinner size="sm" label="Loading live model catalog..." className="py-8" />
            ) : filteredModels.length === 0 ? (
              <div className="py-6 text-center text-xs text-slate-500">
                {activeProvider === 'custom'
                  ? 'Enter your Base URL and click Refresh Live Catalog, or type any model ID directly above.'
                  : 'No models matched your search — you can also type a model ID directly above.'}
              </div>
            ) : (
              filteredModels.map((m) => {
                const isBrief = formSettings.ai_flagship_model === m.id;
                const isNews = (formSettings.ai_news_model || '') === m.id;
                const isSelected = activeModelTarget === 'briefing' ? isBrief : isNews;
                return (
                  <button
                    key={m.id}
                    type="button"
                    onClick={() =>
                      activeModelTarget === 'briefing'
                        ? handleModelFieldsChange(m.id, formSettings.ai_news_model || '')
                        : handleModelFieldsChange(formSettings.ai_flagship_model, m.id)
                    }
                    className={`w-full row-b rounded-lg px-2.5 py-1.5 text-left text-xs transition ${
                      isSelected ? 'bg-emerald-500/20 border border-emerald-500/40 text-white' : 'hover:bg-slate-900 text-slate-300'
                    }`}
                  >
                    <div className="min-w-0 pr-2">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="font-mono font-semibold text-slate-100 truncate">{m.id}</span>
                        {m.supports_vision && (
                          <span
                            title="Supports chart / image attachments in chat"
                            className="inline-flex shrink-0 items-center gap-0.5 rounded bg-violet-500/20 px-1.5 py-0.5 text-[9px] font-bold uppercase text-violet-300"
                          >
                            <Eye className="h-2.5 w-2.5" />
                            Vision
                          </span>
                        )}
                        {isBrief && (
                          <span className="shrink-0 rounded bg-emerald-500/20 px-1 py-0.5 text-[9px] font-bold uppercase text-emerald-300">
                            Brief
                          </span>
                        )}
                        {isNews && (
                          <span className="shrink-0 rounded bg-sky-500/20 px-1 py-0.5 text-[9px] font-bold uppercase text-sky-300">
                            News
                          </span>
                        )}
                      </div>
                      <div className="t10 text-slate-400 truncate">{m.name}</div>
                    </div>
                    {activeProvider === 'openrouter' && (
                      <div className="shrink-0 text-right font-mono t10 text-slate-400">
                        <div>In: ${m.prompt_price_per_m}/M</div>
                        <div>Out: ${m.completion_price_per_m}/M</div>
                      </div>
                    )}
                  </button>
                );
              })
            )}
          </div>
        </div>
      </div>

      <div className="flex items-center justify-between subcard p-3">
        <div>
          <div className="text-xs font-semibold text-white">Enable Extended Thinking / High Reasoning</div>
          <div className="t11 text-slate-400">
            Instructs reasoning-capable frontier models to stress-test Bull vs. Bear scenarios before advising.
          </div>
        </div>
        <input
          type="checkbox"
          checked={formSettings.enable_reasoning}
          onChange={(e) => onChangeSettings({ ...formSettings, enable_reasoning: e.target.checked })}
          className="h-4 w-4 accent-emerald-500"
        />
      </div>

      <div className="space-y-2 border-t border-slate-800/80 pt-4">
        <div>
          <label className="block text-xs font-bold uppercase tracking-wider text-slate-300">
            Investment Experience Level
          </label>
          <p className="t11 text-slate-400 mt-0.5">
            Controls how simply or technically the AI explains news, daily advice, and chat answers.
          </p>
        </div>
        <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
          {INVESTOR_LEVEL_OPTIONS.map((opt) => (
            <ChoiceCard
              key={opt.id}
              active={(formSettings.investor_level || 'beginner') === opt.id}
              title={opt.label}
              description={opt.description}
              onClick={() => onChangeSettings({ ...formSettings, investor_level: opt.id })}
            />
          ))}
        </div>
      </div>

      <div className="space-y-2 border-t border-slate-800/80 pt-4">
        <div>
          <label className="block text-xs font-bold uppercase tracking-wider text-slate-300">
            Your Additional Prompt / Advisor Instructions
          </label>
          <p className="t11 text-slate-400 mt-0.5">
            Packed together with the server&apos;s core prompt for every daily briefing and chat.
          </p>
        </div>
        <textarea
          rows={4}
          value={formSettings.custom_advisor_prompt || ''}
          onChange={(e) => onChangeSettings({ ...formSettings, custom_advisor_prompt: e.target.value })}
          placeholder="e.g. Answer concisely in casual English (or Thai). Focus on revenue durability, FCF margins, and earnings catalysts."
          className={`w-full rounded-xl border bg-slate-950 px-3 py-2.5 text-xs sm:text-sm text-white placeholder-slate-500 focus:outline-none ${fieldBorder(
            validationErrors.custom_advisor_prompt,
            'focus:border-emerald-500'
          )}`}
        />
        {validationErrors.custom_advisor_prompt ? (
          <p className="t11 font-medium text-rose-400">{validationErrors.custom_advisor_prompt}</p>
        ) : (formSettings.custom_advisor_prompt || '').length > 3000 ? (
          <p className="t11 text-slate-400 text-right font-mono">
            {(formSettings.custom_advisor_prompt || '').length.toLocaleString()} /{' '}
            {MAX_CUSTOM_PROMPT_LEN.toLocaleString()}
          </p>
        ) : null}

        {coreSystemPrompt && (
          <details className="rounded-xl border border-slate-800/80 bg-slate-950/60 p-3">
            <summary className="cursor-pointer text-xs font-semibold text-slate-400 hover:text-slate-200">
              Inspect Server Core System Prompt (Read-Only)
            </summary>
            <pre className="mt-2 max-h-64 overflow-auto whitespace-pre-wrap box-sm bg-slate-900/90 p-3 font-mono t11 text-slate-300 leading-relaxed">
              {coreSystemPrompt}
            </pre>
          </details>
        )}
      </div>
    </form>
  );
};
