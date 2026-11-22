import React from 'react';

interface LoadingSpinnerProps {
  label?: string;
  sublabel?: string;
  size?: 'sm' | 'md' | 'lg';
  inline?: boolean;
  className?: string;
}

export const LoadingSpinner: React.FC<LoadingSpinnerProps> = ({
  label,
  sublabel,
  size = 'md',
  inline = false,
  className = '',
}) => {
  const ringSizes = {
    sm: 'h-4 w-4 border-2',
    md: 'h-7 w-7 border-[2.5px]',
    lg: 'h-9 w-9 border-[3px]',
  };

  if (inline) {
    return (
      <span
        role="status"
        aria-live="polite"
        className={`inline-flex items-center gap-2 text-xs text-slate-300 ${className}`}
      >
        <span
          className={`shrink-0 rounded-full border-slate-700/80 border-t-emerald-400 border-r-emerald-400/50 animate-spin ${ringSizes[size]}`}
        />
        {label && <span>{label}</span>}
      </span>
    );
  }

  return (
    <div
      role="status"
      aria-live="polite"
      className={`flex flex-col items-center justify-center gap-2.5 text-center ${className}`}
    >
      <div
        className={`rounded-full border-slate-700/80 border-t-emerald-400 border-r-emerald-400/50 animate-spin ${ringSizes[size]}`}
      />
      {label && <p className="text-xs font-medium text-slate-300">{label}</p>}
      {sublabel && <p className="text-[11px] text-slate-500">{sublabel}</p>}
    </div>
  );
};
