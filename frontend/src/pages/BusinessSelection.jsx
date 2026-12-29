import React, { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { Building2, ArrowRight, Plus, LogOut, ShieldCheck } from 'lucide-react';
import { Modal } from '../components/ui/Modal';
import { Button } from '../components/ui/Button';
import polarisMark from '../assets/polaris-mark.webp?no-inline';

export const BusinessSelection = () => {
  const { user, businesses, selectBusiness, createBusiness, canCreateCompany, logout } = useAuth();
  const navigate = useNavigate();

  const [showCreate, setShowCreate] = useState(() => new URLSearchParams(window.location.search).has('create'));
  const [error, setError] = useState('');
  const [creating, setCreating] = useState(false);
  const [form, setForm] = useState({ name: '', email: '', phone: '', city: '', currency: 'INR' });

  const [selecting, setSelecting] = useState(false);
  const [selectionError, setSelectionError] = useState('');
  const handleSelect = async (bizId) => {
    setSelecting(true);
    setSelectionError('');
    try {
      await selectBusiness(bizId);
      navigate('/');
    } catch {
      setSelectionError('This company could not be opened. Refresh your list and try again.');
    } finally {
      setSelecting(false);
    }
  };

  const handleCreate = async (e) => {
    e.preventDefault();
    if (creating) return;
    if (!form.name.trim()) return setError('Enter a company name.');
    setError('');
    try {
      setCreating(true);
      await createBusiness({ ...form, name: form.name.trim(), email: form.email.trim(), city: form.city.trim() });
    } catch (err) {
      setError(err.response?.data?.error?.message || err.response?.data?.name?.[0] ||
        (err.response ? 'Unable to create the company. Check your details and access.' : 'Connection interrupted. Refresh the company list before retrying.'));
    } finally {
      setCreating(false);
    }
  };

  return (
    <div className="min-h-screen bg-zinc-950 flex items-center justify-center p-3 sm:p-6 relative select-none">
      <div className="max-w-2xl w-full bg-white rounded-2xl shadow-modal border border-zinc-200 overflow-hidden transition-colors">
        <div className="bg-[#163b2c] px-5 sm:px-6 py-4 sm:py-5 text-white flex items-center justify-between border-b border-[#244d3c]">
          <div className="flex items-center gap-3">
            <img
              src={polarisMark}
              alt="Polaris Technologies"
              className="w-9 h-9 rounded-xl object-cover border border-[#d7cbb2] shadow-xs shrink-0"
            />
            <div>
              <h2 className="text-base font-bold tracking-tight text-white leading-tight">Select Business Organization</h2>
              <p className="text-xs text-[#c7d7c0] mt-0.5">Polaris Technologies • Signed in as {user?.email}</p>
            </div>
          </div>
          <button
            type="button"
            onClick={logout}
            className="flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold text-zinc-300 hover:text-white hover:bg-zinc-900 rounded-lg transition-colors cursor-pointer"
          >
            <LogOut className="w-3.5 h-3.5" />
            <span className="hidden sm:inline">Sign Out</span>
          </button>
        </div>

        <div className="p-5 sm:p-6 space-y-4">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
            <p className="text-xs text-zinc-600 ">
              Choose an organization workspace to load your role-specific dashboard and permissions:
            </p>
            {canCreateCompany && <button
              type="button"
              onClick={() => setShowCreate(true)}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 bg-zinc-950 hover:bg-zinc-800   text-white  rounded-lg text-xs font-bold shadow-2xs transition-colors self-start sm:self-auto cursor-pointer"
            >
              <Plus className="w-3.5 h-3.5" />
              <span>Create company</span>
            </button>}
          </div>

          <button type="button" onClick={() => navigate('/')} className="text-xs underline">Back to dashboard</button>
          {selectionError && <p role="alert" className="text-sm text-red-700">{selectionError}</p>}
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            {businesses.map((biz) => (
              <button
                key={biz.id}
                type="button"
                disabled={selecting}
                onClick={() => handleSelect(biz.id)}
                className="text-left p-4 rounded-xl border border-zinc-200  hover:border-zinc-950  bg-white  hover:bg-zinc-50  transition-all group flex items-center justify-between cursor-pointer shadow-subtle"
              >
                <div className="flex items-center gap-3 min-w-0">
                  <div className="w-10 h-10 rounded-lg bg-zinc-100  text-zinc-900  flex items-center justify-center shrink-0 border border-zinc-200/80 ">
                    <Building2 className="w-5 h-5" />
                  </div>
                  <div className="min-w-0">
                    <p className="text-sm font-bold text-zinc-950  truncate group-hover:text-black ">{biz.name}</p>
                    <p className="text-[11px] text-zinc-500  truncate mt-0.5">
                      {biz.city || biz.slug} • {biz.currency || 'INR'}
                    </p>
                  </div>
                </div>
                <ArrowRight className="w-4 h-4 text-zinc-400 group-hover:text-zinc-950  shrink-0 transition-colors" />
              </button>
            ))}
          </div>

          <div className="pt-3 border-t border-zinc-100  flex items-center justify-center gap-2 text-[11px] text-zinc-500 ">
            <ShieldCheck className="w-3.5 h-3.5 text-zinc-700 " />
            <span>Strict Multi-Tenant Data Isolation Enabled</span>
          </div>
        </div>
      </div>

      <Modal isOpen={canCreateCompany && showCreate} onClose={() => !creating && setShowCreate(false)} title="Create company" subtitle="You will be the owner. Next, choose permissions for your first custom role.">
        <form onSubmit={handleCreate} className="space-y-3">
          {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
          <div>
            <label className="block text-xs font-bold text-zinc-800  mb-1">Company Name *</label>
            <input
              type="text"
              required
              maxLength={255} value={form.name}
              onChange={(e) => setForm({ ...form, name: e.target.value })}
              placeholder="Your registered company name"
              className="w-full px-3 py-2 border border-zinc-300  bg-white  text-zinc-900  rounded-lg text-base sm:text-xs focus:ring-1 focus:ring-zinc-950  outline-none"
            />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-xs font-bold text-zinc-800  mb-1">Email</label>
              <input
                type="email"
                value={form.email}
                onChange={(e) => setForm({ ...form, email: e.target.value })}
                className="w-full px-3 py-2 border border-zinc-300  bg-white  text-zinc-900  rounded-lg text-base sm:text-xs focus:ring-1 focus:ring-zinc-950  outline-none"
              />
            </div>
            <div>
              <label className="block text-xs font-bold text-zinc-800  mb-1">City</label>
              <input
                type="text"
                maxLength={100} value={form.city}
                onChange={(e) => setForm({ ...form, city: e.target.value })}
                className="w-full px-3 py-2 border border-zinc-300  bg-white  text-zinc-900  rounded-lg text-base sm:text-xs focus:ring-1 focus:ring-zinc-950  outline-none"
              />
            </div>
          </div>
          <div className="pt-3 flex justify-end gap-2 border-t border-zinc-100 ">
            <Button
              type="button" disabled={creating} variant="secondary"
              size="sm"
              onClick={() => setShowCreate(false)}
            >
              Cancel
            </Button>
            <Button
              type="submit"
              variant="primary"
              size="sm"
              disabled={creating} isLoading={creating}
            >
              {creating ? 'Creating...' : 'Create & set up roles'}
            </Button>
          </div>
        </form>
      </Modal>
    </div>
  );
};

export default BusinessSelection;
