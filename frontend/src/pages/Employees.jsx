import { Settings } from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import { OnboardingProgress } from '../components/employees/OnboardingProgress';
import { ShiftSelect } from '../components/employees/ShiftSelect';
import React, { useState, useEffect, useRef } from 'react';
import { useSearchParams, useNavigate, Link } from 'react-router-dom';
import api from '../api/client';
import { usePermissions } from '../hooks/usePermissions';
import { useNotification } from '../context/NotificationContext';
import {
  Users,
  Search,
  Plus,
  Mail,
  Phone,
  Upload,
  Download,
  ChevronLeft,
  ChevronRight,
  MoreHorizontal,
  User,
  UserPlus,
  Calendar,
  CreditCard,
  FileText,
  Send,
  Sparkles,
  Edit2,
  CheckCircle2,
  XCircle,
  FileSpreadsheet,
  Copy,
  ExternalLink,
  Filter,
  RotateCcw,
  Building2,
  Briefcase,
  MapPin,
  Check,
  AlertTriangle,
} from 'lucide-react';
import { Modal } from '../components/ui/Modal';
import { Badge } from '../components/ui/Badge';
import { Loader } from '../components/ui/Loader';
import { formatDate, calculateAge, getAgeInfo } from '../utils/formatters';
import { calculateEmployeeInactivity } from '../utils/employeeInactivity';
import { HelpButton } from '../components/ui/HelpButton';
import { Button } from '../components/ui/Button';

const INITIAL_FORM = () => ({
  employee_code: undefined,
  first_name: '',
  last_name: '',
  gender: 'PREFER_NOT_TO_SAY',
  date_of_birth: '',
  email: '',
  phone: '',
  address: '',
  city: '',
  employment_type: 'FULL_TIME',
  salary_type: 'MONTHLY',
  joining_date: new Date().toISOString().split('T')[0],
  branch: '',
  department: '',
  designation: '',
  base_salary: '',
  shift_id: '',
  pan_number: '',
  aadhaar_number: '',
  bank_name: '',
  bank_account_number: '',
  bank_ifsc_code: '',
});

