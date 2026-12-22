import type { ComponentChildren } from 'preact';
import { useEffect, useState, type Dispatch, type StateUpdater } from 'preact/hooks';
import { AlertTriangle, ChevronDown } from './icons';
import {
  STRATEGY_TAG_LIST,
  STRATEGY_TAG_META,
  type ManualWealthBucketId,
  type StrategyTag,
  type WealthAssetType,
} from '../types';
import { readStoredBool, writeStoredBool } from '../utils/format';

const ALERT_TONES = {
  rose: 'border-rose-500/35 bg-rose-500/10 text-rose-200',
  amber: 'border-amber-500/35 bg-amber-500/10 text-amber-200',
  emerald: 'border-emerald-500/35 bg-emerald-500/10 text-emerald-200',
  sky: 'border-sky-500/35 bg-sky-500/10 text-sky-200',
};

export const AlertBanner = ({
  tone = 'rose',
  children,
  className = '',
  icon = true,
}: {
  tone?: keyof typeof ALERT_TONES;
  children: ComponentChildren;
  className?: string;
  icon?: boolean;
}) => (
  <div className={`row items-start rounded-xl border px-3 py-2 text-xs ${ALERT_TONES[tone]} ${className}`}>
    {icon && <AlertTriangle className="ico-sm shrink-0 mt-0.5" />}
    <div className="min-w-0 flex-1">{children}</div>
  </div>
);

export const StrategyTagButtons = ({
  value,
  onChange,
  showHorizon = true,
  className = 'grid grid-cols-3 gap-2',
}: {
  value: StrategyTag | '';
  onChange: (tag: StrategyTag) => void;
  showHorizon?: boolean;
  className?: string;
}) => (
  <div className={className}>
    {STRATEGY_TAG_LIST.map((tagId) => {
      const m = STRATEGY_TAG_META[tagId];
      return (
        <button
          key={tagId}
          type="button"
          onClick={() => onChange(tagId)}
          className={`rounded-lg border px-2.5 py-2 text-left transition ${
            value === tagId
              ? m.activeClass
              : 'border-slate-800 bg-slate-950/80 text-slate-400 hover:border-slate-700 hover:text-slate-200'
          }`}
        >
          <div className="row-sm text-xs font-bold">
            <span className={`h-2 w-2 rounded-full ${m.dotClass}`} />
            <span>{m.label}</span>
          </div>
          {showHorizon && <div className="mt-0.5 t10 opacity-75">{m.horizon}</div>}
        </button>
      );
    })}
  </div>
);

export function useStoredBool(key: string, fallback: boolean): [boolean, Dispatch<StateUpdater<boolean>>] {
  const [val, setVal] = useState(() => readStoredBool(key, fallback));
  useEffect(() => { writeStoredBool(key, val); }, [key, val]);
  return [val, setVal];
}

interface CollapsibleCardHeaderProps {
  expanded: boolean;
  onToggle: () => void;
  icon: ComponentChildren;
  title: ComponentChildren;
  collapsedBadge?: ComponentChildren;
  expandedSubtitle?: ComponentChildren;
  rightSlot?: ComponentChildren;
  className?: string;
  hoverTextClass?: string;
}

export const CollapsibleCardHeader = ({
  expanded,
  onToggle,
  icon,
  title,
  collapsedBadge,
  expandedSubtitle,
  rightSlot,
  className = '',
  hoverTextClass = 'group-hover:text-emerald-200',
}: CollapsibleCardHeaderProps) => (
  <div className={`row-bw gap-2.5 ${className}`}>
    <div className="min-w-0">
      <button type="button" onClick={onToggle} aria-expanded={expanded} className="group row text-left">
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
  label: ComponentChildren;
  value: ComponentChildren;
  sub?: ComponentChildren;
  valueClass?: string;
  className?: string;
  title?: string;
}

export const StatTile = ({
  label,
  value,
  sub,
  valueClass = 'text-white',
  className = 'subcard p-3',
  title,
}: StatTileProps) => (
  <div className={className} title={title}>
    <div className="t10 font-semibold kicker">{label}</div>
    <div className={`mt-1 font-mono text-sm sm:text-base font-bold ${valueClass}`}>{value}</div>
    {sub && <div className="mt-0.5 t11 text-slate-400">{sub}</div>}
  </div>
);

export interface SegmentedOption<T extends string> {
  id: T;
  label: ComponentChildren;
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
  outperforming: { label: 'Outperforming', cls: 'border-emerald-500/35 bg-emerald-500/15 text-emerald-300 font-bold' },
  underperforming: { label: 'Lagging Baseline', cls: 'border-rose-500/35 bg-rose-500/15 text-rose-300 font-bold' },
  safety_net: { label: 'Protected Safety Net', cls: 'border-emerald-500/25 bg-emerald-500/10 text-emerald-300 font-semibold' },
  empty: { label: 'Not Funded Yet', cls: 'border-slate-700 bg-slate-800 text-slate-300 font-bold' },
};

export const PaceBadge = ({
  status,
  alphaPct,
  hideEmpty = false,
}: {
  status?: string;
  alphaPct?: number;
  hideEmpty?: boolean;
}) => {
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
