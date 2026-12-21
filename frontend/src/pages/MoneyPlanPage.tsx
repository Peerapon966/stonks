import React, { Suspense, lazy, useMemo, useState } from 'react';
import {
  AlertTriangle,
  Calculator,
  Compass,
  History,
  Layers,
  ReceiptText,
  RotateCcw,
} from 'lucide-react';
import {
  ApiHttpError,
  CfoChatMessage,
  Currency,
  formatCompactThbMoney,
  formatNativeCurrency,
  formatThbMoney,
  MoneyPlanDigestScheduleStatus,
} from '../api';
import { LoadingSpinner } from '../components/LoadingSpinner';
import { CfoCopilotPanel } from '../components/money_plan/CfoCopilotPanel';
import { NorthStarHeroCard } from '../components/money_plan/NorthStarHeroCard';
import { WealthBucketsCard } from '../components/money_plan/WealthBucketsCard';
import type { WealthTxModalPreset } from '../components/money_plan/WealthTransactionModal';
import { useMoneyPlan } from '../hooks/useMoneyPlan';

const LifePhasesCard = lazy(() =>
  import('../components/money_plan/LifePhasesCard').then((m) => ({ default: m.LifePhasesCard }))
);
const TrajectorySimulatorCard = lazy(() =>
  import('../components/money_plan/TrajectorySimulatorCard').then((m) => ({
    default: m.TrajectorySimulatorCard,
  }))
);
const AllocationDcaCard = lazy(() =>
  import('../components/money_plan/AllocationDcaCard').then((m) => ({
    default: m.AllocationDcaCard,
  }))
);
const ThaiTaxPvdCard = lazy(() =>
  import('../components/money_plan/ThaiTaxPvdCard').then((m) => ({ default: m.ThaiTaxPvdCard }))
);
const WealthTransactionModal = lazy(() =>
  import('../components/money_plan/WealthTransactionModal').then((m) => ({
    default: m.WealthTransactionModal,
  }))
);
const MonthlyCheckInModal = lazy(() =>
  import('../components/money_plan/MonthlyCheckInModal').then((m) => ({
    default: m.MonthlyCheckInModal,
  }))
);
const MoneyPlanSetupDrawer = lazy(() =>
  import('../components/money_plan/MoneyPlanSetupDrawer').then((m) => ({
    default: m.MoneyPlanSetupDrawer,
  }))
);

type StatusSubTab = 'buckets' | 'roadmap' | 'tax_dca';

interface MoneyPlanPageProps {
  currency: Currency;
  userTimezone: string;
  weeklySchedule?: MoneyPlanDigestScheduleStatus;
  serverCfoRunning: boolean;
  liveCfoChatSyncEvent?: { seq: number; messages: CfoChatMessage[] } | null;
  refreshVersion: number;
  isAuthenticated: boolean;
  onGoToUsPortfolio: () => void;
  onOpenScheduleSettings: () => void;
  onNotify: (tone: 'amber' | 'rose' | 'emerald', message: string) => void;
}

