import React, { useEffect, useState } from 'react';
import api from '../api/client';
import { Bell, CheckCheck, Info } from 'lucide-react';
import { Loader } from '../components/ui/Loader';
import { formatDate } from '../utils/formatters';

export const Notifications = () => {
  const [notifications, setNotifications] = useState([]);
  const [loading, setLoading] = useState(true);

  const fetchNotifications = async () => {
    try {
      setLoading(true);
      const res = await api.get('/notifications/');
      const d = res.data?.data || res.data?.results || res.data || [];
      setNotifications(Array.isArray(d) ? d : []);
    } catch (err) {
      console.error('Failed to load notifications', err);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchNotifications();
  }, []);

  const handleMarkRead = async (id) => {
    try {
      await api.post(`/notifications/${id}/read/`);
      fetchNotifications();
    } catch {
      // fallback if endpoint differs
      setNotifications((prev) => prev.map((n) => (n.id === id ? { ...n, is_read: true } : n)));
    }
  };

  const handleMarkAllRead = async () => {
    try {
      await api.post('/notifications/mark-all-read/');
      fetchNotifications();
    } catch {
      setNotifications((prev) => prev.map((n) => ({ ...n, is_read: true })));
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h2 className="text-xl font-bold text-zinc-950 tracking-tight flex items-center gap-2">
            <Bell className="w-5 h-5 text-zinc-900" />
            <span>Notification Centre</span>
          </h2>
          <p className="text-xs text-zinc-500 mt-0.5">
            Real-time alerts for leave approvals, payroll runs, attendance, and system updates
          </p>
        </div>

        {notifications.some((notification) => !notification.is_read) && (
          <button
            onClick={handleMarkAllRead}
            className="flex items-center gap-1.5 px-3 py-2 bg-zinc-100 hover:bg-zinc-200   text-zinc-900  border border-zinc-300  rounded-lg text-xs font-semibold transition-colors cursor-pointer"
          >
            <CheckCheck className="w-4 h-4" />
            <span>Mark All Read</span>
          </button>
        )}
      </div>

      <div className="bg-white  rounded-xl border border-zinc-200  shadow-xs overflow-hidden">
        {loading ? (
          <Loader message="Loading notifications..." />
        ) : notifications.length === 0 ? (
          <div className="p-12 text-center space-y-2">
            <div className="w-12 h-12 rounded-full bg-zinc-100  text-zinc-900  flex items-center justify-center mx-auto">
              <Bell className="w-6 h-6" />
            </div>
            <p className="text-sm font-semibold text-zinc-900">No notifications yet</p>
          </div>
        ) : (
          <div className="divide-y divide-zinc-200 ">
            {notifications.map((n) => (
              <div
                key={n.id}
                className={`flex flex-col items-start gap-2 p-4 sm:flex-row sm:justify-between sm:gap-4 ${n.is_read ? 'bg-white' : 'bg-brand-50'}`}
              >
                <div className="flex min-w-0 items-start gap-3">
                  <div className={`mt-0.5 shrink-0 rounded-lg p-2 ${n.is_read ? 'bg-zinc-100 text-zinc-600' : 'bg-brand-100 text-zinc-950'}`}>
                    <Info className="w-4 h-4" />
                  </div>
                  <div className="min-w-0 [overflow-wrap:anywhere]">
                    <p className="text-sm font-semibold text-zinc-950">{n.title || 'System Notification'}</p>
                    <p className="mt-1 text-sm text-zinc-700">{n.message || n.body}</p>
                    <p className="mt-1 text-xs text-zinc-600">{formatDate(n.created_at)}</p>
                  </div>
                </div>
                {!n.is_read && (
                  <button
                    onClick={() => handleMarkRead(n.id)}
                    className="ml-11 min-h-11 shrink-0 rounded-lg px-2 text-xs font-semibold text-zinc-950 hover:bg-brand-100 sm:ml-0"
                  >
                    Mark as read
                  </button>
                )}
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
};

