import type { JSX } from 'preact';
import { useEffect, useMemo, useState, type Dispatch, type StateUpdater } from 'preact/hooks';
import { Briefcase, Check, Edit3, Loader2, Plus, Trash2, X } from '../../components/icons';
import {
  api, Currency, formatMoney, HoldingItem, isValidStrategyTag, matchesTickerQuery,
  PortfolioSummary, STRATEGY_TAG_LIST, StrategyTag, TransactionModalPreset, TransactionRecord, WatchlistItem,
} from '../../api';
import { EmptyFilterState, SearchInput, StrategyFilterPills } from '../../components/FilterControls';
import { LedgerHistoryList } from '../../components/LedgerHistoryList';
import { LoadingSpinner } from '../../components/LoadingSpinner';
import { PaginationBar } from '../../components/PaginationBar';
import { StrategyQuickPicker } from '../../components/StrategyQuickPicker';
import { AlertBanner, StrategyTagButtons } from '../../components/ui';
import { WatchlistEditorCard } from './WatchlistEditorCard';

const PAGE_SIZE = 10;

interface HoldingsOverrideSectionProps {
  currency: Currency; fxRate: number; userTimezone: string; isLoadingPortfolio: boolean;
  summary: PortfolioSummary | null; holdings: HoldingItem[]; watchlist?: WatchlistItem[];
  recentTransactions: TransactionRecord[]; holdingsPage: number;
  onHoldingsPageChange: Dispatch<StateUpdater<number>>; holdingsSearch: string;
  onHoldingsSearchChange: (q: string) => void;
  onOpenTransactionModal: (preset?: TransactionModalPreset) => void;
  onPortfolioChanged: () => Promise<void>;
}

