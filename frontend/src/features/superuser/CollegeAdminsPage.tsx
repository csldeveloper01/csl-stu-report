import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { z } from 'zod';
import { KeyRound, Pencil, Plus, Power } from 'lucide-react';
import { api, extractApiError } from '../../api/client';
import { useToast } from '../../context/ToastContext';
import type { College, CollegeAdminRecord, PaginatedResponse } from '../../types';
import { Button } from '../../components/ui/Button';
import { Card } from '../../components/ui/Card';
import { Input, Select } from '../../components/ui/Input';
import { Modal } from '../../components/ui/Modal';
import { PageHeader } from '../../components/ui/PageHeader';
import { AccountLifecycleBadge } from '../../components/ui/Badge';
import { PasswordCreationFields, SetPasswordModal } from '../../components/ui/PasswordFields';
import { BulkActionBar, DataTable, Pagination, SearchFilterBar, useBulkSelection } from '../../components/ui/Table';
import { ErrorState, LoadingState } from '../../components/ui/States';

const caCreateSchema = z
  .object({
    full_name: z.string().min(2, 'Full name is required.'),
    email: z.string().email('Valid email is required.'),
    college: z.string().min(1, 'Select a college.'),
    password: z.string().min(8, 'Password must be at least 8 characters.'),
    confirm_password: z.string().min(8, 'Please confirm the password.'),
  })
  .refine((d) => d.password === d.confirm_password, {
    message: 'Passwords do not match.',
    path: ['confirm_password'],
  });

const caEditSchema = z.object({
  full_name: z.string().min(2, 'Full name is required.'),
  email: z.string().email('Valid email is required.'),
  college: z.string().min(1, 'Select a college.'),
});

export function CollegeAdminsPage() {
  const { notify } = useToast();
  const qc = useQueryClient();
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(1);
  const caSel = useBulkSelection([search, page]);
  const [bulkBusy, setBulkBusy] = useState(false);
  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<CollegeAdminRecord | null>(null);
  const [showCreatePwd, setShowCreatePwd] = useState(false);
  const [pwdTarget, setPwdTarget] = useState<CollegeAdminRecord | null>(null);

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

  const createForm = useForm<z.infer<typeof caCreateSchema>>({
    resolver: zodResolver(caCreateSchema),
  });
  const editForm = useForm<z.infer<typeof caEditSchema>>({
    resolver: zodResolver(caEditSchema),
  });

  const onCreate = async (values: z.infer<typeof caCreateSchema>) => {
    try {
      await api.post<CollegeAdminRecord>('/admin/college-admins/', values);
      notify('College Admin account created and active for immediate sign-in.', 'success');
      setModalOpen(false);
      createForm.reset();
      qc.invalidateQueries({ queryKey: ['admin-college-admins'] });
    } catch (err) {
      notify(extractApiError(err), 'error');
    }
  };

  const onEdit = async (values: z.infer<typeof caEditSchema>) => {
    if (!editing) return;
    try {
      await api.patch(`/admin/college-admins/${editing.id}/`, values);
      notify('College Admin updated.', 'success');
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
              setShowCreatePwd(false);
              createForm.reset({ full_name: '', email: '', college: '', password: '', confirm_password: '' });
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
            <BulkActionBar selectedCount={caSel.selectedIds.size} onClear={caSel.clearSelection}>
              <Button
                size="sm"
                variant="outline"
                loading={bulkBusy}
                onClick={async () => {
                  setBulkBusy(true);
                  const res = await Promise.allSettled(
                    Array.from(caSel.selectedIds).map((id) => api.post(`/admin/college-admins/${id}/toggle-active/`))
                  );
                  const ok = res.filter((r) => r.status === 'fulfilled').length;
                  const fail = res.length - ok;
                  setBulkBusy(false);
                  if (ok > 0) notify(`Updated status for ${ok} College Admin(s).`, 'success');
                  if (fail > 0) notify(`${fail} College Admin(s) could not be updated.`, 'error');
                  caSel.clearSelection();
                  qc.invalidateQueries({ queryKey: ['admin-college-admins'] });
                }}
                icon={<Power className="h-3.5 w-3.5" />}
              >
                Toggle Status
              </Button>
            </BulkActionBar>
            <DataTable
              rowKey={(r) => r.id}
              data={data?.results || []}
              selectable
              selectedIds={caSel.selectedIds}
              onToggleRow={caSel.toggleRow}
              onToggleAllPage={caSel.toggleAllPage}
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
                  render: (r) => <AccountLifecycleBadge onboardingStatus={r.onboarding_status} isActive={r.is_active} />,
                },
                {
                  key: 'actions',
                  header: 'Actions',
                  className: 'text-right',
                  render: (r) => {
                    const isSuspended = r.onboarding_status === 'SUSPENDED';
                    return (
                      <div className="flex flex-wrap items-center justify-end gap-1.5">
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={() => {
                            setEditing(r);
                            editForm.reset({ full_name: r.full_name, email: r.email, college: r.college });
                            setModalOpen(true);
                          }}
                          icon={<Pencil className="h-3.5 w-3.5" />}
                        >
                          Edit
                        </Button>
                        {!isSuspended && (
                          <Button size="sm" variant="outline" onClick={() => setPwdTarget(r)} icon={<KeyRound className="h-3.5 w-3.5" />}>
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
        {editing ? (
          <form onSubmit={editForm.handleSubmit(onEdit)} className="space-y-4">
            <Input label="Full Name" error={editForm.formState.errors.full_name?.message} {...editForm.register('full_name')} />
            <Input label="Email Address" type="email" error={editForm.formState.errors.email?.message} {...editForm.register('email')} />
            <Select label="College" placeholder="Select College" options={collegeOptions} error={editForm.formState.errors.college?.message} {...editForm.register('college')} />
            <div className="flex justify-end gap-2 pt-2">
              <Button variant="outline" type="button" onClick={() => setModalOpen(false)}>Cancel</Button>
              <Button type="submit" loading={editForm.formState.isSubmitting}>Save Changes</Button>
            </div>
          </form>
        ) : (
          <form onSubmit={createForm.handleSubmit(onCreate)} className="space-y-4">
            <Input label="Full Name" error={createForm.formState.errors.full_name?.message} {...createForm.register('full_name')} />
            <Input label="Email Address" type="email" error={createForm.formState.errors.email?.message} {...createForm.register('email')} />
            <Select label="College" placeholder="Select College" options={collegeOptions} error={createForm.formState.errors.college?.message} {...createForm.register('college')} />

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
              <Button type="submit" loading={createForm.formState.isSubmitting}>Create Account</Button>
            </div>
          </form>
        )}
      </Modal>

      <SetPasswordModal
        open={Boolean(pwdTarget)}
        onClose={() => setPwdTarget(null)}
        accountName={pwdTarget?.full_name || ''}
        accountEmail={pwdTarget?.email || ''}
        roleLabel="College Admin"
        endpoint={pwdTarget ? `/admin/college-admins/${pwdTarget.id}/reset-password/` : ''}
        onSuccess={() => qc.invalidateQueries({ queryKey: ['admin-college-admins'] })}
      />
    </div>
  );
}
