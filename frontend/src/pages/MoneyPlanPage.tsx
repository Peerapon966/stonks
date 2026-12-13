import React, { useState } from 'react';
import { AlertTriangle, History } from 'lucide-react';
import {
  ApiHttpError,
  Currency,
  formatCompactThbMoney,
  formatThbMoney,
  MoneyPlanDigestScheduleStatus,
} from '../api';
import { LoadingSpinner } from '../components/LoadingSpinner';
import { AllocationDcaCard } from '../components/money_plan/AllocationDcaCard';
import { CfoDigestCard } from '../components/money_plan/CfoDigestCard';
import { MoneyPlanSetupDrawer } from '../components/money_plan/MoneyPlanSetupDrawer';
import { MonthlyCheckInModal } from '../components/money_plan/MonthlyCheckInModal';
import { NorthStarHeroCard } from '../components/money_plan/NorthStarHeroCard';
import { ThaiTaxPvdCard } from '../components/money_plan/ThaiTaxPvdCard';
import { TrajectorySimulatorCard } from '../components/money_plan/TrajectorySimulatorCard';
import { WealthBucketsCard } from '../components/money_plan/WealthBucketsCard';
import { useMoneyPlan } from '../hooks/useMoneyPlan';

interface MoneyPlanPageProps {
  currency: Currency;
  userTimezone: string;
  lineConfigured: boolean;
  weeklySchedule?: MoneyPlanDigestScheduleStatus;
  serverCfoRunning: boolean;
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
    <div className="space-y-5">
      {/* 1. North-Star Net Worth Hero & Guardrails */}
      <NorthStarHeroCard
        data={data}
        currency={currency}
        isRefreshing={isRefreshing}
        onRefresh={refresh}
        onOpenCheckIn={() => setCheckInOpen(true)}
        onOpenSetup={() => setSetupOpen(true)}
      />

      {/* 2. AI Personal CFO & Calm Weekly Pulse */}
      <CfoDigestCard
        digests={data.digests || []}
        currency={currency}
        fxRate={fxRate}
        userTimezone={userTimezone}
        lineConfigured={lineConfigured}
        weeklySchedule={weeklySchedule}
        isRunning={isRunningCfo || serverCfoRunning}
        onOpenScheduleSettings={onOpenScheduleSettings}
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

      {/* 3. Trajectory Simulator (Bear / Base / Bull + Today's Baht + Interactive What-If) */}
      <TrajectorySimulatorCard data={data} currency={currency} />

      {/* 3. 4 Wealth Buckets (Live US Portfolio + Manual Accounts) */}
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

      {/* 4. Allocation Drift & Next Month's DCA Guide */}
      <AllocationDcaCard
        data={data}
        currency={currency}
        onOpenSetup={() => setSetupOpen(true)}
      />

      {/* 5. Thai Progressive Tax & PVD / RMF / Thai ESG Optimizer */}
      <ThaiTaxPvdCard data={data} currency={currency} />

      {/* 6. Historical Monthly Check-In Snapshots (Compact History Strip) */}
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
                {[...data.snapshots].reverse().slice(0, 12).map((snap) => (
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
