import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { ArrowUpRight, CheckCircle2, Eye, EyeOff, LockKeyhole, Mail, ShieldCheck, UserPlus, UserRound } from 'lucide-react';
import { PageHeader } from '../components/layout/PageHeader';
import { Card } from '../components/ui/Card';
import { Button } from '../components/ui/Button';
import { Input } from '../components/ui/Input';
import { Select } from '../components/ui/Select';
import { Loader } from '../components/ui/Loader';
import branchArt from '../assets/ash-branch.webp';
import api from '../api/client';
import { useAuth } from '../context/AuthContext';

const initial = { employee_id: undefined, first_name: '', last_name: '', email: '', role_id: '', branch_id: '', password: '', password_confirm: '' };
const control = 'min-w-0 min-h-[40px] sm:!text-sm';
const pair = 'grid min-w-0 gap-4 sm:grid-cols-2';

function SectionTitle({ icon: Icon, children }) {
  return <h2 className="flex items-center gap-2.5 text-base font-semibold tracking-tight text-zinc-950">
    <span className="rounded-lg bg-brand-50 p-2 text-brand-800"><Icon size={17} /></span>
    {children}
  </h2>;
}

function PasswordField({ id, label, value, onChange, mismatch = false }) {
  const [visible, setVisible] = useState(false);
  const Toggle = visible ? EyeOff : Eye;
  return <Input id={id} label={label} type={visible ? 'text' : 'password'}
    containerClassName="min-w-0" className={control} required autoComplete="new-password"
    minLength={12} maxLength={128} value={value} onChange={onChange}
    aria-invalid={!!mismatch} aria-describedby={mismatch ? 'match-error' : 'password-help'}
    rightElement={
      <button type="button" className="flex h-9 w-8 items-center justify-center rounded-md text-zinc-600 hover:text-zinc-950"
        aria-label={(visible ? 'Hide ' : 'Show ') + label.toLowerCase()} aria-pressed={visible}
        onClick={() => setVisible(v => !v)}><Toggle size={17} /></button>
    } />;
}

const scope = {
  HR_MANAGER: 'Company-wide HR access',
  ACCOUNTANT: 'Company-wide finance access',
  AUDITOR: 'Company-wide audit access',
  BRANCH_MANAGER: 'Assigned branch',
  SUPERVISOR: 'Team supervision',
  EMPLOYEE: 'Employee self-service',
  FIELD_EMPLOYEE: 'Field employee self-service',
};

