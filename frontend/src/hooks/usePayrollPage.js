import { useCallback, useEffect, useState } from 'react';
import api from '../api/client';
import { payrollPage } from '../api/payroll';
import { useAuth } from '../context/AuthContext';

const PAGE_SIZE = 20;

export function useRecordPage(path, enabled = true) {
  const { business } = useAuth();
  return usePayrollPage(path, business?.id, enabled);
}

export function usePayrollPage(path, businessId, enabled = true) {
  const identity = JSON.stringify([businessId, path, enabled]);
  const [page, setPage] = useState(1);
  const [version, reload] = useState(0);
  const refresh = useCallback(() => reload(n => n + 1), []);
  /**
   * @typedef {{rows: Array<Record<string, any>>, loading?: boolean, identity?: string,
   * count?: number, error?: boolean, forbidden?: boolean, unread?: number, gpsCount?: number,
   * balances?: Array<Record<string, any>>, summary?: Record<string, number>}} PageState
   */
  const [state, setState] = useState(/** @type {PageState} */ ({ rows: [], loading: true }));

  useEffect(() => {
    if (!enabled) return;
    const controller = new AbortController();
    setState(old => ({ ...(old.identity === identity ? old : {}), identity, rows: [], loading: true, error: false }));
    api.get(path, {
      businessId, params: { page, page_size: PAGE_SIZE }, signal: controller.signal,
    }).then(({ data }) => {
      if (controller.signal.aborted) return;
      setState({ ...payrollPage(data), identity, summary: data.summary, balances: data.balances,
        gpsCount: data.gps_count, unread: data.unread_count });
    }).catch(err => {
      if (controller.signal.aborted) return;
      if (page > 1 && err.response?.status === 404) setPage(1);
      else setState({ identity, rows: [], error: true, forbidden: err.response?.status === 403 });
    });
    return () => controller.abort();
  }, [businessId, enabled, path, page, version]);

  const current = state.identity === identity ? state : { rows: [], loading: enabled };
  const pagination = current === state && !state.loading && state.count > PAGE_SIZE && {
    currentPage: page, totalPages: Math.ceil(state.count / PAGE_SIZE),
    totalItems: state.count, pageSize: PAGE_SIZE, onPageChange: setPage,
  };
  return { count: undefined, error: false, ...current, pagination, setPage, refresh };
}
