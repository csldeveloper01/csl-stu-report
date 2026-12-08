import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Bell, CheckCheck } from 'lucide-react';
import { api } from '../../api/client';
import type { NotificationItem } from '../../types';

export function NotificationsPopover() {
  const [open, setOpen] = useState(false);
  const queryClient = useQueryClient();

  const { data } = useQuery({
    queryKey: ['auth-notifications'],
    queryFn: async () => {
      const res = await api.get<{ unread_count: number; results: NotificationItem[] }>('/auth/notifications/');
      return res.data;
    },
    refetchInterval: 45000,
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

  const unread = data?.unread_count ?? 0;
  const items = data?.results ?? [];

  return (
    <div className="relative">
      <button
        type="button"
        onClick={() => setOpen((prev) => !prev)}
        className="relative rounded-md p-2 text-slate-600 hover:bg-slate-100 hover:text-slate-900"
        aria-label="Notifications"
      >
        <Bell className="h-4 w-4" />
        {unread > 0 && (
          <span className="absolute right-1 top-1 flex h-4 min-w-[16px] items-center justify-center rounded-full bg-rose-600 px-1 text-[10px] font-bold text-white">
            {unread > 99 ? '99+' : unread}
          </span>
        )}
      </button>

      {open && (
        <div className="absolute right-0 z-50 mt-2 w-80 rounded-xl border border-slate-200 bg-white shadow-lg sm:w-96">
          <div className="flex items-center justify-between border-b border-slate-100 px-4 py-2.5">
            <span className="text-sm font-semibold text-slate-900">Notifications</span>
            {unread > 0 && (
              <button
                type="button"
                onClick={() => markAllRead.mutate()}
                className="inline-flex items-center gap-1 text-xs font-medium text-[#114b9a] hover:underline"
              >
                <CheckCheck className="h-3.5 w-3.5" />
                Mark all read
              </button>
            )}
          </div>
          <div className="max-h-80 divide-y divide-slate-100 overflow-y-auto">
            {items.length === 0 ? (
              <p className="px-4 py-6 text-center text-xs text-slate-500">No notifications yet.</p>
            ) : (
              items.map((item) => (
                <div
                  key={item.id}
                  onClick={() => {
                    if (!item.is_read) {
                      markRead.mutate(item.id);
                    }
                  }}
                  className={`cursor-pointer px-4 py-3 text-xs transition hover:bg-slate-50 ${
                    item.is_read ? 'bg-white' : 'bg-sky-50/60'
                  }`}
                >
                  <div className="flex items-start justify-between gap-2">
                    <p className="font-semibold text-slate-900">{item.title}</p>
                    {!item.is_read && <span className="mt-1 h-2 w-2 shrink-0 rounded-full bg-[#114b9a]" />}
                  </div>
                  <p className="mt-0.5 text-slate-600">{item.message}</p>
                  {item.related_batch_name && (
                    <p className="mt-1 text-[11px] font-medium text-slate-500">
                      Batch: {item.related_batch_name}
                    </p>
                  )}
                </div>
              ))
            )}
          </div>
        </div>
      )}
    </div>
  );
}
