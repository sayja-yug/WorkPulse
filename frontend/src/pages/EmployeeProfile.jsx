import React, { useCallback, useEffect, useState } from 'react';
import { useParams, Link } from 'react-router-dom';
import api from '../api/client';
import { usePermissions } from '../hooks/usePermissions';
import { useNotification } from '../context/NotificationContext';
import { useRecordPage } from '../hooks/usePayrollPage';
import {
  ArrowLeft,
  Briefcase,
  CalendarCheck2,
  Clock,
  CalendarOff,
  Banknote,
  HandCoins,
  FileText,
  History,
  Pencil,
  UserMinus,
  LayoutDashboard,
} from 'lucide-react';
import { OnboardingProgress } from '../components/employees/OnboardingProgress';
import { Modal } from '../components/ui/Modal';
import { Loader } from '../components/ui/Loader';
import { Badge } from '../components/ui/Badge';
import { Button } from '../components/ui/Button';
import { Pagination } from '../components/ui/Pagination';
import { formatDate, formatINR, getAgeInfo } from '../utils/formatters';
import { AttendancePanel } from '../components/AttendancePanel';

const profileFields = [
  ['first_name', 'First name', 'text'], ['last_name', 'Last name', 'text'], ['email', 'Email', 'email'],
  ['phone', 'Phone', 'tel'], ['joining_date', 'Joining date', 'date'], ['date_of_birth', 'Date of birth', 'date'],
  ['gender', 'Gender', 'select'], ['city', 'City', 'text'], ['address', 'Address', 'text'],
  ['salary_type', 'Salary type', 'select'], ['base_salary', 'Base salary', 'number'],
];

const choices = {
  gender: [['PREFER_NOT_TO_SAY', 'Prefer not to say'], ['FEMALE', 'Female'], ['MALE', 'Male'], ['OTHER', 'Other']],
  salary_type: [['MONTHLY', 'Monthly'], ['WEEKLY', 'Weekly'], ['DAILY', 'Daily'], ['HOURLY', 'Hourly']],
};

