import type { ComponentChildren, JSX } from 'preact';
import { Search, X } from './icons';
import { STRATEGY_TAG_LIST, STRATEGY_TAG_META, type StrategyTag } from '../types';

interface SearchInputProps {
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
  className?: string;
  inputClassName?: string;
  onClear?: () => void;
  onKeyDown?: JSX.KeyboardEventHandler<HTMLInputElement>;
}

export const SearchInput = ({
  value,
  onChange,
  placeholder = 'Filter ticker...',
  className = 'relative',
  inputClassName = 'w-full rounded-lg border border-slate-800 bg-slate-950/80 py-1.5 pl-7 pr-7 text-xs text-white placeholder-slate-500 focus:border-emerald-500 focus:outline-none',
  onClear,
  onKeyDown,
}: SearchInputProps) => (
  <div className={className}>
    <Search className="pointer-events-none absolute left-2.5 top-1/2 ico-sm -translate-y-1/2 text-slate-500" />
    <input
      type="text"
      value={value}
      onInput={(e) => onChange(e.currentTarget.value)}
      onKeyDown={onKeyDown}
      placeholder={placeholder}
      className={inputClassName}
    />
    {value && (
      <button
        type="button"
        onClick={() => { onChange(''); onClear?.(); }}
        title="Clear search"
        aria-label="Clear search"
        className="absolute right-2 top-1/2 -translate-y-1/2 text-slate-500 hover:text-white transition"
      >
        <X className="ico-sm" />
      </button>
    )}
  </div>
);

interface StrategyFilterPillsProps {
  value: 'all' | StrategyTag;
  onChange: (tag: 'all' | StrategyTag) => void;
  totalCount?: number;
  countsByTag?: Partial<Record<StrategyTag, number>>;
  renderTagExtra?: (tag: StrategyTag) => ComponentChildren;
  className?: string;
  buttonClassName?: string;
}

export const StrategyFilterPills = ({
  value,
  onChange,
  totalCount,
  countsByTag,
  renderTagExtra,
  className = 'flex flex-wrap items-center gap-1',
  buttonClassName = 'rounded-md px-2 py-1',
}: StrategyFilterPillsProps) => (
  <div className={className}>
    <button
      type="button"
      onClick={() => onChange('all')}
      className={`${buttonClassName} border t11 font-semibold transition ${
        value === 'all'
          ? 'border-emerald-500/50 bg-emerald-500/15 text-emerald-300'
          : 'border-slate-800 bg-slate-950/80 text-slate-400 hover:text-white'
      }`}
    >
      {totalCount !== undefined ? `All (${totalCount})` : 'All'}
    </button>
    {STRATEGY_TAG_LIST.map((tag) => {
      const meta = STRATEGY_TAG_META[tag];
      const count = countsByTag?.[tag];
      return (
        <button
          key={tag}
          type="button"
          onClick={() => onChange(tag)}
          className={`iflex-sm ${buttonClassName} border t11 font-semibold transition ${
            value === tag
              ? meta.activeClass
              : 'border-slate-800 bg-slate-950/80 text-slate-400 hover:text-white'
          }`}
        >
          <span className={`h-1.5 w-1.5 rounded-full ${meta.dotClass}`} />
          <span>{meta.label}</span>
          {count !== undefined && <span>({count})</span>}
          {renderTagExtra?.(tag)}
        </button>
      );
    })}
  </div>
);

interface EmptyFilterStateProps {
  message: ComponentChildren;
  onReset: () => void;
  resetLabel?: string;
  className?: string;
}

export const EmptyFilterState = ({
  message,
  onReset,
  resetLabel = 'Clear filter',
  className = 'rounded-xl border border-dashed border-slate-800 bg-slate-950/70 py-8 text-center text-xs text-slate-400',
}: EmptyFilterStateProps) => (
  <div className={className}>
    <p>{message}</p>
    <button
      type="button"
      onClick={onReset}
      className="mt-2 iflex-sm rounded-md border border-slate-700 bg-slate-800/80 px-2.5 py-1 t11 font-semibold text-slate-200 hover:bg-slate-700 transition"
    >
      {resetLabel}
    </button>
  </div>
);
