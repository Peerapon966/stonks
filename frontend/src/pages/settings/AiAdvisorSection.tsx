import React, { useMemo, useState } from 'react';
import { Bot, Check, RefreshCw, Search } from 'lucide-react';
import { AppSettings, InvestorLevel, OpenRouterModel } from '../../api';
import { LoadingSpinner } from '../../components/LoadingSpinner';

const MAX_CUSTOM_PROMPT_LEN = 4000;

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

  const filteredModels = useMemo(() => {
    const q = modelSearch.trim().toLowerCase();
    if (!q) return models.slice(0, 80);
    return models
      .filter((m) => m.id.toLowerCase().includes(q) || m.name.toLowerCase().includes(q))
      .slice(0, 80);
  }, [models, modelSearch]);

  return (
    <form
      onSubmit={onSubmit}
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
                onChangeSettings({ ...formSettings, ai_flagship_model: e.target.value })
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
                Used for daily portfolio advice &amp; interactive chat.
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
                      onChangeSettings({ ...formSettings, ai_news_model: '' });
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
                onChangeSettings({ ...formSettings, ai_news_model: e.target.value })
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

        {/* Live OpenRouter Catalog Picker */}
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
                  activeModelTarget === 'briefing' ? isBriefingSelected : isNewsSelected;
                return (
                  <button
                    key={m.id}
                    type="button"
                    onClick={() =>
                      onChangeSettings(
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