function InformationCard({ title, rows }) {
  return (
    <section className="bg-white rounded-2xl border border-zinc-200 p-5 sm:p-6">
      <h3 className="text-base font-semibold text-zinc-950 mb-4">{title}</h3>
      <dl className="grid grid-cols-1 min-[400px]:grid-cols-2 lg:grid-cols-3 gap-x-6 gap-y-4">
        {rows.map(([label, value]) => (
          <div key={label} className="min-w-0">
            <dt className="text-xs font-medium text-zinc-500">{label}</dt>
            <dd className="mt-1 text-sm font-medium text-zinc-900 break-words">{value || '—'}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

function TabError({ forbidden, label, onRetry }) {
  return (
    <div role="alert" className="rounded-lg border border-red-200 bg-red-50 p-4 text-xs text-red-800 flex flex-wrap items-center justify-between gap-2">
      <span>{forbidden ? `You do not have permission to view ${label}.` : `Could not load ${label}. Please try again.`}</span>
      {!forbidden && (
        <Button variant="outline" size="xs" onClick={onRetry}>Retry</Button>
      )}
    </div>
  );
}

function PagedList({ page, label, emptyText, renderItem }) {
  if (page.loading) return <Loader message={`Loading ${label}...`} />;
  if (page.error) return <TabError forbidden={page.forbidden} label={label} onRetry={page.refresh} />;
  if (!page.rows.length) return <p className="text-xs text-zinc-500">{emptyText}</p>;
  return (
    <div className="space-y-3">
      <div className="space-y-2 text-xs">{page.rows.map(renderItem)}</div>
      {page.pagination && <Pagination {...page.pagination} />}
    </div>
  );
}

function EmployeeProfileContent({ id }) {
  const { hasPermission } = usePermissions();
  const canEdit = hasPermission('employee.update');
  const canChangeStatus = hasPermission('employee.deactivate');
  const { toast, confirm } = useNotification();

  const [activeTab, setActiveTab] = useState('overview');
  const [employee, setEmployee] = useState(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState(null);
  const [reloadKey, setReloadKey] = useState(0);

  const [earnings, setEarnings] = useState(null);
  const [earningsLoading, setEarningsLoading] = useState(false);
  const [earningsError, setEarningsError] = useState(false);
  const [earningsReload, setEarningsReload] = useState(0);

  const [editing, setEditing] = useState(false);
  const [editForm, setEditForm] = useState(/** @type {Record<string, string | number>} */ ({}));
  const [saving, setSaving] = useState(false);

  const encodedId = encodeURIComponent(id || '');
  const fetchEmployee = useCallback(() => setReloadKey(n => n + 1), []);

  useEffect(() => {
    if (!id) return;
    const controller = new AbortController();
    setLoading(true);
    setEmployee(null);
    setLoadError(null);
    api.get(`/employees/${encodedId}/`, { signal: controller.signal })
      .then((res) => {
        if (controller.signal.aborted) return;
        setEmployee(res.data?.data || res.data);
      })
      .catch((err) => {
        if (controller.signal.aborted) return;
        setEmployee(null);
        setLoadError(err.response?.status === 404 ? 'not_found' : err.response?.status === 403 ? 'forbidden' : 'error');
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [id, encodedId, reloadKey]);

  const ready = Boolean(id && employee);
  const shiftsPage = useRecordPage(`/shifts/assignments/?employee=${encodedId}`, ready && activeTab === 'shifts');
  const leavePage = useRecordPage(`/leaves/requests/?employee=${encodedId}`, ready && activeTab === 'leave');
  const payslipsPage = useRecordPage(`/payroll/payslips/?employee=${encodedId}`, ready && activeTab === 'salary');
  const advancesPage = useRecordPage(`/advances/?employee=${encodedId}`, ready && activeTab === 'advances');
  const historyPage = useRecordPage(`/employees/${encodedId}/history/`, ready && activeTab === 'history');

  useEffect(() => {
    if (!ready || activeTab !== 'salary' || employee?.salary_type !== 'HOURLY') {
      setEarnings(null);
      setEarningsError(false);
      setEarningsLoading(false);
      return;
    }
    const controller = new AbortController();
    setEarnings(null);
    setEarningsError(false);
    setEarningsLoading(true);
    api.get('/payroll/payslips/hourly-earnings/', { params: { employee: id }, signal: controller.signal })
      .then((res) => {
        if (controller.signal.aborted) return;
        setEarnings(res.data?.data ?? res.data);
      })
      .catch(() => {
        if (controller.signal.aborted) return;
        setEarnings(null);
        setEarningsError(true);
      })
      .finally(() => {
        if (!controller.signal.aborted) setEarningsLoading(false);
      });
    return () => controller.abort();
  }, [ready, activeTab, id, employee?.salary_type, employee?.base_salary, earningsReload]);

  const handleToggleStatus = async () => {
    const isActivating = ['INACTIVE', 'TERMINATED', 'ABSCONDING'].includes(employee.status);
    const endpoint = isActivating ? 'activate' : 'deactivate';
    const empName = employee.full_name || employee.first_name;
    const confirmed = await confirm({
      title: `${isActivating ? 'Activate' : 'Deactivate'} Employee`,
      message: `Are you sure you want to ${isActivating ? 'activate' : 'deactivate'} ${empName}?`,
      confirmText: isActivating ? 'Activate' : 'Deactivate',
      type: isActivating ? 'primary' : 'warning',
    });
    if (!confirmed) return;

    try {
      await api.post(`/employees/${encodedId}/${endpoint}/`);
      toast.success(`${empName} has been ${isActivating ? 'activated' : 'deactivated'}.`);
      fetchEmployee();
    } catch (err) {
      toast.error(err.response?.data?.error?.message || 'Status update failed');
    }
  };

  const handleSaveEdit = async (e) => {
    e.preventDefault();
    if (editForm.date_of_birth) {
      const ageInfo = getAgeInfo(editForm.date_of_birth);
      if (ageInfo.isUnderage) {
        toast.error(
          ageInfo.isFuture
            ? 'Date of birth cannot be in the future.'
            : `Cannot update employee: Candidate is ${ageInfo.age ?? 'under'} years old. Minimum legal working age is 18 under labor laws.`
        );
        return;
      }
    }
    try {
      setSaving(true);
      const payload = Object.fromEntries(Object.entries(editForm).filter(
        ([key, value]) => value !== (employee[key] ?? '')
      ));
      if (payload.date_of_birth === '') payload.date_of_birth = null;
      await api.patch(`/employees/${encodedId}/`, payload);
      setEditing(false);
      fetchEmployee();
      toast.success('Employee updated.');
    } catch (err) {
      toast.error(err.response?.data?.error?.message || 'Failed to update employee');
    } finally {
      setSaving(false);
    }
  };

  const openEditor = () => {
    setEditForm(Object.fromEntries(profileFields.map(([field]) => [field, employee[field] ?? ''])));
    setEditing(true);
  };

  if (loading) return <Loader message="Loading Employee Profile..." />;
  if (!employee) {
    return (
      <div className="p-8 text-center space-y-3">
        <p role="alert" className="text-sm text-zinc-700">
          {loadError === 'not_found'
            ? 'Employee not found.'
            : loadError === 'forbidden'
            ? 'You do not have permission to view this employee.'
            : 'Could not load employee profile.'}
        </p>
        <div className="flex items-center justify-center gap-3">
          {loadError === 'error' && (
            <Button variant="outline" size="xs" onClick={fetchEmployee}>Retry</Button>
          )}
          <Link to="/employees" className="text-xs text-zinc-900 hover:underline font-semibold inline-block">
            &larr; Back to Employee List
          </Link>
        </div>
      </div>
    );
  }

  const tabs = [
    { id: 'overview', label: 'Overview', icon: LayoutDashboard },
    { id: 'employment', label: 'Employment Details', icon: Briefcase },
    ...(hasPermission('attendance.view') ? [{ id: 'attendance', label: 'Attendance', icon: CalendarCheck2 }] : []),
    ...(hasPermission('shift.view') ? [{ id: 'shifts', label: 'Shifts', icon: Clock }] : []),
    ...(hasPermission('leave.view') ? [{ id: 'leave', label: 'Leave', icon: CalendarOff }] : []),
    ...(hasPermission('payroll.view') ? [{ id: 'salary', label: 'Salary', icon: Banknote }] : []),
    ...(hasPermission('advance.view') ? [{ id: 'advances', label: 'Advances', icon: HandCoins }] : []),
    { id: 'documents', label: 'Documents', icon: FileText },
    { id: 'history', label: 'Activity History', icon: History },
  ];

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <Link to="/employees" className="inline-flex items-center gap-1.5 text-xs font-semibold text-zinc-600 hover:text-black transition-colors">
          <ArrowLeft className="w-4 h-4" />
          <span>Back to Employees</span>
        </Link>
      </div>

      {/* Profile Header */}
      <div className="bg-white rounded-2xl border border-zinc-200 p-6 shadow-xs flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div className="flex items-center gap-4">
          <div className="w-14 h-14 rounded-2xl bg-zinc-950 text-white flex items-center justify-center font-bold text-xl uppercase shadow-xs">
            {employee.first_name?.[0]}
            {employee.last_name?.[0] || ''}
          </div>
          <div>
            <div className="flex flex-wrap items-center gap-2.5">
              <h2 className="text-xl font-bold text-zinc-950">
                {employee.full_name || `${employee.first_name} ${employee.last_name}`}
              </h2>
              <Badge variant={employee.status === 'ACTIVE' ? 'success' : 'neutral'}>
                {employee.deactivated_on ? 'Deactivated' : employee.status.replaceAll('_', ' ')}
              </Badge>
            </div>
            <p className="text-xs text-zinc-500 mt-0.5">
              <span className="font-mono font-semibold text-zinc-900">{employee.employee_code}</span> &bull;{' '}
              {[employee.designation_name, employee.department_name, employee.branch_name].filter(Boolean).join(' · ') || 'Employee'}
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          {canEdit && (
            <button type="button" onClick={openEditor} className="inline-flex items-center gap-2 px-4 py-2 bg-zinc-950 text-white rounded-lg text-sm font-semibold">
              <Pencil className="w-4 h-4" /> Edit
            </button>
          )}
          {canChangeStatus && (
            <button type="button" onClick={handleToggleStatus} className="inline-flex items-center gap-2 px-4 py-2 bg-white border border-zinc-200 rounded-lg text-sm font-semibold">
              <UserMinus className="w-4 h-4" /> {['INACTIVE', 'TERMINATED', 'ABSCONDING'].includes(employee.status) ? 'Activate' : 'Deactivate'}
            </button>
          )}
        </div>
      </div>

      <div className="flex items-center gap-1.5 border-b border-zinc-200 pb-2 overflow-x-auto">
        {tabs.map((t) => (
          <button
            key={t.id}
            onClick={() => setActiveTab(t.id)}
            className={`flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold transition-all cursor-pointer ${
              activeTab === t.id ? 'bg-zinc-950 text-white font-bold shadow-xs' : 'text-zinc-600 hover:bg-zinc-100'
            }`}
          >
            <t.icon className="w-3.5 h-3.5" />
            <span>{t.label}</span>
          </button>
        ))}
      </div>

      <div className={activeTab === 'overview' ? '' : 'bg-white rounded-xl border border-slate-200 shadow-sm p-4 sm:p-6 overflow-x-auto'}>
        {activeTab === 'overview' ? (
          <div className="space-y-4">
            <InformationCard title="Basic Information" rows={[
              ['Employee code', employee.employee_code], ['Email', employee.email], ['Phone', employee.phone],
              ['Joining Date', formatDate(employee.joining_date)], ['Time with the company', employee.tenure],
              ['Employment type', employee.employment_type?.replaceAll('_', ' ')],
              ['Branch', employee.branch_name], ['Department', employee.department_name], ['Designation', employee.designation_name],
            ]} />
            <InformationCard title="Personal Details" rows={[
              ['First name', employee.first_name], ['Last name', employee.last_name],
              ['Gender', choices.gender.find(([code]) => code === employee.gender)?.[1]],
              ['Date of birth', employee.date_of_birth && formatDate(employee.date_of_birth)],
              ['Age', employee.age != null && `${employee.age} years`],
              ['City', employee.city], ['Address', employee.address],
            ]} />
            <OnboardingProgress steps={employee.onboarding_progress} />
          </div>
        ) : activeTab === 'employment' ? (
          <div className="grid grid-cols-2 sm:grid-cols-3 gap-4 text-xs">
            <div><p className="text-slate-400 font-bold text-[10px] uppercase">Employee Code</p><p className="font-mono font-semibold mt-1">{employee.employee_code}</p></div>
            <div><p className="text-slate-400 font-bold text-[10px] uppercase">Branch</p><p className="font-semibold mt-1">{employee.branch_name || '-'}</p></div>
            <div><p className="text-slate-400 font-bold text-[10px] uppercase">Department</p><p className="font-semibold mt-1">{employee.department_name || '-'}</p></div>
            <div><p className="text-slate-400 font-bold text-[10px] uppercase">Designation</p><p className="font-semibold mt-1">{employee.designation_name || '-'}</p></div>
            <div>
              <p className="text-slate-400 font-bold text-[10px] uppercase">Salary Type &amp; Rate</p>
              <div className="font-semibold mt-1 flex items-center gap-2 flex-wrap">
                <Badge variant="neutral">{employee.salary_type || 'MONTHLY'}</Badge>
                {employee.base_salary ? (
                  <span className="text-xs font-mono font-bold text-zinc-900">
                    {formatINR(employee.base_salary)}
                    {employee.salary_type === 'HOURLY'
                      ? ' / hr'
                      : employee.salary_type === 'DAILY'
                      ? ' / day'
                      : employee.salary_type === 'WEEKLY'
                      ? ' / wk'
                      : ' / mo'}
                  </span>
                ) : null}
              </div>
            </div>
            <div><p className="text-slate-400 font-bold text-[10px] uppercase">Field Staff</p><p className="font-semibold mt-1">{employee.is_field_employee ? 'Yes' : 'No'}</p></div>
          </div>
        ) : activeTab === 'attendance' ? (
          <AttendancePanel employee={id} />
        ) : activeTab === 'shifts' ? (
          <PagedList
            page={shiftsPage}
            label="shift assignments"
            emptyText="No shift assignments recorded."
            renderItem={(s) => (
              <div key={s.id} className="p-3 bg-zinc-50 rounded-lg flex justify-between border border-zinc-200">
                <span className="font-semibold text-zinc-900">{s.shift_name || 'Assigned Shift'}</span>
                <span className="text-zinc-500">Effective: {formatDate(s.effective_from)}</span>
              </div>
            )}
          />
        ) : activeTab === 'leave' ? (
          <PagedList
            page={leavePage}
            label="leave requests"
            emptyText="No leave requests found."
            renderItem={(l) => (
              <div key={l.id} className="p-3 bg-zinc-50 rounded-lg flex justify-between border border-zinc-200">
                <span><strong className="text-zinc-900">{l.leave_type_name || 'Leave'}</strong> ({formatDate(l.start_date)} - {formatDate(l.end_date)})</span>
                <Badge variant={l.status === 'APPROVED' ? 'default' : 'neutral'}>{l.status}</Badge>
              </div>
            )}
          />
        ) : activeTab === 'salary' ? (
          <div className="space-y-4">
            {employee.salary_type === 'HOURLY' && (
              <section className="space-y-2 text-sm">
                <h3 className="font-semibold">Estimated monthly earnings</h3>
                {earningsLoading ? <Loader message="Loading earnings..." />
                  : earningsError ? <TabError forbidden={false} label="estimated earnings" onRetry={() => setEarningsReload(n => n + 1)} />
                  : !earnings ? null
                  : earnings.missing_rate ? <p>Set the employee’s hourly rate to calculate earnings.</p>
                  : !earnings.months?.length ? <p>No attendance recorded yet.</p>
                  : <>
                    <p className="text-xs text-zinc-500">Based on the current rate of {formatINR(earnings.rate)}/hr, before deductions.</p>
                    {earnings.months.map(m => (
                      <div key={m.month} className="rounded-lg border border-zinc-200 p-3">
                        <div className="flex justify-between font-semibold"><span>{m.month}</span><span>{formatINR(m.gross)}</span></div>
                        <p>{m.regular} regular hrs · {formatINR(m.basic)}</p>
                        {m.overtime > 0 && <p>{m.overtime} overtime hrs · {formatINR(m.overtime_pay)}</p>}
                        {m.assumed > 0 && <p className="text-xs text-amber-700">Standard hours assumed for {m.assumed} manual entries.</p>}
                        {m.incomplete > 0 && <p className="text-xs text-amber-700">Excluded {m.incomplete} entries with missing or invalid times.</p>}
                      </div>
                    ))}
                  </>}
              </section>
            )}
            <div className="space-y-2">
              <h3 className="text-sm font-semibold">Issued payslips</h3>
              <PagedList
                page={payslipsPage}
                label="payslips"
                emptyText="No payslips generated yet."
                renderItem={(p) => (
                  <div key={p.id} className="p-3 bg-zinc-50 rounded-lg flex justify-between border border-zinc-200">
                    <span className="font-semibold text-zinc-900">{p.period_display || p.payslip_number}</span>
                    <span className="font-bold text-zinc-900">{formatINR(p.net_salary || 0)}</span>
                  </div>
                )}
              />
            </div>
          </div>
        ) : activeTab === 'advances' ? (
          <PagedList
            page={advancesPage}
            label="advances"
            emptyText="No salary advances or loans."
            renderItem={(adv) => (
              <div key={adv.id} className="p-3 bg-zinc-50 rounded-lg flex justify-between border border-zinc-200">
                <span className="text-zinc-900">{adv.reason || 'Advance'} — {formatINR(adv.amount)}</span>
                <Badge variant="neutral">{adv.status}</Badge>
              </div>
            )}
          />
        ) : activeTab === 'documents' ? (
          <div className="grid grid-cols-2 gap-4 text-xs">
            <div className="p-3 bg-zinc-50 rounded-lg border border-zinc-200"><p className="text-[10px] font-bold text-zinc-400 uppercase">PAN Number</p><p className="font-mono font-semibold mt-1 text-zinc-900">{employee.pan_number || 'Not provided'}</p></div>
            <div className="p-3 bg-zinc-50 rounded-lg border border-zinc-200"><p className="text-[10px] font-bold text-zinc-400 uppercase">Aadhaar Number</p><p className="font-mono font-semibold mt-1 text-zinc-900">{employee.aadhaar_number || 'Not provided'}</p></div>
          </div>
        ) : activeTab === 'history' ? (
          <PagedList
            page={historyPage}
            label="employment history"
            emptyText="No employment history entries."
            renderItem={(h) => (
              <div key={h.id} className="p-3 bg-zinc-50 rounded-lg flex justify-between border border-zinc-200">
                <div><p className="font-bold text-zinc-900">{h.change_type}</p><p className="text-zinc-500">{h.notes}</p></div>
                <span className="text-zinc-400">{formatDate(h.effective_date)}</span>
              </div>
            )}
          />
        ) : null}
      </div>

      {canEdit && (
        <Modal isOpen={editing} onClose={() => setEditing(false)} title="Edit employee">
          <form onSubmit={handleSaveEdit} className="space-y-5">
            <div className="grid gap-3 sm:grid-cols-2">
              {profileFields.map(([name, label, type]) => (
                <label key={name} className="text-xs font-medium text-zinc-700">
                  {label}
                  {type === 'select' ? (
                    <select value={editForm[name] ?? ''} onChange={(e) => setEditForm({ ...editForm, [name]: e.target.value })}
                      className="mt-1 block w-full bg-white rounded-lg px-3 py-2 border border-zinc-200">
                      {choices[name].map(([value, text]) => <option key={value} value={value}>{text}</option>)}
                    </select>
                  ) : (
                    <input type={type} required={name === 'first_name' || name === 'joining_date'}
                      min={type === 'number' ? '0' : undefined} step={type === 'number' ? '0.01' : undefined}
                      value={editForm[name] ?? ''} onChange={(e) => setEditForm({ ...editForm, [name]: e.target.value })}
                      className="mt-1 block w-full bg-white rounded-lg px-3 py-2 border border-zinc-200" />
                  )}
                </label>
              ))}
            </div>
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setEditing(false)} className="px-4 py-2 border border-zinc-200 rounded-lg text-sm">Cancel</button>
              <button disabled={saving} className="px-4 py-2 bg-zinc-950 text-white rounded-lg text-sm font-semibold">Save Changes</button>
            </div>
          </form>
        </Modal>
      )}
    </div>
  );
}

export const EmployeeProfile = () => {
  const { id } = useParams();
  return <EmployeeProfileContent key={id} id={id} />;
};
