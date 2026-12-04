import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { api, extractApiError } from '../../api/client';
import type { PaginatedResponse } from '../../types';
import { Card } from '../../components/ui/Card';
import { Select } from '../../components/ui/Input';
import { PageHeader } from '../../components/ui/PageHeader';
import { DataTable, Pagination, SearchFilterBar } from '../../components/ui/Table';
import { ErrorState, LoadingState } from '../../components/ui/States';

interface AuditRow {
  id: string;
  actor_email: string;
  actor_role: string;
  action: string;
  target_type: string;
  target_id: string;
  after_data: Record<string, unknown> | null;
  ip_address: string | null;
  created_at: string;
}

export function AuditLogsPage() {
  const [search, setSearch] = useState('');
  const [roleFilter, setRoleFilter] = useState('');
  const [page, setPage] = useState(1);

  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['audit-logs', search, roleFilter, page],
    queryFn: async () => {
      const params: Record<string, string | number> = { page };
      if (search) params.search = search;
      if (roleFilter) params.actor_role = roleFilter;
      return (await api.get<PaginatedResponse<AuditRow>>('/audit/logs/', { params })).data;
    },
  });

  return (
    <div className="space-y-5">
      <PageHeader title="Audit Logs" description="Immutable record of administrative and academic actions across CSL." />
      <Card>
        <div className="p-4 border-b border-slate-100">
          <SearchFilterBar
            search={search}
            onSearchChange={(v) => {
              setSearch(v);
              setPage(1);
            }}
            placeholder="Search actor email, action, or target..."
          >
            <Select
              value={roleFilter}
              onChange={(e) => {
                setRoleFilter(e.target.value);
                setPage(1);
              }}
              placeholder="All Roles"
              options={[
                { value: 'SUPERUSER', label: 'Superuser' },
                { value: 'TUTOR', label: 'Tutor' },
                { value: 'COLLEGE_ADMIN', label: 'College Admin' },
                { value: 'STUDENT', label: 'Student' },
              ]}
            />
          </SearchFilterBar>
        </div>
        {isLoading ? (
          <LoadingState />
        ) : isError ? (
          <ErrorState message={extractApiError(error)} onRetry={refetch} />
        ) : (
          <>
            <DataTable
              rowKey={(r) => r.id}
              data={data?.results || []}
              emptyTitle="No audit events found"
              columns={[
                { key: 'time', header: 'Timestamp', render: (r) => <span className="text-xs text-slate-500">{new Date(r.created_at).toLocaleString()}</span> },
                {
                  key: 'actor',
                  header: 'Actor',
                  render: (r) => (
                    <div>
                      <p className="text-xs font-semibold text-slate-900">{r.actor_email || 'System'}</p>
                      <p className="text-[11px] text-slate-500">{r.actor_role}</p>
                    </div>
                  ),
                },
                { key: 'action', header: 'Action', render: (r) => <span className="text-xs font-mono font-semibold text-slate-800">{r.action}</span> },
                { key: 'target', header: 'Target', render: (r) => <span className="text-xs text-slate-600">{r.target_type} ({r.target_id.slice(0, 8)}…)</span> },
                {
                  key: 'details',
                  header: 'After State',
                  render: (r) => (
                    <span className="text-[11px] font-mono text-slate-500 block max-w-xs truncate">
                      {r.after_data ? JSON.stringify(r.after_data) : '—'}
                    </span>
                  ),
                },
              ]}
            />
            <Pagination page={page} totalCount={data?.count || 0} onPageChange={setPage} />
          </>
        )}
      </Card>
    </div>
  );
}
