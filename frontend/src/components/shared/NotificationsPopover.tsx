import { useCallback, useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { useNavigate } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Bell, CheckCheck, FolderKanban } from 'lucide-react';
import { api } from '../../api/client';
import type { NotificationItem } from '../../types';

interface PopoverPosition {
  top: number;
  left: number;
  width: number;
  maxHeight: number;
}

export function NotificationsPopover() {
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const [pos, setPos] = useState<PopoverPosition>({ top: 56, left: 16, width: 352, maxHeight: 380 });
  const buttonRef = useRef<HTMLButtonElement | null>(null);
  const panelRef = useRef<HTMLDivElement | null>(null);
  const queryClient = useQueryClient();

  const { data } = useQuery({
    queryKey: ['auth-notifications'],
    queryFn: async () => {
      const res = await api.get<{ unread_count: number; results: NotificationItem[] }>('/auth/notifications/');
      return res.data;
    },
    refetchInterval: 45_000,
    staleTime: 20_000,
  });

  const markRead = useMutation({
    mutationFn: async (id: string) => {
      await api.post(`/auth/notifications/${id}/read/`);
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['auth-notifications'] });
    },
  });

  const markAllRead = useMutation({
    mutationFn: async () => {
      await api.post('/auth/notifications/read-all/');
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['auth-notifications'] });
    },
  });

  const updatePosition = useCallback(() => {
    const btn = buttonRef.current;
    if (!btn || typeof window === 'undefined') return;

    const rect = btn.getBoundingClientRect();
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    const margin = 12;
    const width = Math.min(384, vw - margin * 2);

    // Prefer aligning right edge with button, clamped inside viewport
    let left = rect.right - width;
    if (left < margin) left = Math.max(margin, rect.left);
    if (left + width > vw - margin) left = Math.max(margin, vw - width - margin);

    const spaceBelow = vh - rect.bottom - margin;
    const spaceAbove = rect.top - margin;
    const openUpward = spaceBelow < 240 && spaceAbove > spaceBelow;

    const availableHeight = openUpward ? spaceAbove : spaceBelow;
    const maxHeight = Math.max(180, Math.min(400, availableHeight - 8));
    const top = openUpward
      ? Math.max(margin, rect.top - Math.min(maxHeight, 360) - 8)
      : Math.min(vh - margin - 180, rect.bottom + 8);

    setPos({ top, left, width, maxHeight });
  }, []);

  useEffect(() => {
    if (!open) return;
    updatePosition();

    const handleClickOutside = (e: MouseEvent) => {
      const target = e.target as Node | null;
      if (buttonRef.current?.contains(target) || panelRef.current?.contains(target)) return;
      setOpen(false);
    };
    const handleEscape = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setOpen(false);
    };

    window.addEventListener('resize', updatePosition);
    window.addEventListener('scroll', updatePosition, true);
    document.addEventListener('mousedown', handleClickOutside);
    document.addEventListener('keydown', handleEscape);
    return () => {
      window.removeEventListener('resize', updatePosition);
      window.removeEventListener('scroll', updatePosition, true);
      document.removeEventListener('mousedown', handleClickOutside);
      document.removeEventListener('keydown', handleEscape);
    };
  }, [open, updatePosition]);

  const unread = data?.unread_count ?? 0;
  const items = data?.results ?? [];

  return (
    <div className="relative inline-flex">
      <button
        ref={buttonRef}
        type="button"
        onClick={() => setOpen((prev) => !prev)}
        className="relative rounded-lg p-2 text-slate-600 hover:bg-slate-100 hover:text-slate-900 cursor-pointer"
        aria-label="Notifications"
        aria-expanded={open}
      >
        <Bell className="h-4 w-4" />
        {unread > 0 && (
          <span className="absolute right-0.5 top-0.5 flex h-4 min-w-[16px] items-center justify-center rounded-full bg-rose-600 px-1 text-[10px] font-bold text-white">
            {unread > 99 ? '99+' : unread}
          </span>
        )}
      </button>

      {open &&
        typeof document !== 'undefined' &&
        createPortal(
          <div
            ref={panelRef}
            style={{
              position: 'fixed',
              top: `${pos.top}px`,
              left: `${pos.left}px`,
              width: `${pos.width}px`,
              maxHeight: `${pos.maxHeight}px`,
            }}
            className="z-[9999] flex flex-col rounded-xl border border-slate-200 bg-white shadow-xl"
            role="dialog"
            aria-label="Notifications panel"
          >
            <div className="flex shrink-0 items-center justify-between border-b border-slate-100 px-4 py-2.5">
              <span className="text-sm font-semibold text-slate-900">Notifications</span>
              {unread > 0 && (
                <button
                  type="button"
                  onClick={() => markAllRead.mutate()}
                  className="inline-flex items-center gap-1 text-xs font-medium text-[#114b9a] hover:underline cursor-pointer"
                >
                  <CheckCheck className="h-3.5 w-3.5" />
                  Mark all read
                </button>
              )}
            </div>
            <div className="flex-1 divide-y divide-slate-100 overflow-y-auto">
              {items.length === 0 ? (
                <p className="px-4 py-6 text-center text-xs text-slate-500">No notifications yet.</p>
              ) : (
                items.map((item) => {
                  const isProjectNotif = item.notification_type === 'PROJECT_ASSIGNED';
                  const targetRoute =
                    typeof item.metadata?.route === 'string'
                      ? item.metadata.route
                      : isProjectNotif
                        ? '/student/projects'
                        : null;
                  return (
                    <div
                      key={item.id}
                      onClick={() => {
                        if (!item.is_read) {
                          markRead.mutate(item.id);
                        }
                        setOpen(false);
                        if (targetRoute) {
                          navigate(targetRoute);
                        }
                      }}
                      className={`cursor-pointer px-4 py-3 text-xs transition hover:bg-slate-50 ${
                        item.is_read ? 'bg-white' : 'bg-sky-50/60'
                      }`}
                    >
                      <div className="flex items-start justify-between gap-2">
                        <div className="flex items-center gap-1.5">
                          {isProjectNotif && (
                            <FolderKanban className="h-3.5 w-3.5 shrink-0 text-[#114b9a]" aria-hidden="true" />
                          )}
                          <p className="font-semibold text-slate-900">{item.title}</p>
                        </div>
                        {!item.is_read && <span className="mt-1 h-2 w-2 shrink-0 rounded-full bg-[#114b9a]" />}
                      </div>
                      <p className="mt-0.5 text-slate-600">{item.message}</p>
                      {item.related_batch_name && (
                        <p className="mt-1 text-[11px] font-medium text-slate-500">
                          Batch: {item.related_batch_name}
                        </p>
                      )}
                    </div>
                  );
                })
              )}
            </div>
          </div>,
          document.body
        )}
    </div>
  );
}
