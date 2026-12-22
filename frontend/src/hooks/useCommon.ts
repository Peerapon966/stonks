import React, { useEffect, useMemo, useState } from 'react';

/** Close popovers/modals on Escape and/or outside click across any set of refs. */
export function useDismiss(
  open: boolean,
  onClose: () => void,
  refs?: Array<React.RefObject<HTMLElement | null>>,
  options?: { escape?: boolean; outside?: boolean }
): void {
  const esc = options?.escape ?? true;
  const outside = options?.outside ?? Boolean(refs && refs.length > 0);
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
    return () => {
      if (outside) document.removeEventListener('mousedown', onDown);
      if (esc) document.removeEventListener('keydown', onKey);
    };
  }, [open, onClose, esc, outside]);
}

/** Shared client-side pagination with auto-reset on filter change and auto-clamp. */
export function usePaginatedList<T>(
  items: T[],
  pageSize: number,
  resetDeps: ReadonlyArray<unknown>
) {
  const [page, setPage] = useState(1);
  const totalPages = Math.max(1, Math.ceil(items.length / pageSize));

  useEffect(() => {
    setPage(1);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, resetDeps);

  useEffect(() => {
    setPage((prev) => Math.min(prev, totalPages));
  }, [totalPages]);

  const safePage = Math.min(page, totalPages);
  const pageItems = useMemo(
    () => items.slice((safePage - 1) * pageSize, safePage * pageSize),
    [items, safePage, pageSize]
  );

  return { page: safePage, setPage, totalPages, pageItems };
}
