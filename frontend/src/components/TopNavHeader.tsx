import React, { useRef, useState } from 'react';
import {
  LayoutDashboard,
  Loader2,
  LogOut,
  Menu,
  Newspaper,
  Plus,
  Settings as SettingsIcon,
  Target,
  TrendingUp,
  X,
  Zap,
} from './icons';
import { AppTabId, Currency, UsMarketStatus } from '../api';
import { MarketStatusBadge } from './MarketStatusBadge';
import { SegmentedControl } from './ui';
import { useDismiss } from '../hooks/useCommon';

interface TopNavHeaderProps {
  activeTab: AppTabId;
  currency: Currency;
  marketStatus?: UsMarketStatus | null;
  isCashNegative?: boolean;
  aiKeyError?: string;
  newsCount?: number;
  hasHoldings: boolean;
  isRunningBriefing: boolean;
  authEnabled: boolean;
  onSelectTab: (tab: AppTabId) => void;
  onToggleCurrency: (curr: Currency) => void;
  onOpenTransactionModal: () => void;
  onOpenRunBriefingModal: () => void;
  onLogout: () => void;
}

const NAV_ITEMS: Array<{
  id: AppTabId;
  label: string;
  Icon: React.ComponentType<{ className?: string }>;
  desktopIconClass?: string;
}> = [
  { id: 'money_plan', label: 'Money Plan', Icon: Target, desktopIconClass: 'text-emerald-400' },
  { id: 'overview', label: 'US Portfolio', Icon: LayoutDashboard },
  { id: 'news', label: 'News', Icon: Newspaper },
  { id: 'settings', label: 'Settings', Icon: SettingsIcon },
];

const CURRENCIES: Array<{ id: Currency; label: string }> = [
  { id: 'USD', label: 'USD $' },
  { id: 'THB', label: 'THB ฿' },
];

