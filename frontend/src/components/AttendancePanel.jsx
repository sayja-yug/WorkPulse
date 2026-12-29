import React, { useEffect, useState } from 'react';
import { Calendar, Clock, LogIn, LogOut, MapPin } from 'lucide-react';
import { attendanceTime, punchLocation } from '../api/workday';
import { useAttendancePage } from '../hooks/useAttendancePage';
import { usePermissions } from '../hooks/usePermissions';
import { useWorkday } from '../hooks/useWorkday';
import { formatDate } from '../utils/formatters';
import { formatHoursText } from '../utils/workHours';
import { Card, CardHeader, CardTitle, CardDescription } from './ui/Card';
import { Button } from './ui/Button';
import { CorrectionList, RequestCorrection } from './AttendanceCorrections';
import { Loader } from './ui/Loader';
import { Pagination } from './ui/Pagination';

const dayLabel = day => formatDate(day + 'T12:00:00');
const eventLabels = { CHECK_IN: 'In', CHECK_OUT: 'Out', BREAK_START: 'Break', BREAK_END: 'Resume' };

function HourTotals({ summary, today }) {
  return <div className="grid grid-cols-1 sm:grid-cols-3 gap-3.5">
    {[
      ["Today's hours", summary.today, today],
      ['Weekly hours', summary.weekly, summary.week_start],
      ['Monthly hours', summary.monthly, summary.month_start],
    ].map(([label, hours, start]) => <Card key={label} className="p-4">
      <div className="flex items-center justify-between text-zinc-500">
        <span className="text-[10px] font-bold uppercase tracking-wider">{label}</span>
        {start === today ? <Clock size={16} /> : <Calendar size={16} />}
      </div>
      <p className="text-2xl font-mono font-black text-zinc-950 mt-1.5">{Number(hours).toFixed(2)} hrs</p>
      <p className="text-xs text-zinc-500 mt-1">{formatHoursText(hours)} · {start !== today && 'From '}{dayLabel(start)}</p>
    </Card>)}
  </div>;
}

function MyPunch({ onChange }) {
  const { data, error, busy, canPunch, submitPunch, refresh } = useWorkday(true);
  const [coords, setCoords] = useState(null);
  const [location, setLocation] = useState('Detecting GPS location…');
  useEffect(() => {
    if (!canPunch) return;
    let active = true;
    const unavailable = () => {
      if (active) setLocation('Location unavailable');
    };
    setCoords(null);
    if (!navigator.geolocation) unavailable();
    else navigator.geolocation.getCurrentPosition(pos => {
      if (!active) return;
      setCoords(pos.coords);
      setLocation('GPS locked (±' + Math.round(pos.coords.accuracy) + ' m)');
    }, unavailable, { timeout: 10000 });
    return () => { active = false; };
  }, [canPunch]);
  if (error) return <Button onClick={refresh} variant="outline">Retry work status</Button>;
  if (!data?.linked) return null;
  const current = data.attendance?.current;
  const working = Boolean(current?.in && !current.out);
  const status = data.attendance?.locked ? 'Attendance locked' : working ? 'Currently working'
    : current?.out ? 'Work completed' : current?.status || 'Work status';
  return <Card className="flex items-center justify-between p-4 gap-3 flex-wrap">
    <div>
      <p className="text-sm font-bold">{status} <span className="text-xs font-normal text-zinc-500">{dayLabel(current?.date || data.today)}</span></p>
      {canPunch && <p className="flex items-center gap-1.5 mt-1 text-xs text-zinc-500"><MapPin size={14} />{location}</p>}
    </div>
    {canPunch && <Button size="sm" leftIcon={working ? LogOut : LogIn} isLoading={busy}
      onClick={async () => { await submitPunch(punchLocation(coords)); onChange(); }}>
      {working ? 'End Work' : 'Start Work'}
    </Button>}
  </Card>;
}

function PunchButton({ row, busy, punch }) {
  if (!row.can_mark) return <span className="text-zinc-500">—</span>;
  return <Button size="xs" variant={row.in ? 'outline' : 'primary'} disabled={Boolean(busy)}
    isLoading={busy === row.id} onClick={() => punch(row)}>
    {row.in ? 'Punch out' : 'Punch in'}
  </Button>;
}

