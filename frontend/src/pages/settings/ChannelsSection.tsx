import { Fragment } from 'preact';
import { useState } from 'preact/hooks';
import { Bell, Link2, Loader2, Send } from '../../components/icons';
import {
  api, ApiValidationError, AppSettings, RegisteredChannelItem,
  sanitizeSettingsPayload, SchedulerStatus, SupportedEventItem,
} from '../../api';
import { AlertBanner } from '../../components/ui';

interface ChannelsSectionProps {
  formSettings: AppSettings;
  pluginsToRender: RegisteredChannelItem[];
  validationErrors: Record<string, string>;
  hasValidationErrors: boolean;
  onChangeSettings: (next: AppSettings) => void;
  onSettingsChanged: (newSettings: AppSettings, newScheduler: SchedulerStatus, events?: SupportedEventItem[], channels?: RegisteredChannelItem[]) => void;
  onServerFieldErrors: (errs: Record<string, string>) => void;
  onFocusFirstErrorTab: (errs: Record<string, string>) => void;
  onSubmit: (e: Event) => void;
}

export const ChannelsSection = ({
  formSettings, pluginsToRender, validationErrors, hasValidationErrors,
  onChangeSettings, onSettingsChanged, onServerFieldErrors, onFocusFirstErrorTab, onSubmit,
}: ChannelsSectionProps) => {
  const [testingId, setTestingId] = useState<string | null>(null);
  const [testResults, setTestResults] = useState<Record<string, { ok: boolean; msg: string }>>({});
  const [linkCodes, setLinkCodes] = useState<Record<string, { code: string; expires_at: string }>>({});
  const [genId, setGenId] = useState<string | null>(null);

  const handleTestPlugin = async (pluginId: string) => {
    if (hasValidationErrors) {
      const msg = validationErrors.line_user_id || validationErrors.line_enabled || Object.values(validationErrors)[0] || 'Fix validation errors before testing.';
      setTestResults((p) => ({ ...p, [pluginId]: { ok: false, msg } }));
      onFocusFirstErrorTab(validationErrors);
      return;
    }
    setTestingId(pluginId);
    setTestResults((p) => { const n = { ...p }; delete n[pluginId]; return n; });
    try {
      const saved = await api.updateSettings(sanitizeSettingsPayload(formSettings));
      onSettingsChanged(saved.settings, saved.scheduler, saved.supported_events, saved.registered_channels);
      const res = await api.testPluginNotification(pluginId);
      setTestResults((p) => ({ ...p, [pluginId]: res.ok ? { ok: true, msg: 'Test notification sent successfully!' } : { ok: false, msg: res.error || 'Plugin push failed.' } }));
    } catch (err) {
      if (err instanceof ApiValidationError) onServerFieldErrors(err.fieldErrors);
      setTestResults((p) => ({ ...p, [pluginId]: { ok: false, msg: err instanceof Error ? err.message : 'Failed to test plugin' } }));
    } finally { setTestingId(null); }
  };

  const handleGenerateLinkCode = async (pluginId: string) => {
    setGenId(pluginId);
    try { const res = await api.generatePluginLinkCode(pluginId); setLinkCodes((p) => ({ ...p, [pluginId]: res })); }
    catch { /* ignore */ }
    finally { setGenId(null); }
  };

  return (
    <form onSubmit={onSubmit} className="card p-4 sm:p-6 shadow-xl space-y-5">
      <div>
        <h2 className="text-base sm:text-lg font-bold text-white row"><Bell className="h-5 w-5 text-emerald-400" />Notification &amp; Messaging Plugins</h2>
        <p className="text-xs text-slate-400 mt-0.5">Link your personal messaging account to receive daily pre-market briefings, security alerts, and interactive bot commands.</p>
      </div>

      <div className="space-y-4">
        {pluginsToRender.map((plugin) => {
          const enabledKey = (plugin.enabled_setting_key || 'line_enabled') as keyof AppSettings;
          const testRes = testResults[plugin.id];
          const linkCode = linkCodes[plugin.id];
          return (
            <div key={plugin.id} className="box bg-slate-950/80 p-4 space-y-4">
              <div className="space-y-2 border-b border-slate-800 pb-3">
                <div className="flex items-center justify-between gap-3">
                  <span className="text-sm font-bold text-white">{plugin.label}</span>
                  <label className="inline-flex shrink-0 cursor-pointer items-center gap-2 text-xs font-semibold text-slate-300">
                    <input type="checkbox" checked={Boolean(formSettings[enabledKey])} onChange={(e) => onChangeSettings({ ...formSettings, [enabledKey]: e.currentTarget.checked })} className="h-4 w-4 accent-emerald-500" />
                    Enabled
                  </label>
                </div>
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="whitespace-nowrap rounded bg-slate-800 px-1.5 py-0.5 font-mono t10 uppercase text-slate-400">plugin: {plugin.id}</span>
                  {plugin.server_ready === false && <span className="rounded bg-amber-500/15 border border-amber-500/30 px-2 py-0.5 t10 font-bold text-amber-300">Bot Not Configured on Server</span>}
                </div>
                {plugin.description && <p className="text-xs text-slate-400 leading-relaxed">{plugin.description}</p>}
              </div>

              <div className="space-y-3">
                {(plugin.fields || []).map((field) => {
                  const fKey = field.key as keyof AppSettings;
                  return (
                    <div key={field.key}>
                      <div className="flex flex-wrap items-center justify-between gap-1.5 mb-1">
                        <label className="block text-xs font-semibold text-slate-300">{field.label}</label>
                        {field.key.toLowerCase().includes('user_id') && plugin.supports_account_link_code && (
                          <button type="button" disabled={genId === plugin.id} onClick={() => handleGenerateLinkCode(plugin.id)} className="iflex-sm t11 text-emerald-400 hover:text-emerald-300">
                            <Link2 className="h-3 w-3" />Get 6-Digit Link Code
                          </button>
                        )}
                      </div>
                      <input
                        type={field.type} value={String(formSettings[fKey] ?? '')}
                        onInput={(e) => onChangeSettings({ ...formSettings, [fKey]: e.currentTarget.value })}
                        placeholder={field.placeholder || ''}
                        className={`w-full rounded-lg border bg-slate-900 px-3 py-2 text-xs sm:text-sm font-mono text-white placeholder-slate-500 focus:outline-none ${validationErrors[field.key] ? 'border-rose-500/80 focus:border-rose-400' : 'border-slate-700 focus:border-emerald-500'}`}
                      />
                      {validationErrors[field.key] && <p className="mt-1 t11 font-medium text-rose-400">{validationErrors[field.key]}</p>}
                    </div>
                  );
                })}
              </div>

              {linkCode && (
                <AlertBanner tone="emerald" icon={false}>
                  <div className="font-bold text-emerald-300">1-Step Account Linking Code (Valid 10m):</div>
                  <p className="mt-1">Send <code className="rounded bg-slate-950 px-2 py-0.5 font-mono font-bold text-white">{plugin.link_command_prefix || 'LINK'} {linkCode.code}</code> to the official bot from your personal account to automatically link your User ID.</p>
                </AlertBanner>
              )}

              <div className="row-bw rounded-xl border border-slate-800 bg-slate-900/75 p-3">
                <div className="text-xs text-slate-400">
                  {plugin.commands_hint && plugin.commands_hint.length > 0 && (
                    <div>Bot Commands: {plugin.commands_hint.map((cmd, idx) => <Fragment key={cmd}>{idx > 0 && ', '}<code className="text-slate-200 font-mono">{cmd}</code></Fragment>)}</div>
                  )}
                </div>
                <button type="button" disabled={testingId === plugin.id} onClick={() => handleTestPlugin(plugin.id)} className="iflex rounded-lg border border-emerald-500/40 bg-emerald-500/15 px-3 py-1.5 text-xs font-semibold text-emerald-300 hover:bg-emerald-500/25 disabled:opacity-50 transition">
                  {testingId === plugin.id ? <Loader2 className="ico-sm animate-spin" /> : <Send className="ico-sm" />}Send Test Notification
                </button>
              </div>
              {testRes && <AlertBanner tone={testRes.ok ? 'emerald' : 'rose'} icon={false}>{testRes.msg}</AlertBanner>}
            </div>
          );
        })}
      </div>
    </form>
  );
};
