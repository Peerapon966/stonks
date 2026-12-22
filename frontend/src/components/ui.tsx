import React, { useEffect, useState } from 'react';
import { ChevronDown } from './icons';
import {
  ManualWealthBucketId,
  readStoredBool,
  WealthAssetType,
  writeStoredBool,
} from '../api';

export function useStoredBool(key: string, fallback: boolean): [boolean, React.Dispatch<React.SetStateAction<boolean>>] {
  const [val, setVal] = useState(() => readStoredBool(key, fallback));
  useEffect(() => {
    writeStoredBool(key, val);
  }, [key, val]);
  return [val, setVal];
}

interface CollapsibleCardHeaderProps {
  expanded: boolean;
  onToggle: () => void;
  icon: React.ReactNode;
  title: React.ReactNode;
  collapsedBadge?: React.ReactNode;
  expandedSubtitle?: React.ReactNode;
  rightSlot?: React.ReactNode;
  className?: string;
  hoverTextClass?: string;
}

export const CollapsibleCardHeader: React.FC<CollapsibleCardHeaderProps> = ({
  expanded,
  onToggle,
  icon,
  title,
  collapsedBadge,
  expandedSubtitle,
  rightSlot,
  className = '',
  hoverTextClass = 'group-hover:text-emerald-200',
}) => (
  <div className={`row-bw gap-2.5 ${className}`}>
    <div className="min-w-0">
      <button
        type="button"
        onClick={onToggle}
        aria-expanded={expanded}
        className="group row text-left"
      >
        <ChevronDown
          className={`h-4 w-4 shrink-0 text-slate-400 transition-transform duration-200 group-hover:text-emerald-400 ${
            expanded ? '' : '-rotate-90'
          }`}
        />
        {icon}
        <h2 className={`text-base font-bold text-white transition ${hoverTextClass}`}>{title}</h2>
        {!expanded && collapsedBadge}
      </button>
      {expanded && expandedSubtitle}
    </div>
    {rightSlot}
  </div>
);

interface StatTileProps {
  label: React.ReactNode;
  value: React.ReactNode;
  sub?: React.ReactNode;
  valueClass?: string;
  className?: string;
  title?: string;
}

export const StatTile: React.FC<StatTileProps> = ({
  label,
  value,
  sub,
  valueClass = 'text-white',
  className = 'rounded-xl border border-slate-800/80 bg-slate-950/70 p-3',
  title,
}) => (
  <div className={className} title={title}>
    <div className="t10 font-semibold kicker">{label}</div>
    <div className={`mt-1 font-mono text-sm sm:text-base font-bold ${valueClass}`}>{value}</div>
    {sub && <div className="mt-0.5 t11 text-slate-400">{sub}</div>}
  </div>
);

export interface SegmentedOption<T extends string> {
  id: T;
  label: React.ReactNode;
  activeClass?: string;
}

export function SegmentedControl<T extends string>({
  options,
  value,
  onChange,
  className = 'inline-flex items-center rounded-lg border border-slate-800 bg-slate-950 p-0.5',
  buttonClassName = 'rounded-md px-2.5 py-1 text-xs font-semibold transition',
  activeClassName = 'bg-emerald-500/20 text-emerald-300',
  inactiveClassName = 'text-slate-400 hover:text-white',
}: {
  options: ReadonlyArray<SegmentedOption<T>>;
  value: T;
  onChange: (val: T) => void;
  className?: string;
  buttonClassName?: string;
  activeClassName?: string;
  inactiveClassName?: string;
}) {
  return (
    <div className={className}>
      {options.map((opt) => (
        <button
          key={opt.id}
          type="button"
          onClick={() => onChange(opt.id)}
          className={`${buttonClassName} ${
            value === opt.id ? opt.activeClass || activeClassName : inactiveClassName
          }`}
        >
          {opt.label}
        </button>
      ))}
    </div>
  );
}

const PACE_STYLES: Record<string, { label: string; cls: string }> = {
  outperforming: {
    label: 'Outperforming',
    cls: 'border-emerald-500/35 bg-emerald-500/15 text-emerald-300 font-bold',
  },
  underperforming: {
    label: 'Lagging Baseline',
    cls: 'border-rose-500/35 bg-rose-500/15 text-rose-300 font-bold',
  },
  safety_net: {
    label: 'Protected Safety Net',
    cls: 'border-emerald-500/25 bg-emerald-500/10 text-emerald-300 font-semibold',
  },
  empty: {
    label: 'Not Funded Yet',
    cls: 'border-slate-700 bg-slate-800 text-slate-300 font-bold',
  },
};

export const PaceBadge: React.FC<{
  status?: string;
  alphaPct?: number;
  hideEmpty?: boolean;
}> = ({ status, alphaPct, hideEmpty = false }) => {
  if (hideEmpty && status === 'empty') return null;
  const meta = status ? PACE_STYLES[status] : undefined;
  let text = meta ? meta.label : alphaPct !== undefined ? 'On Baseline Pace' : 'On Baseline';
  if (alphaPct !== undefined && status === 'outperforming') {
    text = `Outperforming (${alphaPct >= 0 ? '+' : ''}${alphaPct.toFixed(1)}%)`;
  } else if (alphaPct !== undefined && status === 'underperforming') {
    text = `Lagging (${alphaPct.toFixed(1)}%)`;
  }
  return (
    <span
      className={`rounded border px-1.5 py-0.5 t10 ${
        alphaPct !== undefined ? 'font-mono ' : ''
      }${meta ? meta.cls : 'border-slate-700 bg-slate-800 text-slate-300 font-semibold'}`}
    >
      {text}
    </span>
  );
};

export const MANUAL_BUCKET_TITLES: Record<ManualWealthBucketId, string> = {
  cash_emergency: 'Cash & Emergency Fund',
  thai_retirement: 'Thai Tax-Advantaged & Retirement',
  gold_crypto: 'Gold & Crypto / Alternatives',
};

export const WEALTH_BUCKET_ASSET_OPTIONS: Record<
  ManualWealthBucketId,
  Array<{ value: WealthAssetType; label: string }>
> = {
  cash_emergency: [
    { value: 'CASH', label: 'Cash / High-Yield Savings' },
    { value: 'OTHER', label: 'Fixed Deposit / Money Market' },
  ],
  thai_retirement: [
    { value: 'PVD', label: 'PVD (Provident Fund)' },
    { value: 'RMF', label: 'RMF (Tax-Deductible)' },
    { value: 'THAI_ESG', label: 'ThaiESG (Tax-Deductible)' },
    { value: 'SSF', label: 'SSF (Legacy Tax Fund)' },
    { value: 'OTHER', label: 'Other Retirement Fund' },
  ],
  gold_crypto: [
    { value: 'GOLD', label: 'Gold (Physical / Gold Savings / ETF)' },
    { value: 'CRYPTO', label: 'Crypto (BTC / ETH / Stables)' },
    { value: 'OTHER', label: 'Other Alternative Asset' },
  ],
};
