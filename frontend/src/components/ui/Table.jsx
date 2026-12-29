import React, { forwardRef } from 'react';

export const Table = forwardRef(
/**
 * @param {React.ComponentPropsWithoutRef<'table'> & {containerClassName?: string}} props
 * @param {React.ForwardedRef<React.ElementRef<'table'>>} ref
 */
({
  children,
  className = '',
  containerClassName = '',
  ...props
}, ref) => {
  return (
    <div className={`w-full overflow-x-auto overscroll-x-contain ${containerClassName}`}>
      <table
        ref={ref}
        className={`w-full caption-bottom text-xs text-left border-collapse ${className}`}
        {...props}
      >
        {children}
      </table>
    </div>
  );
});
Table.displayName = 'Table';

export const TableHeader = forwardRef(
/**
 * @param {React.ComponentPropsWithoutRef<'thead'>} props
 * @param {React.ForwardedRef<React.ElementRef<'thead'>>} ref
 */
({
  children,
  className = '',
  ...props
}, ref) => {
  return (
    <thead
      ref={ref}
      className={`border-b border-zinc-200  bg-zinc-50/70  ${className}`}
      {...props}
    >
      {children}
    </thead>
  );
});
TableHeader.displayName = 'TableHeader';

export const TableBody = forwardRef(
/**
 * @param {React.ComponentPropsWithoutRef<'tbody'>} props
 * @param {React.ForwardedRef<React.ElementRef<'tbody'>>} ref
 */
({
  children,
  className = '',
  ...props
}, ref) => {
  return (
    <tbody
      ref={ref}
      className={`divide-y divide-zinc-100  bg-white  ${className}`}
      {...props}
    >
      {children}
    </tbody>
  );
});
TableBody.displayName = 'TableBody';

export const TableFooter = forwardRef(
/**
 * @param {React.ComponentPropsWithoutRef<'tfoot'>} props
 * @param {React.ForwardedRef<React.ElementRef<'tfoot'>>} ref
 */
({
  children,
  className = '',
  ...props
}, ref) => {
  return (
    <tfoot
      ref={ref}
      className={`border-t border-zinc-200  bg-zinc-50  font-medium ${className}`}
      {...props}
    >
      {children}
    </tfoot>
  );
});
TableFooter.displayName = 'TableFooter';

export const TableRow = forwardRef(
/**
 * @param {React.ComponentPropsWithoutRef<'tr'> & {hover?: boolean, selected?: boolean}} props
 * @param {React.ForwardedRef<React.ElementRef<'tr'>>} ref
 */
({
  children,
  className = '',
  hover = true,
  selected = false,
  ...props
}, ref) => {
  return (
    <tr
      ref={ref}
      className={`
        transition-colors
        ${hover ? 'hover:bg-zinc-50/80 ' : ''}
        ${selected ? 'bg-zinc-100/70 ' : ''}
        ${className}
      `}
      {...props}
    >
      {children}
    </tr>
  );
});
TableRow.displayName = 'TableRow';

export const TableHead = forwardRef(
/**
 * @param {React.ComponentPropsWithoutRef<'th'>} props
 * @param {React.ForwardedRef<React.ElementRef<'th'>>} ref
 */
({
  children,
  className = '',
  ...props
}, ref) => {
  return (
    <th
      ref={ref}
      scope="col"
      className={`
        py-3 px-3.5 text-[11px] font-bold text-zinc-600 
        uppercase tracking-wider whitespace-nowrap select-none ${className}
      `}
      {...props}
    >
      {children}
    </th>
  );
});
TableHead.displayName = 'TableHead';

export const TableCell = forwardRef(
/**
 * @param {React.ComponentPropsWithoutRef<'td'>} props
 * @param {React.ForwardedRef<React.ElementRef<'td'>>} ref
 */
({
  children,
  className = '',
  ...props
}, ref) => {
  return (
    <td
      ref={ref}
      className={`py-3 px-3.5 text-zinc-800  align-middle ${className}`}
      {...props}
    >
      {children}
    </td>
  );
});
TableCell.displayName = 'TableCell';

export default Table;

