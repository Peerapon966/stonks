import React, { useState } from 'react';
import { Loader2, RotateCcw } from 'lucide-react';
import {
  api,
  Currency,
  formatDateTimeInTz,
  formatMoney,
  formatSignedMoney,
  TransactionRecord,
} from '../api';

interface LedgerHistoryListProps {
  transactions: TransactionRecord[];
  canUndoLast?: boolean;
  currency: Currency;
  fxRate: number;
  userTimezone: string;
  onChanged: () => Promise<void>;
  onError?: (msg: string) => void;
}

const EVENT_BADGE: Record<string, string> = {
  BUY: 'bg-emerald-500/20 text-emerald-300 border-emerald-500/35',
  SELL: 'bg-rose-500/20 text-rose-300 border-rose-500/35',
  DEPOSIT: 'bg-sky-500/20 text-sky-300 border-sky-500/35',
  WITHDRAW: 'bg-amber-500/20 text-amber-300 border-amber-500/35',
  DIVIDEND: 'bg-violet-500/20 text-violet-300 border-violet-500/35',
  INIT: 'bg-slate-800 text-slate-300 border-slate-700',
};

export const LedgerHistoryList: React.FC<LedgerHistoryListProps> = ({
  transactions,
  canUndoLast = false,
  currency,
  fxRate,
  userTimezone,
  onChanged,
  onError,
}) => {
  const [isUndoing, setIsUndoing] = useState(false);

  const handleUndo = async () => {
    if (isUndoing) return;
    setIsUndoing(true);
    try {
      await api.undoLastTransaction();
      await onChanged();
    } catch (err: unknown) {
      onError?.(err instanceof Error ? err.message : 'Failed to undo last transaction.');
    } finally {
      setIsUndoing(false);
    }
  };

  if (transactions.length === 0) {
    return (
      <div className="rounded-xl border border-dashed border-slate-800 p-4 text-center text-xs text-slate-500">
        No transactions recorded yet.
      </div>
    );
  }

  return (
    <div className="rounded-xl border border-slate-800/90 bg-slate-950/60 p-3">
      <div className="mb-2 flex items-center justify-between gap-2">
        <span className="text-[11px] font-bold uppercase tracking-wider text-slate-400">
          Asset &amp; Cash Ledger ({transactions.length})
        </span>
        {canUndoLast && (
          <button
            type="button"
            disabled={isUndoing}
            onClick={handleUndo}
            title="Reverse the most recent ledger entry (restores shares, avg cost, realized P&L, and cash)"
            className="inline-flex items-center gap-1 rounded-lg border border-amber-500/40 bg-amber-500/10 px-2.5 py-1 text-[11px] font-semibold text-amber-300 hover:bg-amber-500/20 disabled:opacity-40 transition"
          >
            {isUndoing ? (
              <Loader2 className="h-3 w-3 animate-spin" />
            ) : (
              <RotateCcw className="h-3 w-3" />
            )}
            Undo Last Entry
          </button>
        )}
      </div>

      <div className="select-text max-h-52 overflow-y-auto divide-y divide-slate-800/70 text-xs">
        {transactions.map((tx) => {
          const ev = (tx.event_type || tx.side || 'BUY').toUpperCase();
          const badgeCls = EVENT_BADGE[ev] || EVENT_BADGE.INIT;
          const isStock = ev === 'BUY' || ev === 'SELL';
          const amt = tx.amount_usd ?? tx.shares * tx.price_usd;
          const realized = tx.realized_pnl_usd ?? 0;

          return (
            <div
              key={tx.id}
              className="flex flex-wrap items-center justify-between gap-2 py-2"
            >
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-1.5">
                  <span
                    className={`rounded border px-1.5 py-0.5 text-[10px] font-bold ${badgeCls}`}
                  >
                    {ev}
                  </span>
                  {tx.ticker && tx.ticker !== 'CASH' && (
                    <span className="font-bold text-white">{tx.ticker}</span>
                  )}
                  {isStock ? (
                    <span className="font-mono text-slate-300">
                      {tx.shares} sh @ ${tx.price_usd.toFixed(2)}
                      {(tx.fee_usd ?? 0) > 0 ? ` (+$${tx.fee_usd!.toFixed(2)} fee)` : ''}
                    </span>
                  ) : (
                    <span className="font-mono font-semibold text-slate-200">
                      {formatMoney(amt, currency, fxRate)}
                    </span>
                  )}
                  {ev === 'SELL' && (
                    <span
                      className={`rounded px-1.5 py-0.5 font-mono text-[11px] font-semibold ${
                        realized >= 0
                          ? 'bg-emerald-500/15 text-emerald-300'
                          : 'bg-rose-500/15 text-rose-300'
                      }`}
                    >
                      P&amp;L {formatSignedMoney(realized, currency, fxRate)}
                    </span>
                  )}
                </div>
                {tx.notes && (
                  <div className="mt-0.5 text-[11px] text-slate-400 truncate max-w-md">
                    {tx.notes}
                  </div>
                )}
              </div>

              <div className="text-right font-mono text-[11px] text-slate-400">
                {tx.resulting_cash_usd !== undefined && (
                  <div>
                    Cash:{' '}
                    <span
                      className={
                        tx.resulting_cash_usd < -0.005
                          ? 'text-amber-300 font-semibold'
                          : 'text-slate-200'
                      }
                    >
                      {formatMoney(tx.resulting_cash_usd, currency, fxRate)}
                    </span>
                  </div>
                )}
                <div className="text-[10px] text-slate-500">
                  {formatDateTimeInTz(tx.created_at, userTimezone)}
                </div>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
};
