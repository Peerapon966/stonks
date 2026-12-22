import React from 'react';
import { X } from './icons';
import { useDismiss } from '../hooks/useCommon';

interface ModalShellProps {
  open?: boolean;
  onClose: () => void;
  maxWidthClass?: string;
  zIndexClass?: string;
  icon?: React.ReactNode;
  iconBoxClass?: string;
  title?: React.ReactNode;
  subtitle?: React.ReactNode;
  showHeader?: boolean;
  closeAriaLabel?: string;
  panelClassName?: string;
  headerClassName?: string;
  bodyClassName?: string;
  footer?: React.ReactNode;
  children: React.ReactNode;
}

export const ModalShell: React.FC<ModalShellProps> = ({
  open = true,
  onClose,
  maxWidthClass = 'max-w-lg',
  zIndexClass = 'z-50',
  icon,
  iconBoxClass = 'bg-emerald-500/15 border border-emerald-500/35 text-emerald-400',
  title,
  subtitle,
  showHeader = true,
  closeAriaLabel = 'Close modal',
  panelClassName = '',
  headerClassName = 'border-b border-slate-800 px-5 py-4',
  bodyClassName = '',
  footer,
  children,
}) => {
  useDismiss(open, onClose, undefined, { escape: true, outside: false });

  if (!open) return null;

  return (
    <div
      className={`fixed inset-0 ${zIndexClass} flex items-center justify-center bg-slate-950/80 p-3 sm:p-4 backdrop-blur-sm overflow-y-auto`}
    >
      <div
        className={`my-auto w-full ${maxWidthClass} rounded-2xl border border-slate-700/90 bg-slate-900 shadow-2xl overflow-hidden ${panelClassName}`}
      >
        {showHeader && (
          <div className={`flex items-start justify-between gap-3 ${headerClassName}`}>
            <div className="row gap-2.5 min-w-0">
              {icon && (
                <div
                  className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-xl ${iconBoxClass}`}
                >
                  {icon}
                </div>
              )}
              <div className="min-w-0">
                {title && <h3 className="text-base font-bold text-white leading-tight">{title}</h3>}
                {subtitle && <div className="mt-0.5 text-xs text-slate-400">{subtitle}</div>}
              </div>
            </div>
            <button
              type="button"
              onClick={onClose}
              aria-label={closeAriaLabel}
              className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-800 hover:text-white transition shrink-0"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        )}
        <div className={bodyClassName}>{children}</div>
        {footer}
      </div>
    </div>
  );
};

interface ModalActionsProps {
  onCancel: () => void;
  cancelLabel?: string;
  submitLabel: React.ReactNode;
  submitType?: 'submit' | 'button';
  onSubmitClick?: () => void;
  disabled?: boolean;
  submitClassName?: string;
  className?: string;
}

export const ModalActions: React.FC<ModalActionsProps> = ({
  onCancel,
  cancelLabel = 'Cancel',
  submitLabel,
  submitType = 'submit',
  onSubmitClick,
  disabled,
  submitClassName = 'bg-emerald-500 text-slate-950 hover:bg-emerald-400',
  className = 'flex items-center justify-end gap-2 pt-1',
}) => (
  <div className={className}>
    <button
      type="button"
      onClick={onCancel}
      className="rounded-xl border border-slate-700 bg-slate-800 px-4 py-2 text-xs font-semibold text-slate-200 hover:bg-slate-700 transition"
    >
      {cancelLabel}
    </button>
    <button
      type={submitType}
      disabled={disabled}
      onClick={onSubmitClick}
      className={`iflex rounded-xl px-4 py-2 text-xs font-bold disabled:opacity-50 transition ${submitClassName}`}
    >
      {submitLabel}
    </button>
  </div>
);
