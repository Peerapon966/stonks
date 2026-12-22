import { h, type ComponentChildren, type ComponentProps, type ComponentType } from 'preact';
import { useEffect, useState } from 'preact/hooks';
import { AppSettings, Currency, DailySession } from '../types';

export const DEFAULT_FX_RATE = 34.5;

export function lazyNamed<
  T extends Record<K, ComponentType<any>>,
  K extends keyof T,
>(
  loader: () => Promise<T>,
  name: K,
  fallback: ComponentChildren = null
): ComponentType<ComponentProps<T[K]>> {
  let cached: T[K] | null = null;
  let pending: Promise<T[K]> | null = null;
  return function Lazy(props: ComponentProps<T[K]>) {
    const [Comp, setComp] = useState<T[K] | null>(() => cached);
    useEffect(() => {
      if (cached) return;
      let alive = true;
      (pending ??= loader().then((m) => (cached = m[name]))).then((c) => {
        if (alive) setComp(() => c);
      });
      return () => { alive = false; };
    }, []);
    return Comp ? h(Comp, props) : fallback;
  };
}

export function sanitizeSettingsPayload(formSettings: AppSettings): Partial<AppSettings> {
  const payload: Partial<AppSettings> = { ...formSettings };
  if (!payload.ai_custom_api_key?.trim()) delete payload.ai_custom_api_key;
  if (!payload.clear_ai_custom_api_key) delete payload.clear_ai_custom_api_key;
  return payload;
}

const _numFmtCache = new Map<number, Intl.NumberFormat>();
const _timeFmtCache = new Map<string, Intl.DateTimeFormat>();
const _dateTimeFmtCache = new Map<string, Intl.DateTimeFormat>();

function getNumberFormatter(decimals: number): Intl.NumberFormat {
  let fmt = _numFmtCache.get(decimals);
  if (!fmt) {
    fmt = new Intl.NumberFormat(undefined, {
      minimumFractionDigits: decimals,
      maximumFractionDigits: decimals,
    });
    _numFmtCache.set(decimals, fmt);
  }
  return fmt;
}

function formatWithSymbol(val: number, symbol: string, decimals: number): string {
  const sign = val < 0 ? '-' : '';
  return `${sign}${symbol}${getNumberFormatter(decimals).format(Math.abs(val))}`;
}

