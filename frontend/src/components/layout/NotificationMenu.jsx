import React, { useEffect, useId, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { ArrowRight, Banknote, Bell, CalendarOff, Check, CheckCheck, Clock, Info, X } from 'lucide-react';
import api from '../../api/client';
import { formatDate } from '../../utils/formatters';

const notificationIcons = {
  ATTENDANCE: Clock,
  LEAVE: CalendarOff,
  PAYROLL: Banknote,
};

export const NotificationMenu = () => {
  const [isOpen, setIsOpen] = useState(false);
  const [notifications, setNotifications] = useState([]);
  const [isLoading, setIsLoading] = useState(true);
  const [loadError, setLoadError] = useState(false);
  const [retry, setRetry] = useState(0);
  const [isSaving, setIsSaving] = useState(false);
  const [saveError, setSaveError] = useState(false);
  const wrapperRef = useRef(null);
  const triggerRef = useRef(null);
  const closeRef = useRef(null);
  const panelId = useId();
  const [unreadCount, setUnreadCount] = useState(0);

  useEffect(() => {
    let controller;
    const load = async () => {
      if (document.hidden) return;
      controller?.abort();
      controller = new AbortController();
      const { signal } = controller;
      try {
        const { data } = await api.get('/notifications/', { signal });
        if (signal.aborted) return;
        const items = data.results ?? data.data ?? data;
        if (!Array.isArray(items)) throw new Error('Invalid notification list');
        setNotifications(items);
        setUnreadCount(data.unread_count ?? items.filter(item => !item.is_read).length);
        setLoadError(false);
      } catch {
        if (!signal.aborted) setLoadError(true);
      } finally {
        if (!signal.aborted) setIsLoading(false);
      }
    };
    load();
    const timer = window.setInterval(load, 30000);
    window.addEventListener('notifications-changed', load);
    document.addEventListener('visibilitychange', load);
    return () => {
      controller?.abort();
      window.clearInterval(timer);
      window.removeEventListener('notifications-changed', load);
      document.removeEventListener('visibilitychange', load);
    };
  }, [retry]);

  const closePanel = () => {
    setIsOpen(false);
    triggerRef.current?.focus();
  };

  useEffect(() => {
    if (!isOpen) return;
    closeRef.current?.focus();
    const dismissOutside = (event) => {
      if (!wrapperRef.current?.contains(event.target)) setIsOpen(false);
    };
    const dismissOnEscape = (event) => {
      if (event.key === 'Escape') closePanel();
    };
    document.addEventListener('pointerdown', dismissOutside);
    document.addEventListener('focusin', dismissOutside);
    document.addEventListener('keydown', dismissOnEscape);
    return () => {
      document.removeEventListener('pointerdown', dismissOutside);
      document.removeEventListener('focusin', dismissOutside);
      document.removeEventListener('keydown', dismissOnEscape);
    };
  }, [isOpen]);

  const markRead = async (id) => {
    setIsSaving(true);
    setSaveError(false);
    try {
      const endpoint = id ? `/notifications/${id}/read/` : '/notifications/mark-all-read/';
      await api.post(endpoint);
      if (document.activeElement === document.body || wrapperRef.current?.contains(document.activeElement)) {
        closeRef.current?.focus();
      }
      setUnreadCount(count => id ? Math.max(0, count - 1) : 0);
      window.dispatchEvent(new Event('notifications-changed'));
      setNotifications((items) => items.map((item) => (!id || item.id === id ? { ...item, is_read: true } : item)));
    } catch {
      setSaveError(true);
    } finally {
      setIsSaving(false);
    }
  };

  return (
    <div ref={wrapperRef} className="lg:relative">
      <button
        ref={triggerRef}
        type="button"
        aria-label={unreadCount ? `Notifications, ${unreadCount} unread` : 'Notifications'}
        aria-haspopup="dialog"
        aria-expanded={isOpen}
        aria-controls={isOpen ? panelId : undefined}
        onClick={() => setIsOpen((open) => !open)}
        className={`relative grid size-11 place-items-center rounded-full text-zinc-950 hover:bg-zinc-100 lg:size-10 ${isOpen ? 'bg-brand-100' : ''}`}
      >
        <Bell className="size-5" aria-hidden="true" />
        {unreadCount > 0 && (
          <span aria-hidden="true" className="absolute right-0 top-0 grid h-[18px] min-w-[18px] place-items-center rounded-full border border-white bg-zinc-950 px-0.5 text-2xs font-semibold text-white">
            {unreadCount > 9 ? '9+' : unreadCount}
          </span>
        )}
      </button>

      {isOpen && (
        <section
          id={panelId}
          role="dialog"
          aria-labelledby={`${panelId}-title`}
          className="absolute inset-x-2 top-full mt-2 flex max-h-[min(32rem,calc(100vh-8rem))] flex-col overflow-hidden rounded-2xl border border-zinc-200 bg-white text-zinc-950 shadow-modal supports-[height:100dvh]:max-h-[min(32rem,calc(100dvh-8rem))] sm:inset-x-auto sm:right-4 sm:w-96 lg:right-0"
        >
          <div className="flex shrink-0 items-center justify-between gap-2 border-b border-zinc-200 px-4 py-2.5">
            <div className="min-w-0">
              <h2 id={`${panelId}-title`} className="text-base font-bold">Notifications</h2>
              {unreadCount > 0 && <p aria-live="polite" className="text-xs text-zinc-600">{unreadCount} unread</p>}
            </div>
            <div className="flex shrink-0 items-center gap-1 sm:gap-2">
              {unreadCount > 0 && (
                <button
                  type="button"
                  onClick={() => markRead()}
                  disabled={isSaving}
                  className="flex min-h-11 items-center gap-1.5 rounded-lg px-2 text-xs font-semibold hover:bg-brand-50 disabled:opacity-50"
                >
                  <CheckCheck className="size-4 shrink-0" aria-hidden="true" />
                  Mark all read
                </button>
              )}
              <button
                ref={closeRef}
                type="button"
                onClick={closePanel}
                aria-label="Close notifications"
                className="grid size-10 place-items-center rounded-lg text-zinc-600 hover:bg-zinc-100 hover:text-zinc-950"
              >
                <X className="size-5" aria-hidden="true" />
              </button>
            </div>
          </div>

          {(loadError || saveError) && (
            <div role="alert" className="flex shrink-0 items-center justify-between gap-2 border-b border-zinc-200 bg-zinc-50 px-4 py-1 text-sm text-zinc-700">
              {saveError ? 'Could not mark notifications as read.' : 'Could not refresh notifications.'}
              {loadError && (
                <button type="button" onClick={() => setRetry((attempt) => attempt + 1)} className="min-h-11 shrink-0 px-1 font-semibold underline">
                  Retry
                </button>
              )}
            </div>
          )}
          <div
            role="region"
            aria-label="Recent notifications"
            tabIndex={0}
            className="min-h-0 flex-1 overflow-y-auto overscroll-contain focus-visible:outline focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-brand-600"
          >
            {isLoading ? (
              <p role="status" className="p-6 text-center text-sm text-zinc-600">Loading notifications…</p>
            ) : notifications.length ? (
              <ul className="divide-y divide-zinc-200">
                {notifications.slice(0, 15).map((item) => {
                  const Icon = notificationIcons[item.type] || Info;
                  const title = item.title || 'System notification';
                  return (
                    <li key={item.id} className={`flex items-start gap-3 px-4 py-3 ${item.is_read ? '' : 'bg-brand-50'}`}>
                      <span className={`grid size-9 shrink-0 place-items-center rounded-xl ${item.is_read ? 'bg-zinc-100 text-zinc-600' : 'bg-brand-100 text-zinc-950'}`}>
                        <Icon className="size-4" aria-hidden="true" />
                      </span>
                      <div className="min-w-0 flex-1">
                        <p className={`text-sm [overflow-wrap:anywhere] ${item.is_read ? 'font-medium' : 'font-semibold'}`}>{title}</p>
                        <p className="mt-1 line-clamp-2 text-sm leading-snug text-zinc-700 [overflow-wrap:anywhere]">{item.message || item.body}</p>
                        {item.created_at && (
                          <time dateTime={item.created_at} className="mt-1 block text-xs text-zinc-600">{formatDate(item.created_at)}</time>
                        )}
                      </div>
                      {!item.is_read && (
                        <button
                          type="button"
                          aria-label={`Mark ${title} as read`}
                          title="Mark as read"
                          onClick={() => markRead(item.id)}
                          disabled={isSaving}
                          className="grid size-11 shrink-0 place-items-center rounded-lg text-zinc-700 hover:bg-brand-100 disabled:opacity-50"
                        >
                          <Check className="size-4" aria-hidden="true" />
                        </button>
                      )}
                    </li>
                  );
                })}
              </ul>
            ) : !loadError && (
              <div className="flex flex-col items-center gap-3 px-4 py-9">
                <span className="grid size-11 place-items-center rounded-full bg-zinc-100 text-zinc-600">
                  <Bell className="size-5" aria-hidden="true" />
                </span>
                <p className="text-sm font-semibold">No notifications yet</p>
              </div>
            )}
          </div>
          <Link
            to="/notifications"
            onClick={() => setIsOpen(false)}
            className="flex min-h-11 shrink-0 items-center justify-center gap-2 border-t border-zinc-200 bg-zinc-50 px-4 py-2 text-sm font-semibold hover:bg-brand-100"
          >
            View all notifications
            <ArrowRight className="size-4" aria-hidden="true" />
          </Link>
        </section>
      )}
    </div>
  );
};
