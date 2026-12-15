import React, { useEffect, useRef, useState } from 'react';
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
} from 'lucide-react';
import { AppTabId, Currency, UsMarketStatus } from '../api';
import { MarketStatusBadge } from './MarketStatusBadge';

interface TopNavHeaderProps {
  activeTab: AppTabId;
  currency: Currency;
  marketStatus?: UsMarketStatus | null;
  userTimezone?: string;
  isCashNegative?: boolean;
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

const TAB_LABELS: Record<AppTabId, string> = {
  money_plan: 'Money Plan',
  overview: 'US Portfolio',
  news: 'News',
  settings: 'Settings',
};

export const TopNavHeader: React.FC<TopNavHeaderProps> = ({
  activeTab,
  currency,
  marketStatus,
  userTimezone,
  isCashNegative = false,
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

  useEffect(() => {
    if (!mobileMenuOpen) return;
    const handleOutside = (e: MouseEvent) => {
      if (headerRef.current && !headerRef.current.contains(e.target as Node)) {
        setMobileMenuOpen(false);
      }
    };
    const handleEsc = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setMobileMenuOpen(false);
    };
    document.addEventListener('mousedown', handleOutside);
    document.addEventListener('keydown', handleEsc);
    return () => {
      document.removeEventListener('mousedown', handleOutside);
      document.removeEventListener('keydown', handleEsc);
    };
  }, [mobileMenuOpen]);

  const handleMobileNav = (tab: AppTabId) => {
    setMobileMenuOpen(false);
    onSelectTab(tab);
  };

  return (
    <header
      ref={headerRef}
      className="sticky top-0 shrink-0 z-30 border-b border-slate-800/90 bg-slate-950/95 backdrop-blur-md"
    >
      <div className="mx-auto flex max-w-[1600px] items-center justify-between gap-3 px-4 py-2.5 sm:px-6 sm:py-3">
        {/* LEFT: Brand Logo + Mobile Active Page Pill / Desktop 3-Tab Switcher */}
        <div className="flex items-center gap-3 md:gap-5 min-w-0">
          <button
            type="button"
            onClick={() => handleMobileNav('money_plan')}
            className="flex items-center gap-2.5 text-left group shrink-0"
          >
            <div className="flex h-8 w-8 sm:h-9 sm:w-9 items-center justify-center rounded-xl bg-emerald-500 text-slate-950 shadow-md shadow-emerald-500/15 group-hover:bg-emerald-400 transition">
              <TrendingUp className="h-4 w-4 sm:h-5 sm:w-5 stroke-[2.5]" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <span className="text-base sm:text-lg font-black tracking-tight text-white leading-none">
                  STONKS
                </span>
                {/* Subtle active page badge on mobile */}
                <span className="inline-flex items-center gap-1 rounded-md border border-slate-800 bg-slate-900 px-1.5 py-0.5 text-[10px] font-bold text-slate-300 md:hidden">
                  {TAB_LABELS[activeTab]}
                  {isCashNegative && (
                    <span className="h-1.5 w-1.5 rounded-full bg-amber-400" />
                  )}
                </span>
              </div>
              <div className="mt-0.5 text-[10px] text-slate-400 hidden lg:block">
                Personal Money Plan &amp; US Portfolio Advisor
              </div>
            </div>
          </button>

          {/* Desktop 4-Tab Switcher (>= 768px) */}
          <nav
            aria-label="Primary navigation"
            className="hidden md:flex items-center rounded-xl border border-slate-800 bg-slate-900/90 p-1"
          >
            <button
              type="button"
              onClick={() => onSelectTab('money_plan')}
              className={`inline-flex items-center justify-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-bold transition ${
                activeTab === 'money_plan'
                  ? 'bg-slate-800 text-white shadow'
                  : 'text-slate-400 hover:text-slate-200'
              }`}
            >
              <Target className="h-3.5 w-3.5 text-emerald-400" />
              <span>Money Plan</span>
            </button>

            <button
              type="button"
              onClick={() => onSelectTab('overview')}
              className={`inline-flex items-center justify-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-bold transition ${
                activeTab === 'overview'
                  ? 'bg-slate-800 text-white shadow'
                  : 'text-slate-400 hover:text-slate-200'
              }`}
            >
              <LayoutDashboard className="h-3.5 w-3.5" />
              <span>US Portfolio</span>
              {isCashNegative && (
                <span
                  title="Invalid portfolio: negative cash balance"
                  className="h-2 w-2 rounded-full bg-amber-400 shrink-0"
                />
              )}
            </button>

            <button
              type="button"
              onClick={() => onSelectTab('news')}
              className={`inline-flex items-center justify-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-bold transition ${
                activeTab === 'news'
                  ? 'bg-slate-800 text-white shadow'
                  : 'text-slate-400 hover:text-slate-200'
              }`}
            >
              <Newspaper className="h-3.5 w-3.5" />
              <span>News</span>
              {newsCount > 0 && (
                <span className="rounded bg-slate-950/90 px-1.5 py-0.2 font-mono text-[10px] text-slate-400">
                  {newsCount}
                </span>
              )}
            </button>

            <button
              type="button"
              onClick={() => onSelectTab('settings')}
              className={`inline-flex items-center justify-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-bold transition ${
                activeTab === 'settings'
                  ? 'bg-slate-800 text-white shadow'
                  : 'text-slate-400 hover:text-slate-200'
              }`}
            >
              <SettingsIcon className="h-3.5 w-3.5" />
              <span>Settings</span>
            </button>
          </nav>
        </div>

        {/* RIGHT (Desktop >= 768px): Full horizontal controls */}
        <div className="hidden md:flex items-center gap-2 shrink-0">
          <MarketStatusBadge marketStatus={marketStatus} userTimezone={userTimezone} />

          <button
            type="button"
            onClick={onOpenTransactionModal}
            className="inline-flex h-9 items-center justify-center gap-1.5 rounded-xl bg-emerald-500 px-3.5 text-xs font-bold text-slate-950 shadow-md shadow-emerald-500/15 hover:bg-emerald-400 transition"
          >
            <Plus className="h-4 w-4 stroke-[2.5]" />
            <span>Transaction</span>
          </button>

          <button
            type="button"
            onClick={onOpenRunBriefingModal}
            disabled={isRunningBriefing || !hasHoldings}
            title={
              isRunningBriefing
                ? 'Daily briefing is currently running'
                : 'Run AI portfolio briefing now'
            }
            className="inline-flex h-9 items-center justify-center gap-1.5 rounded-xl bg-emerald-500/15 border border-emerald-500/35 px-3 text-xs font-bold text-emerald-300 hover:bg-emerald-500/25 disabled:opacity-40 transition"
          >
            {isRunningBriefing ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <Zap className="h-3.5 w-3.5" />
            )}
            <span>{isRunningBriefing ? 'Running...' : 'Run Briefing'}</span>
          </button>

          <div className="flex items-center rounded-xl border border-slate-800 bg-slate-900/90 p-1">
            <button
              type="button"
              onClick={() => onToggleCurrency('USD')}
              className={`flex items-center justify-center rounded-lg px-2 py-0.5 text-xs font-bold transition ${
                currency === 'USD'
                  ? 'bg-emerald-500 text-slate-950 shadow-sm'
                  : 'text-slate-400 hover:text-white'
              }`}
            >
              USD $
            </button>
            <button
              type="button"
              onClick={() => onToggleCurrency('THB')}
              className={`flex items-center justify-center rounded-lg px-2 py-0.5 text-xs font-bold transition ${
                currency === 'THB'
                  ? 'bg-emerald-500 text-slate-950 shadow-sm'
                  : 'text-slate-400 hover:text-white'
              }`}
            >
              THB ฿
            </button>
          </div>

          {authEnabled && (
            <button
              type="button"
              onClick={onLogout}
              title="Logout this device"
              className="inline-flex h-9 w-9 items-center justify-center rounded-xl border border-slate-800 bg-slate-900/90 text-slate-400 hover:border-rose-500/40 hover:text-rose-300 transition"
            >
              <LogOut className="h-4 w-4" />
            </button>
          )}
        </div>

        {/* RIGHT (Mobile < 768px): Market Icon + "+ Transaction" + Hamburger Menu Button */}
        <div className="flex md:hidden items-center gap-1.5 shrink-0">
          <MarketStatusBadge marketStatus={marketStatus} userTimezone={userTimezone} compact />

          <button
            type="button"
            onClick={() => {
              setMobileMenuOpen(false);
              onOpenTransactionModal();
            }}
            className="inline-flex h-9 items-center justify-center gap-1 rounded-xl bg-emerald-500 px-3 text-xs font-bold text-slate-950 shadow-md shadow-emerald-500/15 hover:bg-emerald-400 transition"
          >
            <Plus className="h-4 w-4 stroke-[2.5]" />
            <span>Transaction</span>
          </button>

          <button
            type="button"
            onClick={() => setMobileMenuOpen((prev) => !prev)}
            aria-label="Toggle navigation menu"
            aria-expanded={mobileMenuOpen}
            className="relative inline-flex h-9 w-9 items-center justify-center rounded-xl border border-slate-800 bg-slate-900/90 text-slate-200 hover:border-slate-700 hover:text-white transition"
          >
            {mobileMenuOpen ? <X className="h-4 w-4" /> : <Menu className="h-4 w-4" />}
            {isRunningBriefing && !mobileMenuOpen && (
              <span className="absolute -top-1 -right-1 h-2.5 w-2.5 rounded-full bg-emerald-400 animate-pulse" />
            )}
          </button>
        </div>
      </div>

      {/* Mobile Hamburger Menu Sheet (< 768px) */}
      {mobileMenuOpen && (
        <div className="border-t border-slate-800/90 bg-slate-950/98 px-4 py-3.5 shadow-2xl md:hidden space-y-3">
          {/* Page Links */}
          <div className="grid grid-cols-2 gap-2">
            <button
              type="button"
              onClick={() => handleMobileNav('money_plan')}
              className={`flex flex-col items-center justify-center gap-1 rounded-xl border py-2.5 text-xs font-bold transition ${
                activeTab === 'money_plan'
                  ? 'border-emerald-500/50 bg-emerald-500/15 text-emerald-300'
                  : 'border-slate-800 bg-slate-900/80 text-slate-300'
              }`}
            >
              <Target className="h-4 w-4" />
              <span>Money Plan</span>
            </button>

            <button
              type="button"
              onClick={() => handleMobileNav('overview')}
              className={`flex flex-col items-center justify-center gap-1 rounded-xl border py-2.5 text-xs font-bold transition ${
                activeTab === 'overview'
                  ? 'border-emerald-500/50 bg-emerald-500/15 text-emerald-300'
                  : 'border-slate-800 bg-slate-900/80 text-slate-300'
              }`}
            >
              <LayoutDashboard className="h-4 w-4" />
              <span className="flex items-center gap-1">
                US Portfolio
                {isCashNegative && (
                  <span className="h-1.5 w-1.5 rounded-full bg-amber-400" />
                )}
              </span>
            </button>

            <button
              type="button"
              onClick={() => handleMobileNav('news')}
              className={`flex flex-col items-center justify-center gap-1 rounded-xl border py-2.5 text-xs font-bold transition ${
                activeTab === 'news'
                  ? 'border-emerald-500/50 bg-emerald-500/15 text-emerald-300'
                  : 'border-slate-800 bg-slate-900/80 text-slate-300'
              }`}
            >
              <Newspaper className="h-4 w-4" />
              <span>News{newsCount > 0 ? ` (${newsCount})` : ''}</span>
            </button>

            <button
              type="button"
              onClick={() => handleMobileNav('settings')}
              className={`flex flex-col items-center justify-center gap-1 rounded-xl border py-2.5 text-xs font-bold transition ${
                activeTab === 'settings'
                  ? 'border-emerald-500/50 bg-emerald-500/15 text-emerald-300'
                  : 'border-slate-800 bg-slate-900/80 text-slate-300'
              }`}
            >
              <SettingsIcon className="h-4 w-4" />
              <span>Settings</span>
            </button>
          </div>

          {/* Actions Row: Run Briefing + Currency Toggle */}
          <div className="flex items-center justify-between gap-2.5 pt-1 border-t border-slate-800/80">
            <button
              type="button"
              disabled={isRunningBriefing || !hasHoldings}
              onClick={() => {
                setMobileMenuOpen(false);
                onOpenRunBriefingModal();
              }}
              className="flex flex-1 h-9 items-center justify-center gap-1.5 rounded-xl bg-emerald-500/15 border border-emerald-500/35 px-3 text-xs font-bold text-emerald-300 hover:bg-emerald-500/25 disabled:opacity-40 transition"
            >
              {isRunningBriefing ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Zap className="h-3.5 w-3.5" />
              )}
              <span>{isRunningBriefing ? 'Running Briefing...' : 'Run Briefing'}</span>
            </button>

            <div className="flex items-center rounded-xl border border-slate-800 bg-slate-900 p-1">
              <button
                type="button"
                onClick={() => onToggleCurrency('USD')}
                className={`rounded-lg px-2.5 py-1 text-xs font-bold transition ${
                  currency === 'USD'
                    ? 'bg-emerald-500 text-slate-950'
                    : 'text-slate-400 hover:text-white'
                }`}
              >
                USD $
              </button>
              <button
                type="button"
                onClick={() => onToggleCurrency('THB')}
                className={`rounded-lg px-2.5 py-1 text-xs font-bold transition ${
                  currency === 'THB'
                    ? 'bg-emerald-500 text-slate-950'
                    : 'text-slate-400 hover:text-white'
                }`}
              >
                THB ฿
              </button>
            </div>

            {authEnabled && (
              <button
                type="button"
                onClick={() => {
                  setMobileMenuOpen(false);
                  onLogout();
                }}
                title="Logout this device"
                className="inline-flex h-9 items-center justify-center gap-1.5 rounded-xl border border-slate-800 bg-slate-900 px-3 text-xs font-semibold text-rose-300 hover:border-rose-500/40 transition"
              >
                <LogOut className="h-3.5 w-3.5" />
                <span>Logout</span>
              </button>
            )}
          </div>
        </div>
      )}
    </header>
  );
};
