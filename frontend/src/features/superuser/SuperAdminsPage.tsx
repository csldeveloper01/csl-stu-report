import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { z } from 'zod';
import { KeyRound, Pencil, Plus, Power } from 'lucide-react';
import { api, extractApiError } from '../../api/client';
import { useAuth } from '../../context/AuthContext';
import { useToast } from '../../context/ToastContext';
import type { PaginatedResponse, SuperAdminRecord } from '../../types';
import { Button } from '../../components/ui/Button';
import { Card } from '../../components/ui/Card';
import { Input } from '../../components/ui/Input';
import { Modal } from '../../components/ui/Modal';
import { PageHeader } from '../../components/ui/PageHeader';
import { AccountLifecycleBadge } from '../../components/ui/Badge';
import { PasswordCreationFields, SetPasswordModal } from '../../components/ui/PasswordFields';
import { DataTable, Pagination, SearchFilterBar } from '../../components/ui/Table';
import { ErrorState, LoadingState } from '../../components/ui/States';

const createSuperAdminSchema = z
  .object({
    full_name: z.string().min(2, 'Full name is required.'),
    email: z.string().email('Valid email is required.'),
    password: z.string().min(8, 'Password must be at least 8 characters.'),
    confirm_password: z.string().min(8, 'Please confirm the password.'),
  })
  .refine((d) => d.password === d.confirm_password, {
    message: 'Passwords do not match.',
    path: ['confirm_password'],
  });

const editSuperAdminSchema = z.object({
  full_name: z.string().min(2, 'Full name is required.'),
  email: z.string().email('Valid email is required.'),
});

