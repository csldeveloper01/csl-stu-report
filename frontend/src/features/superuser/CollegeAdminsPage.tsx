import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { z } from 'zod';
import { KeyRound, Mail, Pencil, Plus, Power } from 'lucide-react';
import { api, extractApiError } from '../../api/client';
import { useToast } from '../../context/ToastContext';
import type { College, CollegeAdminRecord, PaginatedResponse } from '../../types';
import { Button } from '../../components/ui/Button';
import { Card } from '../../components/ui/Card';
import { Input, Select } from '../../components/ui/Input';
import { Modal } from '../../components/ui/Modal';
import { PageHeader } from '../../components/ui/PageHeader';
import { AccountLifecycleBadge, InvitationStatusBadge } from '../../components/ui/Badge';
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
        const stage = res.data.invitation_delivery_stage;
        if (stage === 'FAILED' || stage === 'RETRY_SCHEDULED' || res.data.invitation_email_sent === false) {
          notify('College Admin created (Pending Registration), but invitation email failed. Use Resend Invite once transport is healthy.', 'error');
        } else if (stage === 'SENT_TO_SMTP' || res.data.invitation_email_sent === true) {
          notify('College Admin created (Pending Registration) and setup invitation sent to SMTP.', 'success');
        } else {
          notify('College Admin created (Pending Registration). Setup invitation queued for delivery.', 'success');
        }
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
    mutationFn: async (id: string) => (await api.post<{ detail: string }>(`/admin/college-admins/${id}/reset-password/`)).data,
    onSuccess: (res) => {
      notify(res.detail || 'Password reset invitation queued for delivery.', 'success');
      qc.invalidateQueries({ queryKey: ['admin-college-admins'] });
    },
    onError: (err) => notify(extractApiError(err), 'error'),
  });

  const resendInviteMutation = useMutation({
    mutationFn: async (id: string) => (await api.post<CollegeAdminRecord>(`/admin/college-admins/${id}/resend-invitation/`)).data,
    onSuccess: () => {
      notify('Setup invitation queued for delivery.', 'success');
      qc.invalidateQueries({ queryKey: ['admin-college-admins'] });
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
                  render: (r) => (
                    <div className="flex flex-col items-start gap-1">
                      <AccountLifecycleBadge onboardingStatus={r.onboarding_status} isActive={r.is_active} />
                      <InvitationStatusBadge
                        stage={r.invitation_delivery_stage}
                        status={r.invitation_delivery_status}
                        mustChangePassword={r.must_change_password}
                        nextRetryAt={r.invitation_next_retry_at}
                        error={r.invitation_last_error}
                      />
                    </div>
                  ),
                },
                {
                  key: 'actions',
                  header: 'Actions',
                  className: 'text-right',
                  render: (r) => {
                    const isPending = r.onboarding_status === 'PENDING_REGISTRATION' || r.onboarding_status === 'INVITATION_SENT';
                    const isSuspended = r.onboarding_status === 'SUSPENDED';
                    return (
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
                        {isPending && !isSuspended && (
                          <Button
                            size="sm"
                            variant="outline"
                            loading={resendInviteMutation.isPending}
                            onClick={() => resendInviteMutation.mutate(r.id)}
                            icon={<Mail className="h-3.5 w-3.5" />}
                          >
                            Resend Invite
                          </Button>
                        )}
                        {r.onboarding_status === 'ACTIVE' && r.is_active && (
                          <Button size="sm" variant="ghost" onClick={() => resetPwdMutation.mutate(r.id)} icon={<KeyRound className="h-3.5 w-3.5" />}>
                            Reset Pwd
                          </Button>
                        )}
                        <Button size="sm" variant="ghost" onClick={() => toggleMutation.mutate(r.id)} icon={<Power className="h-3.5 w-3.5" />}>
                          {isSuspended ? 'Reactivate' : 'Suspend'}
                        </Button>
                      </div>
                    );
                  },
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
    </div>
  );
}
