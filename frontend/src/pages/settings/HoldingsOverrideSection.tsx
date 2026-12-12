import React, { useEffect, useMemo, useState } from 'react';
import { Briefcase, Check, Edit3, Loader2, Plus, Search, Trash2, X } from 'lucide-react';
import {
  api,
  Currency,
  formatMoney,
  HoldingItem,
  isValidStrategyTag,
  PortfolioSummary,
  STRATEGY_TAG_LIST,
  STRATEGY_TAG_META,
  StrategyTag,
  TransactionModalPreset,
  TransactionRecord,
  WatchlistItem,
} from '../../api';
import { LedgerHistoryList } from '../../components/LedgerHistoryList';
import { LoadingSpinner } from '../../components/LoadingSpinner';
import { PaginationBar } from '../../components/PaginationBar';
import { StrategyQuickPicker } from '../../components/StrategyQuickPicker';
import { WatchlistEditorCard } from './WatchlistEditorCard';

const SETTINGS_HOLDINGS_PAGE_SIZE = 10;

interface HoldingsOverrideSectionProps {
  currency: Currency;
  fxRate: number;
  userTimezone: string;
  isLoadingPortfolio: boolean;
  summary: PortfolioSummary | null;
  holdings: HoldingItem[];
  watchlist?: WatchlistItem[];
  recentTransactions: TransactionRecord[];
  holdingsPage: number;
  onHoldingsPageChange: React.Dispatch<React.SetStateAction<number>>;
  holdingsSearch: string;
  onHoldingsSearchChange: (q: string) => void;
  onEditingChange: (isEditing: boolean) => void;
  onOpenTransactionModal: (preset?: TransactionModalPreset) => void;
  onPortfolioChanged: () => Promise<void>;
}

