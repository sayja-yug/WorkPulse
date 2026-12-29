import { useEffect, useState } from 'react';
import api from '../api/client';
import { nextPunch } from '../api/workday';
import { useNotification } from '../context/NotificationContext';

export function useWorkday(attendanceOnly = false) {
  const [data, setData] = useState(null);
  const [version, setVersion] = useState(0);
  const [error, setError] = useState(false);
  const [busy, setBusy] = useState(false);
  const { toast } = useNotification();
  const refresh = () => setVersion(v => v + 1);

  useEffect(() => {
    if (busy) return;
    const controller = new AbortController();
    setError(false);
    api.get('/reports/me/', {
      params: attendanceOnly ? { include: 'attendance' } : undefined,
      signal: controller.signal,
    }).then(response => {
      if (!controller.signal.aborted) setData(response.data.data);
    }).catch(() => {
      if (!controller.signal.aborted) setError(true);
    });
    window.addEventListener('focus', refresh);
    return () => {
      controller.abort();
      window.removeEventListener('focus', refresh);
    };
  }, [version, busy, attendanceOnly]);

  const action = nextPunch(data);
  const submitPunch = async (payload) => {
    if (!action || busy || error) return;
    setBusy(true);
    try {
      await api.post(action.path, payload, { headers: action.headers });
      toast.success(data.attendance.current?.in ? 'Punch-out recorded.' : 'Punch-in recorded.');
    } catch (err) {
      const problem = err.response?.data?.error;
      toast.error(problem?.details?.date?.[0] || problem?.message || 'Could not record your punch.');
    } finally {
      // Re-read after every attempt, including conflicts and uncertain network outcomes.
      setData(null);
      setBusy(false);
      refresh();
    }
  };
  return { data, error, refresh, busy, punch: () => submitPunch({}), submitPunch, canPunch: Boolean(action) };
}
