import React, { useEffect, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import api from '../api/client';
import { useRecordPage } from '../hooks/usePayrollPage';
import { Pagination } from '../components/ui/Pagination';
import { ShieldCheck, Plus, Key } from 'lucide-react';
import { Loader } from '../components/ui/Loader';
import { Badge } from '../components/ui/Badge';
import { Modal } from '../components/ui/Modal';

async function listAll(path, businessId) {
  const rows = [];
  for (let page = 1; ; page++) {
    const { data } = await api.get(path, { businessId, params: { page, page_size: 100 } });
    rows.push(...(data.results || data.data || data));
    if (!data.next) return rows;
  }
}

export const RolesPermissions = () => {
  const { business } = useAuth();
  return <CompanyRoles key={business?.id} />;
};

const CompanyRoles = () => {
  const { business, hasRole, hasPermission, permissions: ownPermissions } = useAuth();
  const businessId = business?.id;
  const canCreate = !!businessId && hasRole('BUSINESS_OWNER') && hasPermission('role.create');
  const [params, setParams] = useSearchParams();
  const [selected, setSelected] = useState([]);
  const [search, setSearch] = useState('');
  const [error, setError] = useState('');
  const [status, setStatus] = useState('');
  const canDelegate = !!businessId && hasRole('BUSINESS_OWNER') && hasPermission('role.assign');
  const grants = useRecordPage('/auth/member-grants/', canDelegate);
  const members = grants.rows;
  const [selectedId, setSelectedId] = useState('');
  const [draft, setDraft] = useState([]);
  const [notice, setNotice] = useState('');
  useEffect(() => {
    setSelectedId('');
    setDraft([]);
    setNotice('');
    setSelected([]);
  }, [canDelegate, businessId]);
  const saveGrants = async () => {
    setSubmitting(true);
    try {
      await api.patch('/auth/member-grants/', { user_id: selectedId, permissions: draft }, { businessId });
      grants.refresh();
      setSelectedId('');
      setNotice('Permissions saved.');
    } catch { setNotice('Unable to save permissions.'); }
    finally { setSubmitting(false); }
  };
  const [roles, setRoles] = useState([]);
  const [permissions, setPermissions] = useState([]);
  const [loading, setLoading] = useState(true);
  const [showModal, setShowModal] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [roleForm, setRoleForm] = useState({ name: '', code: '', description: '' });

  const fetchRbac = async () => {
    try {
      setLoading(true);
      const [allRoles, allPermissions] = await Promise.all([
        listAll('/auth/roles/', businessId),
        listAll('/auth/permissions/', businessId),
      ]);
      setRoles(allRoles);
      setPermissions(allPermissions);
    } catch {
      setError('Unable to load roles and permissions. Refresh the page to try again.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (businessId) fetchRbac();
  }, [businessId]);

  useEffect(() => {
    if (!params.has('setup')) return;
    if (canCreate && params.get('setup') === businessId) setShowModal(true);
    else setStatus('Check your active company before creating a role.');
    setParams({}, { replace: true });
  }, [params, canCreate, businessId, setParams]);

  const close = () => {
    setShowModal(false);
    setRoleForm({ name: '', code: '', description: '' });
    setSearch('');
    setSelected([]);
    setError('');
  };

  const handleCreateRole = async (e) => {
    e.preventDefault();
    if (!canCreate || submitting || !selected.length || !roleForm.name.trim()) return;
    try {
      setSubmitting(true);
      await api.post('/auth/roles/create/', {
        ...roleForm, name: roleForm.name.trim(), code: roleForm.code.toUpperCase(),
        permission_ids: selected,
      }, { businessId });
      setStatus(roleForm.name.trim() + ' created for ' + business.name + ' with ' + selected.length + ' permissions.');
      close();
      fetchRbac();
    } catch (err) {
      const data = err.response?.data;
      setError(data?.error?.message || data?.code?.[0] || 'Could not save the role. Check the code and refresh your company access.');
    } finally {
      setSubmitting(false);
    }
  };

  if (!businessId) return <p>Select a company to manage its roles.</p>;
  return (
    <div className="space-y-6">
      {status && <p role="status" className="text-sm font-medium">{status}</p>}
      {!showModal && error && <p role="alert">{error}</p>}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h2 className="text-xl font-bold text-zinc-950 tracking-tight flex items-center gap-2">
            <ShieldCheck className="w-5 h-5 text-zinc-900" />
            <span>Roles &amp; Permissions (RBAC)</span>
          </h2>
          <p className="text-xs text-zinc-500 mt-0.5">
            Company &middot; {business.name}
          </p>
        </div>

        {canCreate && <button
          onClick={() => setShowModal(true)}
          className="flex items-center gap-2 px-4 py-2 bg-zinc-950 hover:bg-black text-white rounded-lg text-xs font-bold shadow-xs transition-colors cursor-pointer"
        >
          <Plus className="w-4 h-4" />
          <span>Create Custom Role</span>
        </button>}
      </div>

      {canDelegate && <section className="rounded-xl bg-white border border-zinc-200 p-5 space-y-4">
        <h2 className="font-semibold">Member permissions</h2>
        <label className="block text-sm">Company member
          <select className="block mt-1 rounded-lg border border-zinc-300 bg-white px-3 py-2" value={selectedId}
            onChange={event => {
              const id = event.target.value;
              setSelectedId(id);
              setDraft(members.find(m => m.id === id)?.permissions || []);
              setNotice('');
            }}>
            <option value="">Choose a member</option>
            {members.map(m => <option key={m.id} value={m.id}>{m.name} ({m.email})</option>)}
          </select>
        </label>
        {grants.error && <p role="alert">Unable to load company members.</p>}
        {grants.pagination && <Pagination {...grants.pagination} onPageChange={page => {
          setSelectedId('');
          setNotice('');
          grants.setPage(page);
        }} />}
        {selectedId && members.some(m => m.id === selectedId) && <><div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-2">
          {ownPermissions.filter(code => !code.startsWith('platform.')).sort().map(code => <label key={code} className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={draft.includes(code)} onChange={e => setDraft(prev => e.target.checked ? [...prev, code] : prev.filter(p => p !== code))}/>
            {permissions.find(p => p.code === code)?.name || code}
          </label>)}
        </div><button disabled={submitting} onClick={saveGrants} className="px-4 py-2 rounded-lg bg-zinc-950 text-white text-sm">Save permissions</button></>}
        {notice && <p role="status" className="text-sm">{notice}</p>}
      </section>}
      {loading ? (
        <Loader message="Loading RBAC roles and permissions..." />
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
          {/* Roles List */}
          <div className="bg-white  rounded-xl border border-zinc-200  shadow-xs overflow-hidden">
            <div className="p-4 border-b border-zinc-200  bg-zinc-50/50 ">
              <h3 className="text-xs font-bold text-zinc-950  uppercase tracking-wider">
                Configured Roles ({roles.length})
              </h3>
            </div>
            <div className="divide-y divide-zinc-200  max-h-[480px] overflow-y-auto">
              {roles.map((r) => (
                <div key={r.id} className="p-4 flex items-center justify-between hover:bg-zinc-50  transition-colors">
                  <div>
                    <p className="text-sm font-bold text-zinc-950 ">{r.name}</p>
                    <p className="text-[11px] font-mono text-zinc-600 ">{r.code}</p>
                    {r.description && <p className="text-xs text-zinc-500  mt-0.5">{r.description}</p>}
                  </div>
                  <Badge variant={r.is_system ? 'neutral' : 'default'}>
                    {r.is_system ? 'SYSTEM' : 'CUSTOM'}
                  </Badge>
                </div>
              ))}
            </div>
          </div>

          {/* Global Permissions Registry */}
          <div className="bg-white  rounded-xl border border-zinc-200  shadow-xs overflow-hidden">
            <div className="p-4 border-b border-zinc-200  bg-zinc-50/50 ">
              <h3 className="text-xs font-bold text-zinc-950  uppercase tracking-wider flex items-center gap-1.5">
                <Key className="w-3.5 h-3.5 text-zinc-900 " />
                <span>Permission Codes ({permissions.length})</span>
              </h3>
            </div>
            <div className="divide-y divide-zinc-200  max-h-[480px] overflow-y-auto">
              {permissions.map((p) => (
                <div key={p.id} className="p-3.5 flex items-center justify-between hover:bg-zinc-50  transition-colors">
                  <div>
                    <p className="text-xs font-bold font-mono text-zinc-900 ">{p.code}</p>
                    <p className="text-[11px] text-zinc-500 ">{p.name}</p>
                  </div>
                  <span className="text-[10px] font-bold uppercase px-2 py-0.5 rounded bg-zinc-100  text-zinc-700  border border-zinc-200 ">
                    {p.module}
                  </span>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      <Modal isOpen={showModal} onClose={() => !submitting && close()} title="Create role" subtitle={business.name}>
        <form onSubmit={handleCreateRole} className="space-y-3 text-xs">
          <div>
            <label className="block text-[11px] font-semibold text-zinc-700  mb-1">Role Name *</label>
            <input
              type="text"
              required
              maxLength={100} value={roleForm.name}
              onChange={(e) => setRoleForm({ ...roleForm, name: e.target.value })}
              placeholder="e.g. Payroll Reviewer"
              className="w-full px-3 py-1.5 text-xs border border-zinc-300  rounded-lg bg-white  text-zinc-900  outline-none focus:ring-1 focus:ring-zinc-950"
            />
          </div>
          <div>
            <label className="block text-[11px] font-semibold text-zinc-700  mb-1">Role Code *</label>
            <input
              type="text"
              required
              maxLength={50} pattern="[A-Za-z][A-Za-z0-9_]*" title="Start with a letter and use letters, numbers or underscores" value={roleForm.code}
              onChange={(e) => setRoleForm({ ...roleForm, code: e.target.value })}
              placeholder="PAYROLL_REVIEWER"
              className="w-full px-3 py-1.5 text-xs border border-zinc-300  rounded-lg bg-white  text-zinc-900  outline-none focus:ring-1 focus:ring-zinc-950 font-mono uppercase"
            />
          </div>
          <div>
            <label className="block text-[11px] font-semibold text-zinc-700  mb-1">Description</label>
            <input
              type="text"
              value={roleForm.description}
              onChange={(e) => setRoleForm({ ...roleForm, description: e.target.value })}
              className="w-full px-3 py-1.5 text-xs border border-zinc-300  rounded-lg bg-white  text-zinc-900  outline-none focus:ring-1 focus:ring-zinc-950"
            />
          </div>
          <fieldset disabled={submitting} className="space-y-2">
            <legend className="font-semibold">Permissions for {business.name} ({selected.length} selected)</legend>
            <input type="search" placeholder="Search permissions" aria-label="Search permissions"
              className="w-full rounded-lg border border-zinc-300 px-3 py-2"
              value={search} onChange={e => setSearch(e.target.value)} />
            <div className="max-h-48 overflow-auto divide-y divide-zinc-100">
              {loading ? <p>Loading permissions...</p> : permissions.filter(p =>
                (p.name + ' ' + p.code).toLowerCase().includes(search.trim().toLowerCase())
              ).map(p => (
                <label key={p.id} className="flex items-center gap-2 py-2 cursor-pointer">
                  <input type="checkbox" checked={selected.includes(p.id)}
                    onChange={e => setSelected(e.target.checked ? [...selected, p.id] : selected.filter(id => id !== p.id))} />
                  <span>{p.name} <small className="text-zinc-500">{p.code}</small></span>
                </label>
              ))}
            </div>
            {!selected.length && <p>Choose at least one permission.</p>}
          </fieldset>
          {error && <p role="alert" className="text-red-700">{error}</p>}
          <div className="pt-3 border-t border-zinc-200  flex justify-end gap-2">
            <button type="button" disabled={submitting} onClick={close} className="px-3 py-1.5 text-xs font-semibold text-zinc-600  hover:bg-zinc-100  rounded-lg cursor-pointer">
              Cancel
            </button>
            <button type="submit" disabled={submitting || loading || !selected.length || !roleForm.name.trim()} className="px-4 py-1.5 text-xs font-bold bg-zinc-950 hover:bg-black text-white disabled:opacity-50 rounded-lg shadow-xs cursor-pointer">
              {submitting ? 'Creating...' : 'Create Role'}
            </button>
          </div>
        </form>
      </Modal>
    </div>
  );
};

