import React, { useEffect, useState } from 'react';
import {
  AlertTriangle,
  ChevronDown,
  Plus,
  RefreshCw,
  Search,
  Wallet,
  X,
} from 'lucide-react';
import {
  Currency,
  formatMoney,
  formatSignedMoney,
  formatTimeInTz,
  FxInfo,
  getTradingViewChartUrl,
  HoldingItem,
  isValidStrategyTag,
  matchesTickerQuery,
  PortfolioSummary,
  readStoredBool,
  STRATEGY_TAG_LIST,
  STRATEGY_TAG_META,
  StrategyTag,
  TransactionModalPreset,
  TransactionRecord,
  WatchlistItem,
  writeStoredBool,
} from '../../api';
import { LedgerHistoryList } from '../LedgerHistoryList';
import { LoadingSpinner } from '../LoadingSpinner';
import { PaginationBar } from '../PaginationBar';
import { StrategyQuickPicker } from '../StrategyQuickPicker';

const PORTFOLIO_PAGE_SIZE = 6;
const STORAGE_KEY_PORTFOLIO_EXPANDED = 'stonks_ui_portfolio_expanded';

interface PortfolioOverviewCardProps {
  currency: Currency;
  userTimezone: string;
  fx: FxInfo;
  isLoadingPortfolio: boolean;
  isRefreshingFx: boolean;
  summary: PortfolioSummary | null;
  holdings: HoldingItem[];
  watchlist: WatchlistItem[];
  recentTransactions: TransactionRecord[];
  onRefreshFx: () => void;
  onOpenTransactionModal: (preset?: TransactionModalPreset) => void;
  onOpenPortfolioManager: () => void;
  onPortfolioChanged: () => Promise<void>;
  onShowNotice?: (tone: 'amber' | 'rose' | 'emerald', message: string) => void;
}

