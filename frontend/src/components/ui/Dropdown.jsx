import React, { useState, useRef, useEffect, forwardRef } from 'react';

export const Dropdown = forwardRef(
/**
 * @param {React.ComponentPropsWithoutRef<'div'> & {trigger: React.ReactNode, align?: 'left'|'right', menuClassName?: string}} props
 * @param {React.ForwardedRef<React.ElementRef<'div'>>} ref
 */
({
  trigger,
  children,
  align = 'right', // 'left' | 'right'
  className = '',
  menuClassName = '',
  ...props
}, ref) => {
  const [isOpen, setIsOpen] = useState(false);
  const containerRef = useRef(null);

  useEffect(() => {
    const handleClickOutside = (e) => {
      if (containerRef.current && !containerRef.current.contains(e.target)) {
        setIsOpen(false);
      }
    };
    if (isOpen) {
      document.addEventListener('mousedown', handleClickOutside);
    }
    return () => document.removeEventListener('mousedown', handleClickOutside);
  }, [isOpen]);

  const alignStyles = align === 'left' ? 'left-0' : 'right-0';

  return (
    <div ref={containerRef} className={`relative inline-block text-left ${className}`} {...props}>
      <div onClick={() => setIsOpen((prev) => !prev)}>
        {trigger}
      </div>

      {isOpen && (
        <div
          ref={ref}
          className={`
            absolute ${alignStyles} mt-1.5 min-w-[180px] max-w-xs
            bg-white  border border-zinc-200 
            rounded-xl shadow-popover py-1 z-50 text-xs text-zinc-900 
            animate-in fade-in zoom-in-95 duration-100
            ${menuClassName}
          `}
          onClick={() => setIsOpen(false)}
        >
          {children}
        </div>
      )}
    </div>
  );
});
Dropdown.displayName = 'Dropdown';

export const DropdownItem = ({
  children,
  icon: Icon,
  onClick,
  danger = false,
  className = '',
  disabled = false,
  ...props
}) => {
  return (
    <button
      type="button"
      disabled={disabled}
      onClick={onClick}
      className={`
        w-full text-left px-3.5 py-2 flex items-center gap-2.5 transition-colors cursor-pointer select-none
        disabled:opacity-40 disabled:pointer-events-none
        ${danger
          ? 'text-zinc-900  hover:bg-zinc-100  font-semibold'
          : 'text-zinc-700  hover:bg-zinc-100  hover:text-zinc-950 '
        }
        ${className}
      `}
      {...props}
    >
      {Icon && <Icon className="w-4 h-4 shrink-0 text-zinc-400 " />}
      <span className="truncate">{children}</span>
    </button>
  );
};

export const DropdownSeparator = ({ className = '' }) => (
  <div className={`border-t border-zinc-100  my-1 ${className}`} />
);

export default Dropdown;

