import React, { useCallback, useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { Check, ChevronDown, Loader2 } from 'lucide-react';
import {
  api,
  HoldingItem,
  isValidStrategyTag,
  STRATEGY_TAG_LIST,
  STRATEGY_TAG_META,
  StrategyTag,
} from '../api';

interface StrategyQuickPickerProps {
  holding: HoldingItem;
  compact?: boolean;
  onUpdated: () => Promise<void> | void;
  onError?: (message: string) => void;
}

interface MenuCoords {
  top: number;
  left: number;
}

const MENU_WIDTH = 188;
const MENU_ESTIMATED_HEIGHT = 152;

export const StrategyQuickPicker: React.FC<StrategyQuickPickerProps> = ({
  holding,
  compact = false,
  onUpdated,
  onError,
}) => {
  const [isOpen, setIsOpen] = useState(false);
  const [isSaving, setIsSaving] = useState(false);
  const [coords, setCoords] = useState<MenuCoords>({ top: 0, left: 0 });
  const triggerRef = useRef<HTMLButtonElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);

  const currentTag = isValidStrategyTag(holding.strategy_tag)
    ? holding.strategy_tag
    : null;
  const currentMeta = currentTag ? STRATEGY_TAG_META[currentTag] : null;

  const updateCoords = useCallback(() => {
    const el = triggerRef.current;
    if (!el) return;
    const rect = el.getBoundingClientRect();
    const spaceBelow = window.innerHeight - rect.bottom;
    const openUpward =
      spaceBelow < MENU_ESTIMATED_HEIGHT && rect.top > MENU_ESTIMATED_HEIGHT;
    const top = openUpward
      ? Math.max(8, rect.top - MENU_ESTIMATED_HEIGHT - 4)
      : rect.bottom + 4;
    const left = Math.max(
      8,
      Math.min(rect.left, window.innerWidth - MENU_WIDTH - 12)
    );
    setCoords({ top, left });
  }, []);

  const toggleOpen = (e: React.MouseEvent) => {
    e.stopPropagation();
    if (isSaving) return;
    if (!isOpen) {
      updateCoords();
      setIsOpen(true);
    } else {
      setIsOpen(false);
    }
  };

  useEffect(() => {
    if (!isOpen) return;

    const handleMouseDown = (e: MouseEvent) => {
      const target = e.target as Node;
      if (
        triggerRef.current?.contains(target) ||
        menuRef.current?.contains(target)
      ) {
        return;
      }
      setIsOpen(false);
    };

    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setIsOpen(false);
      }
    };

    const handleViewportChange = () => {
      setIsOpen(false);
    };

    document.addEventListener('mousedown', handleMouseDown);
    document.addEventListener('keydown', handleKeyDown);
    window.addEventListener('scroll', handleViewportChange, true);
    window.addEventListener('resize', handleViewportChange);

    return () => {
      document.removeEventListener('mousedown', handleMouseDown);
      document.removeEventListener('keydown', handleKeyDown);
      window.removeEventListener('scroll', handleViewportChange, true);
      window.removeEventListener('resize', handleViewportChange);
    };
  }, [isOpen]);

  const handleSelectTag = async (nextTag: StrategyTag) => {
    setIsOpen(false);
    if (nextTag === currentTag) return;

    setIsSaving(true);
    try {
      await api.overrideHolding(holding.ticker, {
        shares: holding.shares,
        avg_cost_usd: holding.avg_cost_usd,
        strategy_tag: nextTag,
        notes: holding.notes,
      });
      await onUpdated();
    } catch (err: unknown) {
      const msg =
        err instanceof Error
          ? err.message
          : `Failed to switch ${holding.ticker} strategy.`;
      onError?.(msg);
    } finally {
      setIsSaving(false);
    }
  };

  return (
    <>
      <button
        ref={triggerRef}
        type="button"
        disabled={isSaving}
        onClick={toggleOpen}
        title={
          currentMeta
            ? `${currentMeta.label} (${currentMeta.horizon}) — click to switch strategy`
            : 'Click to assign strategy bucket'
        }
        aria-haspopup="listbox"
        aria-expanded={isOpen}
        className={
          compact
            ? `group inline-flex items-center gap-1 rounded px-1 -ml-1 py-0.5 text-[11px] font-medium transition hover:bg-slate-800/90 ${
                currentMeta ? currentMeta.textClass : 'text-rose-400'
              }`
            : `group inline-flex items-center gap-1.5 rounded-lg border px-2 py-1 text-xs font-medium transition ${
                currentMeta
                  ? `${currentMeta.badgeClass} hover:brightness-110`
                  : 'border-rose-500/40 bg-rose-500/10 text-rose-300 hover:bg-rose-500/20'
              }`
        }
      >
        {isSaving ? (
          <Loader2 className="h-3 w-3 animate-spin shrink-0" />
        ) : (
          !compact && (
            <span
              className={`h-1.5 w-1.5 rounded-full shrink-0 ${
                currentMeta ? currentMeta.dotClass : 'bg-rose-400'
              }`}
            />
          )
        )}
        <span>{currentMeta ? currentMeta.label : 'Required'}</span>
        <ChevronDown
          className={`h-3 w-3 shrink-0 transition-transform ${
            compact
              ? 'opacity-60 group-hover:opacity-100'
              : 'opacity-70 group-hover:opacity-100'
          } ${isOpen ? 'rotate-180 opacity-100' : ''}`}
        />
      </button>

      {isOpen &&
        createPortal(
          <div
            ref={menuRef}
            role="listbox"
            aria-label={`Switch ${holding.ticker} strategy`}
            style={{
              position: 'fixed',
              top: `${coords.top}px`,
              left: `${coords.left}px`,
              width: `${MENU_WIDTH}px`,
            }}
            className="z-50 rounded-xl border border-slate-700/90 bg-slate-900/98 p-1.5 shadow-2xl backdrop-blur-md"
          >
            <div className="px-2 py-1 text-[10px] font-bold uppercase tracking-wider text-slate-400">
              {holding.ticker} Strategy
            </div>
            <div className="space-y-0.5">
              {STRATEGY_TAG_LIST.map((tagId) => {
                const meta = STRATEGY_TAG_META[tagId];
                const selected = currentTag === tagId;
                return (
                  <button
                    key={tagId}
                    type="button"
                    role="option"
                    aria-selected={selected}
                    onClick={() => handleSelectTag(tagId)}
                    className={`flex w-full items-center justify-between gap-2 rounded-lg px-2 py-1.5 text-left text-xs transition ${
                      selected
                        ? 'bg-slate-800/90 text-white font-semibold'
                        : 'text-slate-300 hover:bg-slate-800/60 hover:text-white'
                    }`}
                  >
                    <div className="flex items-center gap-2 min-w-0">
                      <span
                        className={`h-2 w-2 rounded-full shrink-0 ${meta.dotClass}`}
                      />
                      <div className="leading-tight">
                        <div className={selected ? meta.textClass : ''}>
                          {meta.label}
                        </div>
                        <div className="text-[10px] font-normal text-slate-500">
                          {meta.horizon}
                        </div>
                      </div>
                    </div>
                    {selected && (
                      <Check className="h-3.5 w-3.5 shrink-0 text-emerald-400" />
                    )}
                  </button>
                );
              })}
            </div>
          </div>,
          document.body
        )}
    </>
  );
};