export const Employees = () => {
  const { canCreateEmployee, hasPermission, isBranchManagerStrict } = usePermissions();
  const canEdit = hasPermission('employee.update');
  const canChangeStatus = hasPermission('employee.deactivate');
  const { toast, confirm } = useNotification();
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();

  const { business } = useAuth();
  const [openSettings, setOpenSettings] = useState(false);
  const [columns, setColumns] = useState([]);
  const [selected, setSelected] = useState([]);
  const [prefix, setPrefix] = useState('');
  const toggle = (list, id) => list.includes(id) ? list.filter(v => v !== id) : [...list, id];
  const savePrefix = async () => {
    try {
      await api.patch('/businesses/' + business.id + '/employee-prefix/', { prefix });
      toast.success('Saved prefix for new employee IDs.');
    } catch { toast.error('Could not save the prefix.'); }
  };
  const [employees, setEmployees] = useState([]);
  const [totalCount, setTotalCount] = useState(0);
  const [page, setPage] = useState(1);
  const [hasNext, setHasNext] = useState(false);
  const [hasPrev, setHasPrev] = useState(false);

  const [branches, setBranches] = useState([]);
  const [departments, setDepartments] = useState([]);
  const [designations, setDesignations] = useState([]);
  const [shifts, setShifts] = useState([]);
  const [loading, setLoading] = useState(true);

  // Filters (Image 2)
  const [search, setSearch] = useState(searchParams.get('search') || '');
  const [branchFilter, setBranchFilter] = useState(searchParams.get('branch') || '');
  const [deptFilter, setDeptFilter] = useState('');
  const [desigFilter, setDesigFilter] = useState('');
  const [statusFilter, setStatusFilter] = useState(searchParams.get('status') || '');
  const [managerOnlyFilter, setManagerOnlyFilter] = useState(false);
  const employeeRequest = useRef(null);
  const previousSearch = useRef(search);

  // Modals & Popups
  const [showModal, setShowModal] = useState(searchParams.get('action') === 'add');
  const [showImportModal, setShowImportModal] = useState(false);
  const [contactModalEmp, setContactModalEmp] = useState(null);
  const [editModalEmp, setEditModalEmp] = useState(null);
  const [activeMenuId, setActiveMenuId] = useState(null);
  const [copiedItem, setCopiedItem] = useState('');

  // Form Submissions
  const [submitting, setSubmitting] = useState(false);
  const [formData, setFormData] = useState(INITIAL_FORM);
  const [editFormData, setEditFormData] = useState(
    /** @type {Partial<ReturnType<typeof INITIAL_FORM> & {status: string}>} */ ({})
  );
  const [importing, setImporting] = useState(false);
  const [importFile, setImportFile] = useState(null);
  const [importResult, setImportResult] = useState(null);
  const [exporting, setExporting] = useState(false);

  const menuRef = useRef(null);

  // Close "More" dropdown when clicking outside
  useEffect(() => {
    const handleClickOutside = (e) => {
      if (menuRef.current && !menuRef.current.contains(e.target)) {
        setActiveMenuId(null);
      }
    };
    document.addEventListener('mousedown', handleClickOutside);
    return () => document.removeEventListener('mousedown', handleClickOutside);
  }, []);

  useEffect(() => {
    setSearch(searchParams.get('search') || '');
    setBranchFilter(searchParams.get('branch') || '');
    setStatusFilter(searchParams.get('status') || '');
    setPage(1);
  }, [searchParams]);

  const fetchEmployees = async () => {
    employeeRequest.current?.abort();
    const controller = new AbortController();
    employeeRequest.current = controller;
    try {
      setLoading(true);
      const res = await api.get('/employees/', {
        signal: controller.signal,
        params: {
          page,
          search: search || undefined,
          branch: branchFilter || undefined,
          department: deptFilter || undefined,
          designation: desigFilter || undefined,
          status: statusFilter || undefined,
        },
      });
      if (controller.signal.aborted) return;
      const list = res.data?.results || res.data?.data || res.data || [];
      setEmployees(Array.isArray(list) ? list : []);
      setTotalCount(res.data?.count ?? (Array.isArray(list) ? list.length : 0));
      setHasNext(!!res.data?.next);
      setHasPrev(!!res.data?.previous);
    } catch (err) {
      if (!controller.signal.aborted) console.error('Failed to load employees', err);
    } finally {
      if (!controller.signal.aborted) setLoading(false);
    }
  };

  useEffect(() => {
    const typing = previousSearch.current !== search && search.length > 0;
    previousSearch.current = search;
    const timer = setTimeout(fetchEmployees, typing ? 250 : 0);
    return () => {
      clearTimeout(timer);
      employeeRequest.current?.abort();
    };
  }, [page, search, branchFilter, deptFilter, desigFilter, statusFilter]);

  useEffect(() => {
    Promise.allSettled([
      api.lookup('/branches/'),
      api.lookup('/branches/departments/'),
      api.lookup('/branches/designations/'),
      api.lookup('/shifts/'),
    ]).then(([bRes, dRes, gRes, sRes]) => {
      if (bRes.status === 'fulfilled') {
        const brList = bRes.value.data?.results || bRes.value.data?.data || [];
        setBranches(brList);
        if (brList.length === 1) {
          setFormData((prev) => ({ ...prev, branch: brList[0].id }));
        }
      }
      if (dRes.status === 'fulfilled') setDepartments(dRes.value.data?.results || dRes.value.data?.data || []);
      if (gRes.status === 'fulfilled') setDesignations(gRes.value.data?.results || gRes.value.data?.data || []);
      if (sRes.status === 'fulfilled') setShifts(sRes.value.data?.results || sRes.value.data?.data || []);
    });
  }, []);

  const getInactivity = (emp) => calculateEmployeeInactivity(emp);

  const displayedEmployees = employees.filter(emp => !managerOnlyFilter || emp.is_branch_manager);
  useEffect(() => { setSelected([]); }, [employees, managerOnlyFilter]);
  const chosen = displayedEmployees.filter(e => selected.includes(e.id));

  const inactiveEmployees = employees.filter(
    (emp) => getInactivity(emp).isInactive && emp.status !== 'TERMINATED' && emp.status !== 'RESIGNED'
  );

  const resetFilters = () => {
    setSearch('');
    setBranchFilter('');
    setDeptFilter('');
    setDesigFilter('');
    setStatusFilter('');
    setManagerOnlyFilter(false);
    setPage(1);
    navigate('/employees', { replace: true });
  };

  const hasActiveFilters = Boolean(search || branchFilter || deptFilter || desigFilter || statusFilter || managerOnlyFilter);

  // Copy helper
  const copyToClipboard = (text, label) => {
    navigator.clipboard.writeText(text);
    setCopiedItem(label);
    setTimeout(() => setCopiedItem(''), 2000);
  };

  // Status toggle (Activate / Deactivate)
  const handleToggleStatus = async (emp) => {
    if (!canChangeStatus) return;
    const isActivating = ['INACTIVE', 'TERMINATED', 'ABSCONDING'].includes(emp.status);
    const action = isActivating ? 'activate' : 'deactivate';
    const confirmed = await confirm({
      title: `${isActivating ? 'Activate' : 'Deactivate'} Employee`,
      message: `Are you sure you want to ${isActivating ? 'activate' : 'deactivate'} ${emp.first_name} ${emp.last_name} (${emp.employee_code})?`,
      confirmText: isActivating ? 'Activate Employee' : 'Deactivate Employee',
      type: isActivating ? 'primary' : 'warning',
    });
    if (!confirmed) return;

    try {
      await api.post(`/employees/${emp.id}/${action}/`);
      toast.success(`${emp.first_name} ${emp.last_name} has been ${isActivating ? 'activated' : 'deactivated'}.`);
      fetchEmployees();
    } catch (err) {
      toast.error(err.response?.data?.error?.message || `Failed to ${action} employee.`);
    }
  };

  // Add Employee Submission
  const submitEmployee = async (mode) => {
    if (!formData.first_name.trim() || !formData.email.trim()) {
      toast.warning('First Name and Email are required.');
      return;
    }
    if (formData.date_of_birth) {
      const ageInfo = getAgeInfo(formData.date_of_birth);
      if (ageInfo.isUnderage) {
        toast.error(
          ageInfo.isFuture
            ? 'Date of birth cannot be in the future.'
            : `Cannot onboard employee: Candidate is ${ageInfo.age ?? 'under'} years old. Employing workers under 18 years of age is illegal under child labor prevention laws.`
        );
        return;
      }
    }
    try {
      setSubmitting(true);
      const payload = {
        ...formData,
        status: mode === 'draft' ? 'INACTIVE' : 'ACTIVE',
      };
      if (!payload.branch) delete payload.branch;
      if (!payload.department) delete payload.department;
      if (!payload.designation) delete payload.designation;
      if (!payload.date_of_birth) delete payload.date_of_birth;
      if (!payload.base_salary) delete payload.base_salary;
      if (!payload.shift_id) delete payload.shift_id;
      if (!hasPermission('employee.view_bank')) {
        delete payload.bank_name;
        delete payload.bank_account_number;
        delete payload.bank_ifsc_code;
      }

      const res = await api.post('/employees/', payload);
      const created = res.data?.data || res.data;

      if (mode === 'another') {
        setFormData(INITIAL_FORM());
        fetchEmployees();
        toast.success('Employee onboarded! Ready to add another.');
      } else if (mode === 'draft') {
        setShowModal(false);
        setFormData(INITIAL_FORM());
        fetchEmployees();
        toast.info('Employee saved as draft (Inactive).');
      } else {
        setShowModal(false);
        setFormData(INITIAL_FORM());
        toast.success(`Employee ${formData.first_name} onboarded successfully!`);
        if (created?.id) {
          navigate(`/employees/${created.id}`);
        } else {
          fetchEmployees();
        }
      }
    } catch (err) {
      const errData = err.response?.data;
      const msg =
        errData?.error?.message ||
        errData?.detail ||
        (typeof errData === 'object'
          ? Object.entries(errData)
              .map(([k, v]) => `${k}: ${Array.isArray(v) ? v[0] : v}`)
              .join('\n')
          : null) ||
        'Failed to save employee';
      toast.error(msg);
    } finally {
      setSubmitting(false);
    }
  };

  // Quick Edit Modal
  const openEditModal = (emp) => {
    setEditModalEmp(emp);
    setEditFormData({
      employee_code: emp.employee_code,
      first_name: emp.first_name || '',
      last_name: emp.last_name || '',
      email: emp.email || '',
      phone: emp.phone || '',
      branch: emp.branch || '',
      department: emp.department || '',
      designation: emp.designation || '',
      status: emp.status || 'ACTIVE',
      joining_date: emp.joining_date || '',
      date_of_birth: emp.date_of_birth || '',
      salary_type: emp.salary_type || 'MONTHLY',
      base_salary: emp.base_salary ?? '',
    });
    setActiveMenuId(null);
  };

  const handleUpdateEmployee = async (e) => {
    e.preventDefault();
    if (!editModalEmp) return;
    if (editFormData.date_of_birth) {
      const ageInfo = getAgeInfo(editFormData.date_of_birth);
      if (ageInfo.isUnderage) {
        toast.error(
          ageInfo.isFuture
            ? 'Date of birth cannot be in the future.'
            : `Cannot update employee: Candidate is ${ageInfo.age ?? 'under'} years old. Minimum legal working age is 18.`
        );
        return;
      }
    }
    try {
      setSubmitting(true);
      const payload = { ...editFormData };
      if (!canChangeStatus || payload.status === editModalEmp.status) delete payload.status;
      for (const field of ['branch', 'department', 'designation', 'date_of_birth']) {
        if (!payload[field]) payload[field] = null;
      }
      if (payload.base_salary === '' || payload.base_salary === null) delete payload.base_salary;

      await api.patch(`/employees/${editModalEmp.id}/`, payload);
      setEditModalEmp(null);
      fetchEmployees();
      toast.success('Employee updated successfully!');
    } catch (err) {
      toast.error(err.response?.data?.error?.message || 'Failed to update employee');
    } finally {
      setSubmitting(false);
    }
  };

  // Export Excel (.xlsx) from backend respecting active filters
  const handleExportExcel = async () => {
    try {
      setExporting(true);
      const res = await api.get('/employees/export-excel/', {
        params: {
          search: search || undefined,
          branch: branchFilter || undefined,
          department: deptFilter || undefined,
          designation: desigFilter || undefined,
          status: statusFilter || undefined,
        },
        responseType: 'blob',
      });
      const blob = new Blob([res.data], {
        type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
      });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `employees_${new Date().toISOString().split('T')[0]}.xlsx`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
    } catch (err) {
      console.error('Failed to export Excel, falling back to CSV', err);
      handleExportCsv();
    } finally {
      setExporting(false);
    }
  };

  // Fallback CSV Export
  const handleExportCsv = (records = employees) => {
    const headers = ['Employee ID', 'First Name', 'Last Name', 'Email', 'Phone', 'Branch', 'Department', 'Joining Date', 'Status'];
    const rows = records.map((e) => [
      e.employee_code || '',
      e.first_name || '',
      e.last_name || '',
      e.email || '',
      e.phone || '',
      e.branch_name || '',
      e.department_name || '',
      e.joining_date || '',
      e.status || '',
    ]);
    const csv = [headers, ...rows].map((r) => r.map((v) => `"${String(v).replace(/^[=+@\-\t\r]/, "'$&").replace(/"/g, '""')}"`).join(',')).join('\n');
    const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `employees_${new Date().toISOString().split('T')[0]}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  };

  // Download Sample Excel Template
  const handleDownloadTemplate = async () => {
    try {
      const res = await api.get('/employees/sample-template/', { responseType: 'blob' });
      const blob = new Blob([res.data], {
        type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
      });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = 'polaris_technologies_employee_template.xlsx';
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
    } catch (err) {
      alert('Failed to download template. Please try again.');
    }
  };

  // Import Excel / CSV Handler
  const handleImportSubmit = async (e) => {
    e.preventDefault();
    if (!importFile) {
      alert('Please select an Excel (.xlsx/.xls) or CSV file.');
      return;
    }
    try {
      setImporting(true);
      setImportResult(null);
      const form = new FormData();
      form.append('file', importFile);

      const res = await api.post('/employees/import-excel/', form, {
        headers: { 'Content-Type': 'multipart/form-data' },
      });
      const resData = res.data?.data || res.data;
      setImportResult(resData);
      fetchEmployees();
    } catch (err) {
      const msg = err.response?.data?.error?.message || err.message || 'Import failed.';
      alert(msg);
    } finally {
      setImporting(false);
    }
  };

  return (
    <div className="space-y-6">
      {/* Header Bar */}
      <div className="flex items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2">
            <span className="text-[10px] font-bold uppercase tracking-wider text-zinc-700 bg-zinc-100 px-2 py-0.5 rounded border border-zinc-200">
              Employee Directory
            </span>
          </div>
          <h2 className="text-xl font-bold text-zinc-950 tracking-tight flex items-center gap-2 mt-1">
            <Users className="w-5 h-5 text-zinc-900" />
            <span>Employees ({totalCount})</span>
            {branches.length === 1 && (
              <span className="text-[11px] font-semibold px-2.5 py-0.5 rounded-full bg-zinc-100 text-zinc-800 border border-zinc-200">
                Branch: {branches[0].name}
              </span>
            )}
          </h2>
        </div>
        <button type="button" title="Directory settings" aria-label="Directory settings" aria-expanded={openSettings}
          className="rounded-xl border bg-white p-2.5 shadow-sm hover:bg-zinc-100" onClick={() => setOpenSettings(!openSettings)}>
          <Settings size={19} />
        </button>
      </div>
      {openSettings && <section className="space-y-4 bg-white border rounded-xl p-4 text-xs">
        <div className="flex flex-wrap items-center gap-2">
          {/* Branch Managers quick filter toggle */}
          <button
            type="button"
            onClick={() => setManagerOnlyFilter(!managerOnlyFilter)}
            className={`flex items-center gap-1.5 px-3 py-2 rounded-lg text-xs font-semibold border transition-colors cursor-pointer ${
              managerOnlyFilter
                ? 'bg-zinc-950 text-white border-zinc-950 shadow-xs'
                : 'bg-white border border-zinc-300 hover:bg-zinc-50 text-zinc-800 shadow-2xs'
            }`}
            title="Filter directory to view designated Branch Managers"
          >
            <Building2 className="w-3.5 h-3.5" />
            <span>Branch Managers</span>
          </button>

          {canCreateEmployee && (
            <button
              type="button"
              onClick={() => {
                setImportFile(null);
                setImportResult(null);
                setShowImportModal(true);
              }}
              className="flex items-center gap-1.5 px-3 py-2 bg-white border border-zinc-300 hover:bg-zinc-50 text-zinc-800 rounded-lg text-xs font-semibold shadow-2xs transition-colors cursor-pointer"
              title="Import employees from Excel (.xlsx) or CSV"
            >
              <Upload className="w-3.5 h-3.5 text-zinc-700" />
              <span>Import Excel</span>
            </button>
          )}

          <button
            type="button"
            disabled={exporting}
            onClick={handleExportExcel}
            className="flex items-center gap-1.5 px-3 py-2 bg-white border border-zinc-300 hover:bg-zinc-50 text-zinc-800 rounded-lg text-xs font-semibold shadow-2xs transition-colors cursor-pointer"
            title="Export full filtered directory to formatted Excel spreadsheet"
          >
            <Download className="w-3.5 h-3.5 text-zinc-700" />
            <span>{exporting ? 'Exporting...' : 'Export Excel'}</span>
          </button>

          {canCreateEmployee && (
            <button
              type="button"
              onClick={() => setShowModal(true)}
              className="flex items-center gap-1.5 px-4 py-2 bg-zinc-950 hover:bg-black text-white rounded-lg text-xs font-bold shadow-xs transition-colors cursor-pointer"
            >
              <Plus className="w-4 h-4" />
              <span>Add Employee</span>
            </button>
          )}

          <HelpButton
            title="Employee Directory"
            whereAmI="Your workforce roster and team records."
            whatCanIDo="Add new employees, manage contact cards, inspect branch designations, and filter active staff."
            whatHappensNext="Employees added here can clock in for work and appear automatically on payroll."
          />
        </div>
        <div className="flex flex-wrap gap-4 border-t pt-4">
          <strong>Show details</strong>
          {['Branch','Department','Phone','Joining Date','Status','Actions'].map((name,i) =>
            <label key={name} className="flex items-center gap-2">
              <input type="checkbox" checked={columns.includes(i)} onChange={() => setColumns(toggle(columns,i))} />{name}
            </label>)}
        </div>
        {hasPermission('business.update') && <div className="flex flex-wrap items-center gap-3">
          <label>Company ID prefix for new hires
            <input className="ml-2 border rounded p-2 w-28" placeholder="e.g. WP" value={prefix} maxLength={12}
              onChange={e => setPrefix(e.target.value.toUpperCase().replace(/[^A-Z0-9]/g,''))} />
          </label>
          <button className="rounded bg-zinc-900 text-white px-3 py-2 disabled:opacity-40" disabled={!prefix} onClick={savePrefix}>Save prefix</button>
        </div>}
      </section>}
      {chosen.length > 0 && <div className="flex flex-wrap items-center gap-4 rounded-xl bg-emerald-50 p-3 text-xs">
        <strong>{chosen.length} selected on this page</strong>
        <button className="underline" onClick={() => handleExportCsv(chosen)}>Export selected CSV</button>
        <button onClick={() => setSelected([])}>Clear</button>
      </div>}

      {/* Search & 4 Core Filters */}
      <div className="bg-white  p-4 rounded-xl border border-zinc-200  shadow-xs space-y-3">
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3">
          {/* 1. Search Employee */}
          <div className="relative">
            <Search className="w-4 h-4 text-zinc-400 absolute left-3 top-2.5 pointer-events-none" />
            <input
              type="text"
              placeholder="Search employee, ID, phone..."
              value={search}
              onChange={(e) => {
                setSearch(e.target.value);
                setPage(1);
              }}
              className="w-full pl-9 pr-8 py-2 text-xs bg-white  border border-zinc-200  rounded-lg text-zinc-900  placeholder:text-zinc-400 focus:outline-none focus:ring-1 focus:ring-zinc-900 "
            />
            {search && (
              <button
                type="button"
                onClick={() => setSearch('')}
                className="absolute right-2.5 top-2.5 text-zinc-400 hover:text-zinc-600 "
              >
                ✕
              </button>
            )}
          </div>

          {/* 2. Filter by Branch */}
          {branches.length === 1 || isBranchManagerStrict ? (
            <div
              className="px-3 py-2 text-xs border border-zinc-200 rounded-lg bg-zinc-50 text-zinc-700 font-medium flex items-center gap-1.5 cursor-not-allowed select-none"
              title="Directory scoped strictly to your assigned branch"
            >
              <span className="w-1.5 h-1.5 rounded-full bg-emerald-500"></span>
              <span className="font-semibold text-zinc-900 truncate">
                {branches.find((b) => String(b.id) === String(branchFilter))?.name || branches[0]?.name || 'Assigned Branch'}
              </span>
            </div>
          ) : (
            <select
              value={branchFilter}
              onChange={(e) => {
                setBranchFilter(e.target.value);
                setPage(1);
              }}
              className="px-3 py-2 text-xs border border-zinc-200  rounded-lg bg-white  text-zinc-900  outline-none focus:ring-1 focus:ring-zinc-900  font-medium"
            >
              <option value="">Filter by Branch (All)</option>
              {branches.map((b) => (
                <option key={b.id} value={b.id}>
                  {b.name}
                </option>
              ))}
            </select>
          )}

          {/* 3. Filter by Department */}
          <select
            value={deptFilter}
            onChange={(e) => {
              setDeptFilter(e.target.value);
              setPage(1);
            }}
            className="px-3 py-2 text-xs border border-zinc-200  rounded-lg bg-white  text-zinc-900  outline-none focus:ring-1 focus:ring-zinc-900  font-medium"
          >
            <option value="">Filter by Department (All)</option>
            {departments.map((d) => (
              <option key={d.id} value={d.id}>
                {d.name}
              </option>
            ))}
          </select>

          {/* 4. Filter by Designation */}
          <select
            value={desigFilter}
            onChange={(e) => {
              setDesigFilter(e.target.value);
              setPage(1);
            }}
            className="px-3 py-2 text-xs border border-zinc-200  rounded-lg bg-white  text-zinc-900  outline-none focus:ring-1 focus:ring-zinc-900  font-medium"
          >
            <option value="">Filter by Designation (All)</option>
            {designations.map((g) => (
              <option key={g.id} value={g.id}>
                {g.name}
              </option>
            ))}
          </select>

          {/* 5. Filter by Status */}
          <select
            value={statusFilter}
            onChange={(e) => {
              setStatusFilter(e.target.value);
              setPage(1);
            }}
            className="px-3 py-2 text-xs border border-zinc-200  rounded-lg bg-white  text-zinc-900  outline-none focus:ring-1 focus:ring-zinc-900  font-medium"
          >
            <option value="">Filter by Status (All)</option>
            <option value="ACTIVE">Active</option>
            <option value="DEACTIVATED">Deactivated</option>
            <option value="INACTIVE_3_DAYS">No punch in 3+ days</option>
            <option value="ON_NOTICE">On Notice</option>
            <option value="TERMINATED">Terminated</option>
            <option value="RESIGNED">Resigned</option>
          </select>
        </div>

        {/* Active Filter Indicators */}
        {hasActiveFilters && (
          <div className="pt-2 border-t border-zinc-100  flex flex-wrap items-center justify-between gap-2 text-xs">
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="text-zinc-500  text-[11px] font-semibold flex items-center gap-1">
                <Filter className="w-3 h-3 text-zinc-700 " />
                Active Filters:
              </span>
              {search && (
                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-medium bg-zinc-100  text-zinc-800  border border-zinc-200 ">
                  Search: "{search}"
                  <button onClick={() => setSearch('')} className="hover:text-zinc-950  font-bold ml-0.5">×</button>
                </span>
              )}
              {branchFilter && (
                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-medium bg-zinc-100  text-zinc-800  border border-zinc-200 ">
                  Branch: {branches.find((b) => b.id === branchFilter)?.name || 'Selected'}
                  <button onClick={() => setBranchFilter('')} className="hover:text-zinc-950  font-bold ml-0.5">×</button>
                </span>
              )}
              {deptFilter && (
                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-medium bg-zinc-100  text-zinc-800  border border-zinc-200 ">
                  Department: {departments.find((d) => d.id === deptFilter)?.name || 'Selected'}
                  <button onClick={() => setDeptFilter('')} className="hover:text-zinc-950  font-bold ml-0.5">×</button>
                </span>
              )}
              {desigFilter && (
                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-medium bg-zinc-100  text-zinc-800  border border-zinc-200 ">
                  Designation: {designations.find((g) => g.id === desigFilter)?.name || 'Selected'}
                  <button onClick={() => setDesigFilter('')} className="hover:text-zinc-950  font-bold ml-0.5">×</button>
                </span>
              )}
              {statusFilter && (
                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-medium bg-zinc-100  text-zinc-800  border border-zinc-200 ">
                  Status: {statusFilter === 'INACTIVE_3_DAYS' ? 'No punch in 3+ days' : statusFilter === 'ACTIVE' ? 'Active' : statusFilter}
                  <button
                    onClick={() => {
                      setStatusFilter('');
                      navigate('/employees', { replace: true });
                    }}
                    className="hover:text-zinc-950 font-bold ml-0.5 cursor-pointer"
                  >
                    ×
                  </button>
                </span>
              )}
              {managerOnlyFilter && (
                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-medium bg-zinc-900 text-white">
                  Role: Branch Managers Only
                  <button onClick={() => setManagerOnlyFilter(false)} className="hover:text-zinc-300 font-bold ml-0.5 cursor-pointer">×</button>
                </span>
              )}
            </div>

            <button
              type="button"
              onClick={resetFilters}
              className="text-xs text-zinc-700  hover:text-black  font-semibold flex items-center gap-1"
            >
              <RotateCcw className="w-3 h-3" />
              Reset Filters
            </button>
          </div>
        )}
      </div>

      {/* HR Enterprise Notice: Inactive Employees (3+ Days No Punch) */}
      {inactiveEmployees.length > 0 && (
        <div className="p-4 bg-amber-50/80 border border-amber-300 rounded-xl flex flex-col sm:flex-row sm:items-center justify-between gap-3 text-xs shadow-2xs">
          <div className="flex items-start gap-2.5">
            <AlertTriangle className="w-4 h-4 text-amber-700 shrink-0 mt-0.5" />
            <div>
              <p className="font-bold text-amber-950">
                Attendance Inactivity Alert: {inactiveEmployees.length} employee{inactiveEmployees.length > 1 ? 's' : ''} unpunched for 3+ consecutive days.
              </p>
              <p className="text-zinc-600 mt-0.5">
                Under enterprise policy, employees without attendance for 3 or more days are marked inactive in the system until next clock-in.
              </p>
            </div>
          </div>
          {statusFilter !== 'INACTIVE_3_DAYS' && (
            <button
              type="button"
              onClick={() => {
                setStatusFilter('INACTIVE_3_DAYS');
                setPage(1);
              }}
              className="px-3 py-1.5 bg-amber-200 hover:bg-amber-300 text-amber-950 font-bold rounded-lg border border-amber-300 text-xs shrink-0 transition-colors cursor-pointer"
            >
              Show Inactive Only ({inactiveEmployees.length})
            </button>
          )}
        </div>
      )}

      {/* Employee Table */}
      <div className="bg-white  rounded-xl border border-zinc-200  shadow-xs overflow-hidden">
        {loading ? (
          <Loader message="Loading workforce directory..." />
        ) : displayedEmployees.length === 0 ? (
          <div className="p-12 text-center text-zinc-500 text-xs space-y-3">
            <div className="w-12 h-12 rounded-full bg-zinc-100 text-zinc-600 flex items-center justify-center mx-auto">
              <Users className="w-6 h-6" />
            </div>
            <div>
              <p className="font-bold text-zinc-950 text-sm">
                {hasActiveFilters ? 'No employees match your filter criteria' : 'No employees added yet'}
              </p>
              <p className="text-zinc-500 text-xs mt-0.5">
                {hasActiveFilters
                  ? 'Try clearing your filters to view all workers.'
                  : 'Click "Add Employee" to onboard your first team member.'}
              </p>
            </div>
            {hasActiveFilters ? (
              <button
                type="button"
                onClick={resetFilters}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 bg-zinc-900 text-white rounded-lg text-xs font-semibold hover:bg-black transition-colors"
              >
                Clear all filters
              </button>
            ) : canCreateEmployee ? (
              <button
                type="button"
                onClick={() => setShowModal(true)}
                className="inline-flex items-center gap-1.5 px-4 py-2 bg-zinc-950 text-white rounded-lg text-xs font-bold hover:bg-black transition-colors"
              >
                <Plus className="w-4 h-4" />
                <span>Add Employee</span>
              </button>
            ) : null}
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full  text-left text-xs border-collapse">
              <thead>
                <tr className="bg-zinc-100/70  border-b border-zinc-200  text-zinc-600  font-semibold uppercase text-[11px] tracking-wider">
                  <th className="pl-3 w-8"><input aria-label="Select all on page" type="checkbox" checked={chosen.length === displayedEmployees.length} onChange={e => setSelected(e.target.checked ? displayedEmployees.map(emp => emp.id) : [])} /></th>
                  <th className="py-3 px-4">Name</th>
                  {columns.includes(0) && (
                  <th className="py-3 px-4">Branch</th>
                  )}
                  {columns.includes(1) && (
                  <th className="py-3 px-4">Department</th>
                  )}
                  {columns.includes(2) && (
                  <th className="py-3 px-4">Phone</th>
                  )}
                  {columns.includes(3) && (
                  <th className="py-3 px-4">Joining Date</th>
                  )}
                  {columns.includes(4) && (
                  <th className="py-3 px-4">Status</th>
                  )}
                  {columns.includes(5) && (
                  <th className="py-3 px-4 text-right">Actions</th>
                  )}
                  <th className="py-3 px-4 text-right">Employee ID</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-zinc-100 ">
                {displayedEmployees.map((emp) => (
                  <tr key={emp.id} className="hover:bg-zinc-50  transition-colors">
                    <td className="pl-3"><input type="checkbox" aria-label={'Select '+emp.full_name} checked={selected.includes(emp.id)} onChange={() => setSelected(toggle(selected, emp.id))} /></td>
                    {/* 2. Name: Click to open profile */}
                    <td className="py-3 px-4">
                      <Link
                        to={`/employees/${emp.id}`}
                        className="flex items-center gap-2.5 group"
                        title="Click to open employee profile"
                      >
                        <div className="relative w-8 h-8 rounded-full bg-zinc-900 text-white   flex items-center justify-center font-bold text-xs uppercase flex-shrink-0 group-hover:opacity-80 transition-opacity">
                          {emp.avatar && <img key={emp.avatar} src={emp.avatar} alt="" className="absolute inset-0 w-full h-full rounded-full object-cover" onError={e => { e.currentTarget.style.display = 'none'; }} />}
                          {emp.first_name?.[0] || 'E'}
                          {emp.last_name?.[0] || ''}
                        </div>
                        <div>
                          <p className="font-semibold text-zinc-900 group-hover:underline leading-tight [overflow-wrap:anywhere]">
                            {emp.first_name} {emp.last_name}
                          </p>
                        </div>
                      </Link>
                    </td>

                    {/* 3. Branch: Click to filter by branch */}
                  {columns.includes(0) && (
                    <td className="py-3 px-4">
                      <button
                        type="button"
                        onClick={() => {
                          if (emp.branch) {
                            setBranchFilter(emp.branch);
                            setPage(1);
                          } else {
                            const found = branches.find((b) => b.name === emp.branch_name);
                            if (found) {
                              setBranchFilter(found.id);
                              setPage(1);
                            }
                          }
                        }}
                        className="text-zinc-700  hover:text-black  font-medium text-left inline-flex items-center gap-1 group"
                        title="Click to filter directory by this branch"
                      >
                        <span>{emp.branch_name || 'Corporate Campus (HQ)'}</span>
                        <Filter className="w-2.5 h-2.5 opacity-0 group-hover:opacity-100 text-zinc-500 transition-opacity" />
                      </button>
                    </td>
                  )}

                    {/* 4. Department: Click to filter */}
                  {columns.includes(1) && (
                    <td className="py-3 px-4">
                      <button
                        type="button"
                        onClick={() => {
                          if (emp.department) {
                            setDeptFilter(emp.department);
                            setPage(1);
                          } else {
                            const found = departments.find((d) => d.name === emp.department_name);
                            if (found) {
                              setDeptFilter(found.id);
                              setPage(1);
                            }
                          }
                        }}
                        className="text-zinc-600  hover:text-black  text-left inline-flex items-center gap-1 group"
                        title="Click to filter directory by this department"
                      >
                        <span>{emp.department_name || 'General Operations'}</span>
                        <Filter className="w-2.5 h-2.5 opacity-0 group-hover:opacity-100 text-zinc-500 transition-opacity" />
                      </button>
                    </td>
                  )}

                    {/* 5. Phone: View contact */}
                  {columns.includes(2) && (
                    <td className="py-3 px-4">
                      <button
                        type="button"
                        onClick={() => setContactModalEmp(emp)}
                        className="text-left group flex items-center gap-1.5 hover:text-black "
                        title="Click to view contact card"
                      >
                        <div className="w-6 h-6 rounded bg-zinc-100  group-hover:bg-zinc-200  flex items-center justify-center text-zinc-600 ">
                          <Phone className="w-3 h-3" />
                        </div>
                        <div>
                          <p className="font-semibold text-zinc-800  group-hover:underline leading-none">
                            {emp.phone || 'No Phone'}
                          </p>
                          <p className="text-[10px] text-zinc-400  mt-0.5">
                            View Contact
                          </p>
                        </div>
                      </button>
                    </td>
                  )}

                    {/* 6. Joining Date: View details */}
                  {columns.includes(3) && (
                    <td className="py-3 px-4 text-zinc-600 ">
                      <Link
                        to={`/employees/${emp.id}`}
                        className="hover:text-black  hover:underline font-medium"
                        title="Click to view employment details"
                      >
                        {formatDate(emp.joining_date)}
                      </Link>
                    </td>
                  )}

                    {/* 7. Status: Enterprise 3-Day Inactivity Indicator */}
                  {columns.includes(4) && (
                    <td className="py-3 px-4">
                      {(() => {
                        const inact = getInactivity(emp);
                        if (emp.status === 'INACTIVE') {
                          return <Badge variant="neutral">{emp.deactivated_on ? 'Deactivated' : 'Inactive'}</Badge>;
                        }
                        if (emp.status === 'TERMINATED' || emp.status === 'RESIGNED') {
                          return (
                            <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-zinc-100 text-zinc-600 border border-zinc-200 select-none">
                              <span className="w-1.5 h-1.5 rounded-full bg-zinc-400" />
                              <span>INACTIVE ({emp.status === 'TERMINATED' ? 'Terminated' : 'Resigned'})</span>
                            </span>
                          );
                        }
                        if (inact.isInactive) {
                          return (
                            <div className="flex flex-col items-start gap-0.5" title={inact.label}>
                              <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-amber-50 text-amber-800 border border-amber-300 select-none">
                                <span className="w-1.5 h-1.5 rounded-full bg-amber-500 animate-pulse" />
                                <span>INACTIVE ({inact.days}d no punch)</span>
                              </span>
                              <span className="text-[10px] text-zinc-500 font-medium pl-1">
                                {inact.lastPunchDate ? `Last: ${inact.lastPunchDate}` : 'No punch on file'}
                              </span>
                            </div>
                          );
                        }
                        return (
                          <div className="inline-flex items-center gap-1.5" title="Active Employee">
                            <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-emerald-50 text-emerald-800 border border-emerald-200 select-none">
                              <span className="w-1.5 h-1.5 rounded-full bg-emerald-500" />
                              <span>ACTIVE</span>
                            </span>
                          </div>
                        );
                      })()}
                    </td>
                  )}

                    {/* 8. Actions: View / Edit / More */}
                  {columns.includes(5) && (
                    <td className="py-3 px-4 text-right whitespace-nowrap">
                      <div className="inline-flex items-center gap-1.5">
                        {/* View Action */}
                        <Link
                          to={`/employees/${emp.id}`}
                          className="px-2.5 py-1 text-xs font-semibold text-zinc-700  hover:text-black  hover:bg-zinc-100  rounded transition-colors"
                          title="View Employee Profile"
                        >
                          View
                        </Link>

                        {/* Edit Action */}
                        {canEdit && <button
                          type="button"
                          onClick={() => openEditModal(emp)}
                          className="px-2.5 py-1 text-xs font-semibold text-zinc-700  hover:text-black  hover:bg-zinc-100  rounded transition-colors"
                          title="Edit Employee Information"
                        >
                          Edit
                        </button>}

                        {/* More Menu Dropdown */}
                        <div className="relative inline-block text-left" ref={activeMenuId === emp.id ? menuRef : null}>
                          <button
                            type="button"
                            onClick={() => setActiveMenuId(activeMenuId === emp.id ? null : emp.id)}
                            className="p-1 text-zinc-400 hover:text-zinc-700  hover:bg-zinc-100  rounded"
                            title="More actions"
                          >
                            <MoreHorizontal className="w-4 h-4" />
                          </button>

                          {activeMenuId === emp.id && (
                            <div className="absolute right-0 mt-1 w-48 bg-white  border border-zinc-200  rounded-lg shadow-lg z-30 py-1 text-xs">
                              <Link
                                to={`/employees/${emp.id}`}
                                className="flex items-center gap-2 px-3 py-1.5 text-zinc-700  hover:bg-zinc-50 "
                                onClick={() => setActiveMenuId(null)}
                              >
                                <User className="w-3.5 h-3.5 text-zinc-400" />
                                <span>View Full Profile</span>
                              </Link>

                              {canEdit && <button
                                type="button"
                                onClick={() => openEditModal(emp)}
                                className="w-full text-left flex items-center gap-2 px-3 py-1.5 text-zinc-700  hover:bg-zinc-50 "
                              >
                                <Edit2 className="w-3.5 h-3.5 text-zinc-400" />
                                <span>Edit Employee</span>
                              </button>}

                              <button
                                type="button"
                                onClick={() => {
                                  setContactModalEmp(emp);
                                  setActiveMenuId(null);
                                }}
                                className="w-full text-left flex items-center gap-2 px-3 py-1.5 text-zinc-700  hover:bg-zinc-50 "
                              >
                                <Phone className="w-3.5 h-3.5 text-zinc-400" />
                                <span>View Contact Info</span>
                              </button>

                              <button
                                type="button"
                                onClick={() => {
                                  copyToClipboard(emp.employee_code || '', emp.id);
                                  setActiveMenuId(null);
                                }}
                                className="w-full text-left flex items-center gap-2 px-3 py-1.5 text-zinc-700  hover:bg-zinc-50 "
                              >
                                <Copy className="w-3.5 h-3.5 text-zinc-400" />
                                <span>{copiedItem === emp.id ? 'Copied!' : 'Copy Employee ID'}</span>
                              </button>

                              <div className="border-t border-zinc-100  my-1"></div>

                              {canChangeStatus && <button
                                type="button"
                                onClick={() => {
                                  setActiveMenuId(null);
                                  handleToggleStatus(emp);
                                }}
                                className="w-full text-left flex items-center gap-2 px-3 py-1.5 text-zinc-800  hover:bg-zinc-50 "
                              >
                                {!['INACTIVE', 'TERMINATED', 'ABSCONDING'].includes(emp.status) ? (
                                  <>
                                    <XCircle className="w-3.5 h-3.5 text-zinc-500" />
                                    <span>Deactivate Employee</span>
                                  </>
                                ) : (
                                  <>
                                    <CheckCircle2 className="w-3.5 h-3.5 text-zinc-900 " />
                                    <span>Activate Employee</span>
                                  </>
                                )}
                              </button>}


                            </div>
                          )}
                        </div>
                      </div>
                    </td>
                  )}
                    <td className="py-3 px-4 text-right whitespace-nowrap">
                      <Link
                        to={`/employees/${emp.id}`}
                        className="font-mono text-zinc-900  hover:underline font-bold text-xs"
                        title="Click to open employee profile"
                      >
                        {emp.employee_code || '-'}
                      </Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {/* 10. Pagination */}
        <div className="px-4 py-3 border-t border-zinc-100  bg-zinc-50/50  flex flex-col sm:flex-row items-center justify-between gap-3 text-xs text-zinc-600 ">
          <div className="flex items-center gap-2">
            <span>
              Showing Page <strong className="text-zinc-900 ">{page}</strong> of{' '}
              <strong className="text-zinc-900 ">{Math.max(1, Math.ceil(totalCount / 20))}</strong>
            </span>
            <span className="text-zinc-300 ">•</span>
            <span>Total <strong className="text-zinc-900 ">{totalCount}</strong> registered employees</span>
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={!hasPrev || page <= 1}
              onClick={() => setPage((p) => Math.max(1, p - 1))}
              className="flex items-center gap-1 px-3 py-1.5 border border-zinc-300  rounded-lg bg-white  hover:bg-zinc-50  disabled:opacity-40 font-semibold text-zinc-700 "
            >
              <ChevronLeft className="w-3.5 h-3.5" />
              <span>Previous</span>
            </button>
            <span className="px-2.5 py-1 font-bold text-white  bg-zinc-950  rounded-lg">
              {page}
            </span>
            <button
              type="button"
              disabled={!hasNext}
              onClick={() => setPage((p) => p + 1)}
              className="flex items-center gap-1 px-3 py-1.5 border border-zinc-300  rounded-lg bg-white  hover:bg-zinc-50  disabled:opacity-40 font-semibold text-zinc-700 "
            >
              <span>Next</span>
              <ChevronRight className="w-3.5 h-3.5" />
            </button>
          </div>
        </div>
      </div>

      {/* MODAL 1: View Contact Modal (Phone column action) */}
      <Modal
        isOpen={Boolean(contactModalEmp)}
        onClose={() => setContactModalEmp(null)}
        title="Employee Contact Details"
      >
        {contactModalEmp && (
          <div className="space-y-4 text-xs">
            <div className="flex items-center gap-3 p-3 bg-zinc-50  rounded-xl border border-zinc-200 ">
              <div className="w-12 h-12 rounded-full bg-zinc-900 text-white   flex items-center justify-center font-bold text-base uppercase">
                {contactModalEmp.first_name?.[0] || 'E'}
                {contactModalEmp.last_name?.[0] || ''}
              </div>
              <div>
                <p className="text-sm font-bold text-zinc-900 ">
                  {contactModalEmp.first_name} {contactModalEmp.last_name}
                </p>
                <p className="text-xs text-zinc-600 font-semibold">{contactModalEmp.designation_name || 'Staff'}</p>
                {contactModalEmp.is_branch_manager && (
                  <span className="inline-block mt-0.5 px-1.5 py-0.5 rounded text-[10px] font-bold bg-zinc-900 text-white">
                    Branch Manager • {contactModalEmp.managed_branch_name || contactModalEmp.branch_name}
                  </span>
                )}
                <p className="text-[11px] text-zinc-400 font-mono mt-0.5">{contactModalEmp.employee_code}</p>
              </div>
            </div>

            <div className="space-y-2.5">
              {/* Direct Phone */}
              <div className="flex items-center justify-between p-2.5 border border-zinc-200  rounded-lg bg-white ">
                <div className="flex items-center gap-2">
                  <div className="w-7 h-7 rounded bg-zinc-100  text-zinc-700  flex items-center justify-center">
                    <Phone className="w-3.5 h-3.5" />
                  </div>
                  <div>
                    <p className="text-[10px] text-zinc-400 uppercase font-semibold">Phone Number</p>
                    <a
                      href={`tel:${contactModalEmp.phone}`}
                      className="font-semibold text-zinc-900  hover:underline"
                    >
                      {contactModalEmp.phone || 'Not Provided'}
                    </a>
                  </div>
                </div>
                {contactModalEmp.phone && (
                  <button
                    type="button"
                    onClick={() => copyToClipboard(contactModalEmp.phone, 'phone')}
                    className="flex items-center gap-1 px-2 py-1 text-[11px] text-zinc-700  hover:bg-zinc-100  rounded font-semibold"
                  >
                    {copiedItem === 'phone' ? <Check className="w-3 h-3 text-zinc-900 " /> : <Copy className="w-3 h-3" />}
                    <span>{copiedItem === 'phone' ? 'Copied' : 'Copy'}</span>
                  </button>
                )}
              </div>

              {/* Email */}
              <div className="flex items-center justify-between p-2.5 border border-zinc-200  rounded-lg bg-white ">
                <div className="flex items-center gap-2">
                  <div className="w-7 h-7 rounded bg-zinc-100  text-zinc-700  flex items-center justify-center">
                    <Mail className="w-3.5 h-3.5" />
                  </div>
                  <div>
                    <p className="text-[10px] text-zinc-400 uppercase font-semibold">Work Email</p>
                    <a
                      href={`mailto:${contactModalEmp.email}`}
                      className="font-semibold text-zinc-900  hover:underline"
                    >
                      {contactModalEmp.email || 'Not Provided'}
                    </a>
                  </div>
                </div>
                {contactModalEmp.email && (
                  <button
                    type="button"
                    onClick={() => copyToClipboard(contactModalEmp.email, 'email')}
                    className="flex items-center gap-1 px-2 py-1 text-[11px] text-zinc-700  hover:bg-zinc-100  rounded font-semibold"
                  >
                    {copiedItem === 'email' ? <Check className="w-3 h-3 text-zinc-900 " /> : <Copy className="w-3 h-3" />}
                    <span>{copiedItem === 'email' ? 'Copied' : 'Copy'}</span>
                  </button>
                )}
              </div>

              {/* Organization Branch & Department */}
              <div className="grid grid-cols-2 gap-2">
                <div className="p-2.5 border border-zinc-200  rounded-lg bg-zinc-50 ">
                  <p className="text-[10px] text-zinc-400 uppercase font-semibold flex items-center gap-1">
                    <Building2 className="w-3 h-3" />
                    Branch
                  </p>
                  <p className="font-semibold text-zinc-900  mt-0.5">{contactModalEmp.branch_name || 'Main Office'}</p>
                </div>
                <div className="p-2.5 border border-zinc-200  rounded-lg bg-zinc-50 ">
                  <p className="text-[10px] text-zinc-400 uppercase font-semibold flex items-center gap-1">
                    <Briefcase className="w-3 h-3" />
                    Department
                  </p>
                  <p className="font-semibold text-zinc-900  mt-0.5">{contactModalEmp.department_name || 'General'}</p>
                </div>
              </div>

              {/* Address / Location if present */}
              {(contactModalEmp.address || contactModalEmp.city) && (
                <div className="p-2.5 border border-zinc-200  rounded-lg bg-zinc-50 ">
                  <p className="text-[10px] text-zinc-400 uppercase font-semibold flex items-center gap-1">
                    <MapPin className="w-3 h-3" />
                    Address
                  </p>
                  <p className="text-zinc-700  mt-0.5">
                    {[contactModalEmp.address, contactModalEmp.city].filter(Boolean).join(', ')}
                  </p>
                </div>
              )}
            </div>

            <div className="pt-3 border-t border-zinc-200  flex items-center justify-between">
              <Link
                to={`/employees/${contactModalEmp.id}`}
                className="text-xs font-semibold text-zinc-900  hover:underline flex items-center gap-1"
              >
                <span>View Full Profile</span>
                <ExternalLink className="w-3 h-3" />
              </Link>
              <button
                type="button"
                onClick={() => setContactModalEmp(null)}
                className="px-4 py-1.5 bg-zinc-100  hover:bg-zinc-200  text-zinc-800  rounded-lg font-semibold"
              >
                Close
              </button>
            </div>
          </div>
        )}
      </Modal>

      {/* MODAL 2: Quick Edit Employee Modal (Actions column Edit) */}
      <Modal
        isOpen={Boolean(editModalEmp)}
        onClose={() => setEditModalEmp(null)}
        title={`Edit Employee — ${editModalEmp?.first_name || ''} ${editModalEmp?.last_name || ''}`}
      >
        <form onSubmit={handleUpdateEmployee} className="space-y-4 text-xs">
          <div className="grid grid-cols-2 gap-3">
            <label className="block text-[11px] font-semibold">Employee ID
              <input className="mt-1 block w-full rounded-lg border p-2" maxLength={50} required
                value={editFormData.employee_code || ''} onChange={e => setEditFormData({ ...editFormData, employee_code: e.target.value })} />
            </label>
            <div>
              <label className="block text-[11px] font-semibold text-slate-700 mb-1">First Name *</label>
              <input
                type="text"
                required
                value={editFormData.first_name || ''}
                onChange={(e) => setEditFormData({ ...editFormData, first_name: e.target.value })}
                className="w-full px-3 py-1.5 border border-slate-300 rounded-lg"
              />
            </div>
            <div>
              <label className="block text-[11px] font-semibold text-slate-700 mb-1">Last Name</label>
              <input
                type="text"
                value={editFormData.last_name || ''}
                onChange={(e) => setEditFormData({ ...editFormData, last_name: e.target.value })}
                className="w-full px-3 py-1.5 border border-slate-300 rounded-lg"
              />
            </div>
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-[11px] font-semibold text-slate-700 mb-1">Work Email</label>
              <input
                type="email"
                value={editFormData.email || ''}
                onChange={(e) => setEditFormData({ ...editFormData, email: e.target.value })}
                className="w-full px-3 py-1.5 border border-slate-300 rounded-lg"
              />
            </div>
            <div>
              <label className="block text-[11px] font-semibold text-slate-700 mb-1">Phone Number</label>
              <input
                type="tel"
                value={editFormData.phone || ''}
                onChange={(e) => setEditFormData({ ...editFormData, phone: e.target.value })}
                className="w-full px-3 py-1.5 border border-slate-300 rounded-lg"
              />
            </div>
          </div>

          <div className="grid grid-cols-3 gap-2.5">
            <div>
              <label className="block text-[11px] font-semibold text-slate-700 mb-1">Branch</label>
              <select
                value={editFormData.branch || (branches[0] ? branches[0].id : '')}
                disabled={branches.length === 1}
                onChange={(e) => setEditFormData({ ...editFormData, branch: e.target.value })}
                className="w-full px-2.5 py-1.5 border border-slate-300 rounded-lg bg-white disabled:bg-zinc-100 disabled:text-zinc-600 font-medium"
              >
                {branches.length > 1 && <option value="">Default Branch</option>}
                {branches.map((b) => (
                  <option key={b.id} value={b.id}>
                    {b.name}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-[11px] font-semibold text-slate-700 mb-1">Department</label>
              <select
                value={editFormData.department || ''}
                onChange={(e) => setEditFormData({ ...editFormData, department: e.target.value })}
                className="w-full px-2.5 py-1.5 border border-slate-300 rounded-lg bg-white"
              >
                <option value="">Select Dept</option>
                {departments.map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.name}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-[11px] font-semibold text-slate-700 mb-1">Designation</label>
              <select
                value={editFormData.designation || ''}
                onChange={(e) => setEditFormData({ ...editFormData, designation: e.target.value })}
                className="w-full px-2.5 py-1.5 border border-slate-300 rounded-lg bg-white"
              >
                <option value="">Select Desig</option>
                {designations.map((g) => (
                  <option key={g.id} value={g.id}>
                    {g.name}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div className="grid grid-cols-3 gap-2.5">
            {canChangeStatus && <div>
              <label className="block text-[11px] font-semibold text-slate-700 mb-1">Status</label>
              <select
                value={editFormData.status || 'ACTIVE'}
                onChange={(e) => setEditFormData({ ...editFormData, status: e.target.value })}
                className="w-full px-2.5 py-1.5 border border-slate-300 rounded-lg bg-white"
              >
                <option value="ACTIVE">ACTIVE</option>
                <option value="INACTIVE">INACTIVE</option>
                <option value="ON_NOTICE">ON_NOTICE</option>
                <option value="TERMINATED">TERMINATED</option>
              </select>
            </div>}
            <div>
              <label className="block text-[11px] font-semibold text-slate-700 mb-1">Date of Birth</label>
              <input
                type="date"
                value={editFormData.date_of_birth || ''}
                onChange={(e) => setEditFormData({ ...editFormData, date_of_birth: e.target.value })}
                className={`w-full px-2.5 py-1.5 border rounded-lg ${
                  editFormData.date_of_birth && getAgeInfo(editFormData.date_of_birth).isUnderage
                    ? 'border-rose-400 bg-rose-50/30'
                    : 'border-slate-300'
                }`}
              />
            </div>
            <div>
              <label className="block text-[11px] font-semibold text-slate-700 mb-1">Joining Date</label>
              <input
                type="date"
                value={editFormData.joining_date || ''}
                onChange={(e) => setEditFormData({ ...editFormData, joining_date: e.target.value })}
                className="w-full px-2.5 py-1.5 border border-slate-300 rounded-lg"
              />
            </div>
          </div>

          {editFormData.date_of_birth && (() => {
            const ageInfo = getAgeInfo(editFormData.date_of_birth);
            return ageInfo.isUnderage ? (
              <div className="p-2.5 rounded-lg bg-rose-50 border border-rose-300 text-rose-900 text-xs flex items-start gap-2 shadow-xs">
                <AlertTriangle className="w-4 h-4 text-rose-600 shrink-0 mt-0.5" />
                <div>
                  <span className="font-bold">{ageInfo.label}</span>
                  <p className="mt-0.5 text-[11px] text-rose-700">{ageInfo.text}</p>
                </div>
              </div>
            ) : (
              <div className="p-2 rounded-lg bg-emerald-50 border border-emerald-200 text-emerald-900 text-xs flex items-center justify-between">
                <div className="flex items-center gap-1.5 font-medium">
                  <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0" />
                  <span>{ageInfo.label}</span>
                </div>
                <span className="text-[10px] text-emerald-700 font-bold uppercase tracking-wider">
                  Legal Working Age (18+)
                </span>
              </div>
            );
          })()}

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-[11px] font-semibold text-slate-700 mb-1">Salary Type</label>
              <select
                value={editFormData.salary_type || 'MONTHLY'}
                onChange={(e) => setEditFormData({ ...editFormData, salary_type: e.target.value })}
                className="w-full px-2.5 py-1.5 border border-slate-300 rounded-lg bg-white"
              >
                <option value="MONTHLY">Monthly Salary</option>
                <option value="HOURLY">Hourly Wage</option>
                <option value="DAILY">Daily Wage</option>
                <option value="WEEKLY">Weekly Wage</option>
              </select>
            </div>
            <div>
              <label className="block text-[11px] font-semibold text-slate-700 mb-1">
                {editFormData.salary_type === 'HOURLY'
                  ? 'Hourly Wage Rate (₹/hr)'
                  : editFormData.salary_type === 'DAILY'
                  ? 'Daily Wage Rate (₹/day)'
                  : editFormData.salary_type === 'WEEKLY'
                  ? 'Weekly Wage Rate (₹/wk)'
                  : 'Base Monthly Salary (₹)'}
              </label>
              <input
                type="number"
                step="0.01"
                placeholder={
                  editFormData.salary_type === 'HOURLY'
                    ? 'e.g. 250'
                    : editFormData.salary_type === 'DAILY'
                    ? 'e.g. 800'
                    : 'e.g. 45000'
                }
                value={editFormData.base_salary ?? ''}
                onChange={(e) => setEditFormData({ ...editFormData, base_salary: e.target.value })}
                className="w-full px-2.5 py-1.5 border border-slate-300 rounded-lg"
              />
            </div>
          </div>

          <div className="pt-3 border-t border-slate-200 flex items-center justify-between gap-2">

            <div className="flex items-center gap-2 ml-auto">
              <button
                type="button"
                onClick={() => setEditModalEmp(null)}
                className="px-3 py-1.5 text-zinc-600  hover:bg-zinc-100  rounded-lg font-semibold"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={submitting || (editFormData.date_of_birth && getAgeInfo(editFormData.date_of_birth).isUnderage)}
                className="px-4 py-1.5 bg-zinc-950 hover:bg-black text-white    rounded-lg font-bold disabled:opacity-50 disabled:cursor-not-allowed"
              >
                {submitting ? 'Saving...' : 'Save Changes'}
              </button>
            </div>
          </div>
        </form>
      </Modal>

      {/* MODAL 3: Import Excel / CSV Modal */}
      <Modal
        isOpen={showImportModal}
        onClose={() => setShowImportModal(false)}
        title="Import Employees from Excel / CSV"
      >
        <form onSubmit={handleImportSubmit} className="space-y-4 text-xs">
          <div className="p-3 bg-zinc-50  rounded-xl border border-zinc-200  space-y-2">
            <div className="flex items-center justify-between">
              <span className="font-bold text-zinc-900  flex items-center gap-1.5">
                <FileSpreadsheet className="w-4 h-4 text-zinc-700 " />
                Excel Batch Onboarding Template
              </span>
              <button
                type="button"
                onClick={handleDownloadTemplate}
                className="text-[11px] font-bold text-zinc-900  hover:underline flex items-center gap-1"
              >
                <Download className="w-3 h-3" />
                Download Sample Template (.xlsx)
              </button>
            </div>
            <p className="text-[11px] text-zinc-600  leading-relaxed">
              Upload an Excel (.xlsx/.xls) or CSV sheet. Standard columns: <strong>First Name, Last Name, Email, Phone, Branch, Department, Designation, Joining Date, Base Salary</strong>.
            </p>
          </div>

          <div className="border-2 border-dashed border-zinc-300  hover:border-zinc-900  rounded-xl p-6 text-center transition-colors bg-zinc-50/50 ">
            <input
              type="file"
              accept=".xlsx,.xls,.csv"
              onChange={(e) => setImportFile(e.target.files?.[0] || null)}
              className="hidden"
              id="excel-file-input"
            />
            <label htmlFor="excel-file-input" className="cursor-pointer space-y-2 block">
              <Upload className="w-8 h-8 text-zinc-400 mx-auto" />
              <p className="font-semibold text-zinc-800 ">
                {importFile ? importFile.name : 'Click or drag Excel/CSV file here'}
              </p>
              <p className="text-[11px] text-zinc-400">Supports .xlsx, .xls, and .csv files</p>
            </label>
          </div>

          {importResult && (
            <div className="p-3 rounded-xl border border-zinc-200  bg-zinc-50  text-zinc-900  text-xs space-y-1">
              <p className="font-bold flex items-center gap-1.5">
                <CheckCircle2 className="w-4 h-4 text-zinc-900 " />
                {importResult.message}
              </p>
              {importResult.errors?.length > 0 && (
                <div className="mt-2 text-[11px] text-zinc-800  bg-zinc-100  p-2 rounded border border-zinc-300  max-h-28 overflow-y-auto">
                  <p className="font-semibold mb-1">Warnings / Skipped rows:</p>
                  <ul className="list-disc pl-4 space-y-0.5">
                    {importResult.errors.map((err, i) => (
                      <li key={i}>{err}</li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          )}

          <div className="pt-3 border-t border-zinc-200  flex items-center justify-end gap-2">
            <button
              type="button"
              onClick={() => setShowImportModal(false)}
              className="px-3 py-1.5 text-zinc-600  hover:bg-zinc-100  rounded-lg font-semibold"
            >
              {importResult ? 'Close' : 'Cancel'}
            </button>
            <button
              type="submit"
              disabled={importing || !importFile}
              className="px-4 py-1.5 bg-zinc-950 hover:bg-black disabled:opacity-50 text-white    rounded-lg font-bold flex items-center gap-1.5"
            >
              <Upload className="w-3.5 h-3.5" />
              <span>{importing ? 'Processing File...' : 'Upload & Import Employees'}</span>
            </button>
          </div>
        </form>
      </Modal>

      {/* MODAL 4: Add Employee Modal (Professional Multi-Section Form) */}
      <Modal
        isOpen={showModal}
        onClose={() => setShowModal(false)}
        title="Onboard New Employee"
        subtitle="Fill in candidate credentials, designate role & branch, and configure compensation."
        maxWidth="max-w-2xl sm:max-w-3xl"
      >
        {(() => {
          const onboardAgeInfo = getAgeInfo(formData.date_of_birth);
          const isUnderage = Boolean(formData.date_of_birth && onboardAgeInfo.isUnderage);

          return (
            <div className="space-y-4 max-h-[75vh] overflow-y-auto pr-1 text-xs">
              {/* 1. Personal & Identity */}
              <div className="p-3.5 bg-zinc-50/70 border border-zinc-200/80 rounded-xl space-y-3">
                <div className="flex items-center gap-1.5 text-zinc-900 font-bold text-[11px] uppercase tracking-wider">
                  <UserPlus className="w-3.5 h-3.5 text-zinc-700" />
                  <span>1. Personal &amp; Demographics</span>
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <label className="block text-[11px] font-semibold">Employee ID
              <input className="mt-1 block w-full rounded-lg border p-2" maxLength={50} placeholder="Automatic company ID"
                value={formData.employee_code || ''} onChange={e => setFormData({ ...formData, employee_code: e.target.value })} />
            </label>
                  <div>
                    <label className="block text-[11px] font-semibold text-zinc-700 mb-1">First Name *</label>
                    <input
                      type="text"
                      placeholder="e.g. Anjali"
                      required
                      value={formData.first_name}
                      onChange={(e) => setFormData({ ...formData, first_name: e.target.value })}
                      className="w-full px-3 py-1.5 border border-zinc-200 rounded-lg bg-white text-zinc-900 placeholder:text-zinc-400 focus:outline-none focus:ring-1 focus:ring-zinc-900 transition-colors"
                    />
                  </div>
                  <div>
                    <label className="block text-[11px] font-semibold text-zinc-700 mb-1">Last Name</label>
                    <input
                      type="text"
                      placeholder="e.g. Sharma"
                      value={formData.last_name}
                      onChange={(e) => setFormData({ ...formData, last_name: e.target.value })}
                      className="w-full px-3 py-1.5 border border-zinc-200 rounded-lg bg-white text-zinc-900 placeholder:text-zinc-400 focus:outline-none focus:ring-1 focus:ring-zinc-900 transition-colors"
                    />
                  </div>
                  <div>
                    <label className="block text-[11px] font-semibold text-zinc-700 mb-1">Gender</label>
                    <select
                      value={formData.gender}
                      onChange={(e) => setFormData({ ...formData, gender: e.target.value })}
                      className="w-full px-2.5 py-1.5 border border-zinc-200 rounded-lg bg-white text-zinc-900 focus:outline-none focus:ring-1 focus:ring-zinc-900 font-medium transition-colors"
                    >
                      <option value="PREFER_NOT_TO_SAY">Prefer Not to Say</option>
                      <option value="FEMALE">Female</option>
                      <option value="MALE">Male</option>
                      <option value="OTHER">Other</option>
                    </select>
                  </div>
                  <div>
                    <label className="block text-[11px] font-semibold text-zinc-700 mb-1">Date of Birth *</label>
                    <input
                      type="date"
                      title="Date of Birth"
                      value={formData.date_of_birth}
                      onChange={(e) => setFormData({ ...formData, date_of_birth: e.target.value })}
                      className={`w-full px-3 py-1.5 border rounded-lg bg-white text-zinc-900 focus:outline-none focus:ring-1 transition-colors ${
                        isUnderage
                          ? 'border-rose-400 focus:ring-rose-500 bg-rose-50/20'
                          : 'border-zinc-200 focus:ring-zinc-900'
                      }`}
                    />
                  </div>
                </div>

                {/* Live Age Display & Legal Working Age Validation Card */}
                {formData.date_of_birth && (
                  <div className="pt-1">
                    {onboardAgeInfo.isUnderage ? (
                      <div className="p-3 rounded-lg bg-rose-50 border border-rose-300 text-rose-950 text-xs shadow-xs">
                        <div className="flex items-start gap-2.5">
                          <AlertTriangle className="w-4 h-4 text-rose-600 shrink-0 mt-0.5" />
                          <div className="space-y-1">
                            <div className="flex items-center gap-2 flex-wrap">
                              <span className="font-bold text-rose-950 text-xs">
                                Age: {onboardAgeInfo.age !== null ? `${onboardAgeInfo.age} years old` : 'Invalid Date'}
                              </span>
                              <span className="px-2 py-0.5 bg-rose-200 text-rose-800 text-[9px] rounded font-bold uppercase tracking-wider">
                                Underage &bull; Illegal to Employ
                              </span>
                            </div>
                            <p className="text-[11px] text-rose-700 leading-relaxed">
                              Employing workers under 18 years of age is strictly prohibited under child labor prevention laws. Candidate cannot be onboarded into the organization.
                            </p>
                          </div>
                        </div>
                      </div>
                    ) : (
                      <div className="flex items-center justify-between px-3 py-2 rounded-lg bg-emerald-50/90 border border-emerald-200 text-emerald-900 text-xs shadow-xs">
                        <div className="flex items-center gap-2">
                          <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0" />
                          <span className="font-semibold text-emerald-950">
                            Candidate Age: <strong>{onboardAgeInfo.age} years old</strong>
                          </span>
                        </div>
                        <span className="px-2 py-0.5 bg-emerald-100 text-emerald-800 text-[10px] rounded-md font-bold uppercase tracking-wider">
                          Legal Working Age (18+)
                        </span>
                      </div>
                    )}
                  </div>
                )}
              </div>

              {/* 2. Contact Information */}
              <div className="p-3.5 bg-zinc-50/70 border border-zinc-200/80 rounded-xl space-y-3">
                <div className="flex items-center gap-1.5 text-zinc-900 font-bold text-[11px] uppercase tracking-wider">
                  <Mail className="w-3.5 h-3.5 text-zinc-700" />
                  <span>2. Contact Details</span>
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <div>
                    <label className="block text-[11px] font-semibold text-zinc-700 mb-1">Work Email Address *</label>
                    <input
                      type="email"
                      placeholder="employee@company.com"
                      required
                      value={formData.email}
                      onChange={(e) => setFormData({ ...formData, email: e.target.value })}
                      className="w-full px-3 py-1.5 border border-zinc-200 rounded-lg bg-white text-zinc-900 placeholder:text-zinc-400 focus:outline-none focus:ring-1 focus:ring-zinc-900 transition-colors"
                    />
                  </div>
                  <div>
                    <label className="block text-[11px] font-semibold text-zinc-700 mb-1">Phone Number</label>
                    <input
                      type="tel"
                      placeholder="+91 98765 43210"
                      value={formData.phone}
                      onChange={(e) => setFormData({ ...formData, phone: e.target.value })}
                      className="w-full px-3 py-1.5 border border-zinc-200 rounded-lg bg-white text-zinc-900 placeholder:text-zinc-400 focus:outline-none focus:ring-1 focus:ring-zinc-900 transition-colors"
                    />
                  </div>
                  <div>
                    <label className="block text-[11px] font-semibold text-zinc-700 mb-1">City</label>
                    <input
                      type="text"
                      placeholder="e.g. Noida / Mumbai"
                      value={formData.city}
                      onChange={(e) => setFormData({ ...formData, city: e.target.value })}
                      className="w-full px-3 py-1.5 border border-zinc-200 rounded-lg bg-white text-zinc-900 placeholder:text-zinc-400 focus:outline-none focus:ring-1 focus:ring-zinc-900 transition-colors"
                    />
                  </div>
                  <div>
                    <label className="block text-[11px] font-semibold text-zinc-700 mb-1">Residential Address</label>
                    <input
                      type="text"
                      placeholder="Street address, building, locality"
                      value={formData.address}
                      onChange={(e) => setFormData({ ...formData, address: e.target.value })}
                      className="w-full px-3 py-1.5 border border-zinc-200 rounded-lg bg-white text-zinc-900 placeholder:text-zinc-400 focus:outline-none focus:ring-1 focus:ring-zinc-900 transition-colors"
                    />
                  </div>
                </div>
              </div>

              {/* 3. Role & Organizational Placement */}
              <div className="p-3.5 bg-zinc-50/70 border border-zinc-200/80 rounded-xl space-y-3">
                <div className="flex items-center gap-1.5 text-zinc-900 font-bold text-[11px] uppercase tracking-wider">
                  <Briefcase className="w-3.5 h-3.5 text-zinc-700" />
                  <span>3. Employment &amp; Placement</span>
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                  <div>
                    <label className="block text-[11px] font-semibold text-zinc-700 mb-1">Employment Type</label>
                    <select
                      value={formData.employment_type}
                      onChange={(e) => setFormData({ ...formData, employment_type: e.target.value })}
                      className="w-full px-2.5 py-1.5 border border-zinc-200 rounded-lg bg-white text-zinc-900 focus:outline-none focus:ring-1 focus:ring-zinc-900 font-medium transition-colors"
                    >
                      <option value="FULL_TIME">Full Time</option>
                      <option value="PART_TIME">Part Time</option>
                      <option value="CONTRACT">Contract</option>
                      <option value="INTERN">Intern</option>
                    </select>
                  </div>
                  <div>
                    <label className="block text-[11px] font-semibold text-zinc-700 mb-1">Salary Type</label>
                    <select
                      value={formData.salary_type}
                      onChange={(e) => setFormData({ ...formData, salary_type: e.target.value })}
                      className="w-full px-2.5 py-1.5 border border-zinc-200 rounded-lg bg-white text-zinc-900 focus:outline-none focus:ring-1 focus:ring-zinc-900 font-medium transition-colors"
                    >
                      <option value="MONTHLY">Monthly Salary</option>
                      <option value="HOURLY">Hourly Wage</option>
                      <option value="DAILY">Daily Wage</option>
                      <option value="WEEKLY">Weekly Wage</option>
                    </select>
                  </div>
                  <div>
                    <label className="block text-[11px] font-semibold text-zinc-700 mb-1">Joining Date *</label>
                    <input
                      type="date"
                      required
                      value={formData.joining_date}
                      onChange={(e) => setFormData({ ...formData, joining_date: e.target.value })}
                      className="w-full px-2.5 py-1.5 border border-zinc-200 rounded-lg bg-white text-zinc-900 focus:outline-none focus:ring-1 focus:ring-zinc-900 transition-colors"
                    />
                  </div>
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 pt-1">
                  <div>
                    <label className="block text-[11px] font-semibold text-zinc-700 mb-1">Branch</label>
                    <select
                      value={formData.branch || ''}
                      disabled={branches.length === 1}
                      onChange={(e) => setFormData({ ...formData, branch: e.target.value })}
                      className="w-full px-2.5 py-1.5 border border-zinc-200 rounded-lg bg-white disabled:bg-zinc-100 disabled:text-zinc-600 text-zinc-900 focus:outline-none focus:ring-1 focus:ring-zinc-900 font-medium transition-colors"
                    >
                      {branches.length > 1 && <option value="">Default Branch</option>}
                      {branches.map((b) => (
                        <option key={b.id} value={b.id}>
                          {b.name}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div>
                    <label className="block text-[11px] font-semibold text-zinc-700 mb-1">Department</label>
                    <select
                      value={formData.department}
                      onChange={(e) => setFormData({ ...formData, department: e.target.value })}
                      className="w-full px-2.5 py-1.5 border border-zinc-200 rounded-lg bg-white text-zinc-900 focus:outline-none focus:ring-1 focus:ring-zinc-900 font-medium transition-colors"
                    >
                      <option value="">Select Department</option>
                      {departments.map((d) => (
                        <option key={d.id} value={d.id}>
                          {d.name}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div>
                    <label className="block text-[11px] font-semibold text-zinc-700 mb-1">Designation (optional)</label>
                    <select
                      value={formData.designation}
                      onChange={(e) => setFormData({ ...formData, designation: e.target.value })}
                      className="w-full px-2.5 py-1.5 border border-zinc-200 rounded-lg bg-white text-zinc-900 focus:outline-none focus:ring-1 focus:ring-zinc-900 font-medium transition-colors"
                    >
                      <option value="">Select Designation</option>
                      {designations.map((g) => (
                        <option key={g.id} value={g.id}>
                          {g.name}
                        </option>
                      ))}
                    </select>
                  </div>
                </div>
              </div>

              {/* 4. Compensation & Shift Assignment */}
              <div className="p-3.5 bg-zinc-50/70 border border-zinc-200/80 rounded-xl space-y-3">
                <div className="flex items-center gap-1.5 text-zinc-900 font-bold text-[11px] uppercase tracking-wider">
                  <CreditCard className="w-3.5 h-3.5 text-zinc-700" />
                  <span>
                    4.{' '}
                    {formData.salary_type === 'HOURLY'
                      ? 'Hourly Wage Rate & Shift Assignment'
                      : formData.salary_type === 'DAILY'
                      ? 'Daily Wage Rate & Shift Assignment'
                      : formData.salary_type === 'WEEKLY'
                      ? 'Weekly Wage Rate & Shift Assignment'
                      : 'Salary Structure & Shift Assignment'}
                  </span>
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <div>
                    <label className="block text-[11px] font-semibold text-zinc-700 mb-1">
                      {formData.salary_type === 'HOURLY'
                        ? 'Hourly Wage Rate (₹/hr) *'
                        : formData.salary_type === 'DAILY'
                        ? 'Daily Wage Rate (₹/day) *'
                        : formData.salary_type === 'WEEKLY'
                        ? 'Weekly Wage Rate (₹/wk) *'
                        : 'Base Monthly Salary (₹) *'}
                    </label>
                    <input
                      type="number"
                      step="0.01"
                      placeholder={
                        formData.salary_type === 'HOURLY'
                          ? 'e.g. 250.00'
                          : formData.salary_type === 'DAILY'
                          ? 'e.g. 800.00'
                          : formData.salary_type === 'WEEKLY'
                          ? 'e.g. 8500.00'
                          : 'e.g. 45000.00'
                      }
                      value={formData.base_salary}
                      onChange={(e) => setFormData({ ...formData, base_salary: e.target.value })}
                      className="w-full px-3 py-1.5 border border-zinc-200 rounded-lg bg-white text-zinc-900 placeholder:text-zinc-400 focus:outline-none focus:ring-1 focus:ring-zinc-900 transition-colors"
                    />
                    <span className="block text-[10px] text-zinc-500 mt-1">
                      {formData.salary_type === 'HOURLY' &&
                        'Wage per hour (₹ / hr). Payroll is dynamically computed from tracked shift hours.'}
                      {formData.salary_type === 'DAILY' &&
                        'Wage per day (₹ / day). Payroll is computed from total present days.'}
                      {formData.salary_type === 'WEEKLY' &&
                        'Wage per week (₹ / wk). Payroll is computed weekly.'}
                      {formData.salary_type === 'MONTHLY' &&
                        'Fixed gross base monthly salary for official monthly payroll.'}
                    </span>
                  </div>
                  {hasPermission('shift.assign') && (
                    <ShiftSelect shifts={shifts} value={formData.shift_id} onChange={(shift_id) => setFormData({ ...formData, shift_id })} />
                  )}
                </div>
              </div>

              {/* 5. Statutory Documents & Account Provisioning */}
              <div className="p-3.5 bg-zinc-50/70 border border-zinc-200/80 rounded-xl space-y-3">
                <div className="flex items-center gap-1.5 text-zinc-900 font-bold text-[11px] uppercase tracking-wider">
                  <FileText className="w-3.5 h-3.5 text-zinc-700" />
                  <span>5. Identification &amp; Account Provisioning</span>
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <div>
                    <label className="block text-[11px] font-semibold text-zinc-700 mb-1">PAN Card Number</label>
                    <input
                      type="text"
                      placeholder="e.g. ABCDE1234F"
                      value={formData.pan_number}
                      onChange={(e) => setFormData({ ...formData, pan_number: e.target.value })}
                      className="w-full px-3 py-1.5 border border-zinc-200 rounded-lg bg-white text-zinc-900 placeholder:text-zinc-400 focus:outline-none focus:ring-1 focus:ring-zinc-900 uppercase transition-colors"
                    />
                  </div>
                  <div>
                    <label className="block text-[11px] font-semibold text-zinc-700 mb-1">Aadhaar Card Number</label>
                    <input
                      type="text"
                      placeholder="e.g. 1234 5678 9012"
                      value={formData.aadhaar_number}
                      onChange={(e) => setFormData({ ...formData, aadhaar_number: e.target.value })}
                      className="w-full px-3 py-1.5 border border-zinc-200 rounded-lg bg-white text-zinc-900 placeholder:text-zinc-400 focus:outline-none focus:ring-1 focus:ring-zinc-900 transition-colors"
                    />
                  </div>
                </div>

                <p className="text-xs text-zinc-500">Saving this employee creates a personnel record. The company owner can link a login from Create account.</p>
              </div>

              {hasPermission('employee.view_bank') && (
                <fieldset className="rounded-xl border border-zinc-200 bg-white p-4">
                  <legend className="px-1 text-xs font-semibold">Bank details (optional)</legend>
                  <div className="grid gap-3 sm:grid-cols-3">
                    {[['bank_name', 'Bank name'], ['bank_account_number', 'Account number'], ['bank_ifsc_code', 'IFSC code']].map(([key, label]) => (
                      <label key={key} className="text-xs font-semibold text-zinc-700">
                        {label}
                        <input value={formData[key] || ''} onChange={(e) => setFormData({ ...formData, [key]: e.target.value })}
                          className="mt-1 w-full rounded-lg border border-zinc-300 bg-white px-3 py-2 font-normal text-zinc-900" />
                      </label>
                    ))}
                  </div>
                </fieldset>
              )}
              <OnboardingProgress steps={{
                phone: formData.phone?.trim(),
                aadhaar: formData.aadhaar_number?.trim(),
                bank: ['bank_name', 'bank_account_number', 'bank_ifsc_code'].every((key) => formData[key]?.trim()),
              }} />

              {/* 4 Action Buttons */}
              <div className="pt-3 border-t border-zinc-200 flex flex-wrap items-center justify-end gap-2.5">
                <button
                  type="button"
                  onClick={() => setShowModal(false)}
                  className="px-3.5 py-2 text-xs font-semibold text-zinc-600 hover:bg-zinc-100 rounded-lg transition-colors cursor-pointer"
                >
                  Cancel
                </button>
                <button
                  type="button"
                  disabled={submitting || isUnderage}
                  onClick={() => submitEmployee('draft')}
                  className="px-3.5 py-2 text-xs font-semibold border border-zinc-300 text-zinc-800 hover:bg-zinc-100 rounded-lg disabled:opacity-50 disabled:cursor-not-allowed transition-colors cursor-pointer"
                >
                  Save as Draft
                </button>
                <button
                  type="button"
                  disabled={submitting || isUnderage}
                  onClick={() => submitEmployee('another')}
                  className="px-3.5 py-2 text-xs font-semibold border border-zinc-300 text-zinc-800 hover:bg-zinc-100 rounded-lg disabled:opacity-50 disabled:cursor-not-allowed transition-colors cursor-pointer"
                >
                  Save &amp; Add Another
                </button>
                <button
                  type="button"
                  disabled={submitting || isUnderage}
                  onClick={() => submitEmployee('save')}
                  className="px-5 py-2 text-xs font-bold bg-zinc-950 hover:bg-black text-white rounded-lg shadow-xs disabled:opacity-50 disabled:cursor-not-allowed transition-all flex items-center gap-1.5 cursor-pointer"
                >
                  {submitting ? (
                    'Saving Employee...'
                  ) : (
                    <>
                      <UserPlus className="w-3.5 h-3.5" />
                      <span>Save Employee</span>
                    </>
                  )}
                </button>
              </div>
            </div>
          );
        })()}
      </Modal>
    </div>
  );
};
