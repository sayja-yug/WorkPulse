import React, { useState } from 'react';
import api from '../api/client';
import { correctionPayload, localPunch } from '../api/corrections';
import { payrollError } from '../api/payroll';
import { useRecordPage } from '../hooks/usePayrollPage';
import { useNotification } from '../context/NotificationContext';
import { Button } from './ui/Button';
import { Modal } from './ui/Modal';
import { Pagination } from './ui/Pagination';

const path = '/attendance/corrections/';
const control = 'mt-1 w-full rounded-lg border border-zinc-300 px-3 py-2 text-sm text-zinc-900';
const statuses = { PRESENT: 'Present', HALF_DAY: 'Half day', ON_DUTY: 'On duty' };

function RequestForm({ row, zone, close, refresh }) {
  const { toast } = useNotification();
  const [start, setStart] = useState(localPunch(row.check_in, zone));
  const [end, setEnd] = useState(localPunch(row.check_out, zone));
  const [status, setStatus] = useState(statuses[row.status_code] ? row.status_code : 'PRESENT');
  const [reason, setReason] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  async function send(event) {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    try {
      await api.post(path, correctionPayload(row, zone, start, end, status, reason));
      toast.success('Correction submitted for review.');
      close();
      refresh();
    } catch (err) {
      const message = payrollError(err, 'Could not submit this correction.');
      if (err.response?.status === 409) {
        toast.error(message);
        close();
        refresh();
      } else setError(message);
    } finally {
      setBusy(false);
    }
  }

  return <Modal isOpen title="Request an attendance correction" onClose={() => !busy && close()}
    subtitle={[row.employee_name, row.date, zone].join(' · ')}>
    <form onSubmit={send} className="space-y-4 text-sm">
      <p className="text-zinc-600">Enter both times in the company timezone. Use the next date if the shift ended after midnight.</p>
      <label className="block">Punch in<input type="datetime-local" required step="1" className={control}
        value={start} onChange={e => setStart(e.target.value)} /></label>
      <label className="block">Punch out<input type="datetime-local" required step="1" className={control}
        value={end} onChange={e => setEnd(e.target.value)} /></label>
      <label className="block">Attendance status<select value={status} onChange={e => setStatus(e.target.value)} className={control}>
        {Object.entries(statuses).map(([code, name]) => <option key={code} value={code}>{name}</option>)}
      </select></label>
      <label className="block">Reason<textarea required className={control} value={reason}
        onChange={e => setReason(e.target.value)} rows={2} maxLength={2000} /></label>
      {error && <p role="alert" className="text-red-800">{error}</p>}
      <div className="flex gap-2 justify-end">
        <Button variant="outline" disabled={busy} onClick={close}>Cancel</Button>
        <Button type="submit" disabled={!reason.trim()} isLoading={busy}>Submit for review</Button>
      </div>
    </form>
  </Modal>;
}

export function RequestCorrection({ row, zone, refresh }) {
  const [open, setOpen] = useState(false);
  if (row.protected) return <span className="text-zinc-500">Protected</span>;
  if (row.pending_correction) return <span>Awaiting review</span>;
  return <>
    <Button variant="outline" size="xs" onClick={() => setOpen(true)}>Request change</Button>
    {open && <RequestForm row={row} zone={zone} close={() => setOpen(false)} refresh={refresh} />}
  </>;
}

function ReviewControls({ row, onDecision }) {
  const [notes, setNotes] = useState('');
  const [busy, setBusy] = useState('');
  const { toast } = useNotification();
  async function decide(action) {
    if (busy) return;
    setBusy(action);
    try {
      await api.patch(path + row.id + '/' + action + '/', { review_notes: notes.trim() });
      toast.success(action === 'approve' ? 'Correction approved and hours updated.' : 'Correction rejected.');
      onDecision();
    } catch (err) {
      toast.error(payrollError(err, 'Could not review this request.'));
      if ([403, 404, 409].includes(err.response?.status)) onDecision();
    } finally {
      setBusy('');
    }
  }
  return <div className="mt-3 space-y-2">
    <label className="block">Review notes (optional)
      <textarea rows={2} className={control} value={notes} maxLength={2000}
        onChange={event => setNotes(event.target.value)} />
    </label>
    <div className="flex justify-end gap-2">
      <Button variant="outline" size="sm" disabled={!!busy} isLoading={busy === 'reject'}
        onClick={() => decide('reject')}>Reject</Button>
      <Button size="sm" disabled={!!busy} isLoading={busy === 'approve'}
        onClick={() => decide('approve')}>Approve and update hours</Button>
    </div>
  </div>;
}

export function CorrectionList({ branch, employee, own, zone, close, onChange }) {
  const [status, setStatus] = useState('PENDING');
  const query = new URLSearchParams({ status });
  if (branch) query.set('branch', branch);
  if (employee) query.set('employee', employee);
  if (own) query.set('own', 'true');
  const list = useRecordPage(path + '?' + query);
  const stamp = value => localPunch(value, zone).replace('T', ' ') || 'Missing';
  const label = code => statuses[code] || code.replaceAll('_', ' ').toLowerCase();
  return <Modal isOpen title="Attendance corrections" subtitle={'Times shown in ' + zone}
    maxWidth="max-w-2xl" onClose={close}>
    <div className="space-y-3 text-sm">
      <label className="block">Review status
        <select value={status} className={control} onChange={event => { list.setPage(1); setStatus(event.target.value); }}>
          <option value="PENDING">Pending</option><option value="APPROVED">Approved</option>
          <option value="REJECTED">Rejected</option>
        </select>
      </label>
      {list.loading ? <p role="status">Loading requests…</p> : list.error ?
        <p role="alert">Could not load requests. <Button size="xs" onClick={list.refresh}>Retry</Button></p> :
        !list.rows.length ? <p>No matching corrections.</p> : list.rows.map(row =>
          <article key={row.id} className="rounded-xl border border-zinc-200 p-4 space-y-2">
            <h3 className="font-semibold">{row.employee_name} · {row.date}</h3>
            <p className="text-zinc-600">Original · {label(row.original_status)} · {stamp(row.original_check_in)} – {stamp(row.original_check_out)}</p>
            <p className="font-medium">Proposed · {label(row.corrected_status)} · {stamp(row.corrected_check_in || row.original_check_in)} – {stamp(row.corrected_check_out || row.original_check_out)}</p>
            <p className="break-words">Reason · {row.reason}</p>
            {row.review_notes && <p className="break-words">Review notes · {row.review_notes}</p>}
            {row.can_review && <ReviewControls row={row} onDecision={() => { list.refresh(); onChange(); }} />}
          </article>)}
      {list.pagination && <Pagination {...list.pagination} />}
    </div>
  </Modal>;
}
