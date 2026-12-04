import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { z } from 'zod';
import { Copy, KeyRound, Pencil, Plus, Power } from 'lucide-react';
import { api, extractApiError } from '../../api/client';
import { useToast } from '../../context/ToastContext';
import type { College, CollegeAdminRecord, PaginatedResponse } from '../../types';
import { Button } from '../../components/ui/Button';
import { Card } from '../../components/ui/Card';
import { Input, Select } from '../../components/ui/Input';
import { Modal } from '../../components/ui/Modal';
import { PageHeader } from '../../components/ui/PageHeader';
import { StatusBadge } from '../../components/ui/Badge';
import { DataTable, Pagination, SearchFilterBar } from '../../components/ui/Table';
import { ErrorState, LoadingState } from '../../components/ui/States';

const caSchema = z.object({
  full_name: z.string().min(2, 'Full name is required.'),
  email: z.string().email('Valid email is required.'),
  college: z.string().min(1, 'Select a college.'),
});

export function CollegeAdminsPage() {
  const { notify } = useToast();
  const qc = useQueryClient();
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(1);
  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<CollegeAdminRecord | null>(null);
  const [setupUrl, setSetupUrl] = useState<string | null>(null);

  const collegesQuery = useQuery({
    queryKey: ['colleges-all'],
    queryFn: async () => (await api.get<PaginatedResponse<College>>('/organisations/colleges/', { params: { page_size: 100 } })).data.results,
  });

  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['admin-college-admins', search, page],
    queryFn: async () => {
      const params: Record<string, string | number> = { page };
      if (search) params.search = search;
      return (await api.get<PaginatedResponse<CollegeAdminRecord>>('/admin/college-admins/', { params })).data;
    },
  });

  const {
    register,
    handleSubmit,
    reset,
    formState: { errors, isSubmitting },
  } = useForm<z.infer<typeof caSchema>>({ resolver: zodResolver(caSchema) });

  const onSubmit = async (values: z.infer<typeof caSchema>) => {
    try {
      if (editing) {
        await api.patch(`/admin/college-admins/${editing.id}/`, values);
        notify('College Admin updated.', 'success');
      } else {
        const res = await api.post<CollegeAdminRecord>('/admin/college-admins/', values);
        notify('College Admin created.', 'success');
        if (res.data.setup_url) setSetupUrl(res.data.setup_url);
      }
      setModalOpen(false);
      qc.invalidateQueries({ queryKey: ['admin-college-admins'] });
    } catch (err) {
      notify(extractApiError(err), 'error');
    }
  };

  const toggleMutation = useMutation({
    mutationFn: async (id: string) => (await api.post(`/admin/college-admins/${id}/toggle-active/`)).data,
    onSuccess: () => {
      notify('Account status updated.', 'success');
      qc.invalidateQueries({ queryKey: ['admin-college-admins'] });
    },
    onError: (err) => notify(extractApiError(err), 'error'),
  });

  const resetPwdMutation = useMutation({
    mutationFn: async (id: string) => (await api.post<{ setup_url: string }>(`/admin/college-admins/${id}/reset-password/`)).data,
    onSuccess: (res) => {
      notify('Password reset link issued.', 'success');
      setSetupUrl(res.setup_url);
    },
    onError: (err) => notify(extractApiError(err), 'error'),
  });

  const collegeOptions = (collegesQuery.data || []).filter((c) => c.is_active).map((c) => ({ value: c.id, label: `${c.name} (${c.code})` }));

  return (
    <div className="space-y-5">
      <PageHeader
        title="College Admins"
        description="Assign read-only academic monitoring administrators strictly to a single college."
        actions={
          <Button
            onClick={() => {
              setEditing(null);
              reset({ full_name: '', email: '', college: '' });
              setModalOpen(true);
            }}
            icon={<Plus className="h-4 w-4" />}
          >
            Create College Admin
          </Button>
        }
      />

      <Card>
        <div className="p-4 border-b border-slate-100">
          <SearchFilterBar
            search={search}
            onSearchChange={(v) => {
              setSearch(v);
              setPage(1);
            }}
            placeholder="Search by name, email, or college..."
          />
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
              emptyTitle="No College Admins found"
              emptyDescription="Create a College Admin account and bind it to a college."
              columns={[
                {
                  key: 'admin',
                  header: 'College Admin',
                  render: (r) => (
                    <div>
                      <p className="font-semibold text-slate-900">{r.full_name}</p>
                      <p className="text-xs text-slate-500">{r.email}</p>
                    </div>
                  ),
                },
                {
                  key: 'college',
                  header: 'Assigned College',
                  render: (r) => (
                    <span className="text-sm font-medium text-slate-800">
                      {r.college_name} <span className="font-mono text-xs text-slate-400">({r.college_code})</span>
                    </span>
                  ),
                },
                {
                  key: 'status',
                  header: 'Status',
                  render: (r) => <StatusBadge status={r.is_active ? 'ACTIVE' : 'INACTIVE'} />,
                },
                {
                  key: 'actions',
                  header: 'Actions',
                  className: 'text-right',
                  render: (r) => (
                    <div className="flex flex-wrap items-center justify-end gap-1.5">
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={() => {
                          setEditing(r);
                          reset({ full_name: r.full_name, email: r.email, college: r.college });
                          setModalOpen(true);
                        }}
                        icon={<Pencil className="h-3.5 w-3.5" />}
                      >
                        Edit
                      </Button>
                      <Button size="sm" variant="ghost" onClick={() => resetPwdMutation.mutate(r.id)} icon={<KeyRound className="h-3.5 w-3.5" />}>
                        Reset Pwd
                      </Button>
                      <Button size="sm" variant="ghost" onClick={() => toggleMutation.mutate(r.id)} icon={<Power className="h-3.5 w-3.5" />}>
                        {r.is_active ? 'Deactivate' : 'Activate'}
                      </Button>
                    </div>
                  ),
                },
              ]}
            />
            <Pagination page={page} totalCount={data?.count || 0} onPageChange={setPage} />
          </>
        )}
      </Card>

      <Modal open={modalOpen} onClose={() => setModalOpen(false)} title={editing ? 'Edit College Admin' : 'Create College Admin'}>
        <form onSubmit={handleSubmit(onSubmit)} className="space-y-4">
          <Input label="Full Name" error={errors.full_name?.message} {...register('full_name')} />
          <Input label="Email Address" type="email" error={errors.email?.message} {...register('email')} />
          <Select label="College" placeholder="Select College" options={collegeOptions} error={errors.college?.message} {...register('college')} />
          <div className="flex justify-end gap-2 pt-2">
            <Button variant="outline" type="button" onClick={() => setModalOpen(false)}>Cancel</Button>
            <Button type="submit" loading={isSubmitting}>{editing ? 'Save Changes' : 'Create Account'}</Button>
          </div>
        </form>
      </Modal>

      <Modal open={Boolean(setupUrl)} onClose={() => setSetupUrl(null)} title="One-Time Password Setup Invitation">
        <div className="space-y-3">
          <p className="text-xs text-slate-600">Share this secure setup link if SMTP email delivery is not configured locally:</p>
          <div className="p-3 rounded-xl bg-slate-50 border border-slate-200 font-mono text-xs break-all">{setupUrl}</div>
          <div className="flex justify-end gap-2">
            <Button
              size="sm"
              variant="outline"
              icon={<Copy className="h-3.5 w-3.5" />}
              onClick={() => {
                if (setupUrl) {
                  navigator.clipboard.writeText(setupUrl);
                  notify('Setup link copied.', 'success');
                }
              }}
            >
              Copy Link
            </Button>
            <Button size="sm" onClick={() => setSetupUrl(null)}>Done</Button>
          </div>
        </div>
      </Modal>
    </div>
  );
}
