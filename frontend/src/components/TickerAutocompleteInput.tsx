import React, { useEffect, useRef, useState } from 'react';
import { Loader2, Search } from './icons';
import { api, TickerSearchResult } from '../api';
import { useDismiss } from '../hooks/useCommon';

interface TickerAutocompleteInputProps {
  value: string;
  onChange: (value: string) => void;
  onSelect: (item: TickerSearchResult) => void;
  placeholder?: string;
  accent?: 'emerald' | 'sky';
  wrapperClassName?: string;
  inputClassName?: string;
  dropdownClassName?: string;
  maxLength?: number;
  required?: boolean;
  disabled?: boolean;
  iconPosition?: 'left' | 'right';
}

export const TickerAutocompleteInput: React.FC<TickerAutocompleteInputProps> = ({
  value,
  onChange,
  onSelect,
  placeholder = 'Search ticker (e.g. NVDA)',
  accent = 'sky',
  wrapperClassName = 'relative',
  inputClassName = '',
  dropdownClassName = 'w-72 max-h-60',
  maxLength = 15,
  required,
  disabled,
  iconPosition = 'right',
}) => {
  const [suggestions, setSuggestions] = useState<TickerSearchResult[]>([]);
  const [showDropdown, setShowDropdown] = useState(false);
  const [isSearching, setIsSearching] = useState(false);
  const containerRef = useRef<HTMLDivElement>(null);

  useDismiss(showDropdown, () => setShowDropdown(false), [containerRef], { escape: true, outside: true });

  useEffect(() => {
    if (!showDropdown) return;
    let cancelled = false;
    const timer = setTimeout(async () => {
      setIsSearching(true);
      try {
        const res = await api.searchTickers(value.trim());
        if (!cancelled) setSuggestions(res.results || []);
      } catch {
        if (!cancelled) setSuggestions([]);
      } finally {
        if (!cancelled) setIsSearching(false);
      }
    }, 220);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [value, showDropdown]);

  const isEmerald = accent === 'emerald';
  const symbolColor = isEmerald ? 'text-emerald-400' : 'text-sky-300';
  const spinnerColor = isEmerald ? 'text-emerald-400' : 'text-sky-400';

  return (
    <div className={wrapperClassName} ref={containerRef}>
      {iconPosition === 'left' && (
        <Search className="pointer-events-none absolute left-2.5 top-1/2 ico-sm -translate-y-1/2 text-slate-500" />
      )}
      <input
        type="text"
        value={value}
        required={required}
        disabled={disabled}
        maxLength={maxLength}
        autoComplete="off"
        onFocus={() => setShowDropdown(true)}
        onChange={(e) => {
          onChange(e.target.value.toUpperCase());
          setShowDropdown(true);
        }}
        placeholder={placeholder}
        className={inputClassName}
      />
      {isSearching ? (
        <Loader2
          className={`pointer-events-none absolute right-2.5 top-1/2 ico-sm -translate-y-1/2 animate-spin ${spinnerColor}`}
        />
      ) : iconPosition === 'right' ? (
        <Search className="pointer-events-none absolute right-2.5 top-1/2 ico-sm -translate-y-1/2 text-slate-500" />
      ) : null}

      {showDropdown && suggestions.length > 0 && (
        <div
          className={`absolute left-0 top-full z-40 mt-1.5 overflow-y-auto rounded-xl border border-slate-700 bg-slate-900 p-1.5 shadow-2xl ${dropdownClassName}`}
        >
          {suggestions.map((item) => (
            <button
              key={`${item.symbol}-${item.exchange}`}
              type="button"
              onClick={() => {
                onSelect(item);
                setShowDropdown(false);
              }}
              className="flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-left text-xs hover:bg-slate-800 transition"
            >
              <div className="min-w-0">
                <div className={`font-mono font-bold ${symbolColor}`}>{item.symbol}</div>
                <div className="truncate t11 text-slate-300">{item.name}</div>
              </div>
              <span className="shrink-0 rounded bg-slate-800 px-1.5 py-0.5 t10 font-mono text-slate-400">
                {item.exchange}
              </span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
};
