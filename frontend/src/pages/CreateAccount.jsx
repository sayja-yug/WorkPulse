import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { CheckCircle2, UserPlus, ShieldCheck } from 'lucide-react';
import api from '../api/client';
import { useAuth } from '../context/AuthContext';

const initial = { first_name: '', last_name: '', email: '', role_id: '', branch_id: '', password: '', password_confirm: '' };
const input = 'mt-1.5 w-full rounded-lg border border-zinc-300 bg-white px-3 py-2.5 text-sm font-normal focus:border-zinc-900 focus:ring-1 focus:ring-zinc-900 outline-none disabled:bg-zinc-100';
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
    setForm({
      ...initial, employee_id: employee?.id, first_name: employee?.first_name || '',
      last_name: employee?.last_name || '', email: employee?.email || '',
      branch_id: employee?.branch_id || (options.branches.length === 1 ? options.branches[0].id : ''),
    });
  }

  async function submit(event) {
    event.preventDefault();
    if (saving || !role || !branch) return;
    if (form.password !== form.password_confirm) return setError('Passwords must match.');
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

  const field = (key, title, type = 'text', disabled = false) => (
    <label className="block text-xs font-semibold">{title}
      <input className={input} type={type} required={key !== 'last_name'} disabled={disabled}
        autoComplete={type === 'password' ? 'new-password' : 'off'}
        minLength={type === 'password' ? 12 : undefined} maxLength={type === 'email' ? 254 : type === 'password' ? 128 : 150}
        value={form[key]} onChange={e => setForm({ ...form, [key]: e.target.value })} />
    </label>
  );

  return <div className="mx-auto max-w-4xl space-y-5 text-zinc-900">
    <header>
      <p className="text-xs font-semibold text-zinc-500">{business.name} · Owner settings</p>
      <h1 className="mt-1 flex items-center gap-2 text-2xl font-bold"><UserPlus size={22} />Create account</h1>
      <p className="mt-1 text-sm text-zinc-600">Give a team member access to this company.</p>
    </header>
    {!options ? (error ? <div role="alert">{error} <button className="underline" onClick={() => setAttempt(attempt + 1)}>Retry</button></div> : <p>Loading roles and branches…</p>) :
      created ? <section role="status" className="rounded-xl border border-emerald-200 bg-emerald-50 p-6 space-y-3">
        <CheckCircle2 className="text-emerald-700" />
        <h2 className="font-semibold">Account created for {created.email}</h2>
        <p className="text-sm">{created.employee_code} · {created.role} · {created.branch}</p>
        <p className="text-sm">Share the login privately. You are still signed in as the owner.</p>
        <button className="rounded-lg bg-zinc-950 text-white px-4 py-2 text-sm" onClick={() => setAttempt(attempt + 1)}>Create another account</button>
      </section> :
      <form onSubmit={submit} className="grid gap-5 lg:grid-cols-3 items-start">
        <fieldset disabled={saving} className="lg:col-span-2 min-w-0 rounded-xl border border-zinc-200 bg-white p-5 space-y-5">
          <label className="block text-xs font-semibold">Employee record
            <select className={input} value={form.employee_id || ''} onChange={e => selectEmployee(e.target.value)}>
              <option value="">Create a new employee</option>
              {options.employees.map(e => <option key={e.id} value={e.id}>{e.employee_code} · {e.first_name} {e.last_name}</option>)}
            </select>
          </label>
          <div className="grid gap-4 sm:grid-cols-2">
            {field('first_name', 'First name', 'text', !!selected)}
            {field('last_name', 'Last name (optional)', 'text', !!selected)}
          </div>
          {field('email', 'Work email', 'email', !!selected?.email)}
          <div className="grid gap-4 sm:grid-cols-2">
            <label className="text-xs font-semibold">Role
              <select required className={input} value={form.role_id} onChange={e => setForm({ ...form, role_id: e.target.value })}>
                <option value="">Select role</option>
                {options.roles.map(r => <option key={r.id} value={r.id}>{r.name}{r.custom ? ' (custom)' : ''}</option>)}
              </select>
            </label>
            <label className="text-xs font-semibold">Branch
              <select required className={input} disabled={!!selected?.branch_id && !!branch} value={form.branch_id} onChange={e => setForm({ ...form, branch_id: e.target.value })}>
                <option value="">Select branch</option>
                {options.branches.map(b => <option key={b.id} value={b.id}>{b.name}</option>)}
              </select>
            </label>
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            {field('password', 'Password (12+ characters)', 'password')}
            {field('password_confirm', 'Confirm password', 'password')}
          </div>
          {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
          <button disabled={saving || !role || !branch} className="w-full rounded-lg bg-zinc-950 py-3 text-sm font-semibold text-white disabled:opacity-50">{saving ? 'Creating…' : 'Create account'}</button>
        </fieldset>
        <aside className="rounded-xl border border-zinc-200 bg-white p-5 text-sm space-y-3">
          <h2 className="flex gap-2 items-center font-semibold"><ShieldCheck size={18}/>Account access</h2>
          <p>{role ? scope[role.code] || 'Custom company permissions' : 'Choose a role to review access.'}</p>
          <p className="text-zinc-600">{selected ? 'This login will use the selected employee record.' : 'A new employee record will be created with today as the joining date.'}</p>
          <Link className="block underline font-medium" to="/roles">Manage roles and permissions</Link>
        </aside>
      </form>}
  </div>;
}
