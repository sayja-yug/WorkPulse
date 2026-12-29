import React, { forwardRef } from 'react';
import { Check } from 'lucide-react';

export const Checkbox = forwardRef(
/**
 * @param {React.ComponentPropsWithoutRef<'input'> & {label?: string, description?: React.ReactNode}} props
 * @param {React.ForwardedRef<React.ElementRef<'input'>>} ref
 */
({
  label,
  description,
  id,
  checked,
  onChange,
  disabled = false,
  className = '',
  ...props
}, ref) => {
  const generatedId = id || (label ? `chk-${label.toLowerCase().replace(/\s+/g, '-')}` : undefined);

  return (
    <label
      htmlFor={generatedId}
      className={`inline-flex items-start gap-2.5 cursor-pointer select-none group ${disabled ? 'opacity-50 cursor-not-allowed' : ''} ${className}`}
    >
      <div className="relative flex items-center justify-center shrink-0 mt-0.5">
        <input
          ref={ref}
          id={generatedId}
          type="checkbox"
          checked={checked}
          onChange={onChange}
          disabled={disabled}
          className="sr-only peer"
          {...props}
        />
        <div className="w-4 h-4 rounded border border-zinc-300  bg-white  peer-checked:bg-zinc-950  peer-checked:border-zinc-950  transition-all peer-focus-visible:ring-2 peer-focus-visible:ring-zinc-950  flex items-center justify-center shadow-2xs">
          <Check className="w-3 h-3 text-white  opacity-0 peer-checked:opacity-100 transition-opacity" strokeWidth={3} />
        </div>
      </div>

      {(label || description) && (
        <div className="flex flex-col">
          {label && (
            <span className="text-xs font-semibold text-zinc-900  leading-tight">
              {label}
            </span>
          )}
          {description && (
            <span className="text-2xs text-zinc-500  mt-0.5 leading-normal">
              {description}
            </span>
          )}
        </div>
      )}
    </label>
  );
});

Checkbox.displayName = 'Checkbox';
export default Checkbox;

