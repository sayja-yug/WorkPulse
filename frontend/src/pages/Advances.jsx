import React, { useState, useEffect } from 'react';
import api from '../api/client';
import { useRecordPage } from '../hooks/usePayrollPage';
import { payrollError } from '../api/payroll';
import { Pagination } from '../components/ui/Pagination';
import { useAuth } from '../context/AuthContext';
import { usePermissions } from '../hooks/usePermissions';
import { useNotification } from '../context/NotificationContext';
import {
  HandCoins,
  Plus,
  CheckCircle2,
  XCircle,
  Clock,
  Banknote,
  AlertCircle,
  Users,
  Send,
  DollarSign,
  ArrowRight,
} from 'lucide-react';
import { Modal } from '../components/ui/Modal';
import { Badge } from '../components/ui/Badge';
import { Loader } from '../components/ui/Loader';
import { formatINR, formatDate } from '../utils/formatters';
import { HelpButton } from '../components/ui/HelpButton';

export const Advances = () => {
  const { business, user } = useAuth();
  return <AdvanceWorkspace key={business?.id + ':' + user?.id} />;
};

const AdvanceWorkspace = () => {
  const { isEmployee, canApproveAdvances, hasPermission } = usePermissions();
  const { toast, confirm } = useNotification();
  const grant = !isEmployee && canApproveAdvances && hasPermission('employee.view');

  const [showModal, setShowModal] = useState(false);
  const [showLoans, setShowLoans] = useState(false);
  const [search, setSearch] = useState('');
  const [term, setTerm] = useState('');
  const records = useRecordPage('/advances/', hasPermission('advance.view'));
  const loans = useRecordPage('/advances/loans/', showLoans);
  const staff = useRecordPage('/employees/?status=ACTIVE&search=' + encodeURIComponent(term), showModal && grant);
  const { rows: advances, loading, refresh: fetchAdvances } = records;
  const employeesList = staff.rows;

  useEffect(() => {
    const timer = setTimeout(() => { setTerm(search); staff.setPage(1); }, 250);
    return () => clearTimeout(timer);
  }, [search]);
  const [isSubmitting, setIsSubmitting] = useState(false);

  const [formData, setFormData] = useState({
    employee: '',
    amount: '',
    reason: '',
    repayment_months: '1',
  });

  const handleSubmit = async (e) => {
    e.preventDefault();
    setIsSubmitting(true);
    try {
      if (!grant) {
        // Employee self-request
        await api.post('/advances/request/', {
          amount: formData.amount,
          reason: formData.reason,
          repayment_months: formData.repayment_months,
        });
        toast.success('Your salary advance request has been submitted to your employer!');
      } else {
        // Owner / Admin direct disbursement to employee
        if (!formData.employee) {
          toast.warning('Please select an employee to receive this advance.');
          setIsSubmitting(false);
          return;
        }
        await api.post('/advances/', {
          employee: formData.employee,
          amount: formData.amount,
          reason: formData.reason,
          repayment_months: formData.repayment_months,
          status: 'APPROVED',
        });
        toast.success('Advance approved. Mark it disbursed after payment.');
      }

      setShowModal(false);
      records.setPage(1);
      setSearch('');
      setFormData({
        employee: '',
        amount: '',
        reason: '',
        repayment_months: '1',
      });
      fetchAdvances();
    } catch (err) {
      toast.error(payrollError(err, 'Action failed.'));
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleApprove = async (id) => {
    try {
      await api.post(`/advances/${id}/approve/`);
      fetchAdvances();
      toast.success('Advance approved. Recovery starts after disbursement.');
    } catch (err) {
      toast.error(payrollError(err, 'Approval failed'));
    }
  };

  const handleDisburse = async (id) => {
    try {
      await api.post(`/advances/${id}/disburse/`);
      fetchAdvances();
      toast.success('Advance disbursed and funds marked as paid to employee!');
    } catch (err) {
      toast.error(payrollError(err, 'Disbursement failed'));
    }
  };

  const handleReject = async (id) => {
    const confirmed = await confirm({
      title: 'Reject Advance Request',
      message: 'Are you sure you want to reject this salary advance request?',
      confirmText: 'Reject Request',
      cancelText: 'Cancel',
      type: 'danger',
    });
    if (!confirmed) return;

    try {
      await api.post(`/advances/${id}/reject/`);
      fetchAdvances();
      toast.info('Salary advance request rejected.');
    } catch (err) {
      toast.error(payrollError(err, 'Rejection failed'));
    }
  };

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h2 className="text-xl font-bold text-zinc-950 tracking-tight flex items-center gap-2">
            <HandCoins className="w-5 h-5 text-zinc-900" />
            <span>{isEmployee ? 'My Salary Advance Requests' : 'Salary Advances & Employee Loans'}</span>
          </h2>
          <p className="text-xs text-zinc-500 mt-0.5">
            {isEmployee
              ? 'Request a salary advance against upcoming salary and track approval & EMI deductions.'
              : 'Review incoming employee advance requests, approve or reject them, or directly issue advances to staff.'}
          </p>
        </div>

        <div className="flex items-center gap-2">
          {/* Action Button: Role-Aware */}
          {hasPermission('advance.request') && <button
            onClick={() => setShowModal(true)}
            className="flex items-center gap-2 px-4 py-2 rounded-lg text-xs font-bold shadow-xs transition-colors text-white bg-zinc-950 hover:bg-black cursor-pointer"
          >
            <Plus className="w-4 h-4" />
            <span>{!grant ? 'Request Advance' : 'Issue Advance to Employee'}</span>
          </button>}

          <HelpButton
            title="Advances Guide"
            whereAmI="Your salary advances and loan tracking register."
            whatCanIDo="Request a salary advance, approve employee requests, and disburse approved funds."
            whatHappensNext="Disbursed advances are scheduled for automatic recovery during monthly payroll."
          />
        </div>
      </div>

      {/* KPI Cards (for Owners & Managers) */}
      {!isEmployee && (
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
          <div className="bg-white  p-4 rounded-xl border border-zinc-200  shadow-xs flex items-center justify-between">
            <div>
              <span className="text-[11px] font-bold uppercase text-zinc-500  tracking-wider">
                Pending Requests
              </span>
              <p className="text-2xl font-bold text-zinc-950  mt-1">{records.summary?.pending ?? '...'}</p>
              <p className="text-[11px] text-zinc-400 mt-0.5">Awaiting your approval</p>
            </div>
            <div className="w-10 h-10 rounded-xl bg-zinc-100  flex items-center justify-center text-zinc-900 ">
              <Clock className="w-5 h-5" />
            </div>
          </div>

          <div className="bg-white  p-4 rounded-xl border border-zinc-200  shadow-xs flex items-center justify-between">
            <div>
              <span className="text-[11px] font-bold uppercase text-zinc-500  tracking-wider">
                Active Advances
              </span>
              <p className="text-2xl font-bold text-zinc-950  mt-1">{records.summary?.active ?? '...'}</p>
              <p className="text-[11px] text-zinc-400 mt-0.5">Approved, disbursed or in recovery</p>
            </div>
            <div className="w-10 h-10 rounded-xl bg-zinc-100  flex items-center justify-center text-zinc-900 ">
              <CheckCircle2 className="w-5 h-5" />
            </div>
          </div>

          <div className="bg-white  p-4 rounded-xl border border-zinc-200  shadow-xs flex items-center justify-between">
            <div>
              <span className="text-[11px] font-bold uppercase text-zinc-500  tracking-wider">
                Outstanding Balance
              </span>
              <p className="text-2xl font-bold text-zinc-950  mt-1">{records.summary ? formatINR(records.summary.outstanding) : '...'}</p>
              <p className="text-[11px] text-zinc-400 mt-0.5">Under monthly payroll deduction</p>
            </div>
            <div className="w-10 h-10 rounded-xl bg-zinc-100  flex items-center justify-center text-zinc-900 ">
              <Banknote className="w-5 h-5" />
            </div>
          </div>
        </div>
      )}

      {/* Advance Records Table */}
      <div className="bg-white  rounded-xl border border-zinc-200  shadow-xs overflow-hidden">
        <div className="p-4 border-b border-zinc-200  bg-zinc-50/50  flex items-center justify-between">
          <h3 className="text-xs font-bold text-zinc-950  uppercase tracking-wider">
            {isEmployee ? 'My Advance Records' : 'Staff Salary Advance Requests & Disbursements'}
          </h3>
          <span className="text-[11px] font-semibold text-zinc-500 ">{records.count ?? '...'} Records</span>
        </div>

        {records.error ? <button className="p-4 underline" onClick={fetchAdvances}>Could not load advances. Retry</button> : loading ? (
          <Loader message="Loading salary advances..." />
        ) : advances.length === 0 ? (
          <div className="p-12 text-center text-zinc-500  text-xs">
            {isEmployee
              ? 'You have not submitted any salary advance requests.'
              : 'No salary advance applications submitted yet. Employees can request advances or you can issue one using the button above.'}
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[700px] text-left text-xs border-collapse">
              <thead>
                <tr className="bg-zinc-50  border-b border-zinc-200  text-zinc-500  font-semibold uppercase text-[11px] tracking-wider">
                  <th className="py-3 px-4">Request Date</th>
                  {!isEmployee && <th className="py-3 px-4">Employee</th>}
                  <th className="py-3 px-4">Amount</th>
                  <th className="py-3 px-4">Remaining balance</th>
                  <th className="py-3 px-4">Reason / Notes</th>
                  <th className="py-3 px-4">Status</th>
                  {canApproveAdvances && <th className="py-3 px-4 text-right">Owner / Admin Actions</th>}
                </tr>
              </thead>
              <tbody className="divide-y divide-zinc-200 ">
                {advances.map((adv) => (
                  <tr key={adv.id} className="hover:bg-zinc-50  transition-colors">
                    <td className="py-3.5 px-4 font-semibold text-zinc-900 ">
                      {formatDate(adv.requested_at || adv.created_at)}
                    </td>

                    {!isEmployee && (
                      <td className="py-3.5 px-4">
                        <div className="font-bold text-zinc-900 ">{adv.employee_name || 'Staff Member'}</div>
                        <div className="text-[10px] text-zinc-400 font-mono">{adv.employee_code || '-'}</div>
                      </td>
                    )}

                    <td className="py-3.5 px-4 font-bold text-zinc-900 ">
                      {formatINR(adv.amount)}
                      {adv.monthly_deduction && (
                        <div className="text-[10px] text-zinc-400 font-normal">
                          {formatINR(adv.monthly_deduction)}/mo
                        </div>
                      )}
                    </td>

                    <td className="py-3.5 px-4 text-zinc-600 ">
                      {['DISBURSED', 'DEDUCTING', 'COMPLETED'].includes(adv.status) ? formatINR(adv.remaining_balance) : 'Not paid'}
                    </td>

                    <td className="py-3.5 px-4 text-zinc-600  max-w-xs truncate">
                      {adv.reason || 'Salary advance'}
                    </td>

                    <td className="py-3.5 px-4">
                      <Badge
                        variant={
                          adv.status === 'APPROVED' || adv.status === 'DISBURSED'
                            ? 'default'
                            : adv.status === 'REJECTED'
                            ? 'outline'
                            : 'neutral'
                        }
                      >
                        {adv.status}
                      </Badge>
                    </td>

                    {/* Owner / Approver Actions */}
                    {canApproveAdvances && (
                      <td className="py-3.5 px-4 text-right">
                        {adv.status === 'PENDING' ? (
                          <div className="inline-flex items-center gap-1.5">
                            <button
                              onClick={() => handleApprove(adv.id)}
                              className="px-2.5 py-1 bg-zinc-950 hover:bg-black text-white    rounded text-xs font-semibold shadow-xs transition-colors cursor-pointer"
                            >
                              Approve
                            </button>
                            <button
                              onClick={() => handleReject(adv.id)}
                              className="px-2.5 py-1 bg-white hover:bg-zinc-100   text-zinc-700  border border-zinc-300  rounded text-xs font-semibold transition-colors cursor-pointer"
                            >
                              Reject
                            </button>
                          </div>
                        ) : adv.status === 'APPROVED' ? (
                          <button
                            onClick={() => handleDisburse(adv.id)}
                            className="px-2.5 py-1 bg-zinc-950 hover:bg-black text-white    rounded text-xs font-semibold shadow-xs transition-colors cursor-pointer"
                          >
                            Disburse Funds
                          </button>
                        ) : adv.status === 'DISBURSED' ? (
                          <span className="text-[11px] text-zinc-800  font-medium">
                            ✓ In Payroll Recovery
                          </span>
                        ) : (
                          <span className="text-[11px] text-zinc-400 italic">No action needed</span>
                        )}
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {records.pagination && <Pagination {...records.pagination} />}
      {hasPermission('advance.view') && (
        <section className="rounded-xl border border-zinc-200 bg-white p-4">
          <button type="button" aria-expanded={showLoans} onClick={() => setShowLoans(open => !open)}
            className="flex w-full justify-between text-sm font-bold">
            <span>Employee loans{loans.count != null ? ' (' + loans.count + ')' : ''}</span>
            <span>{showLoans ? 'Hide' : 'View loans'}</span>
          </button>
          {showLoans && (loans.error ? <button className="mt-3 underline" onClick={loans.refresh}>Could not load loans. Retry</button>
            : loans.loading ? <Loader message="Loading loans..." />
            : !loans.rows.length ? <p className="mt-3 text-sm text-zinc-500">No loans recorded.</p>
            : <>{loans.rows.map(loan => <div key={loan.id} className="mt-3 flex flex-wrap items-center justify-between gap-3 border-t pt-3 text-sm">
                <div><strong>{loan.employee_name}</strong><p>{formatINR(loan.amount)} over {loan.tenure_months} months</p></div>
                <div>{formatINR(loan.emi_amount)} per month
                  <p className="text-xs text-zinc-500">{loan.repayments.length} repayments recorded</p>
                </div>
                <Badge>{loan.status}</Badge>
                {canApproveAdvances && loan.status === 'PENDING' && <button type="button" className="rounded-lg bg-zinc-950 px-3 py-2 text-xs text-white"
                  onClick={async () => {
                    if (!await confirm({ title: 'Activate loan', message: 'Confirm that ' + formatINR(loan.amount) + ' has been paid to ' + loan.employee_name + '.', confirmText: 'Confirm payment' })) return;
                    try {
                      await api.post('/advances/loans/' + loan.id + '/approve/');
                      loans.refresh();
                    } catch (err) { toast.error(payrollError(err, 'Loan approval failed')); }
                  }}>Approve and mark paid</button>}
              </div>)}
              {loans.pagination && <Pagination {...loans.pagination} />}</>)}
        </section>
      )}

      {/* Role-Specific Advance Modal */}
      <Modal
        isOpen={showModal}
        onClose={() => setShowModal(false)}
        title={!grant ? 'Request Salary Advance' : 'Issue Salary Advance to Employee'}
      >
        <form onSubmit={handleSubmit} className="space-y-4 text-xs">
          {/* If Owner / Admin: Select Employee */}
          {grant && (
            <div>
              <label className="block text-[11px] font-semibold text-zinc-700  mb-1">
                Select Recipient Employee *
              </label>
              <input type="search" aria-label="Search employees" value={search} placeholder="Search by name or code"
                className="mb-2 w-full rounded-lg border px-3 py-2"
                onChange={e => { setSearch(e.target.value); setFormData({ ...formData, employee: '' }); }} />
              {staff.error && <button type="button" onClick={staff.refresh}>Could not load employees. Retry</button>}
              <select
                required disabled={staff.loading || search !== term}
                value={formData.employee}
                onChange={(e) => setFormData({ ...formData, employee: e.target.value })}
                className="w-full px-3 py-2 border border-zinc-300  rounded-lg bg-white  text-zinc-900  outline-none focus:ring-1 focus:ring-zinc-950 font-medium"
              >
                <option value="" disabled>
                  -- Choose Employee --
                </option>
                {employeesList.map((emp) => (
                  <option key={emp.id} value={emp.id}>
                    {emp.first_name} {emp.last_name} ({emp.employee_code || emp.designation_name || 'Staff'})
                  </option>
                ))}
              </select>
              {staff.pagination && <Pagination {...staff.pagination} />}
            </div>
          )}

          <div>
            <label className="block text-[11px] font-semibold text-zinc-700  mb-1">
              Advance Amount (₹) *
            </label>
            <input
              type="number"
              required
              min="500"
              max="200000"
              step="500"
              value={formData.amount}
              onChange={(e) => setFormData({ ...formData, amount: e.target.value })}
              placeholder="e.g. 15000"
              className="w-full px-3 py-2 border border-zinc-300  rounded-lg bg-white  text-zinc-900  outline-none focus:ring-1 focus:ring-zinc-950"
            />
            {isEmployee && (
              <p className="text-[10px] text-zinc-400 mt-1">Recovery starts after payment.</p>
            )}
          </div>

          <div>
            <label className="block text-[11px] font-semibold text-zinc-700  mb-1">
              Repayment Schedule (EMIs) *
            </label>
            <select
              value={formData.repayment_months}
              onChange={(e) => setFormData({ ...formData, repayment_months: e.target.value })}
              className="w-full px-3 py-2 border border-zinc-300  rounded-lg bg-white  text-zinc-900  outline-none focus:ring-1 focus:ring-zinc-950 font-medium"
            >
              <option value="1">1 Month (Deduct 100% from next payslip)</option>
              <option value="2">2 Months (Equal split across 2 payslips)</option>
              <option value="3">3 Months (Equal split across 3 payslips)</option>
              <option value="6">6 Months (Equal split across 6 payslips)</option>
            </select>
          </div>

          <div>
            <label className="block text-[11px] font-semibold text-zinc-700  mb-1">
              {isEmployee ? 'Reason for Advance *' : 'Disbursement Notes / Reason *'}
            </label>
            <textarea
              required
              rows={3}
              value={formData.reason}
              onChange={(e) => setFormData({ ...formData, reason: e.target.value })}
              placeholder={isEmployee ? 'State reason for salary advance...' : 'Disbursement purpose or internal notes...'}
              className="w-full px-3 py-2 border border-zinc-300  rounded-lg bg-white  text-zinc-900  outline-none focus:ring-1 focus:ring-zinc-950"
            />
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
              type="submit"
              disabled={isSubmitting || (grant && (staff.loading || term !== search || !employeesList.some(emp => emp.id === formData.employee)))}
              className="px-4 py-2 text-xs font-bold text-white bg-zinc-950 hover:bg-black    rounded-lg shadow-xs transition-colors flex items-center gap-1.5 disabled:opacity-50 cursor-pointer"
            >
              <span>{!grant ? 'Submit Advance Request' : 'Issue Advance to Employee'}</span>
              <ArrowRight className="w-3.5 h-3.5" />
            </button>
          </div>
        </form>
      </Modal>
    </div>
  );
};