export const HoldingsOverrideSection: React.FC<HoldingsOverrideSectionProps> = ({
  currency,
  fxRate,
  userTimezone,
  isLoadingPortfolio,
  summary,
  holdings,
  watchlist,
  recentTransactions,
  holdingsPage,
  onHoldingsPageChange,
  holdingsSearch,
  onHoldingsSearchChange,
  onEditingChange,
  onOpenTransactionModal,
  onPortfolioChanged,
}) => {
  const [editingTicker, setEditingTicker] = useState<string | null>(null);
  const [editShares, setEditShares] = useState('');
  const [editAvgCost, setEditAvgCost] = useState('');
  const [editNetCost, setEditNetCost] = useState('');
  const [editStrategyTag, setEditStrategyTag] = useState<StrategyTag | ''>('');
  const [editNotes, setEditNotes] = useState('');
  const [overrideError, setOverrideError] = useState<string | null>(null);
  const [isSavingOverride, setIsSavingOverride] = useState(false);
  const [holdingsTagFilter, setHoldingsTagFilter] = useState<'all' | StrategyTag>('all');

  useEffect(() => {
    onEditingChange(editingTicker !== null);
  }, [editingTicker, onEditingChange]);

  const handleHoldingsSearchChange = (val: string) => {
    onHoldingsSearchChange(val);
    onHoldingsPageChange(1);
  };

  const filteredSettingsHoldings = useMemo(() => {
    const q = holdingsSearch.trim().toLowerCase();
    const tokens = q ? q.split(/[\s,]+/).filter(Boolean) : [];
    return holdings.filter((h) => {
      if (holdingsTagFilter !== 'all' && h.strategy_tag !== holdingsTagFilter) {
        return false;
      }
      if (tokens.length === 0) return true;
      return tokens.some((tok) => h.ticker.toLowerCase().includes(tok));
    });
  }, [holdings, holdingsSearch, holdingsTagFilter]);

  useEffect(() => {
    const maxPage = Math.max(
      1,
      Math.ceil(filteredSettingsHoldings.length / SETTINGS_HOLDINGS_PAGE_SIZE)
    );
    onHoldingsPageChange((prev) => Math.min(prev, maxPage));
  }, [filteredSettingsHoldings.length, onHoldingsPageChange]);

  const paginatedSettingsHoldings = filteredSettingsHoldings.slice(
    (holdingsPage - 1) * SETTINGS_HOLDINGS_PAGE_SIZE,
    holdingsPage * SETTINGS_HOLDINGS_PAGE_SIZE
  );

  const startEditingHolding = (h: HoldingItem) => {
    setEditingTicker(h.ticker);
    setEditShares(String(h.shares));
    setEditAvgCost(String(h.avg_cost_usd));
    setEditNetCost(String(h.net_cost_usd));
    setEditStrategyTag(isValidStrategyTag(h.strategy_tag) ? h.strategy_tag : '');
    setEditNotes(h.notes || '');
    setOverrideError(null);
  };

  const handleEditSharesChange = (val: string) => {
    setEditShares(val);
    const s = parseFloat(val);
    const avg = parseFloat(editAvgCost);
    if (!isNaN(s) && s > 0 && !isNaN(avg) && avg >= 0) {
      setEditNetCost((s * avg).toFixed(4));
    }
  };

  const handleEditAvgChange = (val: string) => {
    setEditAvgCost(val);
    const s = parseFloat(editShares);
    const avg = parseFloat(val);
    if (!isNaN(s) && s > 0 && !isNaN(avg) && avg >= 0) {
      setEditNetCost((s * avg).toFixed(4));
    }
  };

  const handleEditNetChange = (val: string) => {
    setEditNetCost(val);
    const s = parseFloat(editShares);
    const net = parseFloat(val);
    if (!isNaN(s) && s > 0 && !isNaN(net) && net >= 0) {
      setEditAvgCost((net / s).toFixed(6));
    }
  };

  const saveDirectOverride = async (ticker: string) => {
    const s = parseFloat(editShares);
    const avg = parseFloat(editAvgCost);
    if (isNaN(s) || s < 0 || isNaN(avg) || avg < 0) return;
    if (s > 0 && !editStrategyTag) {
      setOverrideError(
        'Please pick a Strategy Tag (Core, Satellite, or Trade) before saving.'
      );
      return;
    }

    setIsSavingOverride(true);
    setOverrideError(null);
    try {
      await api.overrideHolding(ticker, {
        shares: s,
        avg_cost_usd: avg,
        strategy_tag: editStrategyTag || undefined,
        notes: editNotes,
      });
      setEditingTicker(null);
      await onPortfolioChanged();
    } catch (err: unknown) {
      setOverrideError(
        err instanceof Error ? err.message : 'Failed to update holding.'
      );
    } finally {
      setIsSavingOverride(false);
    }
  };

  const handleDeleteHolding = async (ticker: string) => {
    try {
      await api.deleteHolding(ticker);
      await onPortfolioChanged();
    } catch (err) {
      setOverrideError(
        err instanceof Error ? err.message : 'Failed to delete holding.'
      );
    }
  };

  return (
    <div className="rounded-2xl border border-slate-800 bg-slate-900/75 p-4 sm:p-6 shadow-xl space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-base sm:text-lg font-bold text-white flex items-center gap-2">
            <Briefcase className="h-5 w-5 text-emerald-400" />
            Holdings, Watchlist &amp; Ledger Manager
          </h2>
          <p className="text-xs text-slate-400 mt-0.5">
            Use <strong>+ Transaction</strong> for real stock buys/sells and cash deposits/withdrawals. Use the manual override table below only to switch strategies, update AI notes, or fix initial cost-basis typos (manual overrides do not move Cash).
          </p>
        </div>

        <button
          type="button"
          onClick={() => onOpenTransactionModal({ mode: 'stock', side: 'BUY' })}
          className="inline-flex shrink-0 items-center gap-1.5 rounded-xl bg-emerald-500 px-3.5 py-2 text-xs font-bold text-slate-950 shadow hover:bg-emerald-400 transition"
        >
          <Plus className="h-4 w-4 stroke-[2.5]" />
          Log Transaction / Cash
        </button>
      </div>

      {/* Watchlist ("Radar") Card */}
      <WatchlistEditorCard
        watchlistProp={watchlist}
        onPortfolioChanged={onPortfolioChanged}
      />

      {/* Manual Override Holdings Table */}
      <div>
        <div className="mb-2 flex items-center justify-between">
          <h3 className="text-xs font-bold uppercase tracking-wider text-slate-400">
            Current Holdings — Click Strategy badge to switch in 1 click, or &quot;Edit&quot; for emergency Share / Cost fix (does not move Cash)
          </h3>
        </div>

        {overrideError && (
          <div className="mb-3 rounded-lg border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-xs text-rose-300">
            {overrideError}
          </div>
        )}

        {isLoadingPortfolio ? (
          <div className="rounded-xl border border-slate-800/80 bg-slate-950/40 py-8">
            <LoadingSpinner label="Loading holdings..." />
          </div>
        ) : holdings.length === 0 ? (
          <div className="rounded-xl border border-dashed border-slate-800 p-6 text-center text-xs text-slate-500">
            No holdings yet. Click <strong>Log Transaction / Cash</strong> above to add your first stock.
          </div>
        ) : (
          <div>
            <div className="mb-2.5 flex flex-wrap items-center gap-1.5">
              <button
                type="button"
                onClick={() => {
                  setHoldingsTagFilter('all');
                  onHoldingsPageChange(1);
                }}
                className={`rounded-lg border px-2.5 py-1 text-[11px] font-semibold transition ${
                  holdingsTagFilter === 'all'
                    ? 'border-emerald-500/60 bg-emerald-500/15 text-emerald-200'
                    : 'border-slate-800 bg-slate-950/80 text-slate-400 hover:border-slate-700 hover:text-slate-200'
                }`}
              >
                All ({holdings.length})
              </button>
              {STRATEGY_TAG_LIST.map((tagId) => {
                const meta = STRATEGY_TAG_META[tagId];
                const count = holdings.filter((h) => h.strategy_tag === tagId).length;
                const isActive = holdingsTagFilter === tagId;
                return (
                  <button
                    key={tagId}
                    type="button"
                    onClick={() => {
                      setHoldingsTagFilter((prev) => (prev === tagId ? 'all' : tagId));
                      onHoldingsPageChange(1);
                    }}
                    className={`rounded-lg border px-2.5 py-1 text-[11px] font-semibold transition ${
                      isActive
                        ? meta.activeClass
                        : 'border-slate-800 bg-slate-950/80 text-slate-400 hover:border-slate-700 hover:text-slate-200'
                    }`}
                  >
                    {meta.label} ({count})
                  </button>
                );
              })}
            </div>

            <div className="mb-3 relative">
              <Search className="pointer-events-none absolute left-2.5 top-2.5 h-3.5 w-3.5 text-slate-500" />
              <input
                type="text"
                value={holdingsSearch}
                onChange={(e) => handleHoldingsSearchChange(e.target.value)}
                placeholder="Search holding by ticker (e.g. MELI, ORCL)..."
                aria-label="Search holdings by ticker"
                className="w-full rounded-lg border border-slate-800 bg-slate-950/90 pl-8 pr-8 py-1.5 text-xs text-slate-200 placeholder-slate-500 focus:border-emerald-500/60 focus:outline-none"
              />
              {holdingsSearch && (
                <button
                  type="button"
                  onClick={() => handleHoldingsSearchChange('')}
                  aria-label="Clear holdings search"
                  className="absolute right-2 top-2 text-slate-500 hover:text-slate-200 transition"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              )}
            </div>

            {filteredSettingsHoldings.length === 0 ? (
              <div className="rounded-xl border border-dashed border-slate-800 p-5 text-center text-xs text-slate-400">
                No holdings matched your filter.{' '}
                <button
                  type="button"
                  onClick={() => {
                    handleHoldingsSearchChange('');
                    setHoldingsTagFilter('all');
                  }}
                  className="text-emerald-400 underline hover:text-emerald-300"
                >
                  Reset filters
                </button>
              </div>
            ) : (
              <>
                <div className="overflow-x-auto">
                  <table className="w-full text-left border-collapse">
                    <thead>
                      <tr className="border-b border-slate-800 text-[11px] uppercase tracking-wider text-slate-400">
                        <th className="py-2.5 pr-2">Ticker</th>
                        <th className="py-2.5 px-2">Strategy</th>
                        <th className="py-2.5 px-2 text-right">Shares</th>
                        <th className="py-2.5 px-2 text-right">Avg Price</th>
                        <th className="py-2.5 px-2 text-right">Net Cost</th>
                        <th className="py-2.5 pl-2 text-right">Actions</th>
                      </tr>
                    </thead>
                    <tbody className="select-text divide-y divide-slate-800/70 text-xs sm:text-sm">
                      {paginatedSettingsHoldings.map((h) => {
                        const isEditing = editingTicker === h.ticker;
                        const handleEditKeyDown = (
                          e: React.KeyboardEvent<HTMLInputElement>
                        ) => {
                          if (e.key === 'Enter') {
                            e.preventDefault();
                            void saveDirectOverride(h.ticker);
                          } else if (e.key === 'Escape') {
                            e.preventDefault();
                            setEditingTicker(null);
                          }
                        };

                        if (isEditing) {
                          return (
                            <tr key={h.ticker}>
                              <td colSpan={6} className="py-2.5">
                                <div className="rounded-xl border border-emerald-500/45 bg-slate-900/90 p-3 sm:p-3.5 shadow-lg space-y-3">
                                  <div className="flex flex-wrap items-center justify-between gap-2">
                                    <div className="flex flex-wrap items-center gap-2.5">
                                      <span className="rounded-lg bg-slate-950 px-2.5 py-1 text-sm font-bold text-white border border-slate-800">
                                        {h.ticker}
                                      </span>
                                      <div className="inline-flex items-center gap-1">
                                        {STRATEGY_TAG_LIST.map((tagId) => {
                                          const meta = STRATEGY_TAG_META[tagId];
                                          const selected = editStrategyTag === tagId;
                                          return (
                                            <button
                                              key={tagId}
                                              type="button"
                                              onClick={() => {
                                                setEditStrategyTag(tagId);
                                                setOverrideError(null);
                                              }}
                                              className={`rounded-lg border px-2.5 py-1 text-xs font-bold transition ${
                                                selected
                                                  ? meta.activeClass
                                                  : 'border-slate-700/90 bg-slate-950 text-slate-400 hover:border-slate-600 hover:text-slate-200'
                                              }`}
                                            >
                                              {meta.label}
                                            </button>
                                          );
                                        })}
                                      </div>
                                    </div>

                                    <div className="flex items-center gap-1.5 ml-auto">
                                      <button
                                        type="button"
                                        disabled={isSavingOverride}
                                        onClick={() => saveDirectOverride(h.ticker)}
                                        className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-500 px-3 py-1.5 text-xs font-bold text-slate-950 hover:bg-emerald-400 disabled:opacity-50 transition"
                                      >
                                        {isSavingOverride ? (
                                          <Loader2 className="h-3.5 w-3.5 animate-spin" />
                                        ) : (
                                          <Check className="h-3.5 w-3.5 stroke-[2.5]" />
                                        )}
                                        Save
                                      </button>
                                      <button
                                        type="button"
                                        disabled={isSavingOverride}
                                        onClick={() => setEditingTicker(null)}
                                        className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-800 px-2.5 py-1.5 text-xs font-medium text-slate-300 hover:text-white transition"
                                      >
                                        <X className="h-3.5 w-3.5" />
                                        Cancel
                                      </button>
                                    </div>
                                  </div>

                                  <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-3">
                                    <div>
                                      <label className="mb-1 block text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                                        Shares
                                      </label>
                                      <input
                                        type="number"
                                        step="any"
                                        value={editShares}
                                        onKeyDown={handleEditKeyDown}
                                        onChange={(e) => handleEditSharesChange(e.target.value)}
                                        className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 font-mono text-xs text-white focus:border-emerald-500 focus:outline-none"
                                      />
                                    </div>

                                    <div>
                                      <label className="mb-1 block text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                                        Avg Price (USD)
                                      </label>
                                      <div className="relative">
                                        <span className="pointer-events-none absolute left-2.5 top-1.5 font-mono text-xs text-slate-500">
                                          $
                                        </span>
                                        <input
                                          type="number"
                                          step="any"
                                          value={editAvgCost}
                                          onKeyDown={handleEditKeyDown}
                                          onChange={(e) => handleEditAvgChange(e.target.value)}
                                          className="w-full rounded-lg border border-slate-700 bg-slate-950 pl-6 pr-2.5 py-1.5 font-mono text-xs text-white focus:border-emerald-500 focus:outline-none"
                                        />
                                      </div>
                                    </div>

                                    <div>
                                      <label className="mb-1 block text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                                        Net Cost (USD)
                                      </label>
                                      <div className="relative">
                                        <span className="pointer-events-none absolute left-2.5 top-1.5 font-mono text-xs text-slate-500">
                                          $
                                        </span>
                                        <input
                                          type="number"
                                          step="any"
                                          value={editNetCost}
                                          onKeyDown={handleEditKeyDown}
                                          onChange={(e) => handleEditNetChange(e.target.value)}
                                          className="w-full rounded-lg border border-slate-700 bg-slate-950 pl-6 pr-2.5 py-1.5 font-mono text-xs text-white focus:border-emerald-500 focus:outline-none"
                                        />
                                      </div>
                                    </div>
                                  </div>

                                  <div>
                                    <label className="mb-1 block text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                                      Strategy Note for AI Advisor (Optional)
                                    </label>
                                    <input
                                      type="text"
                                      value={editNotes}
                                      onKeyDown={handleEditKeyDown}
                                      onChange={(e) => setEditNotes(e.target.value)}
                                      placeholder="e.g. Accumulate on dips, trim above target, exit before earnings..."
                                      className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-white placeholder-slate-500 focus:border-emerald-500 focus:outline-none"
                                    />
                                  </div>
                                </div>
                              </td>
                            </tr>
                          );
                        }

                        return (
                          <tr key={h.ticker} className="hover:bg-slate-800/25">
                            <td className="py-3 pr-2">
                              <div className="font-bold text-white">{h.ticker}</div>
                              {h.notes ? (
                                <div
                                  title={h.notes}
                                  className="mt-0.5 max-w-[190px] truncate text-[11px] text-slate-400"
                                >
                                  {h.notes}
                                </div>
                              ) : null}
                            </td>
                            <td className="py-3 px-2 whitespace-nowrap">
                              <StrategyQuickPicker
                                holding={h}
                                onUpdated={onPortfolioChanged}
                                onError={(msg) => setOverrideError(msg)}
                              />
                            </td>
                            <td className="py-3 px-2 text-right font-mono text-slate-200 whitespace-nowrap">
                              {h.shares}
                            </td>
                            <td className="py-3 px-2 text-right font-mono text-slate-300 whitespace-nowrap">
                              ${h.avg_cost_usd.toFixed(4)}
                            </td>
                            <td className="py-3 px-2 text-right font-mono whitespace-nowrap">
                              <div className="text-white font-semibold">
                                {formatMoney(h.net_cost_usd, currency, fxRate)}
                              </div>
                              <div className="text-slate-500 text-[11px]">
                                {formatMoney(
                                  h.net_cost_usd,
                                  currency === 'USD' ? 'THB' : 'USD',
                                  fxRate
                                )}
                              </div>
                            </td>
                            <td className="py-3 pl-2 text-right whitespace-nowrap">
                              <div className="inline-flex items-center gap-1.5">
                                <button
                                  type="button"
                                  onClick={() => startEditingHolding(h)}
                                  className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-800/80 px-2.5 py-1 text-xs text-slate-200 hover:border-emerald-500/50 hover:text-emerald-300 transition"
                                >
                                  <Edit3 className="h-3.5 w-3.5" />
                                  Edit
                                </button>
                                <button
                                  type="button"
                                  onClick={() => handleDeleteHolding(h.ticker)}
                                  className="inline-flex items-center rounded-lg border border-slate-800 bg-slate-900 p-1.5 text-slate-400 hover:border-rose-500/40 hover:text-rose-400 transition"
                                  title="Delete holding (manual removal)"
                                >
                                  <Trash2 className="h-3.5 w-3.5" />
                                </button>
                              </div>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>

                <PaginationBar
                  page={holdingsPage}
                  totalItems={filteredSettingsHoldings.length}
                  pageSize={SETTINGS_HOLDINGS_PAGE_SIZE}
                  onPageChange={onHoldingsPageChange}
                  itemLabel="holdings"
                />
              </>
            )}
          </div>
        )}
      </div>

      {/* Full Asset & Cash Ledger Log + Undo */}
      <LedgerHistoryList
        transactions={recentTransactions}
        canUndoLast={summary?.can_undo_last_transaction}
        currency={currency}
        fxRate={fxRate}
        userTimezone={userTimezone}
        onChanged={onPortfolioChanged}
        onError={(msg) => setOverrideError(msg)}
      />
    </div>
  );
};
