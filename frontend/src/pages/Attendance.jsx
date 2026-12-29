import React, { useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { Building2, CalendarCheck2, History, Users } from 'lucide-react';
import { usePermissions } from '../hooks/usePermissions';
import { AttendancePanel } from '../components/AttendancePanel';
import { HelpButton } from '../components/ui/HelpButton';
import { Button } from '../components/ui/Button';

export const Attendance = () => {
  const { isSelfAttendanceOnly: own } = usePermissions();
  const [searchParams, setSearchParams] = useSearchParams();
  const [branches, setBranches] = useState([]);
  const [today, setToday] = useState(true);
  const branch = own ? '' : searchParams.get('branch') || '';
  const changeBranch = value => {
    const selected = branches.find(item => item.id === value);
    setSearchParams(selected ? { branch: value, branchName: selected.name } : {});
  };

  return <div className="space-y-5">
    <div className="flex flex-wrap items-center justify-between gap-4">
      <div>
        <h2 className="text-xl font-bold text-zinc-950 tracking-tight flex items-center gap-2">
          <CalendarCheck2 size={20} />{own ? 'My Work Hours' : 'Attendance Sheet'}
        </h2>
        <p className="text-xs text-zinc-500 mt-1">
          {own ? 'Review recorded hours for your workday, week and month.' : 'View the active roster or browse attendance history.'}
        </p>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <HelpButton title="Attendance Guide" whereAmI="Daily attendance and work hours"
          whatCanIDo="Record a punch from the current workday. Use Request change on a log to correct a punch. Open Corrections to check its status or review requests."
          whatHappensNext="Hours follow the company timezone and the date the shift started. Payroll can also include policy adjustments." />
        {!own && <>
          <label className="flex items-center gap-2 bg-white border border-zinc-200 rounded-lg px-3 py-2">
            <Building2 size={15} />
            <select aria-label="Filter attendance by branch" className="max-w-44 text-xs font-semibold"
              value={branch} onChange={event => changeBranch(event.target.value)}>
              <option value="">All accessible branches</option>
              {branch && !branches.some(item => item.id === branch) && <option value={branch}>Selected branch</option>}
              {branches.map(item => <option key={item.id} value={item.id}>{item.name} ({item.code})</option>)}
            </select>
          </label>
          <div className="flex items-center gap-1 rounded-lg bg-zinc-100 p-1">
            <Button size="xs" leftIcon={Users} aria-pressed={today} variant={today ? 'primary' : 'ghost'}
              onClick={() => setToday(true)}>Today’s Sheet</Button>
            <Button size="xs" leftIcon={History} aria-pressed={!today} variant={!today ? 'primary' : 'ghost'}
              onClick={() => setToday(false)}>All Logs</Button>
          </div>
        </>}
      </div>
    </div>
    <AttendancePanel own={own} register={!own && today} branch={branch} onBranches={setBranches} />
  </div>;
};

export default Attendance;