export const TopNavHeader: React.FC<TopNavHeaderProps> = ({
  activeTab,
  currency,
  marketStatus,
  isCashNegative = false,
  aiKeyError,
  newsCount = 0,
  hasHoldings,
  isRunningBriefing,
  authEnabled,
  onSelectTab,
  onToggleCurrency,
  onOpenTransactionModal,
  onOpenRunBriefingModal,
  onLogout,
}) => {
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const headerRef = useRef<HTMLElement>(null);

  useDismiss(mobileMenuOpen, () => setMobileMenuOpen(false), [headerRef]);

  const activeLabel = NAV_ITEMS.find((n) => n.id === activeTab)?.label ?? 'Money Plan';
  const selectAndClose = (fn: () => void) => () => {
    setMobileMenuOpen(false);
    fn();
  };

  const renderCurrencyToggle = (btnPad: string) => (
    <SegmentedControl
      options={CURRENCIES}
      value={currency}
      onChange={onToggleCurrency}
      className="flex items-center box bg-slate-900/90 p-1"
      buttonClassName={`flex items-center justify-center rounded-lg ${btnPad} text-xs font-bold transition`}
      activeClassName="bg-emerald-500 text-slate-950 shadow-sm"
    />
  );

  const renderRunBriefingBtn = (mobile: boolean) => (
    <button
      type="button"
      onClick={mobile ? selectAndClose(onOpenRunBriefingModal) : onOpenRunBriefingModal}
      disabled={isRunningBriefing || !hasHoldings}
      title={isRunningBriefing ? 'Daily briefing is currently running' : 'Run AI portfolio briefing now'}
      className={`${
        mobile ? 'flex flex-1' : 'inline-flex'
      } h-9 items-center justify-center gap-1.5 rounded-xl bg-emerald-500/15 border border-emerald-500/35 px-3 text-xs font-bold text-emerald-300 hover:bg-emerald-500/25 disabled:opacity-40 transition`}
    >
      {isRunningBriefing ? (
        <Loader2 className={`${mobile ? 'ico-sm' : 'h-4 w-4'} animate-spin`} />
      ) : (
        <Zap className="ico-sm" />
      )}
      <span>
        {isRunningBriefing ? (mobile ? 'Running Briefing...' : 'Running...') : 'Run Briefing'}
      </span>
    </button>
  );

  const renderTxBtn = (mobile: boolean) => (
    <button
      type="button"
      onClick={mobile ? selectAndClose(onOpenTransactionModal) : onOpenTransactionModal}
      className={`inline-flex h-9 items-center justify-center ${
        mobile ? 'gap-1 px-3' : 'gap-1.5 px-3.5'
      } rounded-xl bg-emerald-500 text-xs font-bold text-slate-950 shadow-md shadow-emerald-500/15 hover:bg-emerald-400 transition`}
    >
      <Plus className="h-4 w-4 stroke-[2.5]" />
      <span>Transaction</span>
    </button>
  );

  return (
    <header
      ref={headerRef}
      className="sticky top-0 shrink-0 z-30 border-b border-slate-800/90 bg-slate-950/95 backdrop-blur-md"
    >
      <div className="mx-auto flex max-w-[1600px] items-center justify-between gap-3 px-4 py-2.5 sm:px-6 sm:py-3">
        <div className="flex items-center gap-3 md:gap-5 min-w-0">
          <button
            type="button"
            onClick={selectAndClose(() => onSelectTab('money_plan'))}
            className="row sm:gap-2.5 text-left group min-w-0"
          >
            <div className="flex h-8 w-8 sm:h-9 sm:w-9 shrink-0 items-center justify-center rounded-xl bg-emerald-500 text-slate-950 shadow-md shadow-emerald-500/15 group-hover:bg-emerald-400 transition">
              <TrendingUp className="h-4 w-4 sm:h-5 sm:w-5 stroke-[2.5]" />
            </div>
            <div className="min-w-0">
              <div className="flex items-center gap-1.5 min-w-0">
                <span className="text-base sm:text-lg font-black tracking-tight text-white leading-none shrink-0">
                  STONKS
                </span>
                <MarketStatusBadge marketStatus={marketStatus} />
                <span className="inline-flex items-center gap-1 min-w-0 rounded-md border border-slate-800 bg-slate-900 px-1.5 py-0.5 t10 font-bold text-slate-300 md:hidden">
                  <span className="truncate">{activeLabel}</span>
                  {isCashNegative && (
                    <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-amber-400" />
                  )}
                </span>
              </div>
              <div className="mt-0.5 t10 text-slate-400 hidden lg:block">
                Personal Money Plan &amp; US Portfolio Advisor
              </div>
            </div>
          </button>

          <nav
            aria-label="Primary navigation"
            className="hidden md:flex items-center box bg-slate-900/90 p-1"
          >
            {NAV_ITEMS.map(({ id, label, Icon, desktopIconClass }) => (
              <button
                key={id}
                type="button"
                onClick={() => onSelectTab(id)}
                className={`inline-flex items-center justify-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-bold transition ${
                  activeTab === id
                    ? 'bg-slate-800 text-white shadow'
                    : 'text-slate-400 hover:text-slate-200'
                }`}
              >
                <Icon className={`ico-sm ${desktopIconClass ?? ''}`} />
                <span>{label}</span>
                {id === 'overview' && isCashNegative && (
                  <span
                    title="Invalid portfolio: negative cash balance"
                    className="h-2 w-2 rounded-full bg-amber-400 shrink-0"
                  />
                )}
                {id === 'settings' && aiKeyError && (
                  <span
                    title={`Invalid AI API key: ${aiKeyError}`}
                    className="h-2 w-2 rounded-full bg-rose-500 shrink-0"
                  />
                )}
                {id === 'news' && newsCount > 0 && (
                  <span className="rounded bg-slate-950/90 px-1.5 py-0.2 font-mono t10 text-slate-400">
                    {newsCount}
                  </span>
                )}
              </button>
            ))}
          </nav>
        </div>

        <div className="hidden md:flex items-center gap-2 shrink-0">
          {renderTxBtn(false)}
          {renderRunBriefingBtn(false)}
          {renderCurrencyToggle('px-2 py-0.5')}
          {authEnabled && (
            <button
              type="button"
              onClick={onLogout}
              title="Logout this device"
              className="inline-flex h-9 w-9 items-center justify-center box bg-slate-900/90 text-slate-400 hover:border-rose-500/40 hover:text-rose-300 transition"
            >
              <LogOut className="h-4 w-4" />
            </button>
          )}
        </div>

        <div className="flex md:hidden items-center gap-2 shrink-0">
          {renderTxBtn(true)}
          <button
            type="button"
            onClick={() => setMobileMenuOpen((prev) => !prev)}
            aria-label="Toggle navigation menu"
            aria-expanded={mobileMenuOpen}
            className="relative inline-flex h-9 w-9 items-center justify-center box bg-slate-900/90 text-slate-200 hover:border-slate-700 hover:text-white transition"
          >
            {mobileMenuOpen ? <X className="h-4 w-4" /> : <Menu className="h-4 w-4" />}
            {!mobileMenuOpen && (aiKeyError || isRunningBriefing) && (
              <span
                className={`absolute -top-1 -right-1 h-2.5 w-2.5 rounded-full ${
                  aiKeyError ? 'bg-rose-500' : 'bg-emerald-400 animate-pulse'
                }`}
              />
            )}
          </button>
        </div>
      </div>

      {mobileMenuOpen && (
        <div className="border-t border-slate-800/90 bg-slate-950/98 px-4 py-3.5 shadow-2xl md:hidden space-y-3">
          <div className="grid grid-cols-2 gap-2">
            {NAV_ITEMS.map(({ id, label, Icon }) => (
              <button
                key={id}
                type="button"
                onClick={selectAndClose(() => onSelectTab(id))}
                className={`flex flex-col items-center justify-center gap-1 rounded-xl border py-2.5 text-xs font-bold transition ${
                  activeTab === id
                    ? 'border-emerald-500/50 bg-emerald-500/15 text-emerald-300'
                    : 'border-slate-800 bg-slate-900/80 text-slate-300'
                }`}
              >
                <Icon className="h-4 w-4" />
                <span className="flex items-center gap-1">
                  {id === 'news' && newsCount > 0 ? `${label} (${newsCount})` : label}
                  {id === 'overview' && isCashNegative && (
                    <span className="h-1.5 w-1.5 rounded-full bg-amber-400" />
                  )}
                  {id === 'settings' && aiKeyError && (
                    <span className="h-1.5 w-1.5 rounded-full bg-rose-500" />
                  )}
                </span>
              </button>
            ))}
          </div>

          <div className="row-b gap-2.5 pt-1 border-t border-slate-800/80">
            {renderRunBriefingBtn(true)}
            {renderCurrencyToggle('px-2.5 py-1')}
            {authEnabled && (
              <button
                type="button"
                onClick={selectAndClose(onLogout)}
                title="Logout this device"
                className="inline-flex h-9 items-center justify-center gap-1.5 box bg-slate-900 px-3 text-xs font-semibold text-rose-300 hover:border-rose-500/40 transition"
              >
                <LogOut className="ico-sm" />
                <span>Logout</span>
              </button>
            )}
          </div>
        </div>
      )}
    </header>
  );
};
