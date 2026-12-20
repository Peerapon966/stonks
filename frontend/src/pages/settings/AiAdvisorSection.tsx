import React, { useEffect, useMemo, useState } from 'react';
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
  Search,
  Server,
} from 'lucide-react';
import {
  AiProviderId,
  AiProviderModelPair,
  api,
  AppSettings,
  InvestorLevel,
  OpenRouterModel,
} from '../../api';
import { LoadingSpinner } from '../../components/LoadingSpinner';

const MAX_CUSTOM_PROMPT_LEN = 4000;

const AI_PROVIDER_OPTIONS: {
  id: AiProviderId;
  label: string;
  endpointHint: string;
  description: string;
}[] = [
  {
    id: 'openrouter',
    label: 'OpenRouter',
    endpointHint: 'openrouter.ai/api/v1',
    description: '200+ models (Claude, Gemini, GPT, DeepSeek, Nemotron) via one key.',
  },
  {
    id: 'opencode',
    label: 'OpenCode Zen',
    endpointHint: 'opencode.ai/zen/v1',
    description: 'GLM-5.3-Flash (Vision + 1M context), GLM-5.4 & Zen catalog.',
  },
  {
    id: 'custom',
    label: 'Custom OpenAI API',
    endpointHint: 'Any /v1 endpoint',
    description: 'Bring your own OpenAI-compatible provider (Z.ai, DeepSeek, vLLM, Ollama).',
  },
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

interface AiAdvisorSectionProps {
  formSettings: AppSettings;
  savedSettings: AppSettings;
  models: OpenRouterModel[];
  loadingModels: boolean;
  coreSystemPrompt: string;
  validationErrors: Record<string, string>;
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
  onChangeSettings,
  onRefreshModels,
  onSubmit,
}) => {
  const [modelSearch, setModelSearch] = useState('');
  const [activeModelTarget, setActiveModelTarget] = useState<'briefing' | 'news'>('briefing');
  const [isEditingKey, setIsEditingKey] = useState(false);
  const [isTestingKey, setIsTestingKey] = useState(false);
  const [keyTestResult, setKeyTestResult] = useState<{ ok: boolean; text: string } | null>(null);

  const filteredModels = useMemo(() => {
    const q = modelSearch.trim().toLowerCase();
    if (!q) return models.slice(0, 80);
    return models
      .filter((m) => m.id.toLowerCase().includes(q) || m.name.toLowerCase().includes(q))
      .slice(0, 80);
  }, [models, modelSearch]);

  const activeProvider: AiProviderId = formSettings.ai_provider || 'openrouter';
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
  const showKeyInput = !isKeyActive || isEditingKey || Boolean(validationErrors.ai_custom_api_key);

  useEffect(() => {
    setIsEditingKey(false);
    setKeyTestResult(null);
  }, [activeProvider, formSettings.ai_provider_key_status]);

  const handleTestKey = async () => {
    if (isTestingKey) return;
    setIsTestingKey(true);
    setKeyTestResult(null);
    try {
      const res = await api.testAiProvider({
        ai_provider: activeProvider,
        ai_custom_base_url: formSettings.ai_custom_base_url || '',
        ai_custom_api_key: (formSettings.ai_custom_api_key || '').trim() || undefined,
        ai_flagship_model: (formSettings.ai_flagship_model || '').trim() || undefined,
      });
      setKeyTestResult({
        ok: Boolean(res.ok),
        text: res.ok
          ? res.message || 'API key verified.'
          : res.error || 'API key verification failed.',
      });
    } catch (err) {
      setKeyTestResult({
        ok: false,
        text: err instanceof Error ? err.message : 'Failed to test API key.',
      });
    } finally {
      setIsTestingKey(false);
    }
  };

  const buildUpdatedProviderModelsMap = (
    baseMap: Record<AiProviderId, AiProviderModelPair> | undefined,
    provider: AiProviderId,
    flagship: string,
    news: string
  ): Record<AiProviderId, AiProviderModelPair> => {
    const seed = savedSettings.ai_provider_models;
    return {
      openrouter: baseMap?.openrouter || seed?.openrouter || { flagship: '', news: '' },
      opencode: baseMap?.opencode || seed?.opencode || { flagship: '', news: '' },
      custom: baseMap?.custom || seed?.custom || { flagship: '', news: '' },
      [provider]: { flagship, news },
    };
  };

  const handleModelFieldsChange = (nextFlagship: string, nextNews: string) => {
    onChangeSettings({
      ...formSettings,
      ai_flagship_model: nextFlagship,
      ai_news_model: nextNews,
      ai_provider_models: buildUpdatedProviderModelsMap(
        formSettings.ai_provider_models,
        activeProvider,
        nextFlagship,
        nextNews
      ),
    });
  };

  // Auto-populate Custom provider's model from its live /models catalog if not yet chosen
  useEffect(() => {
    if (
      activeProvider === 'custom' &&
      !(formSettings.ai_flagship_model || '').trim() &&
      models.length > 0
    ) {
      handleModelFieldsChange(models[0].id, formSettings.ai_news_model || '');
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeProvider, models]);

  const handleSelectProvider = (nextProvider: AiProviderId) => {
    if (nextProvider === activeProvider) return;

    const updatedMap = buildUpdatedProviderModelsMap(
      formSettings.ai_provider_models,
      activeProvider,
      formSettings.ai_flagship_model || '',
      formSettings.ai_news_model || ''
    );

    const remembered =
      updatedMap[nextProvider]?.flagship || updatedMap[nextProvider]?.news
        ? updatedMap[nextProvider]
        : savedSettings.ai_provider_models?.[nextProvider];
    const savedActiveProvider: AiProviderId = savedSettings.ai_provider || 'openrouter';

    let nextFlagship = remembered?.flagship || '';
    let nextNews = remembered?.news || '';

    if (!nextFlagship) {
      if (nextProvider === savedActiveProvider && savedSettings.ai_flagship_model) {
        nextFlagship = savedSettings.ai_flagship_model;
        nextNews = savedSettings.ai_news_model || '';
      } else if (nextProvider === 'opencode') {
        nextFlagship = 'glm-5.3-flash';
      } else if (nextProvider === 'openrouter') {
        nextFlagship = 'anthropic/claude-opus-4.6';
      } else {
        nextFlagship = '';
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
      ai_provider_models: {
        ...updatedMap,
        [nextProvider]: { flagship: nextFlagship, news: nextNews },
      },
    });
  };

  const providerEndpointLabel =
    activeProvider === 'openrouter'
      ? 'OpenRouter Endpoint'
      : activeProvider === 'opencode'
      ? 'OpenCode Zen Endpoint'
      : 'Custom OpenAI-Compatible Base URL';
  const providerEndpointUrl =
    activeProvider === 'openrouter'
      ? 'https://openrouter.ai/api/v1'
      : 'https://opencode.ai/zen/v1';
  const providerKeyLabel =
    activeProvider === 'openrouter'
      ? 'OpenRouter API Key'
      : activeProvider === 'opencode'
      ? 'OpenCode API Key'
      : 'Provider API Key';

  return (
    <form
      onSubmit={onSubmit}
      className="rounded-2xl border border-slate-800 bg-slate-900/75 p-4 sm:p-6 shadow-xl space-y-5"
    >
      <div>
        <h2 className="text-base sm:text-lg font-bold text-white flex items-center gap-2">
          <Bot className="h-5 w-5 text-emerald-400" />
          AI Advisor Provider &amp; Models
        </h2>
        <p className="text-xs text-slate-400 mt-0.5">
          Choose your AI provider and reasoning/vision model for daily briefings, Money Plan reviews, and interactive chat.
        </p>
      </div>

      {/* AI Provider Selector */}
      <div className="space-y-3">
        <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-3">
          {AI_PROVIDER_OPTIONS.map((opt) => {
            const active = activeProvider === opt.id;
            const optActive = Boolean(formSettings.ai_provider_key_status?.[opt.id]?.active);
            return (
              <button
                key={opt.id}
                type="button"
                onClick={() => handleSelectProvider(opt.id)}
                className={`rounded-xl border p-3 text-left transition ${
                  active
                    ? 'border-emerald-500/60 bg-emerald-500/12 text-white'
                    : 'border-slate-800 bg-slate-950/70 text-slate-300 hover:border-slate-700 hover:text-white'
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs font-bold">{opt.label}</span>
                  <div className="flex items-center gap-1.5 shrink-0">
                    {optActive && (
                      <span className="h-2 w-2 rounded-full bg-emerald-400" title="API key active" />
                    )}
                    {active && <Check className="h-3.5 w-3.5 text-emerald-400 shrink-0" />}
                  </div>
                </div>
                <div className="mt-0.5 font-mono text-[10px] text-emerald-300/80 truncate">
                  {opt.endpointHint}
                </div>
                <p className="mt-1 text-[11px] leading-snug text-slate-400">{opt.description}</p>
              </button>
            );
          })}
        </div>

        {/* Provider Endpoint & API Key Card (all 3 providers) */}
        <div className="rounded-xl border border-slate-800 bg-slate-950/75 p-3.5 space-y-3">
          {activeProvider === 'custom' ? (
            <div>
              <label className="mb-1 flex items-center gap-1.5 text-xs font-bold text-slate-200">
                <Server className="h-3.5 w-3.5 text-sky-400" />
                {providerEndpointLabel}
              </label>
              <input
                type="url"
                value={formSettings.ai_custom_base_url || ''}
                onChange={(e) => {
                  setKeyTestResult(null);
                  onChangeSettings({
                    ...formSettings,
                    ai_custom_base_url: e.target.value,
                  });
                }}
                placeholder="https://api.example.com/v1"
                className={`w-full rounded-lg border bg-slate-950 px-3 py-2 text-xs font-mono text-sky-300 placeholder-slate-500 focus:outline-none ${
                  validationErrors.ai_custom_base_url
                    ? 'border-rose-500/80 focus:border-rose-400'
                    : 'border-slate-700 focus:border-sky-400'
                }`}
              />
              {validationErrors.ai_custom_base_url ? (
                <p className="mt-1 text-[11px] font-medium text-rose-400">
                  {validationErrors.ai_custom_base_url}
                </p>
              ) : (
                <p className="mt-1 text-[10px] text-slate-500">
                  Enter the base URL ending in <code className="text-slate-300">/v1</code> (Stonks calls <code className="text-slate-300">/chat/completions</code> and <code className="text-slate-300">/models</code>).
                </p>
              )}
            </div>
          ) : (
            <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
              <span className="inline-flex items-center gap-1.5 font-semibold text-slate-200">
                <Server className="h-3.5 w-3.5 text-emerald-400" />
                {providerEndpointLabel}
              </span>
              <code className="rounded bg-slate-900 px-2 py-0.5 font-mono text-[11px] text-emerald-300 border border-slate-800">
                {providerEndpointUrl}
              </code>
            </div>
          )}

          {/* Clean API Key Row: Active badge + Test + Edit key (expands input on click) */}
          <div className="border-t border-slate-800/80 pt-3 space-y-2.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <KeyRound className="h-3.5 w-3.5 text-amber-400 shrink-0" />
                <span className="text-xs font-bold text-slate-200">{providerKeyLabel}</span>
                {isKeyActive ? (
                  <span className="inline-flex items-center gap-1 rounded-full border border-emerald-500/35 bg-emerald-500/15 px-2 py-0.5 text-[10px] font-bold text-emerald-300">
                    <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" />
                    Active
                  </span>
                ) : (
                  <span className="rounded-full border border-amber-500/35 bg-amber-500/15 px-2 py-0.5 text-[10px] font-bold text-amber-300">
                    Not set
                  </span>
                )}
              </div>

              <div className="flex flex-wrap items-center gap-2">
                {(isKeyActive || Boolean((formSettings.ai_custom_api_key || '').trim())) && (
                  <button
                    type="button"
                    disabled={isTestingKey}
                    onClick={handleTestKey}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1 text-[11px] font-semibold text-slate-200 hover:border-emerald-500/50 hover:text-emerald-300 disabled:opacity-50 transition"
                  >
                    {isTestingKey ? (
                      <Loader2 className="h-3 w-3 animate-spin" />
                    ) : (
                      <CheckCircle2 className="h-3 w-3 text-emerald-400" />
                    )}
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
                    className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1 text-[11px] font-semibold text-slate-200 hover:border-slate-500 hover:text-white transition"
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
                    onChangeSettings({
                      ...formSettings,
                      ai_custom_api_key: e.target.value,
                      clear_ai_custom_api_key: false,
                    });
                  }}
                  placeholder={
                    activeProvider === 'openrouter'
                      ? 'Paste your OpenRouter API key (sk-or-...)...'
                      : activeProvider === 'opencode'
                      ? 'Paste your OpenCode Console API key...'
                      : 'Paste your provider API key...'
                  }
                  className={`w-full rounded-lg border bg-slate-950 px-3 py-2 text-xs font-mono text-white placeholder-slate-500 focus:outline-none ${
                    validationErrors.ai_custom_api_key
                      ? 'border-rose-500/80 focus:border-rose-400'
                      : 'border-slate-700 focus:border-emerald-400'
                  }`}
                />
                {validationErrors.ai_custom_api_key && (
                  <p className="text-[11px] font-medium text-rose-400">
                    {validationErrors.ai_custom_api_key}
                  </p>
                )}
                <div className="flex flex-wrap items-center justify-between gap-2 text-[11px]">
                  <span className="text-[10px] text-slate-500">
                    Verified automatically before saving — stored securely on your private server.
                  </span>
                  <div className="flex items-center gap-3">
                    {hasSavedOverride && (
                      <button
                        type="button"
                        onClick={() => {
                          setKeyTestResult(null);
                          setIsEditingKey(false);
                          onChangeSettings({
                            ...formSettings,
                            ai_custom_api_key: '',
                            clear_ai_custom_api_key: true,
                          });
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
                          onChangeSettings({
                            ...formSettings,
                            ai_custom_api_key: '',
                            clear_ai_custom_api_key: false,
                          });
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

            {keyTestResult && (
              <div
                className={`flex items-start gap-2 rounded-lg border px-2.5 py-2 text-[11px] ${
                  keyTestResult.ok
                    ? 'border-emerald-500/35 bg-emerald-500/10 text-emerald-200'
                    : 'border-rose-500/40 bg-rose-500/10 text-rose-200'
                }`}
              >
                {keyTestResult.ok ? (
                  <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400 shrink-0 mt-0.5" />
                ) : (
                  <AlertCircle className="h-3.5 w-3.5 text-rose-400 shrink-0 mt-0.5" />
                )}
                <span>{keyTestResult.text}</span>
              </div>
            )}
          </div>
        </div>
      </div>

      <div className="space-y-3">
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
                Briefing &amp; Chat Model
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
                handleModelFieldsChange(e.target.value, formSettings.ai_news_model || '')
              }
              placeholder={
                activeProvider === 'opencode'
                  ? 'e.g. glm-5.3-flash or glm-5.3'
                  : activeProvider === 'custom'
                  ? 'e.g. glm-5.3-flash'
                  : 'e.g. anthropic/claude-opus-4.6'
              }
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
                Used for daily portfolio advice, Money Plan CFO &amp; interactive chat.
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
                      handleModelFieldsChange(formSettings.ai_flagship_model, '');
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
                handleModelFieldsChange(formSettings.ai_flagship_model, e.target.value)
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

        {/* Live Provider Model Catalog Picker */}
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
              onClick={onRefreshModels}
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
              placeholder={
                activeProvider === 'opencode'
                  ? 'Filter OpenCode Zen models (e.g. glm, flash, free)...'
                  : 'Filter live models (e.g. claude, gemini, glm, gpt, deepseek, free)...'
              }
              className="w-full rounded-lg border border-slate-800 bg-slate-900 pl-8 pr-3 py-1.5 text-xs text-slate-200 placeholder-slate-500 focus:border-emerald-500/60 focus:outline-none"
            />
          </div>

          <div className="max-h-64 overflow-y-auto space-y-1">
            {loadingModels && filteredModels.length === 0 ? (
              <LoadingSpinner
                size="sm"
                label="Loading live model catalog..."
                className="py-8"
              />
            ) : filteredModels.length === 0 ? (
              <div className="py-6 text-center text-xs text-slate-500">
                {activeProvider === 'custom'
                  ? 'Enter your Base URL and click Refresh Live Catalog, or type any model ID directly above.'
                  : 'No models matched your search — you can also type a model ID directly above.'}
              </div>
            ) : (
              filteredModels.map((m) => {
                const isBriefingSelected = formSettings.ai_flagship_model === m.id;
                const isNewsSelected = (formSettings.ai_news_model || '') === m.id;
                const isTargetSelected =
                  activeModelTarget === 'briefing' ? isBriefingSelected : isNewsSelected;
                return (
                  <button
                    key={m.id}
                    type="button"
                    onClick={() =>
                      activeModelTarget === 'briefing'
                        ? handleModelFieldsChange(m.id, formSettings.ai_news_model || '')
                        : handleModelFieldsChange(formSettings.ai_flagship_model, m.id)
                    }
                    className={`w-full flex items-center justify-between gap-2 rounded-lg px-2.5 py-1.5 text-left text-xs transition ${
                      isTargetSelected
                        ? 'bg-emerald-500/20 border border-emerald-500/40 text-white'
                        : 'hover:bg-slate-900 text-slate-300'
                    }`}
                  >
                    <div className="min-w-0 pr-2">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="font-mono font-semibold text-slate-100 truncate">
                          {m.id}
                        </span>
                        {m.supports_vision && (
                          <span
                            title="Supports chart / image attachments in chat"
                            className="inline-flex shrink-0 items-center gap-0.5 rounded bg-violet-500/20 px-1.5 py-0.5 text-[9px] font-bold uppercase text-violet-300"
                          >
                            <Eye className="h-2.5 w-2.5" />
                            Vision
                          </span>
                        )}
                        {isBriefingSelected && (
                          <span className="shrink-0 rounded bg-emerald-500/20 px-1 py-0.5 text-[9px] font-bold uppercase text-emerald-300">
                            Brief
                          </span>
                        )}
                        {isNewsSelected && (
                          <span className="shrink-0 rounded bg-sky-500/20 px-1 py-0.5 text-[9px] font-bold uppercase text-sky-300">
                            News
                          </span>
                        )}
                      </div>
                      <div className="text-[10px] text-slate-400 truncate">{m.name}</div>
                    </div>
                    {activeProvider === 'openrouter' && (
                      <div className="shrink-0 text-right font-mono text-[10px] text-slate-400">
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
            onChangeSettings({ ...formSettings, enable_reasoning: e.target.checked })
          }
          className="h-4 w-4 accent-emerald-500"
        />
      </div>

      {/* Investor Competency Level */}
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
                  onChangeSettings({ ...formSettings, investor_level: opt.id })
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
                <p className="mt-1 text-[11px] leading-snug text-slate-400">{opt.hint}</p>
              </button>
            );
          })}
        </div>
      </div>

      {/* User Additional Prompt */}
      <div className="space-y-2 border-t border-slate-800/80 pt-4">
        <div>
          <label className="block text-xs font-bold uppercase tracking-wider text-slate-300">
            Your Additional Prompt / Advisor Instructions
          </label>
          <p className="text-[11px] text-slate-400 mt-0.5">
            Packed together with the server&apos;s core prompt for every daily briefing and chat.
          </p>
        </div>
        <textarea
          rows={4}
          value={formSettings.custom_advisor_prompt || ''}
          onChange={(e) =>
            onChangeSettings({
              ...formSettings,
              custom_advisor_prompt: e.target.value,
            })
          }
          placeholder="e.g. Answer concisely in casual English (or Thai). Focus on revenue durability, FCF margins, and earnings catalysts."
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

        {coreSystemPrompt && (
          <details className="rounded-xl border border-slate-800/80 bg-slate-950/60 p-3">
            <summary className="cursor-pointer text-xs font-semibold text-slate-400 hover:text-slate-200">
              Inspect Server Core System Prompt (Read-Only)
            </summary>
            <pre className="mt-2 max-h-64 overflow-auto whitespace-pre-wrap rounded-lg border border-slate-800 bg-slate-900/90 p-3 font-mono text-[11px] text-slate-300 leading-relaxed">
              {coreSystemPrompt}
            </pre>
          </details>
        )}
      </div>
    </form>
  );
};
