import { Currency, DailySession } from '../types';

export function formatMoney(amountUsd: number, currency: Currency, fxRate: number): string {
  const val = currency === 'THB' ? amountUsd * fxRate : amountUsd;
  const symbol = currency === 'THB' ? '฿' : '$';
  const sign = val < 0 ? '-' : '';
  return `${sign}${symbol}${Math.abs(val).toLocaleString(undefined, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
}

export function formatSignedMoney(
  amountUsd: number,
  currency: Currency,
  fxRate: number
): string {
  const prefix = amountUsd > 0 ? '+' : '';
  return `${prefix}${formatMoney(amountUsd, currency, fxRate)}`;
}

export function formatThbMoney(
  amountThb: number,
  currency: Currency,
  fxRate: number,
  decimals: number = 0
): string {
  const safeFx = fxRate > 0 ? fxRate : 34.5;
  const val = currency === 'USD' ? amountThb / safeFx : amountThb;
  const symbol = currency === 'USD' ? '$' : '฿';
  const sign = val < 0 ? '-' : '';
  return `${sign}${symbol}${Math.abs(val).toLocaleString(undefined, {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  })}`;
}

export function formatSignedThbMoney(
  amountThb: number,
  currency: Currency,
  fxRate: number,
  decimals: number = 0
): string {
  const prefix = amountThb > 0 ? '+' : '';
  return `${prefix}${formatThbMoney(amountThb, currency, fxRate, decimals)}`;
}

export function formatCompactThbMoney(
  amountThb: number,
  currency: Currency,
  fxRate: number
): string {
  const safeFx = fxRate > 0 ? fxRate : 34.5;
  const val = currency === 'USD' ? amountThb / safeFx : amountThb;
  const symbol = currency === 'USD' ? '$' : '฿';
  const sign = val < 0 ? '-' : '';
  const abs = Math.abs(val);
  if (abs >= 1_000_000) {
    return `${sign}${symbol}${(abs / 1_000_000).toFixed(2)}M`;
  }
  if (abs >= 1_000) {
    return `${sign}${symbol}${(abs / 1_000).toFixed(0)}k`;
  }
  return `${sign}${symbol}${abs.toFixed(0)}`;
}

export function formatNativeCurrency(amount: number, nativeCurrency: Currency): string {
  const symbol = nativeCurrency === 'USD' ? '$' : '฿';
  const sign = amount < 0 ? '-' : '';
  return `${sign}${symbol}${Math.abs(amount).toLocaleString(undefined, {
    minimumFractionDigits: nativeCurrency === 'USD' ? 2 : 0,
    maximumFractionDigits: nativeCurrency === 'USD' ? 2 : 0,
  })}`;
}

export function formatTimeInTz(
  isoString: string | null | undefined,
  timeZone: string = 'UTC'
): string {
  if (!isoString) return '';
  try {
    return new Intl.DateTimeFormat('en-GB', {
      hour: '2-digit',
      minute: '2-digit',
      hour12: false,
      timeZone: timeZone || 'UTC',
    }).format(new Date(isoString));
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
    const formatted = new Intl.DateTimeFormat('en-CA', {
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
      hour12: false,
      timeZone: tz,
    }).format(new Date(isoString));
    return `${formatted} (${tz})`;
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
  if (
    model.includes('no api key') ||
    model.includes('quantitative-fallback') ||
    model.endsWith('(error)')
  ) {
    return false;
  }
  return true;
}

export function matchesTickerQuery(ticker: string, rawQuery: string): boolean {
  const q = rawQuery.trim().toLowerCase();
  if (!q) return true;
  const tokens = q.split(/[\s,]+/).filter(Boolean);
  const sym = ticker.toLowerCase();
  return tokens.some((tok) => sym.includes(tok));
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
  if (s.includes('BULL')) {
    return 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30';
  }
  if (s.includes('BEAR')) {
    return 'bg-rose-500/15 text-rose-300 border-rose-500/30';
  }
  if (s.includes('MIX')) {
    return 'bg-amber-500/15 text-amber-300 border-amber-500/30';
  }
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