export function SuperAdminsPage() {
  const { user: currentUser } = useAuth();
  const { notify } = useToast();
  const qc = useQueryClient();
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(1);
  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<SuperAdminRecord | null>(null);
  const [showCreatePwd, setShowCreatePwd] = useState(false);
  const [pwdTarget, setPwdTarget] = useState<SuperAdminRecord | null>(null);

  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['admin-super-admins', search, page],
    queryFn: async () => {
      const params: Record<string, string | number> = { page };
      if (search) params.search = search;
      return (await api.get<PaginatedResponse<SuperAdminRecord>>('/admin/super-admins/', { params })).data;
    },
  });

  const createForm = useForm<z.infer<typeof createSuperAdminSchema>>({
    resolver: zodResolver(createSuperAdminSchema),
  });
  const editForm = useForm<z.infer<typeof editSuperAdminSchema>>({
    resolver: zodResolver(editSuperAdminSchema),
  });

  const onCreate = async (values: z.infer<typeof createSuperAdminSchema>) => {
    try {
      await api.post<SuperAdminRecord>('/admin/super-admins/', values);
      notify('Super Admin account created and ready for immediate sign-in.', 'success');
      setModalOpen(false);
      createForm.reset();
      qc.invalidateQueries({ queryKey: ['admin-super-admins'] });
    } catch (err) {
      notify(extractApiError(err), 'error');
    }
  };

  const onEdit = async (values: z.infer<typeof editSuperAdminSchema>) => {
    if (!editing) return;
    try {
      await api.patch(`/admin/super-admins/${editing.id}/`, values);
      notify('Super Admin updated.', 'success');
      setModalOpen(false);
      qc.invalidateQueries({ queryKey: ['admin-super-admins'] });
    } catch (err) {
      notify(extractApiError(err), 'error');
    }
  };

  const toggleMutation = useMutation({
    mutationFn: async (id: string) => (await api.post(`/admin/super-admins/${id}/toggle-active/`)).data,
    onSuccess: () => {
      notify('Super Admin status updated.', 'success');
      qc.invalidateQueries({ queryKey: ['admin-super-admins'] });
    },
    onError: (err) => notify(extractApiError(err), 'error'),
  });

  return (
    <div className="space-y-5">
      <PageHeader
        title="Super Admins"
        description="Manage platform Super Admin accounts and reset credentials directly."
        actions={
          <Button
            onClick={() => {
              setEditing(null);
              setShowCreatePwd(false);
              createForm.reset({ full_name: '', email: '', password: '', confirm_password: '' });
              setModalOpen(true);
            }}
            icon={<Plus className="h-4 w-4" />}
          >
            Create Super Admin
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
            placeholder="Search by name or email..."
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
              emptyTitle="No Super Admins found"
              columns={[
                {
                  key: 'admin',
                  header: 'Super Admin',
                  render: (r) => (
                    <div>
                      <p className="font-semibold text-slate-900">
                        {r.full_name}
                        {currentUser?.id === r.id && (
                          <span className="ml-2 text-[11px] font-medium text-slate-500">(You)</span>
                        )}
                      </p>
                      <p className="text-xs text-slate-500">{r.email}</p>
                    </div>
                  ),
                },
                {
                  key: 'status',
                  header: 'Status',
                  render: (r) => <AccountLifecycleBadge onboardingStatus={r.onboarding_status} isActive={r.is_active} />,
                },
                {
                  key: 'actions',
                  header: 'Actions',
                  className: 'text-right',
                  render: (r) => {
                    const isSuspended = r.onboarding_status === 'SUSPENDED' || !r.is_active;
                    const isSelf = currentUser?.id === r.id;
                    return (
                      <div className="flex flex-wrap items-center justify-end gap-1.5">
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={() => {
                            setEditing(r);
                            editForm.reset({ full_name: r.full_name, email: r.email });
                            setModalOpen(true);
                          }}
                          icon={<Pencil className="h-3.5 w-3.5" />}
                        >
                          Edit
                        </Button>
                        {!isSuspended && (
                          <Button
                            size="sm"
                            variant="outline"
                            onClick={() => setPwdTarget(r)}
                            icon={<KeyRound className="h-3.5 w-3.5" />}
                          >
                            Reset Pwd
                          </Button>
                        )}
                        {!isSelf && (
                          <Button
                            size="sm"
                            variant="ghost"
                            onClick={() => toggleMutation.mutate(r.id)}
                            icon={<Power className="h-3.5 w-3.5" />}
                          >
                            {isSuspended ? 'Reactivate' : 'Suspend'}
                          </Button>
                        )}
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

      <Modal open={modalOpen} onClose={() => setModalOpen(false)} title={editing ? 'Edit Super Admin' : 'Create Super Admin'}>
        {editing ? (
          <form onSubmit={editForm.handleSubmit(onEdit)} className="space-y-4">
            <Input label="Full Name" error={editForm.formState.errors.full_name?.message} {...editForm.register('full_name')} />
            <Input label="Email Address" type="email" error={editForm.formState.errors.email?.message} {...editForm.register('email')} />
            <div className="flex justify-end gap-2 pt-2">
              <Button variant="outline" type="button" onClick={() => setModalOpen(false)}>Cancel</Button>
              <Button type="submit" loading={editForm.formState.isSubmitting}>Save Changes</Button>
            </div>
          </form>
        ) : (
          <form onSubmit={createForm.handleSubmit(onCreate)} className="space-y-4">
            <Input label="Full Name" error={createForm.formState.errors.full_name?.message} {...createForm.register('full_name')} />
            <Input label="Email Address" type="email" error={createForm.formState.errors.email?.message} {...createForm.register('email')} />

            <PasswordCreationFields
              visible={showCreatePwd}
              onToggleVisibility={() => setShowCreatePwd((v) => !v)}
              onGenerate={(gen) => {
                createForm.setValue('password', gen, { shouldValidate: true });
                createForm.setValue('confirm_password', gen, { shouldValidate: true });
                setShowCreatePwd(true);
              }}
              passwordError={createForm.formState.errors.password?.message}
              confirmPasswordError={createForm.formState.errors.confirm_password?.message}
              passwordFieldProps={createForm.register('password')}
              confirmPasswordFieldProps={createForm.register('confirm_password')}
            />

            <div className="flex justify-end gap-2 pt-2">
              <Button variant="outline" type="button" onClick={() => setModalOpen(false)}>Cancel</Button>
              <Button type="submit" loading={createForm.formState.isSubmitting}>Create Super Admin</Button>
            </div>
          </form>
        )}
      </Modal>

      <SetPasswordModal
        open={Boolean(pwdTarget)}
        onClose={() => setPwdTarget(null)}
        accountName={pwdTarget?.full_name || ''}
        accountEmail={pwdTarget?.email || ''}
        roleLabel="Super Admin"
        endpoint={pwdTarget ? `/admin/super-admins/${pwdTarget.id}/reset-password/` : ''}
        onSuccess={() => qc.invalidateQueries({ queryKey: ['admin-super-admins'] })}
      />
    </div>
  );
}