export const HoldingsOverrideSection = ({
  currency, fxRate, userTimezone, isLoadingPortfolio, summary, holdings, watchlist,
  recentTransactions, holdingsPage, onHoldingsPageChange, holdingsSearch, onHoldingsSearchChange,
  onOpenTransactionModal, onPortfolioChanged,
}: HoldingsOverrideSectionProps) => {
  const [editingTicker, setEditingTicker] = useState<string | null>(null);
  const [editDraft, setEditDraft] = useState({ shares: '', avgCost: '', netCost: '', strategyTag: '' as StrategyTag | '', notes: '' });
  const [overrideError, setOverrideError] = useState<string | null>(null);
  const [isSavingOverride, setIsSavingOverride] = useState(false);
  const [holdingsTagFilter, setHoldingsTagFilter] = useState<'all' | StrategyTag>('all');

  const handleSearch = (val: string) => { onHoldingsSearchChange(val); onHoldingsPageChange(1); };
  const countsByTag = useMemo(
    () => Object.fromEntries(STRATEGY_TAG_LIST.map((t) => [t, holdings.filter((h) => h.strategy_tag === t).length])) as Record<StrategyTag, number>,
    [holdings]
  );
  const filtered = useMemo(
    () => holdings.filter((h) => (holdingsTagFilter === 'all' || h.strategy_tag === holdingsTagFilter) && matchesTickerQuery(h.ticker, holdingsSearch)),
    [holdings, holdingsSearch, holdingsTagFilter]
  );
  useEffect(() => { onHoldingsPageChange((p) => Math.min(p, Math.max(1, Math.ceil(filtered.length / PAGE_SIZE)))); }, [filtered.length, onHoldingsPageChange]);
  const paginated = filtered.slice((holdingsPage - 1) * PAGE_SIZE, holdingsPage * PAGE_SIZE);

  const startEdit = (h: HoldingItem) => {
    setEditingTicker(h.ticker);
    setEditDraft({ shares: String(h.shares), avgCost: String(h.avg_cost_usd), netCost: String(h.net_cost_usd), strategyTag: isValidStrategyTag(h.strategy_tag) ? h.strategy_tag : '', notes: h.notes || '' });
    setOverrideError(null);
  };

  const updateCostField = (field: 'shares' | 'avgCost' | 'netCost', val: string) =>
    setEditDraft((prev) => {
      const next = { ...prev, [field]: val };
      const s = parseFloat(next.shares), avg = parseFloat(next.avgCost), net = parseFloat(next.netCost);
      if (field === 'netCost') { if (!isNaN(s) && s > 0 && !isNaN(net) && net >= 0) next.avgCost = (net / s).toFixed(6); }
      else if (!isNaN(s) && s > 0 && !isNaN(avg) && avg >= 0) next.netCost = (s * avg).toFixed(4);
      return next;
    });

  const saveDirectOverride = async (ticker: string) => {
    const s = parseFloat(editDraft.shares), avg = parseFloat(editDraft.avgCost);
    if (isNaN(s) || s < 0 || isNaN(avg) || avg < 0) return;
    if (s > 0 && !editDraft.strategyTag) { setOverrideError('Please pick a Strategy Tag (Core, Satellite, or Trade) before saving.'); return; }
    setIsSavingOverride(true); setOverrideError(null);
    try {
      await api.overrideHolding(ticker, { shares: s, avg_cost_usd: avg, strategy_tag: editDraft.strategyTag || undefined, notes: editDraft.notes });
      setEditingTicker(null);
      await onPortfolioChanged();
    } catch (err) { setOverrideError(err instanceof Error ? err.message : 'Failed to update holding.'); }
    finally { setIsSavingOverride(false); }
  };

  const handleDelete = async (ticker: string) => {
    try { await api.deleteHolding(ticker); await onPortfolioChanged(); }
    catch (err) { setOverrideError(err instanceof Error ? err.message : 'Failed to delete holding.'); }
  };

  return (
    <div className="card p-4 sm:p-6 shadow-xl space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-base sm:text-lg font-bold text-white row"><Briefcase className="h-5 w-5 text-emerald-400" />Holdings, Watchlist &amp; Ledger Manager</h2>
          <p className="text-xs text-slate-400 mt-0.5">
            Use <strong>+ Transaction</strong> for real stock buys/sells and cash deposits/withdrawals. Use the manual override table below only to switch strategies, update AI notes, or fix initial cost-basis typos (manual overrides do not move Cash).
          </p>
        </div>
        <button type="button" onClick={() => onOpenTransactionModal({ mode: 'stock', side: 'BUY' })} className="btn-pri shrink-0 rounded-xl px-3.5 py-2 shadow">
          <Plus className="h-4 w-4 stroke-[2.5]" />Log Transaction / Cash
        </button>
      </div>

      <WatchlistEditorCard watchlistProp={watchlist} onPortfolioChanged={onPortfolioChanged} />

      <div>
        <h3 className="mb-2 text-xs font-bold kicker">Current Holdings — Click Strategy badge to switch in 1 click, or &quot;Edit&quot; for emergency Share / Cost fix (does not move Cash)</h3>
        {overrideError && <AlertBanner tone="rose" className="mb-3">{overrideError}</AlertBanner>}
        {isLoadingPortfolio ? (
          <div className="subcard py-8"><LoadingSpinner label="Loading holdings..." /></div>
        ) : holdings.length === 0 ? (
          <div className="box-dashed p-6 text-center text-xs text-slate-500">No holdings yet. Click <strong>Log Transaction / Cash</strong> above to add your first stock.</div>
        ) : (
          <div>
            <StrategyFilterPills
              value={holdingsTagFilter}
              onChange={(tag) => { setHoldingsTagFilter((p) => (tag !== 'all' && p === tag ? 'all' : tag)); onHoldingsPageChange(1); }}
              totalCount={holdings.length} countsByTag={countsByTag} className="mb-2.5 flex flex-wrap items-center gap-1.5"
            />
            <SearchInput
              value={holdingsSearch} onChange={handleSearch} placeholder="Search holding by ticker (e.g. MELI, ORCL)..."
              className="mb-3 relative" inputClassName="w-full rounded-lg border border-slate-800 bg-slate-950/80 pl-8 pr-8 py-1.5 text-xs text-slate-200 placeholder-slate-500 focus:border-emerald-500/60 focus:outline-none"
            />
            {filtered.length === 0 ? (
              <EmptyFilterState message="No holdings matched your filter." resetLabel="Reset filters" className="box-dashed p-5 text-center text-xs text-slate-400" onReset={() => { handleSearch(''); setHoldingsTagFilter('all'); }} />
            ) : (
              <>
                <div className="overflow-x-auto">
                  <table className="w-full text-left border-collapse">
                    <thead>
                      <tr className="border-b border-slate-800 t11 kicker">
                        <th className="py-2.5 pr-2">Ticker</th><th className="py-2.5 px-2">Strategy</th>
                        <th className="py-2.5 px-2 text-right">Shares</th><th className="py-2.5 px-2 text-right">Avg Price</th>
                        <th className="py-2.5 px-2 text-right">Net Cost</th><th className="py-2.5 pl-2 text-right">Actions</th>
                      </tr>
                    </thead>
                    <tbody className="select-text divide-y divide-slate-800/70 text-xs sm:text-sm">
                      {paginated.map((h) => {
                        if (editingTicker === h.ticker) {
                          const onKeyDown = (e: JSX.TargetedKeyboardEvent<HTMLInputElement>) => {
                            if (e.key === 'Enter') { e.preventDefault(); void saveDirectOverride(h.ticker); }
                            else if (e.key === 'Escape') { e.preventDefault(); setEditingTicker(null); }
                          };
                          return (
                            <tr key={h.ticker}>
                              <td colSpan={6} className="py-2.5">
                                <div className="rounded-xl border border-emerald-500/45 bg-slate-900/90 p-3 sm:p-3.5 shadow-lg space-y-3">
                                  <div className="row-bw">
                                    <div className="row-w gap-2.5">
                                      <span className="rounded-lg bg-slate-950 px-2.5 py-1 text-sm font-bold text-white border border-slate-800">{h.ticker}</span>
                                      <StrategyTagButtons value={editDraft.strategyTag} onChange={(t) => { setEditDraft((p) => ({ ...p, strategyTag: t })); setOverrideError(null); }} showHorizon={false} className="iflex-sm" />
                                    </div>
                                    <div className="row-sm ml-auto">
                                      <button type="button" disabled={isSavingOverride} onClick={() => saveDirectOverride(h.ticker)} className="btn-pri px-3 py-1.5">
                                        {isSavingOverride ? <Loader2 className="ico-sm animate-spin" /> : <Check className="ico-sm stroke-[2.5]" />}Save
                                      </button>
                                      <button type="button" disabled={isSavingOverride} onClick={() => setEditingTicker(null)} className="iflex-sm rounded-lg border border-slate-700 bg-slate-800 px-2.5 py-1.5 text-xs font-medium text-slate-300 hover:text-white transition">
                                        <X className="ico-sm" />Cancel
                                      </button>
                                    </div>
                                  </div>
                                  <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-3">
                                    {([{ key: 'shares', label: 'Shares', prefix: false }, { key: 'avgCost', label: 'Avg Price (USD)', prefix: true }, { key: 'netCost', label: 'Net Cost (USD)', prefix: true }] as const).map((f) => (
                                      <div key={f.key}>
                                        <label className="mb-1 block t10 font-semibold kicker">{f.label}</label>
                                        <div className="relative">
                                          {f.prefix && <span className="pointer-events-none absolute left-2.5 top-1.5 font-mono text-xs text-slate-500">$</span>}
                                          <input type="number" step="any" value={editDraft[f.key]} onKeyDown={onKeyDown} onInput={(e) => updateCostField(f.key, e.currentTarget.value)} className={`w-full inp font-mono py-1.5 ${f.prefix ? 'pl-6 pr-2.5' : 'px-2.5'}`} />
                                        </div>
                                      </div>
                                    ))}
                                  </div>
                                  <div>
                                    <label className="mb-1 block t10 font-semibold kicker">Strategy Note for AI Advisor (Optional)</label>
                                    <input type="text" value={editDraft.notes} onKeyDown={onKeyDown} onInput={(e) => setEditDraft((p) => ({ ...p, notes: e.currentTarget.value }))} placeholder="e.g. Accumulate on dips, trim above target, exit before earnings..." className="w-full inp py-1.5 placeholder-slate-500" />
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
                              {h.notes && <div title={h.notes} className="mt-0.5 max-w-[190px] truncate t11 text-slate-400">{h.notes}</div>}
                            </td>
                            <td className="py-3 px-2 whitespace-nowrap"><StrategyQuickPicker holding={h} onUpdated={onPortfolioChanged} onError={setOverrideError} /></td>
                            <td className="py-3 px-2 text-right font-mono text-slate-200 whitespace-nowrap">{h.shares}</td>
                            <td className="py-3 px-2 text-right font-mono text-slate-300 whitespace-nowrap">${h.avg_cost_usd.toFixed(4)}</td>
                            <td className="py-3 px-2 text-right font-mono whitespace-nowrap">
                              <div className="text-white font-semibold">{formatMoney(h.net_cost_usd, currency, fxRate)}</div>
                              <div className="text-slate-500 t11">{formatMoney(h.net_cost_usd, currency === 'USD' ? 'THB' : 'USD', fxRate)}</div>
                            </td>
                            <td className="py-3 pl-2 text-right whitespace-nowrap">
                              <div className="iflex">
                                <button type="button" onClick={() => startEdit(h)} className="iflex-sm rounded-lg border border-slate-700 bg-slate-800/80 px-2.5 py-1 text-xs text-slate-200 hover:border-emerald-500/50 hover:text-emerald-300 transition"><Edit3 className="ico-sm" />Edit</button>
                                <button type="button" onClick={() => handleDelete(h.ticker)} className="inline-flex items-center box-sm bg-slate-900 p-1.5 text-slate-400 hover:border-rose-500/40 hover:text-rose-400 transition" title="Delete holding (manual removal)"><Trash2 className="ico-sm" /></button>
                              </div>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
                <PaginationBar page={holdingsPage} totalItems={filtered.length} pageSize={PAGE_SIZE} onPageChange={onHoldingsPageChange} itemLabel="holdings" />
              </>
            )}
          </div>
        )}
      </div>

      <LedgerHistoryList transactions={recentTransactions} canUndoLast={summary?.can_undo_last_transaction} currency={currency} fxRate={fxRate} userTimezone={userTimezone} onChanged={onPortfolioChanged} onError={setOverrideError} />
    </div>
  );
};
