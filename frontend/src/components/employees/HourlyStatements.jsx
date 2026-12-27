import React, { useEffect, useState } from 'react';
import { createPortal } from 'react-dom';
import { FileText, Printer } from 'lucide-react';
import api from '../../api/client';
import { formatINR } from '../../utils/formatters';
import { Button } from '../ui/Button';
import { Modal } from '../ui/Modal';

function ReviewNotes({ row }) {
  return <div className="text-xs text-amber-800 space-y-1">
    {row.long_days.map(day => <p key={day.date}>Review {day.date} · {day.hours} hours included for one day.</p>)}
    {row.incomplete > 0 && <p>Excluded {row.incomplete} entries with missing or invalid times.</p>}
    {row.assumed > 0 && <p>Used standard hours for {row.assumed} manual entries without times.</p>}
  </div>;
}

function Slip({ row, company }) {
  const lines = [
    [row.regular + ' regular hours × ' + formatINR(row.rate), row.basic],
    [row.overtime + ' overtime hours × ' + formatINR(row.rate) + ' × ' + row.multiplier, row.overtime_pay],
    ['Gross earnings', row.gross],
    ['PF (12% of regular earnings)', -row.pf],
    ['Tax (5% of regular earnings)', -row.tax],
    ['Advance recovery', -row.advance],
  ];
  return <article className="space-y-4 text-sm text-zinc-900">
    <header>
      <p className="text-xs font-semibold uppercase tracking-wide">{company}</p>
      <h2 className="text-xl font-bold mt-1">Provisional payslip · {row.month}</h2>
      <p className="mt-2">{row.employee_name} · {row.employee_code}</p>
      <p>{row.hours} hours {row.current && '· Month to date'}</p>
    </header>
    <ReviewNotes row={row} />
    <dl className="divide-y divide-zinc-200 tabular-nums">
      {lines.map(([label, amount]) => <div key={label} className="flex justify-between gap-4 py-2">
        <dt>{label}</dt><dd className="font-semibold whitespace-nowrap">{amount < 0 && '−'}{formatINR(Math.abs(amount))}</dd>
      </div>)}
      <div className="flex justify-between gap-4 py-3 font-bold text-lg">
        <dt>Estimated take-home</dt><dd>{formatINR(row.net)}</dd>
      </div>
    </dl>
    <p className="text-xs text-zinc-600">Based on recorded attendance, the current hourly rate, payroll rules and outstanding advances. Each month is estimated independently. Pending approval. This does not confirm payment.</p>
  </article>;
}

export function HourlyStatements({ company, own, onProcess, refresh }) {
  const [page, setPage] = useState(1);
  const [data, setData] = useState(null);
  const [selected, setSelected] = useState(null);
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    setData(null);
    setSelected(null);
    api.get('/payroll/payslips/provisional/', {
      params: { page, own: own || undefined, page_size: 10 }, signal: controller.signal,
    }).then(res => {
      if (!controller.signal.aborted) setData(res.data);
    }).catch(err => {
      if (controller.signal.aborted) return;
      if (page > 1 && err.response?.status === 404) setPage(1);
      else setData({ error: true });
    });
    return () => controller.abort();
  }, [page, own, refresh, retry]);

  if (!data) return <p role="status" className="text-sm text-zinc-500">Loading attendance earnings…</p>;
  if (data.error) return <p role="alert">Could not load attendance earnings. <button type="button" className="underline" onClick={() => setRetry(v => v + 1)}>Retry</button></p>;
  if (!data.results.length) return null;
  return <section className="rounded-xl border border-zinc-200 bg-white overflow-hidden">
    <header className="p-4 sm:p-5 bg-emerald-50/60">
      <h2 className="font-bold text-zinc-950">Provisional payslips ({data.count})</h2>
      <p className="mt-1 text-xs text-zinc-600">Calculated from attendance at the current hourly rate. Official slips appear after payroll approval.</p>
    </header>
    <div className="divide-y divide-zinc-100">
      {data.results.map(row => <div key={row.employee + row.period} className="p-4 sm:px-5 flex flex-wrap gap-4 items-center text-sm">
        <div className="flex-1 min-w-44">
          <h3 className="font-bold">{row.month} {row.current && <span className="ml-1 text-xs font-normal text-zinc-500">Month to date</span>}</h3>
          <p className="text-xs text-zinc-600">{row.employee_name} · {row.employee_code}</p>
        </div>
        {row.net == null ? <p className="text-amber-800 text-xs">Hourly rate missing</p> : <>
          <div className="flex-1 min-w-48">
            <p>{row.hours} hours · {formatINR(row.rate)}/hr</p>
            <p className="text-xs text-zinc-600">{row.regular} regular · {row.overtime} overtime</p>
            <ReviewNotes row={row} />
          </div>
          <div className="min-w-36 tabular-nums">
            <p className="font-bold">{formatINR(row.net)} est. net</p>
            <p className="text-xs text-zinc-600">{formatINR(row.gross)} gross</p>
          </div>
          <Button size="sm" leftIcon={FileText} onClick={() => setSelected(row)}>View slip</Button>
        </>}
      </div>)}
    </div>
    {(data.next || data.previous) && <footer className="flex items-center justify-end gap-3 p-4">
      <Button size="sm" disabled={!data.previous} onClick={() => setPage(page - 1)}>Previous</Button>
      <span className="text-xs">Page {page}</span>
      <Button size="sm" disabled={!data.next} onClick={() => setPage(page + 1)}>Next</Button>
    </footer>}
    {selected && <>
      <Modal isOpen title="Monthly earnings" onClose={() => setSelected(null)}>
        <Slip row={selected} company={company} />
        <div className="flex flex-wrap gap-2 mt-4">
          <Button size="sm" leftIcon={Printer} onClick={() => window.print()}>Print / Save PDF</Button>
          {onProcess && <Button size="sm" variant="outline" onClick={() => {
            onProcess(selected.period);
            setSelected(null);
          }}>Review company payroll</Button>}
        </div>
      </Modal>
      {createPortal(<div className="hourly-print hidden"><Slip row={selected} company={company} /></div>, document.body)}
    </>}
  </section>;
}
