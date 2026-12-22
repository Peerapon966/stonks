import React from 'react';
import { Calculator } from './icons';
import { Currency, HoldingItem, TransactionModalPreset, TransactionRecord } from '../api';
import { LedgerHistoryList } from './LedgerHistoryList';
import { ModalShell } from './ModalShell';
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
}) => (
  <ModalShell
    open={isOpen}
    onClose={onClose}
    maxWidthClass="max-w-2xl"
    icon={<Calculator className="h-4 w-4" />}
    title={isLineQuickMode ? 'Quick Portfolio & Cash Update' : 'Log Stock Order or Cash Event'}
    subtitle="BUY pulls from Cash • SELL transfers proceeds to Cash & records Realized P&L"
    headerClassName="px-4 sm:px-6 pt-4 sm:pt-6 pb-3"
    bodyClassName="px-4 sm:px-6 pb-4 sm:pb-6 space-y-4"
  >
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
  </ModalShell>
);
