import { useEffect, useState } from 'react';
import api from '../api/client';
import { teamPunch } from '../api/workday';
import { useNotification } from '../context/NotificationContext';

const pageSize = 20;

export function useAttendancePage({ register, branch, own, employee }) {
  const { toast } = useNotification();
  const scope = JSON.stringify([register, branch, own, employee]);
  const [position, setPosition] = useState({ scope, page: 1 });
  const page = position.scope === scope ? position.page : 1;
  const setPage = page => setPosition({ scope, page });
  const [revision, setRevision] = useState(0);
  const [result, setResult] = useState(null);
  const [busy, setBusy] = useState('');
  const key = JSON.stringify([scope, page, revision]);
  const refresh = () => setRevision(v => v + 1);

  useEffect(() => {
    const controller = new AbortController();
    const params = { page, page_size: pageSize, branch: branch || undefined,
      active: register || undefined, employee, own: own || undefined };
    api.get(register ? '/attendance/register/' : '/attendance/history/', { params, signal: controller.signal })
      .then(res => {
        if (!controller.signal.aborted) setResult({ key, data: res.data });
      }).catch(err => {
        if (controller.signal.aborted) return;
        if (page > 1 && err.response?.status === 404) {
          setPosition({ scope, page: 1 });
          return;
        }
        setResult({ key, error: err.response?.data?.error?.message || 'Attendance could not load.' });
      });
    window.addEventListener('focus', refresh);
    return () => {
      controller.abort();
      window.removeEventListener('focus', refresh);
    };
  }, [key, scope, page, register, branch, employee, own]);

  const current = result?.key === key ? result : null;
  const punch = async row => {
    const action = teamPunch(row, current?.data?.today);
    if (busy || !action) return;
    setBusy(row.id);
    try {
      await api.post('/attendance/punch-employee/', action.body, {
        headers: action.headers, params: { branch: branch || undefined },
      });
      toast.success(action.body.action === 'IN' ? 'Punch-in recorded.' : 'Punch-out recorded.');
    } catch (err) {
      const problem = err.response?.data?.error;
      toast.error(problem?.details?.date?.[0] || problem?.details?.employee_id?.[0] ||
        problem?.message || 'Could not record the punch.');
    } finally {
      setBusy('');
      refresh();
    }
  };
  return { data: current?.data, error: current?.error, busy, page, pageSize, setPage, refresh, punch };
}