export function isSafeHttpUrl(raw: string | null | undefined): boolean {
  if (!raw) return false;
  const clean = raw.trim();
  return /^https?:\/\/[^\s<>"'\\]+$/i.test(clean);
}

export function formatSignedPct(val: number, decimals: number = 2): string {
  return `${val >= 0 ? '+' : ''}${val.toFixed(decimals)}%`;
}

export function pnlTextClass(val: number, pos = 'text-emerald-400', neg = 'text-rose-400'): string {
  return val >= 0 ? pos : neg;
}

export function formatMoney(amountUsd: number, currency: Currency, fxRate: number): string {
  const val = currency === 'THB' ? amountUsd * fxRate : amountUsd;
  return formatWithSymbol(val, currency === 'THB' ? '฿' : '$', 2);
}

export function formatSignedMoney(
  amountUsd: number,
  currency: Currency,
  fxRate: number
): string {
  return `${amountUsd > 0 ? '+' : ''}${formatMoney(amountUsd, currency, fxRate)}`;
}

export function formatThbMoney(
  amountThb: number,
  currency: Currency,
  fxRate: number,
  decimals: number = 0
): string {
  const safeFx = fxRate > 0 ? fxRate : DEFAULT_FX_RATE;
  const val = currency === 'USD' ? amountThb / safeFx : amountThb;
  return formatWithSymbol(val, currency === 'USD' ? '$' : '฿', decimals);
}

export function formatSignedThbMoney(
  amountThb: number,
  currency: Currency,
  fxRate: number,
  decimals: number = 0
): string {
  return `${amountThb > 0 ? '+' : ''}${formatThbMoney(amountThb, currency, fxRate, decimals)}`;
}

export function formatCompactThbMoney(
  amountThb: number,
  currency: Currency,
  fxRate: number
): string {
  const safeFx = fxRate > 0 ? fxRate : DEFAULT_FX_RATE;
  const val = currency === 'USD' ? amountThb / safeFx : amountThb;
  const symbol = currency === 'USD' ? '$' : '฿';
  const sign = val < 0 ? '-' : '';
  const abs = Math.abs(val);
  if (abs >= 1_000_000) return `${sign}${symbol}${(abs / 1_000_000).toFixed(2)}M`;
  if (abs >= 1_000) return `${sign}${symbol}${(abs / 1_000).toFixed(0)}k`;
  return `${sign}${symbol}${abs.toFixed(0)}`;
}

export function formatNativeCurrency(amount: number, nativeCurrency: Currency): string {
  return formatWithSymbol(
    amount,
    nativeCurrency === 'USD' ? '$' : '฿',
    nativeCurrency === 'USD' ? 2 : 0
  );
}

export function formatTimeInTz(
  isoString: string | null | undefined,
  timeZone: string = 'UTC'
): string {
  if (!isoString) return '';
  const tz = timeZone || 'UTC';
  try {
    let fmt = _timeFmtCache.get(tz);
    if (!fmt) {
      fmt = new Intl.DateTimeFormat('en-GB', {
        hour: '2-digit',
        minute: '2-digit',
        hour12: false,
        timeZone: tz,
      });
      _timeFmtCache.set(tz, fmt);
    }
    return fmt.format(new Date(isoString));
  } catch {
    return new Date(isoString).toISOString().slice(11, 16);
  }
}

export function formatDateTimeInTz(
  isoString: string | null | undefined,
  timeZone: string = 'UTC'
): string {
  if (!isoString) return '';
  const tz = timeZone || 'UTC';
  try {
    let fmt = _dateTimeFmtCache.get(tz);
    if (!fmt) {
      fmt = new Intl.DateTimeFormat('en-CA', {
        year: 'numeric',
        month: '2-digit',
        day: '2-digit',
        hour: '2-digit',
        minute: '2-digit',
        hour12: false,
        timeZone: tz,
      });
      _dateTimeFmtCache.set(tz, fmt);
    }
    return `${fmt.format(new Date(isoString))} (${tz})`;
  } catch {
    return `${new Date(isoString).toISOString().slice(0, 16).replace('T', ' ')} (UTC)`;
  }
}

export function isSessionChatReady(session: DailySession | null | undefined): boolean {
  if (!session) return false;
  if (typeof session.chat_ready === 'boolean') return session.chat_ready;
  const advice = (session.overall_advice_markdown || '').trim();
  const model = (session.model_used || '').trim().toLowerCase();
  if (!advice || !model) return false;
  return !(
    model.includes('no api key') ||
    model.includes('quantitative-fallback') ||
    model.endsWith('(error)')
  );
}

export function matchesTickerQuery(ticker: string, rawQuery: string): boolean {
  const q = rawQuery.trim().toLowerCase();
  if (!q) return true;
  const sym = ticker.toLowerCase();
  return q.split(/[\s,]+/).some((tok) => tok.length > 0 && sym.includes(tok));
}

export function readStoredBool(key: string, fallback: boolean): boolean {
  try {
    const raw = window.localStorage.getItem(key);
    if (raw === 'true') return true;
    if (raw === 'false') return false;
  } catch {
    // ignore storage errors
  }
  return fallback;
}

export function writeStoredBool(key: string, value: boolean): void {
  try {
    window.localStorage.setItem(key, value ? 'true' : 'false');
  } catch {
    // ignore storage errors
  }
}

export function getSentimentBadgeClass(sentiment: string): string {
  const s = (sentiment || 'NEUTRAL').toUpperCase();
  if (s.includes('BULL')) return 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30';
  if (s.includes('BEAR')) return 'bg-rose-500/15 text-rose-300 border-rose-500/30';
  if (s.includes('MIX')) return 'bg-amber-500/15 text-amber-300 border-amber-500/30';
  return 'bg-slate-800 text-slate-300 border-slate-700';
}

export function getTradingViewChartUrl(
  ticker: string,
  tvExchange?: string | null
): string {
  const cleanTicker = (ticker || '').trim().toUpperCase().replace(/-/g, '.');
  const cleanExch = (tvExchange || '').trim().toUpperCase();
  const symbolParam =
    cleanExch && !cleanTicker.includes(':') ? `${cleanExch}:${cleanTicker}` : cleanTicker;
  return `https://www.tradingview.com/chart/?symbol=${encodeURIComponent(symbolParam)}`;
}
