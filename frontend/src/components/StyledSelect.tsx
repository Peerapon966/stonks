import type { JSX } from 'preact';
import { ChevronDown } from './icons';

interface StyledSelectProps extends JSX.SelectHTMLAttributes<HTMLSelectElement> {
  wrapperClassName?: string;
  chevronClassName?: string;
}

export const StyledSelect = ({
  wrapperClassName = 'relative',
  chevronClassName = 'right-2.5 ico-sm text-slate-400',
  className = '',
  children,
  ...props
}: StyledSelectProps) => (
  <div className={wrapperClassName}>
    <select {...props} className={`appearance-none ${className}`}>
      {children}
    </select>
    <ChevronDown
      className={`pointer-events-none absolute top-1/2 -translate-y-1/2 ${chevronClassName}`}
    />
  </div>
);
