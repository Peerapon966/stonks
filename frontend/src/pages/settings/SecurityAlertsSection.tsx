import React, { useCallback, useEffect, useState } from 'react';
import {
  KeyRound,
  Loader2,
  LogOut,
  ShieldAlert,
  ShieldCheck,
  Smartphone,
  Trash2,
} from 'lucide-react';
import {
  api,
  AppSettings,
  AuthSessionItem,
  formatDateTimeInTz,
  RegisteredChannelItem,
  SupportedEventItem,
} from '../../api';
import { LoadingSpinner } from '../../components/LoadingSpinner';

interface SecurityAlertsSectionProps {
  formSettings: AppSettings;
  pluginsToRender: RegisteredChannelItem[];
  supportedEvents: SupportedEventItem[];
  hasAnyChannelConfigured: boolean;
  authSessionsVersion: number;
  activeTz: string;
  onChangeSettings: (next: AppSettings) => void;
  onLoggedOutAll: () => void;
  onSubmit: (e: React.FormEvent) => void;
}

export const SecurityAlertsSection: React.FC<SecurityAlertsSectionProps> = ({
  formSettings,
  pluginsToRender,
  supportedEvents,
  hasAnyChannelConfigured,
  authSessionsVersion,
  activeTz,
  onChangeSettings,
  onLoggedOutAll,
  onSubmit,
}) => {
  const [authSessions, setAuthSessions] = useState<AuthSessionItem[]>([]);
  const [authEnabled, setAuthEnabled] = useState(false);
  const [loadingSessions, setLoadingSessions] = useState(false);
  const [revokingId, setRevokingId] = useState<number | null>(null);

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
    loadDeviceSessions();
  }, [authSessionsVersion, loadDeviceSessions]);

  const toggleEventSubscription = (eventId: string) => {
    const current = formSettings.subscribed_events || [];
    const next = current.includes(eventId)
      ? current.filter((x) => x !== eventId)
      : [...current, eventId];
    onChangeSettings({ ...formSettings, subscribed_events: next });
  };

  const toggleEventChannel = (channelId: string) => {
    const current = formSettings.event_channels || [];
    const next = current.includes(channelId)
      ? current.filter((x) => x !== channelId)
      : [...current, channelId];
    onChangeSettings({ ...formSettings, event_channels: next });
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

  return (
    <div className="space-y-6">
      {/* Sub-card A: Event Notification Subscriptions */}
      <form
        onSubmit={onSubmit}
        className="rounded-2xl border border-slate-800 bg-slate-900/75 p-4 sm:p-6 shadow-xl space-y-4"
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-base sm:text-lg font-bold text-white flex items-center gap-2">
              <ShieldAlert className="h-5 w-5 text-emerald-400" />
              Security &amp; System Event Notification Subscriptions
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
                onChangeSettings({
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
            At least 1 notification plugin must be configured and enabled in the{' '}
            <strong>Notification Plugins</strong> tab before event subscriptions can send alerts.
          </div>
        )}

        <div>
          <div className="text-xs font-semibold text-slate-300 mb-2">
            Target Notification Plugins:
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
              Active Device Sessions &amp; Token Revocation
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
  );
};