export function AttendancePanel({ employee = undefined, own = false, branch = '', register = false, onBranches = undefined }) {
  const { hasPermission } = usePermissions();
  const { data, error, page, pageSize, setPage, refresh, busy, punch } =
    useAttendancePage({ register, branch, own, employee });
  const showStaff = !employee && !own;
  const canMark = hasPermission('attendance.mark');
  const canRequest = !register && hasPermission('attendance.correct');
  const canSeeCorrections = hasPermission('attendance.correct') || hasPermission('attendance.approve');
  const [reviewZone, setReviewZone] = useState('');
  useEffect(() => {
    if (data?.branches) onBranches?.(data.branches);
  }, [data, onBranches]);
  const time = stamp => attendanceTime(stamp, data.timezone);
  const title = register ? "Today's Attendance Sheet" : own ? 'My Daily Attendance Logs'
    : employee ? 'Attendance history' : 'Workforce Attendance Logs';

  return <div className="space-y-4">
    {!employee && hasPermission('attendance.mark_own') && <MyPunch onChange={refresh} />}
    {reviewZone && <CorrectionList branch={branch} employee={employee} own={own} zone={reviewZone}
      close={() => setReviewZone('')} onChange={refresh} />}
    {error ? <Card className="p-5"><div role="alert">{error} <Button size="xs" variant="outline" onClick={refresh}>Retry</Button></div></Card>
      : !data ? <Loader message="Loading attendance…" /> : <>
        {data.summary && <HourTotals summary={data.summary} today={data.today} />}
        {employee && data.current && canMark && <Card className="flex justify-between items-center p-4 gap-2">
          <div className="text-sm font-semibold">{dayLabel(data.current.date)} · {data.current.status}
            {data.current.in && !data.current.out && ' · Working since ' + time(data.current.in)}</div>
          <PunchButton row={data.current} busy={busy} punch={punch} />
        </Card>}
        <Card>
          <CardHeader className="justify-between flex-wrap">
            <div><CardTitle>{title}</CardTitle>
              <CardDescription>{dayLabel(data.today)} · {data.timezone} · Recorded hours</CardDescription>
            </div>
            {canSeeCorrections && <Button variant="outline" size="sm"
              onClick={() => setReviewZone(data.timezone)}>Corrections</Button>}
            <span className="text-xs font-bold text-zinc-700 bg-zinc-100 px-3 py-1 rounded-full whitespace-nowrap">
              {data.count} {register ? 'employees' : 'logs'}
            </span>
          </CardHeader>
          {!data.count ? <p className="p-8 text-sm text-center text-zinc-500">
            {register ? 'No active employees in this selection.' : 'No attendance records in this selection.'}
          </p> : <div className="overflow-x-auto">
            <table className="w-full text-left text-xs whitespace-nowrap">
              <thead className="bg-zinc-50 text-zinc-600 uppercase text-[11px]">
                <tr>{['Date', showStaff && 'Employee', register && !branch && 'Branch', 'Status', 'Punch in', 'Punch out',
                  'Hours', employee && 'Punch logs', canRequest && 'Correction', register && canMark && 'Action'].filter(Boolean).map(label =>
                  <th key={label} scope="col" className="py-3 px-4">{label}</th>)}</tr>
              </thead>
              <tbody className="divide-y divide-zinc-100">
                {data.results.map(row => <tr key={row.id} className="hover:bg-zinc-50 [&>td]:py-3 [&>td]:px-4">
                  <td>{dayLabel(row.date)}</td>
                  {showStaff && <td><div className="font-semibold">{register ? row.name : row.employee_name}</div>
                    <span className="text-zinc-500">{register ? row.code : row.employee_code}</span></td>}
                  {register && !branch && <td>{row.branch || 'Unassigned'}</td>}
                  <td>{row.status}</td>
                  <td>{time(register ? row.in : row.check_in)}</td>
                  <td>{time(register ? row.out : row.check_out)}</td>
                  <td className="tabular-nums font-semibold">{row.working_hours == null ? '—' : Number(row.working_hours).toFixed(2)}</td>
                  {employee && <td>{row.punches?.map(p => (eventLabels[p.punch_type] || p.punch_type) + ' ' + time(p.timestamp)).join(' · ') || '—'}</td>}
                  {canRequest && <td className="whitespace-normal">
                    {row.date <= data.today && <RequestCorrection row={row} zone={data.timezone} refresh={refresh} />}
                  </td>}
                  {register && canMark && <td><PunchButton row={row} busy={busy} punch={punch} /></td>}
                </tr>)}
              </tbody>
            </table>
          </div>}
          <Pagination currentPage={page} pageSize={pageSize} totalPages={Math.ceil(data.count / pageSize)}
            totalItems={data.count} onPageChange={setPage} />
        </Card>
      </>}
  </div>;
}
