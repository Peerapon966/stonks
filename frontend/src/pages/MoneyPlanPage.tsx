import React, { useState } from 'react';
import {
  AlertTriangle,
  Calculator,
  Compass,
  History,
  Layers,
} from 'lucide-react';
import {
  ApiHttpError,
  CfoChatMessage,
  Currency,
  formatCompactThbMoney,
  formatThbMoney,
  MoneyPlanDigestScheduleStatus,
} from '../api';
import { LoadingSpinner } from '../components/LoadingSpinner';
import { AllocationDcaCard } from '../components/money_plan/AllocationDcaCard';
import { CfoCopilotPanel } from '../components/money_plan/CfoCopilotPanel';
import { LifePhasesCard } from '../components/money_plan/LifePhasesCard';
import { MoneyPlanSetupDrawer } from '../components/money_plan/MoneyPlanSetupDrawer';
import { MonthlyCheckInModal } from '../components/money_plan/MonthlyCheckInModal';
import { NorthStarHeroCard } from '../components/money_plan/NorthStarHeroCard';
import { ThaiTaxPvdCard } from '../components/money_plan/ThaiTaxPvdCard';
import { TrajectorySimulatorCard } from '../components/money_plan/TrajectorySimulatorCard';
import { WealthBucketsCard } from '../components/money_plan/WealthBucketsCard';
import { useMoneyPlan } from '../hooks/useMoneyPlan';

type StatusSubTab = 'buckets' | 'roadmap' | 'tax_dca';

interface MoneyPlanPageProps {
  currency: Currency;
  userTimezone: string;
  lineConfigured: boolean;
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
  lineConfigured,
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
    submitCheckIn,
    runCfoReview,
  } = useMoneyPlan(refreshVersion, isAuthenticated);

  const [statusTab, setStatusTab] = useState<StatusSubTab>('buckets');
  const [checkInOpen, setCheckInOpen] = useState(false);
  const [setupOpen, setSetupOpen] = useState(false);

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

        {/* 3 Clean Status Sub-Tabs (No more vertical wall of 6 giant stacked cards) */}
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
            <span className="truncate">Buckets &amp; Check-In</span>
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
            <span className="truncate">DCA &amp; Thai Tax</span>
          </button>
        </div>

        {/* Sub-Tab 1: 4 Wealth Buckets + Check-In History */}
        {statusTab === 'buckets' && (
          <div className="space-y-5">
            <WealthBucketsCard
              data={data}
              currency={currency}
              isSaving={isSaving}
              onGoToUsPortfolio={onGoToUsPortfolio}
              onCreateAccount={async (payload) => {
                await createAccount(payload);
                onNotify('emerald', `Added "${payload.name}" to your Money Plan.`);
              }}
              onUpdateAccount={async (id, payload) => {
                await updateAccount(id, payload);
                onNotify('emerald', 'Account updated.');
              }}
              onDeleteAccount={async (id) => {
                await deleteAccount(id);
                onNotify('amber', 'Account removed.');
              }}
            />

            {data.snapshots.length > 0 && (
              <section className="rounded-2xl border border-slate-800/90 bg-slate-900/75 p-5 shadow-lg">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <History className="h-4 w-4 text-slate-400" />
                    <h2 className="text-sm font-bold text-white">Net Worth Check-In History</h2>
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
                      {[...data.snapshots].reverse().slice(0, 10).map((snap) => (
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
        )}

        {/* Sub-Tab 3: Allocation Drift / Next DCA + Thai Income Tax & PVD Optimizer */}
        {statusTab === 'tax_dca' && (
          <div className="space-y-5">
            <AllocationDcaCard
              data={data}
              currency={currency}
              onOpenSetup={() => setSetupOpen(true)}
            />
            <ThaiTaxPvdCard data={data} currency={currency} />
          </div>
        )}
      </div>

      {/* RIGHT COLUMN (xl:col-span-5): Sticky Interactive Personal Strategy Co-Pilot + Weekly Pulses */}
      <div className="xl:col-span-5 min-w-0">
        <CfoCopilotPanel
          digests={data.digests || []}
          currency={currency}
          fxRate={fxRate}
          userTimezone={userTimezone}
          lineConfigured={lineConfigured}
          weeklySchedule={weeklySchedule}
          isRunningReview={isRunningCfo || serverCfoRunning}
          liveChatSyncEvent={liveCfoChatSyncEvent}
          onOpenScheduleSettings={onOpenScheduleSettings}
          onNotify={onNotify}
          onRunReview={async (sendLine) => {
            try {
              const res = await runCfoReview(sendLine);
              if (sendLine && res.line_notification?.ok) {
                onNotify('emerald', 'CFO Plan Review generated & pushed to LINE.');
              } else {
                onNotify('emerald', 'Personal CFO Plan Review updated.');
              }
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

      {/* Modals */}
      <MonthlyCheckInModal
        open={checkInOpen}
        data={data}
        currency={currency}
        isSaving={isSaving}
        onClose={() => setCheckInOpen(false)}
        onSubmitCheckIn={async (accounts, snapshotDate) => {
          await submitCheckIn(accounts, snapshotDate);
          onNotify('emerald', 'Monthly Check-In saved & Net Worth snapshot recorded.');
        }}
      />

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
    </div>
  );
};
