import React from 'react';
import { Calculator, X } from 'lucide-react';
import {
  Currency,
  HoldingItem,
  TransactionModalPreset,
  TransactionRecord,
} from '../api';
import { LedgerHistoryList } from './LedgerHistoryList';
import { TransactionForm } from './TransactionForm';

interface TransactionModalProps {
  isOpen: boolean;
  isLineQuickMode?: boolean;
  preset?: TransactionModalPreset | null;
  currency: Currency;
  fxRate: number;
  userTimezone: string;
  holdings: HoldingItem[];
  recentTransactions: TransactionRecord[];
  canUndoLast?: boolean;
  onClose: () => void;
  onPortfolioChanged: () => Promise<void>;
  onError?: (msg: string) => void;
}

export const TransactionModal: React.FC<TransactionModalProps> = ({
  isOpen,
  isLineQuickMode = false,
  preset = null,
  currency,
  fxRate,
  userTimezone,
  holdings,
  recentTransactions,
  canUndoLast = false,
  onClose,
  onPortfolioChanged,
  onError,
}) => {
  if (!isOpen) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/85 backdrop-blur-sm p-3 sm:p-4 overflow-y-auto">
      <div className="my-auto w-full max-w-2xl rounded-2xl border border-slate-700/90 bg-slate-900 p-4 sm:p-6 shadow-2xl space-y-4">
        <div className="flex items-center justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-emerald-500/15 border border-emerald-500/35 text-emerald-400">
              <Calculator className="h-4 w-4" />
            </div>
            <div>
              <h3 className="text-base font-bold text-white leading-tight">
                {isLineQuickMode ? 'Quick Portfolio & Cash Update' : 'Log Stock Order or Cash Event'}
              </h3>
              <p className="text-[11px] text-slate-400">
                BUY pulls from Cash • SELL transfers proceeds to Cash &amp; records Realized P&amp;L
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close modal"
            className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-800 hover:text-white transition"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <TransactionForm
          currency={currency}
          fxRate={fxRate}
          holdings={holdings}
          preset={preset}
          onSuccess={onPortfolioChanged}
        />

        <LedgerHistoryList
          transactions={recentTransactions}
          canUndoLast={canUndoLast}
          currency={currency}
          fxRate={fxRate}
          userTimezone={userTimezone}
          onChanged={onPortfolioChanged}
          onError={onError}
        />

        <div className="flex justify-end pt-1">
          <button
            type="button"
            onClick={onClose}
            className="rounded-xl border border-slate-700 bg-slate-800 px-4 py-1.5 text-xs font-bold text-slate-200 hover:bg-slate-700 transition"
          >
            Done
          </button>
        </div>
      </div>
    </div>
  );
};