export const PortfolioOverviewCard: React.FC<PortfolioOverviewCardProps> = ({
  currency,
  userTimezone,
  fx,
  isLoadingPortfolio,
  isRefreshingFx,
  summary,
  holdings,
  watchlist,
  recentTransactions,
  onRefreshFx,
  onOpenTransactionModal,
  onOpenPortfolioManager,
  onPortfolioChanged,
  onShowNotice,
}) => {
  const [portfolioExpanded, setPortfolioExpanded] = useState(() =>
    readStoredBool(STORAGE_KEY_PORTFOLIO_EXPANDED, true)
  );
  const [portfolioPage, setPortfolioPage] = useState(1);
  const [portfolioTickerSearch, setPortfolioTickerSearch] = useState('');
  const [portfolioTagFilter, setPortfolioTagFilter] = useState<'all' | StrategyTag>('all');

  useEffect(() => {
    writeStoredBool(STORAGE_KEY_PORTFOLIO_EXPANDED, portfolioExpanded);
  }, [portfolioExpanded]);

  const fxRate = fx.rate || 34.5;

  const filteredHoldings = holdings.filter((h) => {
    if (portfolioTagFilter !== 'all' && h.strategy_tag !== portfolioTagFilter) {
      return false;
    }
    return matchesTickerQuery(h.ticker, portfolioTickerSearch);
  });

  useEffect(() => {
    setPortfolioPage(1);
  }, [portfolioTickerSearch, portfolioTagFilter]);

  useEffect(() => {
    const maxPage = Math.max(1, Math.ceil(filteredHoldings.length / PORTFOLIO_PAGE_SIZE));
    setPortfolioPage((prev) => Math.min(prev, maxPage));
  }, [filteredHoldings.length]);

  const paginatedHoldings = filteredHoldings.slice(
    (portfolioPage - 1) * PORTFOLIO_PAGE_SIZE,
    portfolioPage * PORTFOLIO_PAGE_SIZE
  );

  const cashUsd = summary?.available_cash_usd ?? 0;
  const isCashNegative = Boolean(summary?.is_cash_negative);
  const cashDeficitUsd = summary?.cash_deficit_usd ?? Math.abs(Math.min(0, cashUsd));
  const allTimePnlUsd = summary?.all_time_pnl_usd ?? summary?.total_unrealized_pnl_usd ?? 0;
  const allTimePct = summary?.all_time_return_pct ?? summary?.total_unrealized_pnl_pct ?? 0;
  const realizedUsd = summary?.realized_pnl_usd ?? 0;
  const dividendsUsd = summary?.dividends_usd ?? 0;
  const totalCapitalUsd = summary?.total_capital_usd ?? summary?.total_market_value_usd ?? 0;
  const closedStats = summary?.closed_trade_stats;

  return (
    <div className="space-y-4">
      {/* Prominent Invalid Negative-Cash Alert Banner */}
      {summary && isCashNegative && (
        <div
          role="alert"
          className="rounded-2xl border border-amber-500/55 bg-amber-500/10 p-3.5 sm:p-4 shadow-lg flex flex-wrap items-center justify-between gap-3"
        >
          <div className="flex items-start gap-2.5 min-w-0">
            <AlertTriangle className="h-5 w-5 text-amber-400 shrink-0 mt-0.5" />
            <div className="text-xs leading-relaxed text-amber-100">
              <div className="font-bold text-amber-200">
                Invalid Portfolio State — Cash Balance is Negative (
                {formatMoney(cashUsd, currency, fxRate)})
              </div>
              <p className="mt-0.5 text-amber-200/85">
                A purchase pulled more cash than was registered in your account. Register the missing Cash Deposit (or undo a mistaken trade) to reconcile your total capital.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={() =>
              onOpenTransactionModal({
                mode: 'cash',
                side: 'DEPOSIT',
                amountUsd: Number(cashDeficitUsd.toFixed(2)),
                notes: 'Reconcile cash deposit',
              })
            }
            className="inline-flex shrink-0 items-center gap-1.5 rounded-xl bg-amber-400 px-3.5 py-2 text-xs font-bold text-slate-950 shadow hover:bg-amber-300 transition"
          >
            <Plus className="h-3.5 w-3.5 stroke-[2.5]" />
            Deposit {formatMoney(cashDeficitUsd, currency, fxRate)}
          </button>
        </div>
      )}

      {/* Main Portfolio Summary Card */}
      <div className="rounded-2xl border border-slate-800/90 bg-slate-900/70 p-4 sm:p-5 shadow-lg">
        <div
          className={`flex flex-wrap items-center justify-between gap-2.5 ${
            portfolioExpanded ? 'mb-4' : ''
          }`}
        >
          <div className="min-w-0">
            <button
              type="button"
              onClick={() => setPortfolioExpanded((prev) => !prev)}
              aria-expanded={portfolioExpanded}
              className="group flex items-center gap-2 text-left"
            >
              <ChevronDown
                className={`h-4 w-4 shrink-0 text-slate-400 transition-transform duration-200 group-hover:text-emerald-400 ${
                  portfolioExpanded ? '' : '-rotate-90'
                }`}
              />
              <Wallet className="h-4 w-4 shrink-0 text-emerald-400" />
              <h2 className="text-base font-bold text-white group-hover:text-emerald-200 transition">
                Portfolio Overview
              </h2>
              {!portfolioExpanded && summary && !isLoadingPortfolio && (
                <span className="ml-1 inline-flex items-center gap-1.5 rounded-md border border-slate-800 bg-slate-950/90 px-2 py-0.5 font-mono text-[11px] font-semibold text-slate-200">
                  <span>{formatMoney(totalCapitalUsd, currency, fxRate)}</span>
                  <span className={allTimePnlUsd >= 0 ? 'text-emerald-400' : 'text-rose-400'}>
                    {allTimePct >= 0 ? '+' : ''}
                    {allTimePct.toFixed(2)}%
                  </span>
                </span>
              )}
            </button>
            {portfolioExpanded && (
              <div className="mt-0.5 pl-6 flex items-center gap-1.5 text-xs text-slate-400">
                <span>US Market (NYSE/NASDAQ) • 1 USD = {fxRate.toFixed(2)} THB</span>
                <button
                  type="button"
                  onClick={onRefreshFx}
                  disabled={isRefreshingFx}
                  title={`Refresh FX & Quotes (${
                    fx.updated_at
                      ? `Last: ${formatTimeInTz(fx.updated_at, userTimezone)} ${userTimezone}`
                      : 'Updates every 2m'
                  })`}
                  className="inline-flex items-center justify-center rounded-md border border-slate-800 bg-slate-950/80 p-1 text-slate-400 hover:border-emerald-500/40 hover:text-emerald-400 transition"
                >
                  <RefreshCw
                    className={`h-3 w-3 ${
                      isRefreshingFx ? 'animate-spin text-emerald-400' : ''
                    }`}
                  />
                </button>
              </div>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-1.5">
            <button
              type="button"
              onClick={onOpenPortfolioManager}
              title="Manage Watchlist, AI holding notes, or fix initial cost-basis typos"
              className="rounded-lg border border-slate-700 bg-slate-800/80 px-2.5 py-1.5 text-xs font-medium text-slate-300 hover:border-slate-600 hover:text-white transition"
            >
              Watchlist / Fix
            </button>
            <button
              type="button"
              onClick={() => onOpenTransactionModal({ mode: 'cash', side: 'DEPOSIT' })}
              className="rounded-lg border border-slate-700 bg-slate-800/80 px-2.5 py-1.5 text-xs font-medium text-slate-200 hover:border-sky-500/50 hover:text-sky-300 transition"
            >
              + Cash
            </button>
            <button
              type="button"
              onClick={() => onOpenTransactionModal({ mode: 'stock', side: 'BUY' })}
              className="rounded-lg border border-emerald-500/40 bg-emerald-500/15 px-3 py-1.5 text-xs font-semibold text-emerald-300 hover:bg-emerald-500/25 transition"
            >
              + Buy / Sell
            </button>
          </div>
        </div>

        {portfolioExpanded &&
          (isLoadingPortfolio ? (
            <LoadingSpinner
              label="Loading portfolio & live quotes..."
              className="py-10"
            />
          ) : (
            <>
              {/* 4 True-Performance Summary Cards */}
              {summary && (
                <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                  {/* Card 1: Total Capital (Equities + Cash) */}
                  <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3">
                    <div className="text-[11px] font-medium uppercase tracking-wider text-slate-400">
                      Total Capital
                    </div>
                    <div className="mt-1 text-lg sm:text-xl font-bold text-white">
                      {formatMoney(totalCapitalUsd, currency, fxRate)}
                    </div>
                    <div className="mt-0.5 text-[11px] text-slate-500">
                      Stocks: {formatMoney(summary.total_market_value_usd, currency, fxRate)}
                    </div>
                  </div>

                  {/* Card 2: All-Time Gain / Loss (Unrealized + Realized + Dividends) */}
                  <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3">
                    <div className="flex items-center justify-between gap-1">
                      <span className="text-[11px] font-medium uppercase tracking-wider text-slate-400">
                        All-Time P&amp;L
                      </span>
                      <span
                        className={`font-mono text-[11px] font-bold ${
                          allTimePct >= 0 ? 'text-emerald-400' : 'text-rose-400'
                        }`}
                      >
                        {allTimePct >= 0 ? '+' : ''}
                        {allTimePct.toFixed(2)}%
                      </span>
                    </div>
                    <div
                      className={`mt-1 text-lg sm:text-xl font-bold ${
                        allTimePnlUsd >= 0 ? 'text-emerald-400' : 'text-rose-400'
                      }`}
                    >
                      {formatSignedMoney(allTimePnlUsd, currency, fxRate)}
                    </div>
                    <div className="mt-1 flex flex-col sm:flex-row sm:flex-wrap sm:items-center sm:gap-x-1.5 text-[10px] text-slate-400 font-mono leading-tight">
                      <span>
                        Open {formatSignedMoney(summary.total_unrealized_pnl_usd, currency, fxRate)}
                      </span>
                      <span className="hidden sm:inline text-slate-600">·</span>
                      <span>
                        Realized {formatSignedMoney(realizedUsd + dividendsUsd, currency, fxRate)}
                      </span>
                    </div>
                  </div>

                  {/* Card 3: 1D Change */}
                  <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3">
                    <div className="text-[11px] font-medium uppercase tracking-wider text-slate-400">
                      Today (1D)
                    </div>
                    <div
                      className={`mt-1 text-lg sm:text-xl font-bold ${
                        summary.total_day_change_usd >= 0 ? 'text-emerald-400' : 'text-rose-400'
                      }`}
                    >
                      {formatSignedMoney(summary.total_day_change_usd, currency, fxRate)}
                    </div>
                    <div
                      className={`mt-0.5 text-xs font-semibold ${
                        summary.total_day_change_pct >= 0
                          ? 'text-emerald-400/90'
                          : 'text-rose-400/90'
                      }`}
                    >
                      {summary.total_day_change_pct >= 0 ? '+' : ''}
                      {summary.total_day_change_pct.toFixed(2)}% today
                    </div>
                  </div>

                  {/* Card 4: Auto Cash Balance */}
                  <div
                    className={`rounded-xl border p-3 ${
                      isCashNegative
                        ? 'border-amber-500/50 bg-amber-500/10'
                        : 'border-slate-800 bg-slate-950/70'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-1">
                      <span className="text-[11px] font-medium uppercase tracking-wider text-slate-400">
                        Cash Balance
                      </span>
                      {isCashNegative && (
                        <span className="rounded bg-amber-500/25 px-1.5 py-0.2 text-[9px] font-bold uppercase text-amber-200">
                          Invalid
                        </span>
                      )}
                    </div>
                    <div
                      className={`mt-1 text-lg sm:text-xl font-bold ${
                        isCashNegative ? 'text-amber-300' : 'text-white'
                      }`}
                    >
                      {formatMoney(cashUsd, currency, fxRate)}
                    </div>
                    <div className="mt-0.5 text-[11px] text-slate-400">
                      {isCashNegative
                        ? 'Missing cash deposit'
                        : `${(summary.cash_pct_of_capital ?? 0).toFixed(1)}% of capital`}
                    </div>
                  </div>
                </div>
              )}

              {/* Closed-Trade Win Rate Strip (appears automatically once you close/trim your first trade!) */}
              {closedStats && closedStats.closed_count > 0 && (
                <div className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-800/90 bg-slate-950/60 px-3 py-2 text-xs">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                      Closed Trades:
                    </span>
                    <span className="font-mono font-bold text-white">
                      {closedStats.win_count}W – {closedStats.loss_count}L
                    </span>
                    {closedStats.win_rate_pct !== null && (
                      <span className="rounded border border-emerald-500/30 bg-emerald-500/10 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-emerald-300">
                        {closedStats.win_rate_pct.toFixed(0)}% win rate
                      </span>
                    )}
                    <span className="text-slate-400 font-mono text-[11px]">
                      • Realized:{' '}
                      <strong
                        className={realizedUsd >= 0 ? 'text-emerald-400' : 'text-rose-400'}
                      >
                        {formatSignedMoney(realizedUsd, currency, fxRate)}
                      </strong>
                    </span>
                  </div>
                </div>
              )}

              {/* Watchlist Strip */}
              <div className="mt-3.5 flex flex-wrap items-center gap-2 border-t border-slate-800/80 pt-3">
                <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-400 mr-0.5">
                  Watchlist:
                </span>
                {watchlist.length === 0 ? (
                  <button
                    type="button"
                    onClick={onOpenPortfolioManager}
                    className="text-xs text-slate-500 hover:text-sky-300 transition"
                  >
                    No tickers yet —{' '}
                    <span className="underline text-sky-400">add watchlist</span>
                  </button>
                ) : (
                  <>
                    {watchlist.map((w) => {
                      const pct = w.day_change_pct ?? 0;
                      const hasPrice = (w.current_price_usd ?? 0) > 0;
                      const tipParts = [
                        w.rsi_14 != null ? `RSI ${w.rsi_14}` : '',
                        w.notes ? w.notes : '',
                        `Open ${w.ticker} chart on TradingView`,
                      ].filter(Boolean);
                      return (
                        <a
                          key={w.ticker}
                          href={getTradingViewChartUrl(w.ticker, w.tv_exchange)}
                          target="_blank"
                          rel="noopener noreferrer"
                          title={tipParts.join(' • ')}
                          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-800 bg-slate-950/80 px-2.5 py-1 text-xs hover:border-sky-500/45 transition"
                        >
                          <span className="font-bold text-sky-300">{w.ticker}</span>
                          {hasPrice && (
                            <>
                              <span className="font-mono text-slate-300">
                                {formatMoney(w.current_price_usd!, currency, fxRate)}
                              </span>
                              <span
                                className={`font-mono font-semibold ${
                                  pct >= 0 ? 'text-emerald-400' : 'text-rose-400'
                                }`}
                              >
                                {pct >= 0 ? '+' : ''}
                                {pct.toFixed(2)}%
                              </span>
                            </>
                          )}
                        </a>
                      );
                    })}
                    <button
                      type="button"
                      onClick={onOpenPortfolioManager}
                      className="ml-auto text-[11px] font-semibold text-slate-500 hover:text-sky-300 transition"
                    >
                      Edit Watchlist
                    </button>
                  </>
                )}
              </div>

              {/* Holdings Table */}
              {holdings.length === 0 ? (
                <div className="mt-5 rounded-xl border border-dashed border-slate-700 bg-slate-950/40 p-6 text-center">
                  <p className="text-sm text-slate-300 font-medium">
                    Your portfolio has no open stock holdings.
                  </p>
                  <p className="mt-1 text-xs text-slate-400">
                    Click <strong>+ Transaction</strong> to deposit cash and log your first stock purchase.
                  </p>
                  <button
                    type="button"
                    onClick={() => onOpenTransactionModal({ mode: 'stock', side: 'BUY' })}
                    className="mt-3 inline-flex items-center gap-1.5 rounded-lg bg-emerald-500 px-4 py-2 text-xs font-bold text-slate-950 hover:bg-emerald-400 transition"
                  >
                    + Log First Transaction
                  </button>
                </div>
              ) : (
                <div>
                  {/* Strategy Bucket Mix + Per-Bucket Total P&L Pills */}
                  <div className="mt-4 flex flex-wrap items-center gap-1.5">
                    <button
                      type="button"
                      onClick={() => setPortfolioTagFilter('all')}
                      className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-[11px] font-semibold transition ${
                        portfolioTagFilter === 'all'
                          ? 'border-emerald-500/60 bg-emerald-500/15 text-emerald-200'
                          : 'border-slate-800 bg-slate-950/80 text-slate-400 hover:border-slate-700 hover:text-slate-200'
                      }`}
                    >
                      <span>All</span>
                      <span className="font-mono opacity-75">({holdings.length})</span>
                    </button>
                    {STRATEGY_TAG_LIST.map((tagId) => {
                      const meta = STRATEGY_TAG_META[tagId];
                      const alloc = summary?.bucket_allocation?.[tagId];
                      const count =
                        alloc?.count ??
                        holdings.filter((h) => h.strategy_tag === tagId).length;
                      const weightPct = alloc?.weight_pct ?? 0;
                      const bucketPnl = alloc?.total_pnl_usd ?? 0;
                      const isActive = portfolioTagFilter === tagId;
                      return (
                        <button
                          key={tagId}
                          type="button"
                          onClick={() =>
                            setPortfolioTagFilter((prev) => (prev === tagId ? 'all' : tagId))
                          }
                          title={`${meta.label} (${meta.horizon}) • Open + Realized P&L: ${formatSignedMoney(
                            bucketPnl,
                            currency,
                            fxRate
                          )}`}
                          className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 text-[11px] font-semibold transition ${
                            isActive
                              ? meta.activeClass
                              : 'border-slate-800 bg-slate-950/80 text-slate-400 hover:border-slate-700 hover:text-slate-200'
                          }`}
                        >
                          <span>{meta.label}</span>
                          <span className="font-mono text-[10px] opacity-85">
                            {weightPct.toFixed(0)}%
                          </span>
                          {(count > 0 || Math.abs(bucketPnl) > 0.01) && (
                            <span
                              className={`font-mono text-[10px] ${
                                bucketPnl >= 0 ? 'text-emerald-400/90' : 'text-rose-400/90'
                              }`}
                            >
                              {formatSignedMoney(bucketPnl, currency, fxRate)}
                            </span>
                          )}
                        </button>
                      );
                    })}
                  </div>

                  {/* Quick Ticker Search */}
                  <div className="mt-2.5 relative">
                    <Search className="pointer-events-none absolute left-2.5 top-2.5 h-3.5 w-3.5 text-slate-500" />
                    <input
                      type="text"
                      value={portfolioTickerSearch}
                      onChange={(e) => setPortfolioTickerSearch(e.target.value)}
                      placeholder="Search holding by ticker (e.g. MELI, ORCL)..."
                      aria-label="Search portfolio by ticker"
                      className="w-full rounded-lg border border-slate-800 bg-slate-950/90 pl-8 pr-8 py-1.5 text-xs text-slate-200 placeholder-slate-500 focus:border-emerald-500/60 focus:outline-none"
                    />
                    {portfolioTickerSearch && (
                      <button
                        type="button"
                        onClick={() => setPortfolioTickerSearch('')}
                        aria-label="Clear portfolio search"
                        className="absolute right-2 top-2 text-slate-500 hover:text-slate-200 transition"
                      >
                        <X className="h-3.5 w-3.5" />
                      </button>
                    )}
                  </div>

                  {filteredHoldings.length === 0 ? (
                    <div className="mt-3 rounded-xl border border-dashed border-slate-800 bg-slate-950/40 p-5 text-center text-xs text-slate-400">
                      No holdings matched your filter.{' '}
                      <button
                        type="button"
                        onClick={() => {
                          setPortfolioTickerSearch('');
                          setPortfolioTagFilter('all');
                        }}
                        className="text-emerald-400 underline hover:text-emerald-300"
                      >
                        Reset filters
                      </button>
                    </div>
                  ) : (
                    <>
                      <div className="mt-3 overflow-x-auto">
                        <table className="w-full text-left border-collapse">
                          <thead>
                            <tr className="border-b border-slate-800 text-[11px] uppercase tracking-wider text-slate-400">
                              <th className="py-2.5 pr-3">Ticker</th>
                              <th className="py-2.5 px-2 text-right">Shares</th>
                              <th className="py-2.5 px-2 text-right">Avg Cost</th>
                              <th className="py-2.5 px-2 text-right">Price (1D)</th>
                              <th className="py-2.5 px-2 text-right">Net Value</th>
                              <th className="py-2.5 pl-2 text-right">Open P&amp;L</th>
                            </tr>
                          </thead>
                          <tbody className="select-text divide-y divide-slate-800/60 text-xs sm:text-sm">
                            {paginatedHoldings.map((h) => {
                              const q = h.quant;
                              const tagMeta = isValidStrategyTag(h.strategy_tag)
                                ? STRATEGY_TAG_META[h.strategy_tag]
                                : null;
                              const hasEarningsSoon =
                                q?.days_until_earnings != null &&
                                q.days_until_earnings >= 0 &&
                                q.days_until_earnings <= 14;
                              const rsiColor =
                                q?.rsi_14 != null && q.rsi_14 >= 70
                                  ? 'text-rose-400 font-semibold'
                                  : q?.rsi_14 != null && q.rsi_14 <= 30
                                  ? 'text-emerald-400 font-semibold'
                                  : 'text-slate-500';
                              return (
                                <tr key={h.ticker} className="hover:bg-slate-800/30 transition">
                                  <td className="py-2.5 pr-3">
                                    <div className="flex items-stretch gap-2.5">
                                      <span
                                        title={
                                          tagMeta
                                            ? `${tagMeta.label} (${tagMeta.horizon})`
                                            : undefined
                                        }
                                        className={`w-[3px] shrink-0 rounded-full ${
                                          tagMeta ? tagMeta.barClass : 'bg-slate-700'
                                        }`}
                                      />
                                      <div className="min-w-0">
                                        <div className="flex items-baseline gap-2">
                                          <a
                                            href={getTradingViewChartUrl(
                                              h.ticker,
                                              q?.tv_exchange
                                            )}
                                            target="_blank"
                                            rel="noopener noreferrer"
                                            title={`Open ${h.ticker} chart on TradingView`}
                                            className="font-bold text-white hover:text-emerald-300 transition"
                                          >
                                            {h.ticker}
                                          </a>
                                          <span className="font-mono text-[11px] text-slate-400">
                                            {h.weight_pct.toFixed(1)}%
                                          </span>
                                        </div>
                                        <div className="mt-0.5 flex flex-wrap items-center gap-x-1.5 text-[11px] leading-tight">
                                          <StrategyQuickPicker
                                            compact
                                            holding={h}
                                            onUpdated={onPortfolioChanged}
                                            onError={(msg) => onShowNotice?.('rose', msg)}
                                          />
                                          {q?.rsi_14 != null && (
                                            <>
                                              <span className="text-slate-700">·</span>
                                              <span className={rsiColor}>RSI {q.rsi_14}</span>
                                            </>
                                          )}
                                          {hasEarningsSoon && (
                                            <>
                                              <span className="text-slate-700">·</span>
                                              <span className="font-medium text-amber-400">
                                                Earn {q!.days_until_earnings}d
                                              </span>
                                            </>
                                          )}
                                        </div>
                                      </div>
                                    </div>
                                  </td>
                                  <td className="py-2.5 px-2 text-right font-mono text-slate-200">
                                    {h.shares.toLocaleString(undefined, {
                                      maximumFractionDigits: 4,
                                    })}
                                  </td>
                                  <td className="py-2.5 px-2 text-right font-mono text-slate-300">
                                    {formatMoney(h.avg_cost_usd, currency, fxRate)}
                                  </td>
                                  <td className="py-2.5 px-2 text-right font-mono">
                                    <div className="text-slate-100">
                                      {formatMoney(h.current_price_usd, currency, fxRate)}
                                    </div>
                                    <div
                                      className={`text-[11px] ${
                                        h.day_change_pct >= 0
                                          ? 'text-emerald-400'
                                          : 'text-rose-400'
                                      }`}
                                    >
                                      {h.day_change_pct >= 0 ? '+' : ''}
                                      {h.day_change_pct.toFixed(2)}%
                                    </div>
                                  </td>
                                  <td className="py-3 px-2 text-right font-mono font-semibold text-white">
                                    {formatMoney(h.market_value_usd, currency, fxRate)}
                                  </td>
                                  <td className="py-3 pl-2 text-right font-mono">
                                    <div
                                      className={`font-semibold ${
                                        h.unrealized_pnl_usd >= 0
                                          ? 'text-emerald-400'
                                          : 'text-rose-400'
                                      }`}
                                    >
                                      {formatSignedMoney(h.unrealized_pnl_usd, currency, fxRate)}
                                    </div>
                                    <div
                                      className={`text-[11px] ${
                                        h.unrealized_pnl_pct >= 0
                                          ? 'text-emerald-400/80'
                                          : 'text-rose-400/80'
                                      }`}
                                    >
                                      {h.unrealized_pnl_pct >= 0 ? '+' : ''}
                                      {h.unrealized_pnl_pct.toFixed(2)}%
                                    </div>
                                  </td>
                                </tr>
                              );
                            })}
                          </tbody>
                        </table>
                      </div>
                      <PaginationBar
                        page={portfolioPage}
                        totalItems={filteredHoldings.length}
                        pageSize={PORTFOLIO_PAGE_SIZE}
                        onPageChange={setPortfolioPage}
                        itemLabel="stocks"
                      />
                    </>
                  )}
                </div>
              )}

              {/* Collapsible Recent Asset & Cash Ledger Drawer right under Holdings */}
              {recentTransactions.length > 0 && (
                <details className="mt-4 group">
                  <summary className="cursor-pointer select-none text-xs font-semibold text-slate-400 hover:text-slate-200 transition">
                    Recent Asset &amp; Cash Activity ({recentTransactions.length})
                  </summary>
                  <div className="mt-2">
                    <LedgerHistoryList
                      transactions={recentTransactions}
                      canUndoLast={summary?.can_undo_last_transaction}
                      currency={currency}
                      fxRate={fxRate}
                      userTimezone={userTimezone}
                      onChanged={onPortfolioChanged}
                      onError={(msg) => onShowNotice?.('rose', msg)}
                    />
                  </div>
                </details>
              )}
            </>
          ))}
      </div>
    </div>
  );
};
