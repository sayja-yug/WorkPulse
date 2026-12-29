import React, { useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { ArrowUpRight, RefreshCw } from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import { formatMoney } from '../utils/formatters';
import api from '../api/client';

export function useMonthlyFinance(ledger = false) {
  const { business, hasPermission } = useAuth();
  const [params, setParams] = useSearchParams();
  const month = params.get('month') || '';
  const page = ledger ? Number(params.get('page')) || 1 : 1;
  /** @typedef {{key?: string, data?: Record<string, any>, error?: string}} FinanceState */
  const [state, setState] = useState(/** @type {FinanceState} */ ({}));
  const [version, bump] = useState(0);
  const allowed = hasPermission(ledger ? 'expense.view' : 'report.view');
  const key = JSON.stringify([business?.id, month, page, allowed]);
  const refresh = () => bump(n => n + 1);
  useEffect(() => {
    if (!allowed) return;
    const controller = new AbortController();
    const path = ledger ? '/expenses/ledger/' : '/reports/overview/';
    api.get(path, { params: { month: month || undefined, page: ledger ? page : undefined }, signal: controller.signal })
      .then(({ data }) => {
        if (!controller.signal.aborted) setState({ key, data: ledger ? data : data.data });
      }).catch(err => {
        if (controller.signal.aborted) return;
        const body = err.response?.data;
        const fields = body?.error?.details ?? body;
        const issue = fields?.month ?? fields?.page ?? fields?.page_size;
        const message = Array.isArray(issue) ? issue[0] : issue;
        setState({ key, error: typeof message === 'string' ? message :
          body?.error?.message || 'Unable to load this month. Please retry.' });
      });
    return () => controller.abort();
  }, [key, version, ledger]);
  useEffect(() => {
    window.addEventListener('focus', refresh);
    return () => window.removeEventListener('focus', refresh);
  }, []);
  const current = state.key === key ? state : {};
  const selected = month || current.data?.financials?.month || '';
  const choose = value => setParams(value ? { month: value } : {});
  return {
    data: current.data, error: current.error, refresh, page, choose,
    go: n => setParams({ month: selected, page: String(n) }),
    controls: <div className="flex items-center gap-2">
      <input aria-label="Financial month" type="month" value={selected}
        onChange={e => choose(e.target.value)} className="rounded-lg border border-zinc-300 bg-white px-3 py-2 text-sm" />
      <button type="button" onClick={refresh} className="rounded-lg border border-zinc-300 bg-white p-2.5" aria-label="Refresh totals" title="Refresh totals"><RefreshCw size={16}/></button>
    </div>,
  };
}

function Amount({ label, value, bold = false }) {
  return <div className={'flex items-baseline justify-between gap-4 py-1.5 text-sm ' + (bold ? 'font-semibold text-zinc-950 border-t border-zinc-200 mt-1 pt-3' : 'text-zinc-600')}>
    <dt>{label}</dt><dd className="tabular-nums whitespace-nowrap">{formatMoney(value)}</dd>
  </div>;
}

export function MonthlyFinance({ data, ledger = false }) {
  const { payroll: pay, cash, month } = data || {};
  if (!pay && !cash) return null;
  const label = new Date(month + '-01T12:00:00').toLocaleDateString('en-IN', { month: 'long', year: 'numeric' });
  const estimated = pay && (pay.provisional > 0 || pay.review > 0 || pay.missing_rates > 0);
  return <section className="space-y-3">
    <h2 className="font-semibold text-zinc-900">{label} · Financial summary</h2>
    <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
      {pay && <div className="rounded-xl bg-[#143c30] text-white p-5">
        <Link to="/payroll" className="flex justify-between items-center text-sm font-medium">Net payroll <ArrowUpRight size={17} /></Link>
        <p className="mt-2 text-2xl font-semibold tabular-nums">{formatMoney(pay.net)}</p>
        <dl className="mt-4 space-y-2 text-sm text-emerald-50">
          {Object.entries({ 'From attendance': pay.provisional, 'Under review': pay.review, 'Issued': pay.issued }).map(([name, value]) =>
            <div key={name} className="flex justify-between gap-2"><dt>{name}</dt><dd className="tabular-nums">{formatMoney(value)}</dd></div>)}
        </dl>
        {!pay.entries && <p className="mt-3 text-xs">No calculated wages this month.</p>}
      </div>}
      {cash && <>
        <div className="rounded-xl border border-zinc-200 bg-white p-5">
          <h3 className="text-sm font-medium">{estimated ? 'Projected expenses' : pay ? 'Total expenses' : 'Non-payroll expenses'}</h3>
          <p className="mt-2 text-2xl font-semibold tabular-nums">{formatMoney(data.monthly_expenses_total)}</p>
          <dl className="mt-3">
            {pay && <Amount label="Gross payroll" value={pay.gross} />}
            <Amount label="Approved expenses" value={data.approved_expenses} />
            <Amount label="Manual cash out" value={cash.withdrawals} />
          </dl>
        </div>
        <div className="rounded-xl border border-zinc-200 bg-white p-5">
          <h3 className="text-sm font-medium">{ledger ? 'Cash flow' : <Link to={'/cashbook?month=' + month} className="flex justify-between">Cash flow <ArrowUpRight size={17}/></Link>}</h3>
          <dl className="mt-1">
            <Amount label="Opening balance" value={cash.opening} />
            <Amount label="Cash in" value={cash.deposits} />
            <Amount label="Manual cash out" value={cash.withdrawals} />
            {pay && <Amount label="Salaries paid" value={cash.payroll_paid} />}
            <Amount label="Closing balance" value={cash.closing} bold />
          </dl>
        </div>
      </>}
    </div>
    {pay && cash && <p className="text-xs text-zinc-600">Wages count in the work month. Salary payments appear automatically on the payment date. Avoid entering them again as manual cash out.</p>}
    {!pay && cash && <p className="text-xs text-zinc-600">Your view excludes payroll and salary payments.</p>}
    {pay && (pay.missing_rates + pay.flagged_days + pay.incomplete + pay.assumed > 0) &&
      <Link to="/payroll" className="block rounded-lg bg-amber-50 border border-amber-200 px-4 py-3 text-xs text-amber-900">
        Review payroll · {[
          pay.flagged_days && 'Days over 24 hours included: ' + pay.flagged_days,
          pay.missing_rates && 'Missing rates excluded: ' + pay.missing_rates,
          pay.incomplete && 'Incomplete entries excluded: ' + pay.incomplete,
          pay.assumed && 'Standard hours assumed: ' + pay.assumed,
        ].filter(Boolean).join(' · ')}
      </Link>}
  </section>;
}