export default function CreateAccount() {
  const { business } = useAuth();
  const businessId = business.id;
  const [options, setOptions] = useState(null);
  const [attempt, setAttempt] = useState(0);
  const [form, setForm] = useState(initial);
  const [error, setError] = useState('');
  const [created, setCreated] = useState(null);
  const [saving, setSaving] = useState(false);
  const [confirmTouched, setConfirmTouched] = useState(false);
  const mismatch = confirmTouched && form.password !== form.password_confirm;
  const selected = options?.employees.find(e => e.id === form.employee_id);
  const role = options?.roles.find(r => r.id === form.role_id);
  const branch = options?.branches.find(b => b.id === form.branch_id);

  useEffect(() => {
    const controller = new AbortController();
    setOptions(null);
    setError('');
    setCreated(null);
    setForm(initial);
    api.get('/auth/register/', { businessId, signal: controller.signal }).then(({ data }) => {
      if (controller.signal.aborted) return;
      setOptions(data.data);
      if (data.data.branches.length === 1) setForm({ ...initial, branch_id: data.data.branches[0].id });
    }).catch(() => {
      if (!controller.signal.aborted) setError('Unable to load account options. Check your company access.');
    });
    return () => controller.abort();
  }, [businessId, attempt]);

  function selectEmployee(id) {
    const employee = options.employees.find(e => e.id === id);
    setError('');
    setConfirmTouched(false);
    setForm({
      ...initial, employee_id: employee?.id, first_name: employee?.first_name || '',
      last_name: employee?.last_name || '', email: employee?.email || '',
      branch_id: employee?.branch_id || (options.branches.length === 1 ? options.branches[0].id : ''),
    });
  }

  async function submit(event) {
    event.preventDefault();
    if (saving || !role || !branch) return;
    if (!form.first_name.trim()) return setError('Enter a first name.');
    if (form.password !== form.password_confirm) {
      setConfirmTouched(true);
      document.getElementById('password_confirm')?.focus();
      return;
    }
    setSaving(true);
    setError('');
    try {
      const res = await api.post('/auth/register/', { ...form, email: form.email.trim().toLowerCase() }, { businessId });
      setCreated(res.data.data);
      setForm(initial);
    } catch (err) {
      const problem = err.response?.data?.error;
      const detail = Object.values(problem?.details || {}).flat()[0];
      setError(typeof detail === 'string' ? detail : problem?.message || 'Could not confirm account creation. Refresh the employee list before retrying.');
    } finally {
      setSaving(false);
    }
  }

  const change = key => event => {
    setError('');
    setForm({ ...form, [key]: event.target.value });
  };
  const unavailable = !options?.roles.length ? 'No roles are available. Check your role permissions.'
    : !options.branches.length ? 'Add an active branch before creating an account.'
    : selected?.branch_id && !branch ? 'This employee needs an active branch. Update their employee record first.' : '';

  return (
    <div className="space-y-5 text-zinc-900">
      <PageHeader title="Create account" description="Set up a team member's login and choose what they can access."
        actions={<Link to="/roles" className="inline-flex items-center gap-2 rounded-lg border border-zinc-300 bg-white px-3 py-2 text-xs font-semibold hover:bg-zinc-100">
          <ShieldCheck size={15} />Roles &amp; permissions<ArrowUpRight size={14} />
        </Link>} />

      {!options ? (error ? (
        <Card className="space-y-3 p-6 text-center">
          <p role="alert" className="text-sm text-red-700">{error}</p>
          <Button variant="secondary" onClick={() => setAttempt(attempt + 1)}>Retry</Button>
        </Card>
      ) : <Loader message="Loading roles and branches" />) : created ? (
        <Card className="p-6 sm:p-10">
          <div role="status" className="mx-auto max-w-lg space-y-4 text-center">
            <CheckCircle2 className="mx-auto text-brand-700" size={36} />
            <h2 className="break-words font-serif text-2xl">Account created for {created.email}</h2>
            <p className="text-sm font-medium">{created.employee_code} &middot; {created.role} &middot; {created.branch}</p>
            <p className="text-sm text-zinc-600">Share the login privately. You are still signed in as the owner.</p>
            <Button leftIcon={UserPlus} onClick={() => { setConfirmTouched(false); setAttempt(attempt + 1); }}>Create another account</Button>
          </div>
        </Card>
      ) : (
        <Card>
          <form onSubmit={submit} aria-busy={saving}>
            <fieldset disabled={saving} className="grid min-w-0 lg:grid-cols-[minmax(0,1.65fr)_minmax(18rem,1fr)]">
              <div className="min-w-0 divide-y divide-zinc-200 px-4 sm:px-6">
                <section className="space-y-4 py-5">
                  <SectionTitle icon={UserRound}>Employee details</SectionTitle>
                  <Select id="employee" label="Employee record" className={control}
                    value={form.employee_id || ''} onChange={e => selectEmployee(e.target.value)}>
                    <option value="">Create a new employee</option>
                    {options.employees.map(e => <option key={e.id} value={e.id}>{e.employee_code} &middot; {e.first_name} {e.last_name}</option>)}
                  </Select>
                  <div className={pair}>
                    <Input id="first_name" label="First name" required maxLength={150} autoComplete="off" className={control}
                      placeholder="First name" disabled={!!selected} value={form.first_name} onChange={change('first_name')} />
                    <Input id="last_name" label="Last name" maxLength={150} autoComplete="off" className={control}
                      placeholder="Optional" disabled={!!selected} value={form.last_name} onChange={change('last_name')} />
                  </div>
                  <Input id="email" label="Work email" type="email" required maxLength={254} autoComplete="off" leftIcon={Mail}
                    className={control} placeholder="name@company.com" disabled={!!selected?.email} value={form.email} onChange={change('email')} />
                </section>
                <section className="space-y-4 py-5">
                  <SectionTitle icon={LockKeyhole}>Login credentials</SectionTitle>
                  <div className={pair} key={form.employee_id || 'new'} onBlur={e => {
                    if (e.target.id === 'password_confirm' && form.password_confirm) setConfirmTouched(true);
                  }}>
                    <PasswordField id="password" label="Password" value={form.password} onChange={change('password')} />
                    <PasswordField id="password_confirm" label="Confirm password" value={form.password_confirm}
                      onChange={change('password_confirm')} mismatch={mismatch} />
                  </div>
                  <p id="password-help" className="text-xs text-zinc-600">Use at least 12 characters. Share the password privately.</p>
                  {mismatch && <p id="match-error" role="alert" className="text-xs font-medium text-red-700">Passwords must match.</p>}
                </section>
              </div>

              <section className="min-w-0 space-y-5 border-t border-zinc-200 bg-zinc-50/50 p-4 sm:p-6 lg:border-l lg:border-t-0">
                <SectionTitle icon={ShieldCheck}>Account access</SectionTitle>
                <div className="relative isolate overflow-hidden rounded-xl bg-zinc-950 px-4 py-5 text-white">
                  <img src={branchArt} alt="" className="absolute inset-y-0 right-0 -z-10 h-full w-1/2 object-cover opacity-25" />
                  <p className="text-2xs font-bold uppercase tracking-widest text-brand-200">Company</p>
                  <p className="mt-1 break-words font-serif text-xl leading-tight">{business.name}</p>
                </div>
                <Select id="role" label="Role" required className={control} value={form.role_id} onChange={change('role_id')}>
                  <option value="">Select a role</option>
                  {options.roles.map(r => <option key={r.id} value={r.id}>{r.name}{r.custom ? ' (custom)' : ''}</option>)}
                </Select>
                <Select id="branch" label="Branch" required className={control} disabled={!!selected?.branch_id}
                  value={form.branch_id} onChange={change('branch_id')}>
                  <option value="">Select a branch</option>
                  {options.branches.map(b => <option key={b.id} value={b.id}>{b.name}</option>)}
                </Select>
                <div aria-live="polite" className="space-y-1.5 border-t border-zinc-200 pt-4 text-sm leading-relaxed">
                  <p className="font-semibold">{role ? (role.code === 'BRANCH_MANAGER' && branch ? 'Branch access for ' + branch.name : scope[role.code] || role.name) : 'Choose a role to review access'}</p>
                  <p className="text-zinc-600">{selected ? 'This login will link to employee ' + selected.employee_code + '.' : 'A new employee record will be created with today as the joining date.'}</p>
                </div>
              </section>
            </fieldset>
            <div className="flex flex-col gap-3 border-t border-zinc-200 px-4 py-4 sm:flex-row sm:items-center sm:justify-between sm:px-6">
              {error || unavailable ? <p role="alert" className="text-sm text-red-700">{error || unavailable}</p>
                : <p className="text-xs text-zinc-600">Fields marked * are required.</p>}
              <Button type="submit" className="min-h-[42px] shrink-0" leftIcon={UserPlus} disabled={!!unavailable} isLoading={saving}>
                {saving ? 'Creating account…' : 'Create account'}
              </Button>
            </div>
          </form>
        </Card>
      )}
    </div>
  );
}
