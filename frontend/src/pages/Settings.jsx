import React, { useState, useEffect } from 'react';
import api from '../api/client';
import { useRecordPage } from '../hooks/usePayrollPage';
import { Pagination } from '../components/ui/Pagination';
import { useAuth } from '../context/AuthContext';
import { Building2, MapPin, Shield, CheckCircle2, Globe } from 'lucide-react';
import { Loader } from '../components/ui/Loader';
import { Badge } from '../components/ui/Badge';

export const Settings = () => {
  const { business: selected } = useAuth();
  const [profile, setProfile] = useState(null);
  const [error, setError] = useState(false);
  const business = profile?.id === selected?.id ? profile : selected;
  const page = useRecordPage('/branches/');
  const { loading, rows: branches } = page;

  useEffect(() => {
    if (!selected?.id) return;
    const controller = new AbortController();
    setError(false);
    api.get(`/businesses/${selected.id}/`, { businessId: selected.id, signal: controller.signal })
      .then(({ data }) => { if (!controller.signal.aborted) setProfile(data.data ?? data); })
      .catch(() => { if (!controller.signal.aborted) setError(true); });
    return () => controller.abort();
  }, [selected?.id]);

  return (
    <div className="space-y-6">
      {/* Page Header */}
      <div>
        <h2 className="text-xl font-bold text-zinc-950 tracking-tight">Organization &amp; Branch Configuration</h2>
        <p className="text-xs text-zinc-500 mt-0.5">Manage multi-site branch geofences, business timezone, and localization</p>
      </div>

      {error && <p role="alert">Company details could not be refreshed.</p>}
      {/* Business Details Card */}
      <div className="bg-white  rounded-xl border border-zinc-200  p-6 shadow-xs space-y-4">
        <div className="flex items-center gap-3">
          <div className="w-10 h-10 rounded-xl bg-zinc-100  border border-zinc-300  text-zinc-900  font-bold flex items-center justify-center">
            <Building2 className="w-5 h-5" />
          </div>
          <div>
            <h3 className="font-bold text-zinc-950  text-base leading-tight">{business?.name}</h3>
            <p className="text-xs text-zinc-500  font-mono">Tenant UUID: {business?.id}</p>
          </div>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-4 pt-2 text-xs text-zinc-600 ">
          <div className="p-3 bg-zinc-50  rounded-lg border border-zinc-200 ">
            <span className="text-zinc-400 block font-semibold mb-0.5">Operating Timezone</span>
            <span className="font-bold text-zinc-900 ">{business?.timezone || 'Asia/Kolkata'}</span>
          </div>
          <div className="p-3 bg-zinc-50  rounded-lg border border-zinc-200 ">
            <span className="text-zinc-400 block font-semibold mb-0.5">Base Currency</span>
            <span className="font-bold text-zinc-900 ">{business?.currency || 'INR (₹)'}</span>
          </div>
          <div className="p-3 bg-zinc-50  rounded-lg border border-zinc-200 ">
            <span className="text-zinc-400 block font-semibold mb-0.5">URL Identifier</span>
            <span className="font-bold text-zinc-900  font-mono">{business?.slug}</span>
          </div>
        </div>
      </div>

      {/* Branch Geofences Table */}
      <div className="bg-white  rounded-xl border border-zinc-200  shadow-xs overflow-hidden">
        <div className="px-6 py-4 border-b border-zinc-200  flex items-center justify-between">
          <h3 className="text-sm font-bold text-zinc-950 ">Worksite Branches &amp; Geofence Radiuses</h3>
          <span className="text-xs text-zinc-500  font-medium">{page.count ?? 0} locations configured</span>
        </div>

        {page.error ? <p role="alert">Could not load branches.</p> : loading ? (
          <Loader message="Loading branch settings..." />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs border-collapse">
              <thead>
                <tr className="bg-zinc-50  border-b border-zinc-200  text-zinc-500  font-semibold uppercase text-[11px] tracking-wider">
                  <th className="py-3 px-4">Branch Name</th>
                  <th className="py-3 px-4">Code</th>
                  <th className="py-3 px-4">City</th>
                  <th className="py-3 px-4">GPS Coordinates</th>
                  <th className="py-3 px-4">Geofence Radius</th>
                  <th className="py-3 px-4">Head Office</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-zinc-200 ">
                {branches.map((b) => (
                  <tr key={b.id} className="hover:bg-zinc-50  transition-colors">
                    <td className="py-3.5 px-4 font-semibold text-zinc-900 ">{b.name}</td>
                    <td className="py-3.5 px-4 font-mono text-zinc-700 ">{b.code}</td>
                    <td className="py-3.5 px-4 text-zinc-600 ">{b.city}</td>
                    <td className="py-3.5 px-4 font-mono text-[11px] text-zinc-500 ">
                      {b.latitude != null && b.longitude != null ? `${Number(b.latitude).toFixed(4)}, ${Number(b.longitude).toFixed(4)}` : 'Not Set'}
                    </td>
                    <td className="py-3.5 px-4">
                      <span className="font-semibold text-zinc-900  bg-zinc-100  px-2 py-0.5 rounded border border-zinc-300 ">
                        {b.geofence_radius ?? 200} meters
                      </span>
                    </td>
                    <td className="py-3.5 px-4">
                      {b.is_head_office ? (
                        <Badge variant="default">HQ</Badge>
                      ) : (
                        <span className="text-zinc-400 text-xs">Branch</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {page.pagination && <Pagination {...page.pagination} />}
      </div>
    </div>
  );
};

