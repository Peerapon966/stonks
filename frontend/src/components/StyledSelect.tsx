import React from 'react';
import { ChevronDown } from './icons';

interface StyledSelectProps extends React.SelectHTMLAttributes<HTMLSelectElement> {
  wrapperClassName?: string;
  chevronClassName?: string;
}

export const StyledSelect: React.FC<StyledSelectProps> = ({
  wrapperClassName = 'relative',
  chevronClassName = 'right-2.5 h-3.5 w-3.5 text-slate-400',
  className = '',
  children,
  ...props
}) => (
  <div className={wrapperClassName}>
    <select {...props} className={`appearance-none ${className}`}>
      {children}
    </select>
    <ChevronDown
      className={`pointer-events-none absolute top-1/2 -translate-y-1/2 ${chevronClassName}`}
    />
  </div>
);
