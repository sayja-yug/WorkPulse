import React from 'react';
import { useRecordPage } from '../hooks/usePayrollPage';
import { useAuth } from '../context/AuthContext';
import { Pagination } from '../components/ui/Pagination';
import { MapPin, Navigation, Users, Clock } from 'lucide-react';
import { Loader } from '../components/ui/Loader';
import { Badge } from '../components/ui/Badge';
import { formatDate, formatTime } from '../utils/formatters';
import { HelpButton } from '../components/ui/HelpButton';

export const FieldManagement = () => {
  const { hasPermission } = useAuth();
  const canReadStaff = hasPermission('employee.view');
  const canReadLogs = hasPermission('attendance.view');
  const staff = useRecordPage('/employees/?is_field_employee=true', canReadStaff);
  const logs = useRecordPage('/attendance/field-logs/', canReadLogs);
  const { rows: fieldEmployees, loading } = staff;

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h2 className="text-xl font-bold text-zinc-950 tracking-tight flex items-center gap-2">
            <Navigation className="w-5 h-5 text-zinc-900" />
            <span>Field Work &amp; Site Tracking</span>
          </h2>
          <p className="text-xs text-zinc-500 mt-0.5">
            Review field staff attendance and recorded location checks
          </p>
        </div>

        <HelpButton
          title="Field Work Guide"
          whereAmI="Your mobile GPS and field visit tracking center."
          whatCanIDo="Review recorded attendance for staff marked as field employees."
          whatHappensNext="A location is marked within radius only when a location check was recorded for that check-in."
        />
      </div>

      {/* Summary KPIs */}
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
        <div className="bg-white  p-5 rounded-xl border border-zinc-200  shadow-xs">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-zinc-500  uppercase">Field Staff</span>
            <Users className="w-5 h-5 text-zinc-900 " />
          </div>
          <p className="text-2xl font-bold text-zinc-950  mt-2">{staff.count ?? '-'}</p>
          <p className="text-xs text-zinc-500  mt-1">Assigned field personnel</p>
        </div>
        <div className="bg-white  p-5 rounded-xl border border-zinc-200  shadow-xs">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-zinc-500  uppercase">Field attendance records</span>
            <MapPin className="w-5 h-5 text-zinc-900 " />
          </div>
          <p className="text-2xl font-bold text-zinc-950  mt-2">{logs.count ?? '-'}</p>
          <p className="text-xs text-zinc-500  mt-1">Records with a check-in</p>
        </div>
        <div className="bg-white  p-5 rounded-xl border border-zinc-200  shadow-xs">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-zinc-500  uppercase">GPS check-ins</span>
            <Clock className="w-5 h-5 text-zinc-900 " />
          </div>
          <p className="text-xl font-bold text-zinc-950  mt-2">{logs.gpsCount ?? '-'}</p>
          <p className="text-xs text-zinc-500  mt-1">Records with coordinates</p>
        </div>
      </div>

      {/* Field Employees Directory */}
      <div className="bg-white  rounded-xl border border-zinc-200  shadow-xs overflow-hidden">
        <div className="p-4 border-b border-zinc-200  bg-zinc-50/50 ">
          <h3 className="text-xs font-bold text-zinc-950  uppercase tracking-wider">Field Personnel</h3>
        </div>
        {!canReadStaff ? <p className="p-4">Employee directory access required.</p> :
          staff.error ? <p role="alert" className="p-4">Could not load field staff.</p> : loading ? (
          <Loader message="Loading field staff..." />
        ) : fieldEmployees.length === 0 ? (
          <div className="p-8 text-center text-xs text-zinc-500 ">
            No employees marked as field employees yet.
          </div>
        ) : (
          <table className="w-full text-left text-xs border-collapse">
            <thead>
              <tr className="bg-zinc-50  border-b border-zinc-200  text-zinc-500  font-semibold uppercase text-[11px]">
                <th className="py-3 px-4">Name</th>
                <th className="py-3 px-4">Code</th>
                <th className="py-3 px-4">Email</th>
                <th className="py-3 px-4">Branch</th>
                <th className="py-3 px-4">Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-zinc-200 ">
              {fieldEmployees.map((emp) => (
                <tr key={emp.id} className="hover:bg-zinc-50  transition-colors">
                  <td className="py-3 px-4 font-semibold text-zinc-900 ">
                    {emp.full_name || `${emp.first_name} ${emp.last_name}`}
                  </td>
                  <td className="py-3 px-4 font-mono text-zinc-600 ">{emp.employee_code}</td>
                  <td className="py-3 px-4 text-zinc-600 ">{emp.email}</td>
                  <td className="py-3 px-4 text-zinc-600 ">{emp.branch_name || '-'}</td>
                  <td className="py-3 px-4"><Badge variant="default">{emp.status}</Badge></td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {staff.pagination && <Pagination {...staff.pagination} />}
      </div>

      {/* Recent Location Logs */}
      <div className="bg-white  rounded-xl border border-zinc-200  shadow-xs overflow-hidden">
        <div className="p-4 border-b border-zinc-200  bg-zinc-50/50 ">
          <h3 className="text-xs font-bold text-zinc-950  uppercase tracking-wider">Recent Field &amp; Punch Logs</h3>
        </div>
        {!canReadLogs ? <p className="p-4">Attendance access required.</p> :
          logs.loading ? <Loader /> : logs.error ? <p role="alert" className="p-4">Could not load field logs.</p> :
          !logs.rows.length ? <p className="p-4">No field check-ins recorded.</p> :
        <div className="overflow-x-auto"><table className="w-full text-left text-xs border-collapse">
          <thead>
            <tr className="bg-zinc-50  border-b border-zinc-200  text-zinc-500  font-semibold uppercase text-[11px]">
              <th className="py-3 px-4">Date</th>
              <th className="py-3 px-4">Employee</th>
              <th className="py-3 px-4">Punch In</th>
              <th className="py-3 px-4">Punch Out</th>
              <th className="py-3 px-4">Source</th>
              <th className="py-3 px-4">Location check</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-zinc-200 ">
            {logs.rows.map((log) => (
              <tr key={log.id} className="hover:bg-zinc-50  transition-colors">
                <td className="py-3 px-4 font-semibold text-zinc-900 ">{formatDate(log.date)}</td>
                <td className="py-3 px-4 text-zinc-800 ">{log.employee_name || '-'}</td>
                <td className="py-3 px-4 font-mono text-zinc-600 ">{formatTime(log.check_in)}</td>
                <td className="py-3 px-4 font-mono text-zinc-600 ">{formatTime(log.check_out)}</td>
                <td className="py-3 px-4 font-mono text-[11px] text-zinc-700 ">{log.source || '-'}</td>
                <td className="py-3 px-4">{log.location_status}</td>
              </tr>
            ))}
          </tbody>
        </table></div>}
        {logs.pagination && <Pagination {...logs.pagination} />}
      </div>
    </div>
  );
};

