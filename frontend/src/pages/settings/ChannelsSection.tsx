import React, { useState } from 'react';
import { Bell, Link2, Loader2, Send } from 'lucide-react';
import {
  api,
  ApiValidationError,
  AppSettings,
  RegisteredChannelItem,
  SchedulerStatus,
  SupportedEventItem,
} from '../../api';

interface ChannelsSectionProps {
  formSettings: AppSettings;
  pluginsToRender: RegisteredChannelItem[];
  validationErrors: Record<string, string>;
  hasValidationErrors: boolean;
  onChangeSettings: (next: AppSettings) => void;
  onSettingsChanged: (
    newSettings: AppSettings,
    newScheduler: SchedulerStatus,
    events?: SupportedEventItem[],
    channels?: RegisteredChannelItem[]
  ) => void;
  onServerFieldErrors: (errs: Record<string, string>) => void;
  onFocusFirstErrorTab: (errs: Record<string, string>) => void;
  onSubmit: (e: React.FormEvent) => void;
}

export const ChannelsSection: React.FC<ChannelsSectionProps> = ({
  formSettings,
  pluginsToRender,
  validationErrors,
  hasValidationErrors,
  onChangeSettings,
  onSettingsChanged,
  onServerFieldErrors,
  onFocusFirstErrorTab,
  onSubmit,
}) => {
  const [testingPluginId, setTestingPluginId] = useState<string | null>(null);
  const [pluginTestResults, setPluginTestResults] = useState<
    Record<string, { ok: boolean; msg: string }>
  >({});
  const [pluginLinkCodes, setPluginLinkCodes] = useState<
    Record<string, { code: string; expires_at: string }>
  >({});
  const [generatingLinkPluginId, setGeneratingLinkPluginId] = useState<string | null>(null);

  const handleTestPlugin = async (pluginId: string) => {
    if (hasValidationErrors) {
      const pluginErr =
        validationErrors.line_user_id ||
        validationErrors.line_enabled ||
        Object.values(validationErrors)[0];
      setPluginTestResults((prev) => ({
        ...prev,
        [pluginId]: {
          ok: false,
          msg: pluginErr || 'Fix validation errors before testing.',
        },
      }));
      onFocusFirstErrorTab(validationErrors);
      return;
    }

    setTestingPluginId(pluginId);
    setPluginTestResults((prev) => {
      const next = { ...prev };
      delete next[pluginId];
      return next;
    });
    try {
      const payloadToSave: Partial<AppSettings> = { ...formSettings };
      if (!payloadToSave.ai_custom_api_key?.trim()) {
        delete payloadToSave.ai_custom_api_key;
      }
      if (!payloadToSave.clear_ai_custom_api_key) {
        delete payloadToSave.clear_ai_custom_api_key;
      }
      const saved = await api.updateSettings(payloadToSave);
      onSettingsChanged(
        saved.settings,
        saved.scheduler,
        saved.supported_events,
        saved.registered_channels
      );
      const res = await api.testPluginNotification(pluginId);
      setPluginTestResults((prev) => ({
        ...prev,
        [pluginId]: res.ok
          ? { ok: true, msg: 'Test notification sent successfully!' }
          : { ok: false, msg: res.error || 'Plugin push failed.' },
      }));
    } catch (err: unknown) {
      if (err instanceof ApiValidationError) {
        onServerFieldErrors(err.fieldErrors);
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

  return (
    <form
      onSubmit={onSubmit}
      className="rounded-2xl border border-slate-800 bg-slate-900/75 p-4 sm:p-6 shadow-xl space-y-5"
    >
      <div>
        <h2 className="text-base sm:text-lg font-bold text-white flex items-center gap-2">
          <Bell className="h-5 w-5 text-emerald-400" />
          Notification &amp; Messaging Plugins
        </h2>
        <p className="text-xs text-slate-400 mt-0.5">
          Link your personal messaging account to receive daily pre-market briefings, security alerts, and interactive bot commands.
        </p>
      </div>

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
                  <span className="text-sm font-bold text-white">{plugin.label}</span>
                  <label className="inline-flex shrink-0 cursor-pointer items-center gap-2 text-xs font-semibold text-slate-300">
                    <input
                      type="checkbox"
                      checked={isPluginEnabled}
                      onChange={(e) =>
                        onChangeSettings({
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
                          onChangeSettings({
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

              <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-800/90 bg-slate-900/70 p-3">
                <div className="text-xs text-slate-400">
                  {plugin.commands_hint && plugin.commands_hint.length > 0 && (
                    <div>
                      Bot Commands:{' '}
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
  );
};