export const MoneyPlanPage: React.FC<MoneyPlanPageProps> = ({
  currency,
  userTimezone,
  weeklySchedule,
  serverCfoRunning,
  liveCfoChatSyncEvent,
  refreshVersion,
  isAuthenticated,
  onGoToUsPortfolio,
  onOpenScheduleSettings,
  onNotify,
}) => {
  const {
    data,
    isLoading,
    isRefreshing,
    isSaving,
    isRunningCfo,
    error,
    refresh,
    saveProfile,
    createAccount,
    updateAccount,
    deleteAccount,
    addWealthTransaction,
    undoLastWealthTransaction,
    submitCheckIn,
    runCfoReview,
  } = useMoneyPlan(refreshVersion, isAuthenticated);

  const [statusTab, setStatusTab] = useState<StatusSubTab>('buckets');
  const [checkInOpen, setCheckInOpen] = useState(false);
  const [setupOpen, setSetupOpen] = useState(false);
  const [wealthTxOpen, setWealthTxOpen] = useState(false);
  const [wealthTxPreset, setWealthTxPreset] = useState<WealthTxModalPreset | null>(null);

  const recentSnapshots = useMemo(
    () => (data?.snapshots ? [...data.snapshots].reverse().slice(0, 10) : []),
    [data?.snapshots]
  );

  const openWealthTxModal = (preset?: WealthTxModalPreset) => {
    setWealthTxPreset(preset || { eventType: 'BUY' });
    setWealthTxOpen(true);
  };

  if (isLoading && !data) {
    return (
      <div className="flex min-h-[55vh] items-center justify-center">
        <LoadingSpinner label="Loading your Money Plan..." />
      </div>
    );
  }

  if (!data) {
    return (
      <div className="mx-auto max-w-2xl rounded-2xl border border-rose-500/30 bg-rose-500/10 p-6 text-center text-sm text-rose-200">
        <AlertTriangle className="mx-auto h-6 w-6 text-rose-400" />
        <p className="mt-2 font-bold">Could not load Money Plan</p>
        {error && <p className="mt-1 text-xs text-rose-300/80">{error}</p>}
        <button
          type="button"
          onClick={refresh}
          className="mt-4 rounded-xl bg-rose-500 px-4 py-2 text-xs font-bold text-slate-950 hover:bg-rose-400"
        >
          Retry
        </button>
      </div>
    );
  }

  const fxRate = data.fx.rate || 34.5;
  const wealthTxs = data.performance?.recent_wealth_transactions || [];
  const canUndoWealthTx = Boolean(data.performance?.can_undo_wealth_transaction);

  return (
    <div className="grid grid-cols-1 gap-5 xl:grid-cols-12 items-start">
      {/* LEFT COLUMN (xl:col-span-7): My Current Status & Tabbed Planning Tools */}
      <div className="xl:col-span-7 space-y-5 min-w-0">
        <NorthStarHeroCard
          data={data}
          currency={currency}
          isRefreshing={isRefreshing}
          onRefresh={refresh}
          onOpenCheckIn={() => setCheckInOpen(true)}
          onOpenSetup={() => setSetupOpen(true)}
        />

        {/* 3 Clean Status Sub-Tabs */}
        <div className="grid grid-cols-3 rounded-2xl border border-slate-800/90 bg-slate-900/90 p-1.5 text-xs font-bold">
          <button
            type="button"
            onClick={() => setStatusTab('buckets')}
            className={`inline-flex items-center justify-center gap-1.5 rounded-xl py-2 px-2 transition ${
              statusTab === 'buckets'
                ? 'bg-slate-800 text-white shadow'
                : 'text-slate-400 hover:text-slate-200'
            }`}
          >
            <Layers className="h-3.5 w-3.5 text-emerald-400 shrink-0" />
            <span className="truncate">Buckets &amp; Ledger</span>
          </button>
          <button
            type="button"
            onClick={() => setStatusTab('roadmap')}
            className={`inline-flex items-center justify-center gap-1.5 rounded-xl py-2 px-2 transition ${
              statusTab === 'roadmap'
                ? 'bg-slate-800 text-white shadow'
                : 'text-slate-400 hover:text-slate-200'
            }`}
          >
            <Compass className="h-3.5 w-3.5 text-sky-400 shrink-0" />
            <span className="truncate">Roadmap &amp; Curve</span>
          </button>
          <button
            type="button"
            onClick={() => setStatusTab('tax_dca')}
            className={`inline-flex items-center justify-center gap-1.5 rounded-xl py-2 px-2 transition ${
              statusTab === 'tax_dca'
                ? 'bg-slate-800 text-white shadow'
                : 'text-slate-400 hover:text-slate-200'
            }`}
          >
            <Calculator className="h-3.5 w-3.5 text-amber-400 shrink-0" />
            <span className="truncate">Pace &amp; Thai Tax</span>
          </button>
        </div>

        {/* Sub-Tab 1: 4 Auditable Wealth Buckets + Wealth Ledger Log + Snapshot History */}
        {statusTab === 'buckets' && (
          <div className="space-y-5">
            <WealthBucketsCard
              data={data}
              currency={currency}
              isSaving={isSaving}
              onGoToUsPortfolio={onGoToUsPortfolio}
              onOpenWealthTxModal={openWealthTxModal}
              onUpdateAccount={async (id, payload) => {
                await updateAccount(id, payload);
                onNotify('emerald', 'Account details updated.');
              }}
              onDeleteAccount={async (id) => {
                await deleteAccount(id);
                onNotify('amber', 'Account removed.');
              }}
            />

            {/* Auditable Non-US Wealth Transaction Log */}
            {wealthTxs.length > 0 && (
              <section className="rounded-2xl border border-slate-800/90 bg-slate-900/75 p-5 shadow-lg">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <ReceiptText className="h-4 w-4 text-emerald-400" />
                    <h2 className="text-sm font-bold text-white">
                      Auditable Wealth Ledger ({wealthTxs.length})
                    </h2>
                  </div>
                  {canUndoWealthTx && (
                    <button
                      type="button"
                      disabled={isSaving}
                      onClick={async () => {
                        try {
                          const res = await undoLastWealthTransaction();
                          onNotify(
                            'amber',
                            `Undid ${res.undone_transaction.event_type} on ${res.undone_transaction.account_name}.`
                          );
                        } catch (err) {
                          onNotify(
                            'rose',
                            err instanceof Error ? err.message : 'Could not undo transaction.'
                          );
                        }
                      }}
                      className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-800 px-2.5 py-1 text-[11px] font-bold text-slate-200 hover:bg-slate-700 disabled:opacity-50 transition"
                    >
                      <RotateCcw className="h-3 w-3" />
                      <span>Undo Last</span>
                    </button>
                  )}
                </div>

                <div className="mt-3 overflow-x-auto">
                  <table className="w-full text-left text-xs">
                    <thead className="border-b border-slate-800 text-[10px] uppercase text-slate-500">
                      <tr>
                        <th className="py-2 pr-3">Date</th>
                        <th className="py-2 px-2">Account</th>
                        <th className="py-2 px-2">Event</th>
                        <th className="py-2 px-2 text-right">Amount</th>
                        <th className="py-2 pl-2 text-right">P&amp;L / Impact</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-800/60 font-mono">
                      {wealthTxs.slice(0, 15).map((tx) => {
                        const evBadge =
                          tx.event_type === 'BUY'
                            ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30'
                            : tx.event_type === 'SELL'
                            ? 'bg-rose-500/15 text-rose-300 border-rose-500/30'
                            : tx.event_type === 'VALUATION'
                            ? 'bg-sky-500/15 text-sky-300 border-sky-500/30'
                            : tx.event_type === 'YIELD'
                            ? 'bg-amber-500/15 text-amber-300 border-amber-500/30'
                            : 'bg-slate-800 text-slate-400 border-slate-700';

                        return (
                          <tr key={tx.id}>
                            <td className="py-2 pr-3 text-slate-400 whitespace-nowrap">
                              {tx.tx_date}
                            </td>
                            <td className="py-2 px-2 font-sans">
                              <div className="font-semibold text-slate-100">
                                {tx.account_name}{' '}
                                <span className="rounded bg-slate-800 px-1 py-0.5 font-mono text-[10px] text-slate-400">
                                  {tx.asset_type}
                                </span>
                              </div>
                              {tx.notes && (
                                <div className="text-[11px] text-slate-500 truncate max-w-[200px]">
                                  {tx.notes}
                                </div>
                              )}
                            </td>
                            <td className="py-2 px-2 whitespace-nowrap">
                              <span
                                className={`rounded border px-1.5 py-0.5 text-[10px] font-bold ${evBadge}`}
                              >
                                {tx.event_type === 'VALUATION' ? 'MARK' : tx.event_type}
                              </span>
                            </td>
                            <td className="py-2 px-2 text-right text-white whitespace-nowrap">
                              {formatNativeCurrency(tx.amount, tx.currency)}
                            </td>
                            <td className="py-2 pl-2 text-right whitespace-nowrap">
                              {tx.event_type === 'SELL' ? (
                                <span
                                  className={
                                    tx.realized_pnl >= 0
                                      ? 'text-emerald-400 font-bold'
                                      : 'text-rose-400 font-bold'
                                  }
                                >
                                  {tx.realized_pnl >= 0 ? '+' : ''}
                                  {formatNativeCurrency(tx.realized_pnl, tx.currency)}
                                </span>
                              ) : tx.event_type === 'VALUATION' ? (
                                <span
                                  className={
                                    tx.valuation_delta >= 0 ? 'text-sky-300' : 'text-rose-400'
                                  }
                                >
                                  {tx.valuation_delta >= 0 ? '+' : ''}
                                  {formatNativeCurrency(tx.valuation_delta, tx.currency)}
                                </span>
                              ) : tx.event_type === 'BUY' &&
                                (tx.asset_type === 'RMF' || tx.asset_type === 'THAI_ESG') ? (
                                <span className="text-[10px] font-sans font-bold text-emerald-300">
                                  Tax Deductible
                                </span>
                              ) : (
                                <span className="text-slate-500">
                                  Bal {formatNativeCurrency(tx.resulting_balance, tx.currency)}
                                </span>
                              )}
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              </section>
            )}

            {data.snapshots.length > 0 && (
              <section className="rounded-2xl border border-slate-800/90 bg-slate-900/75 p-5 shadow-lg">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <History className="h-4 w-4 text-slate-400" />
                    <h2 className="text-sm font-bold text-white">Net Worth Check-In Snapshots</h2>
                  </div>
                  <span className="text-xs text-slate-500">
                    {data.snapshots.length} snapshot{data.snapshots.length === 1 ? '' : 's'}
                  </span>
                </div>
                <div className="mt-3 overflow-x-auto">
                  <table className="w-full text-left text-xs">
                    <thead className="border-b border-slate-800 text-[10px] uppercase text-slate-500">
                      <tr>
                        <th className="py-2 pr-3">Date</th>
                        <th className="py-2 px-3 text-right">Total Net Worth</th>
                        <th className="py-2 px-3 text-right">Liquid</th>
                        <th className="py-2 px-3 text-right">Retirement-Locked</th>
                        <th className="py-2 pl-3 text-right">FX</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-800/60 font-mono">
                      {recentSnapshots.map((snap) => (
                        <tr key={snap.snapshot_date}>
                          <td className="py-2 pr-3 text-slate-300">{snap.snapshot_date}</td>
                          <td className="py-2 px-3 text-right font-bold text-white">
                            {formatThbMoney(snap.total_net_worth_thb, currency, fxRate)}
                          </td>
                          <td className="py-2 px-3 text-right text-sky-300">
                            {formatCompactThbMoney(snap.liquid_net_worth_thb, currency, fxRate)}
                          </td>
                          <td className="py-2 px-3 text-right text-violet-300">
                            {formatCompactThbMoney(snap.retirement_locked_thb, currency, fxRate)}
                          </td>
                          <td className="py-2 pl-3 text-right text-slate-500">
                            ฿{snap.usd_thb_rate.toFixed(2)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </section>
            )}
          </div>
        )}

        {/* Sub-Tab 2: Milestone Staircase + Multi-Stage Life Phases + Trajectory Simulator */}
        {statusTab === 'roadmap' && (
          <Suspense
            fallback={
              <div className="flex min-h-[240px] items-center justify-center rounded-2xl border border-slate-800/90 bg-slate-900/75">
                <LoadingSpinner label="Loading Roadmap & Simulator..." />
              </div>
            }
          >
            <div className="space-y-5">
              <LifePhasesCard
                data={data}
                currency={currency}
                isSaving={isSaving}
                onSaveProfile={async (payload) => {
                  await saveProfile(payload);
                  onNotify('emerald', 'Life Phases roadmap saved & trajectory recalculated.');
                }}
              />
              <TrajectorySimulatorCard data={data} currency={currency} />
            </div>
          </Suspense>
        )}

        {/* Sub-Tab 3: Actual vs Expected Pace + Thai Income Tax & PVD Optimizer */}
        {statusTab === 'tax_dca' && (
          <Suspense
            fallback={
              <div className="flex min-h-[240px] items-center justify-center rounded-2xl border border-slate-800/90 bg-slate-900/75">
                <LoadingSpinner label="Loading Tax & DCA Optimizer..." />
              </div>
            }
          >
            <div className="space-y-5">
              <AllocationDcaCard
                data={data}
                currency={currency}
                onOpenSetup={() => setSetupOpen(true)}
              />
              <ThaiTaxPvdCard
                data={data}
                currency={currency}
                onLogTaxBuy={(assetType) =>
                  openWealthTxModal({
                    bucket: 'thai_retirement',
                    assetType,
                    eventType: 'BUY',
                  })
                }
              />
            </div>
          </Suspense>
        )}
      </div>

      {/* RIGHT COLUMN (xl:col-span-5): Sticky Interactive Personal Strategy Co-Pilot + Weekly Pulses */}
      <div className="xl:col-span-5 min-w-0">
        <CfoCopilotPanel
          digests={data.digests || []}
          targetNetWorthThb={data.profile.target_net_worth_thb}
          targetAge={data.profile.target_age}
          currency={currency}
          fxRate={fxRate}
          userTimezone={userTimezone}
          weeklySchedule={weeklySchedule}
          isRunningReview={isRunningCfo || serverCfoRunning}
          liveChatSyncEvent={liveCfoChatSyncEvent}
          onOpenScheduleSettings={onOpenScheduleSettings}
          onNotify={onNotify}
          onRunReview={async () => {
            try {
              await runCfoReview(false);
              onNotify('emerald', 'Personal CFO Plan Review updated.');
            } catch (err) {
              if (err instanceof ApiHttpError && err.status === 409) {
                onNotify('amber', 'A CFO Plan Review is already running — syncing live here.');
              } else {
                onNotify(
                  'rose',
                  err instanceof Error ? err.message : 'Failed to run CFO Plan Review.'
                );
              }
            }
          }}
        />
      </div>

      {/* Modals — mounted only when open to avoid idle hooks & background-sync state clobber */}
      {wealthTxOpen && (
        <Suspense fallback={null}>
          <WealthTransactionModal
            open={wealthTxOpen}
            accounts={data.accounts}
            preset={wealthTxPreset}
            isSaving={isSaving}
            onClose={() => setWealthTxOpen(false)}
            onCreateAccount={async (payload) => {
              await createAccount(payload);
              onNotify('emerald', `Added "${payload.name}" and logged opening transaction.`);
            }}
            onSubmitTransaction={async (payload) => {
              const res = await addWealthTransaction(payload);
              onNotify(
                'emerald',
                `Logged ${res.transaction.event_type} on "${res.transaction.account_name}".`
              );
            }}
          />
        </Suspense>
      )}

      {checkInOpen && (
        <Suspense fallback={null}>
          <MonthlyCheckInModal
            open={checkInOpen}
            data={data}
            currency={currency}
            isSaving={isSaving}
            onClose={() => setCheckInOpen(false)}
            onSubmitCheckIn={async (accounts, snapshotDate) => {
              await submitCheckIn(accounts, snapshotDate);
              onNotify('emerald', 'Monthly Check-In saved & valuation audit recorded.');
            }}
          />
        </Suspense>
      )}

      {setupOpen && (
        <Suspense fallback={null}>
          <MoneyPlanSetupDrawer
            open={setupOpen}
            profile={data.profile}
            isSaving={isSaving}
            onClose={() => setSetupOpen(false)}
            onSaveProfile={async (payload) => {
              await saveProfile(payload);
              onNotify('emerald', 'Money Plan settings updated.');
            }}
          />
        </Suspense>
      )}
    </div>
  );
};
