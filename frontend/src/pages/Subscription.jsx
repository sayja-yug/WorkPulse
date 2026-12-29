import React, { useEffect, useState } from 'react';
import { CreditCard, FileText, Printer } from 'lucide-react';
import api from '../api/client';
import { useAuth } from '../context/AuthContext';
import { useRecordPage } from '../hooks/usePayrollPage';
import { Loader } from '../components/ui/Loader';
import { Badge } from '../components/ui/Badge';
import { Pagination } from '../components/ui/Pagination';
import { formatDate, formatINR } from '../utils/formatters';

const limit = value => value === -1 ? 'Unlimited' : value;

export const Subscription = () => {
  const { business } = useAuth();
  return <CompanyBilling key={business?.id} business={business} />;
};

function CompanyBilling({ business }) {
  const [current, setCurrent] = useState(null);
  const [failed, setFailed] = useState(false);
  const [compare, setCompare] = useState(false);
  const plans = useRecordPage('/subscriptions/plans/', compare);
  const invoicePage = useRecordPage('/subscriptions/invoices/');
  useEffect(() => {
    const controller = new AbortController();
    api.get('/subscriptions/current/', { businessId: business?.id, signal: controller.signal })
      .then(({ data }) => { if (!controller.signal.aborted) setCurrent(data.data); })
      .catch(() => { if (!controller.signal.aborted) setFailed(true); });
    return () => controller.abort();
  }, [business?.id]);

  const companyName = current?.business_name || business?.name;
  const annual = current?.billing_cycle === 'ANNUAL';
  const price = annual ? Number(current?.annual_price) || Number(current?.monthly_price) * 12 : current?.monthly_price;
  const features = Array.isArray(current?.features) ? current.features.filter(item => typeof item === 'string') : [];
  return (
    <div className="space-y-6">
      <style>{'@media print { .billing-history:has(.printing) tbody tr:not(.printing), .billing-history button { display: none } }'}</style>
      <header className="flex flex-wrap items-center justify-between gap-3 print:hidden">
        <div>
          <h2 className="text-xl font-bold flex items-center gap-2"><CreditCard size={21} />Subscription &amp; billing</h2>
          <p className="text-sm text-zinc-500">{companyName}</p>
        </div>
        <button type="button" className="text-sm font-semibold underline" onClick={() => setCompare(!compare)}>
          {compare ? 'Hide plans' : 'Compare plans'}
        </button>
      </header>
      <section className="rounded-xl bg-zinc-950 text-white p-6 space-y-4 print:hidden">
        {failed ? <p role="alert">Could not load the subscription.</p> : !current ? <p>Loading subscription...</p> :
          !current.plan ? <p>No subscription recorded for this company.</p> : <>
            <div className="flex justify-between items-center">
              <h3 className="text-xl font-semibold">{current.plan_name}</h3>
              <Badge variant="neutral">{current.status}</Badge>
            </div>
            <p className="text-sm">{current.plan_description}</p>
            <dl className="grid grid-cols-2 md:grid-cols-4 gap-4 text-sm">
              <div><dt className="text-zinc-300">Plan price</dt><dd>{formatINR(price)} / {annual ? 'year' : 'month'}</dd></div>
              <div><dt className="text-zinc-300">Period ends</dt><dd>{formatDate(current.current_period_end)}</dd></div>
              <div><dt className="text-zinc-300">Staff limit</dt><dd>{limit(current.max_employees)}</dd></div>
              <div><dt className="text-zinc-300">Branch limit</dt><dd>{limit(current.max_branches)}</dd></div>
            </dl>
            {features.length > 0 && <p className="text-xs">{features.join(' / ')}</p>}
          </>}
      </section>
      {compare && <section className="space-y-3 print:hidden">
        <h3 className="font-semibold">Available plans</h3>
        {plans.loading ? <Loader /> : plans.error ? <p role="alert">Could not load plans.</p> :
          !plans.rows.length ? <p>No plans available.</p> :
          <div className="grid gap-3 sm:grid-cols-3">{plans.rows.map(plan => (
            <div key={plan.id} className="rounded-xl border bg-white p-4 text-sm space-y-2">
              <h4 className="font-bold">{plan.name}</h4>
              <p>{formatINR(plan.monthly_price)} / month</p>
              <p>Staff limit {limit(plan.max_employees)} / Branch limit {limit(plan.max_branches)}</p>
              <p className="text-zinc-600">{plan.description}</p>
            </div>
          ))}</div>}
        {plans.pagination && <Pagination {...plans.pagination} />}
      </section>}
      {/* Invoices Section */}
      <div className="billing-history bg-white  rounded-xl border border-zinc-200  shadow-xs overflow-hidden">
        <div className="p-4 border-b border-zinc-200  bg-zinc-50/50  flex items-center justify-between">
          <div className="flex items-center gap-2">
            <FileText className="w-4 h-4 text-zinc-900 " />
            <h3 className="text-xs font-bold text-zinc-950  uppercase tracking-wider">
              Billing Invoices for {companyName}
            </h3>
          </div>
          <span className="text-[11px] font-semibold text-zinc-800  bg-zinc-100  border border-zinc-300  px-2.5 py-0.5 rounded">
            {invoicePage.count ?? '-'} invoices
          </span>
        </div>

        {invoicePage.loading ? <Loader message="Loading invoices..." /> : invoicePage.error ? (
          <p role="alert" className="p-4">Could not load invoices.</p>
        ) : invoicePage.rows.length === 0 ? (
          <div className="p-8 text-center text-xs text-zinc-500  space-y-1">
            <FileText className="w-6 h-6 text-zinc-300  mx-auto" />
            <p className="font-semibold text-zinc-700 ">No invoices recorded for this company.</p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs border-collapse">
              <thead>
                <tr className="bg-zinc-50  border-b border-zinc-200  text-zinc-500  font-semibold uppercase text-[11px]">
                  <th className="py-3 px-4">Invoice #</th>
                  <th className="py-3 px-4">Billed To Company</th>
                  <th className="py-3 px-4">Description</th>
                  <th className="py-3 px-4">Issue Date</th>
                  <th className="py-3 px-4">Total Amount</th>
                  <th className="py-3 px-4">Status</th>
                  <th className="py-3 px-4 text-right">Receipt</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-zinc-200 ">
                {invoicePage.rows.map((inv) => (
                  <tr id={'invoice-' + inv.id} key={inv.id} className="hover:bg-zinc-50  transition-colors">
                    <td className="py-3.5 px-4 font-mono font-bold text-zinc-900 ">{inv.invoice_number}</td>
                    <td className="py-3.5 px-4 font-medium text-zinc-800 ">{inv.business_name || companyName}</td>
                    <td className="py-3.5 px-4 text-zinc-600 ">{inv.notes || inv.plan_name || '-'}</td>
                    <td className="py-3.5 px-4 text-zinc-600 ">{formatDate(inv.created_at)}</td>
                    <td className="py-3.5 px-4 font-bold text-zinc-950  text-sm">{formatINR(inv.total ?? inv.amount)}</td>
                    <td className="py-3.5 px-4">
                      <Badge variant={inv.status === 'PAID' ? 'default' : 'neutral'}>{inv.status}</Badge>
                    </td>
                    <td className="py-3.5 px-4 text-right">
                      {inv.status === 'PAID' && <button
                        onClick={() => {
                          const row = document.getElementById('invoice-' + inv.id);
                          row?.classList.add('printing');
                          try { window.print(); } finally { row?.classList.remove('printing'); }
                        }}
                        className="inline-flex items-center gap-1 px-2.5 py-1 bg-white hover:bg-zinc-100   text-zinc-800  border border-zinc-300  rounded text-xs font-semibold transition-colors cursor-pointer"
                        title="Print / Save Receipt"
                      >
                        <Printer className="w-3.5 h-3.5" />
                        <span>Print</span>
                      </button>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {invoicePage.pagination && <Pagination {...invoicePage.pagination} className="print:hidden" />}
      </div>
    </div>
  );
};

export default Subscription;
