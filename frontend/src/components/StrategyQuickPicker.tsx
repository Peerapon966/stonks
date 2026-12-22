import React, { useCallback, useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { Check, ChevronDown, Loader2 } from './icons';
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
  const [coords, setCoords] = useState({ top: 0, left: 0 });
  const triggerRef = useRef<HTMLButtonElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);

  const currentTag = isValidStrategyTag(holding.strategy_tag) ? holding.strategy_tag : null;
  const currentMeta = currentTag ? STRATEGY_TAG_META[currentTag] : null;

  const updateCoords = useCallback(() => {
    const rect = triggerRef.current?.getBoundingClientRect();
    if (!rect) return;
    const openUpward =
      window.innerHeight - rect.bottom < MENU_ESTIMATED_HEIGHT && rect.top > MENU_ESTIMATED_HEIGHT;
    setCoords({
      top: openUpward ? Math.max(8, rect.top - MENU_ESTIMATED_HEIGHT - 4) : rect.bottom + 4,
      left: Math.max(8, Math.min(rect.left, window.innerWidth - MENU_WIDTH - 12)),
    });
  }, []);

  useEffect(() => {
    if (!isOpen) return;
    const close = () => setIsOpen(false);
    const onMouseDown = (e: MouseEvent) => {
      const t = e.target as Node;
      if (!triggerRef.current?.contains(t) && !menuRef.current?.contains(t)) close();
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') close();
    };
    document.addEventListener('mousedown', onMouseDown);
    document.addEventListener('keydown', onKeyDown);
    window.addEventListener('scroll', close, true);
    window.addEventListener('resize', close);
    return () => {
      document.removeEventListener('mousedown', onMouseDown);
      document.removeEventListener('keydown', onKeyDown);
      window.removeEventListener('scroll', close, true);
      window.removeEventListener('resize', close);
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
      onError?.(
        err instanceof Error ? err.message : `Failed to switch ${holding.ticker} strategy.`
      );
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
        onClick={(e) => {
          e.stopPropagation();
          if (isSaving) return;
          if (!isOpen) updateCoords();
          setIsOpen((v) => !v);
        }}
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
        ) : !compact ? (
          <span className={`h-1.5 w-1.5 rounded-full shrink-0 ${currentMeta ? currentMeta.dotClass : 'bg-rose-400'}`} />
        ) : null}
        <span>{currentMeta ? currentMeta.label : 'Required'}</span>
        <ChevronDown
          className={`h-3 w-3 shrink-0 transition-transform ${
            compact ? 'opacity-60' : 'opacity-70'
          } group-hover:opacity-100 ${isOpen ? 'rotate-180 opacity-100' : ''}`}
        />
      </button>

      {isOpen &&
        createPortal(
          <div
            ref={menuRef}
            role="listbox"
            aria-label={`Switch ${holding.ticker} strategy`}
            style={{ position: 'fixed', top: `${coords.top}px`, left: `${coords.left}px`, width: `${MENU_WIDTH}px` }}
            className="z-50 rounded-xl border border-slate-700/90 bg-slate-900/98 p-1.5 shadow-2xl backdrop-blur-md"
          >
            <div className="px-2 py-1 t10 font-bold kicker">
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
                    <div className="row min-w-0">
                      <span className={`h-2 w-2 rounded-full shrink-0 ${meta.dotClass}`} />
                      <div className="leading-tight">
                        <div className={selected ? meta.textClass : ''}>{meta.label}</div>
                        <div className="t10 font-normal text-slate-500">{meta.horizon}</div>
                      </div>
                    </div>
                    {selected && <Check className="ico-sm shrink-0 text-emerald-400" />}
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
