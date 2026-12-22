import type { RefObject } from 'preact';
import { useEffect, useMemo, useState } from 'preact/hooks';

/** Close popovers/modals on Escape, outside click, and optionally scroll/resize. */
export function useDismiss(
  open: boolean,
  onClose: () => void,
  refs?: Array<RefObject<HTMLElement | null>>,
  options?: { escape?: boolean; outside?: boolean; scroll?: boolean }
): void {
  const esc = options?.escape ?? true;
  const outside = options?.outside ?? Boolean(refs && refs.length > 0);
  const scroll = options?.scroll ?? false;
  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (!outside || !refs?.length) return;
      const t = e.target as Node;
      if (refs.every((r) => !r.current || !r.current.contains(t))) onClose();
    };
    const onKey = (e: KeyboardEvent) => {
      if (esc && e.key === 'Escape') onClose();
    };
    if (outside) document.addEventListener('mousedown', onDown);
    if (esc) document.addEventListener('keydown', onKey);
    if (scroll) {
      window.addEventListener('scroll', onClose, true);
      window.addEventListener('resize', onClose);
    }
    return () => {
      if (outside) document.removeEventListener('mousedown', onDown);
      if (esc) document.removeEventListener('keydown', onKey);
      if (scroll) {
        window.removeEventListener('scroll', onClose, true);
        window.removeEventListener('resize', onClose);
      }
    };
  }, [open, onClose, esc, outside, scroll]);
}

/** Shared client-side pagination with auto-reset on filter change and auto-clamp. */
export function usePaginatedList<T>(items: T[], pageSize: number, resetDeps: ReadonlyArray<unknown>) {
  const [page, setPage] = useState(1);
  const totalPages = Math.max(1, Math.ceil(items.length / pageSize));

  useEffect(() => { setPage(1); }, resetDeps);
  useEffect(() => { setPage((prev) => Math.min(prev, totalPages)); }, [totalPages]);

  const safePage = Math.min(page, totalPages);
  const pageItems = useMemo(
    () => items.slice((safePage - 1) * pageSize, safePage * pageSize),
    [items, safePage, pageSize]
  );

  return { page: safePage, setPage, totalPages, pageItems };
}
