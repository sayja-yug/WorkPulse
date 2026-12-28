import React, { useState } from 'react';
import { MonthlyFinance, useMonthlyFinance } from '../components/MonthlyFinance';
import api from '../api/client';
import { usePermissions } from '../hooks/usePermissions';
import { useNotification } from '../context/NotificationContext';
import {
  Plus,
  ArrowDownLeft,
  ArrowUpRight,
  Wallet,
  Shield,
} from 'lucide-react';
import { Modal } from '../components/ui/Modal';
import { Loader } from '../components/ui/Loader';
import { formatMoney, formatDate } from '../utils/formatters';
import { HelpButton } from '../components/ui/HelpButton';

export const Expenses = () => {
  const { canManageExpenses, isAuditor } = usePermissions();
  const { toast } = useNotification();

  const { data, error, controls, page, go, choose, refresh } = useMonthlyFinance(true);
  const transactions = data?.results || [];
  const [showModal, setShowModal] = useState(false);
  const [saving, setSaving] = useState(false);
  const [formData, setFormData] = useState({
    type: 'CASH_OUT',
    amount: '',
    description: '',
    payment_mode: 'CASH',
    date: new Date().toISOString().split('T')[0],
  });

  const handleCreate = async (e) => {
    e.preventDefault();
    if (saving) return;
    setSaving(true);
    try {
      await api.post('/expenses/transactions/', formData);
      setShowModal(false);
      setFormData({
        type: 'CASH_OUT',
        amount: '',
        description: '',
        payment_mode: 'CASH',
        date: new Date().toISOString().split('T')[0],
      });
      choose(formData.date.slice(0, 7));
      refresh();
      toast.success('Transaction recorded in Cashbook successfully!');
    } catch (err) {
      toast.error(err.response?.data?.error?.message || err.response?.data?.detail || 'Transaction recording failed');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h2 className="text-xl font-bold text-zinc-950  tracking-tight flex items-center gap-2">
            <Wallet className="w-5 h-5 text-zinc-900 " />
            <span>Cashbook &amp; Business Expenses</span>
          </h2>
          <p className="text-xs text-zinc-500  mt-0.5">
            Monthly expenses and payments across cash, bank, card and UPI
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {controls}
          {/* Record Transaction Button: Only visible to Accountants & Owners */}
          {canManageExpenses && (
            <button
              onClick={() => setShowModal(true)}
              className="flex items-center gap-2 px-4 py-2 bg-zinc-950 hover:bg-black text-white rounded-lg text-xs font-bold shadow-xs transition-colors cursor-pointer"
            >
              <Plus className="w-4 h-4" />
              <span>Record Cash Entry</span>
            </button>
          )}

          {isAuditor && (
            <div className="flex items-center gap-2 px-3 py-1.5 bg-zinc-100 border border-zinc-300 text-zinc-800 rounded-lg text-xs font-semibold">
              <Shield className="w-4 h-4 text-zinc-700" />
              <span>Auditor Compliance (Read-Only)</span>
            </div>
          )}

          <HelpButton
            title="Cashbook & Expenses"
            whereAmI="Your petty cash and daily business expense register."
            whatCanIDo="Record cash in and cash out vouchers, monitor the live register balance, and view full transaction history."
            whatHappensNext="Every entry immediately updates the liquid cashbook balance and links to corporate reports."
          />
        </div>
      </div>

      <MonthlyFinance data={data?.financials} ledger />

      {/* Transactions Ledger */}
      <div className="bg-white  rounded-xl border border-zinc-200  shadow-xs overflow-hidden">
        <div className="p-4 border-b border-zinc-200  bg-zinc-50/50  flex items-center justify-between">
          <h3 className="text-xs font-bold text-zinc-950  uppercase tracking-wider">
            Cash movements
          </h3>
          <span className="text-[11px] font-semibold text-zinc-500 ">{data ? data.count + ' transactions' : ''}</span>
        </div>

        {error ? <p className="p-4" role="alert">{error}</p> : !data ? (
          <Loader message="Loading cashbook transactions..." />
        ) : transactions.length === 0 ? (
          <div className="p-12 text-center text-zinc-500 text-xs space-y-2">
            <Wallet className="w-8 h-8 text-zinc-300 mx-auto" />
            <p className="font-bold text-zinc-800 text-sm">No cash movements in this month.</p>
            <p className="text-zinc-500 text-xs">Salary payments appear here after disbursement.</p>
            {canManageExpenses && (
              <button
                type="button"
                onClick={() => setShowModal(true)}
                className="mt-2 inline-flex items-center gap-1.5 px-3.5 py-1.5 bg-zinc-900 text-white rounded-lg text-xs font-bold hover:bg-black transition-colors cursor-pointer"
              >
                <Plus className="w-3.5 h-3.5" />
                <span>Record Cash Entry</span>
              </button>
            )}
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[650px] text-left text-xs border-collapse">
              <thead>
                <tr className="bg-zinc-50  border-b border-zinc-200  text-zinc-500  font-semibold uppercase text-[11px] tracking-wider">
                  <th className="py-3 px-4">Date</th>
                  <th className="py-3 px-4">Type</th>
                  <th className="py-3 px-4">Description</th>
                  <th className="py-3 px-4">Mode</th>
                  <th className="py-3 px-4">Amount</th>
                  <th className="py-3 px-4 text-right">Source</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-zinc-200 ">
                {transactions.map((t) => (
                  <tr key={t.source + t.id} className="hover:bg-zinc-50  transition-colors">
                    <td className="py-3.5 px-4 font-semibold text-zinc-900 ">
                      {formatDate(t.entry_date)}
                    </td>
                    <td className="py-3.5 px-4">
                      <span
                        className="inline-flex items-center gap-1 px-2 py-0.5 rounded text-[10px] font-bold bg-zinc-100  text-zinc-900  border border-zinc-300 "
                      >
                        {t.direction === 'CASH_IN' ? (
                          <ArrowDownLeft className="w-3 h-3 text-zinc-700 " />
                        ) : (
                          <ArrowUpRight className="w-3 h-3 text-zinc-700 " />
                        )}
                        {t.direction === 'CASH_IN' ? 'Cash in' : 'Cash out'}
                      </span>
                    </td>
                    <td className="py-3.5 px-4 text-zinc-700  font-medium">
                      {t.narration || 'Petty cash disbursement'}
                    </td>
                    <td className="py-3.5 px-4 text-zinc-500  font-mono text-[11px]">
                      {(t.payment_mode || 'CASH').replaceAll('_', ' ')}
                    </td>
                    <td
                      className="py-3.5 px-4 font-bold text-zinc-950 "
                    >
                      {t.direction === 'CASH_IN' ? '+' : '-'} {formatMoney(t.amount)}
                    </td>
                    <td className="py-3.5 px-4 text-right font-mono text-zinc-900  font-semibold">
                      {t.source}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {(data?.previous || data?.next) && <div className="flex justify-end items-center gap-4 text-sm">
        <button disabled={!data.previous} className="disabled:opacity-40" onClick={() => go(page - 1)}>Previous</button>
        <span>Page {page}</span>
        <button disabled={!data.next} className="disabled:opacity-40" onClick={() => go(page + 1)}>Next</button>
      </div>}

      {/* Record Modal */}
      <Modal isOpen={showModal} onClose={() => setShowModal(false)} title="Record Cashbook Entry">
        <form onSubmit={handleCreate} className="space-y-4 text-xs">
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-[11px] font-semibold text-zinc-700  mb-1">Entry Type</label>
              <select
                value={formData.type}
                onChange={(e) => setFormData({ ...formData, type: e.target.value })}
                className="w-full px-3 py-2 border border-zinc-300  rounded-lg bg-white  text-zinc-900  outline-none focus:ring-1 focus:ring-zinc-950"
              >
                <option value="CASH_OUT">Cash Out (Expense)</option>
                <option value="CASH_IN">Cash In (Deposit / Revenue)</option>
              </select>
            </div>
            <div>
              <label className="block text-[11px] font-semibold text-zinc-700  mb-1">Amount (₹)</label>
              <input
                type="number"
                required
                min="1"
                step="0.01"
                value={formData.amount}
                onChange={(e) => setFormData({ ...formData, amount: e.target.value })}
                placeholder="e.g. 2500"
                className="w-full px-3 py-2 border border-zinc-300  rounded-lg bg-white  text-zinc-900  outline-none focus:ring-1 focus:ring-zinc-950"
              />
            </div>
          </div>

          <div>
            <label className="block text-[11px] font-semibold text-zinc-700  mb-1">Description / Narration</label>
            <input
              type="text"
              required
              value={formData.description}
              onChange={(e) => setFormData({ ...formData, description: e.target.value })}
              placeholder="e.g. Office tea, client refreshments, courier charges"
              className="w-full px-3 py-2 border border-zinc-300  rounded-lg bg-white  text-zinc-900  outline-none focus:ring-1 focus:ring-zinc-950"
            />
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-[11px] font-semibold text-zinc-700  mb-1">Payment Mode</label>
              <select
                value={formData.payment_mode}
                onChange={(e) => setFormData({ ...formData, payment_mode: e.target.value })}
                className="w-full px-3 py-2 border border-zinc-300  rounded-lg bg-white  text-zinc-900  outline-none focus:ring-1 focus:ring-zinc-950"
              >
                <option value="CASH">Cash</option>
                <option value="UPI">UPI / GPay / PhonePe</option>
                <option value="BANK_TRANSFER">Bank Transfer (IMPS/NEFT)</option>
                <option value="CARD">Debit / Credit Card</option>
              </select>
            </div>
            <div>
              <label className="block text-[11px] font-semibold text-zinc-700  mb-1">Date</label>
              <input
                type="date"
                required
                value={formData.date}
                onChange={(e) => setFormData({ ...formData, date: e.target.value })}
                className="w-full px-3 py-2 border border-zinc-300  rounded-lg bg-white  text-zinc-900  outline-none focus:ring-1 focus:ring-zinc-950"
              />
            </div>
          </div>

          <div className="pt-3 border-t border-zinc-200  flex items-center justify-end gap-2">
            <button
              type="button"
              onClick={() => setShowModal(false)}
              className="px-3 py-1.5 text-xs font-semibold text-zinc-600  hover:bg-zinc-100  rounded-lg transition-colors cursor-pointer"
            >
              Cancel
            </button>
            <button
              type="submit" disabled={saving}
              className="px-4 py-1.5 text-xs font-bold bg-zinc-950 hover:bg-black text-white    rounded-lg shadow-xs transition-colors cursor-pointer"
            >
              Save Entry
            </button>
          </div>
        </form>
      </Modal>
    </div>
  );
};

