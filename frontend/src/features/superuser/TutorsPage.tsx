import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { z } from 'zod';
import { KeyRound, Layers, Pencil, Plus, Power, Trash2 } from 'lucide-react';
import { api, extractApiError } from '../../api/client';
import { useToast } from '../../context/ToastContext';
import type { Batch, PaginatedResponse, TutorRecord } from '../../types';
import { DeleteConfirmationModal } from '../../components/shared/DeleteConfirmationModal';
import { Button } from '../../components/ui/Button';
import { Card } from '../../components/ui/Card';
import { Input, Select } from '../../components/ui/Input';
import { Modal } from '../../components/ui/Modal';
import { PageHeader } from '../../components/ui/PageHeader';
import { AccountLifecycleBadge } from '../../components/ui/Badge';
import { PasswordCreationFields, SetPasswordModal } from '../../components/ui/PasswordFields';
import { BulkActionBar, DataTable, Pagination, SearchFilterBar, useBulkSelection } from '../../components/ui/Table';
import { ErrorState, LoadingState } from '../../components/ui/States';

const tutorCreateSchema = z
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

const tutorEditSchema = z.object({
  full_name: z.string().min(2, 'Full name is required.'),
  email: z.string().email('Valid email is required.'),
});

export function TutorsPage() {
  const { notify } = useToast();
  const qc = useQueryClient();
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(1);
  const tutorSel = useBulkSelection([search, page]);
  const [bulkBusy, setBulkBusy] = useState(false);
  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<TutorRecord | null>(null);
  const [showCreatePwd, setShowCreatePwd] = useState(false);
  const [pwdTarget, setPwdTarget] = useState<TutorRecord | null>(null);
  const [batchModalTutor, setBatchModalTutor] = useState<TutorRecord | null>(null);
  const [selectedBatchId, setSelectedBatchId] = useState('');
  const [deleteIds, setDeleteIds] = useState<string[] | null>(null);

  const batchesQuery = useQuery({
    queryKey: ['batches-all'],
    queryFn: async () => (await api.get<PaginatedResponse<Batch>>('/organisations/batches/', { params: { page_size: 100 } })).data.results,
  });

  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['admin-tutors', search, page],
    queryFn: async () => {
      const params: Record<string, string | number> = { page };
      if (search) params.search = search;
      return (await api.get<PaginatedResponse<TutorRecord>>('/admin/tutors/', { params })).data;
    },
  });

  const createForm = useForm<z.infer<typeof tutorCreateSchema>>({
    resolver: zodResolver(tutorCreateSchema),
  });
  const editForm = useForm<z.infer<typeof tutorEditSchema>>({
    resolver: zodResolver(tutorEditSchema),
  });

  const onCreate = async (values: z.infer<typeof tutorCreateSchema>) => {
    try {
      await api.post<TutorRecord>('/admin/tutors/', values);
      notify('Tutor account created and active for immediate sign-in.', 'success');
      setModalOpen(false);
      createForm.reset();
      qc.invalidateQueries({ queryKey: ['admin-tutors'] });
      qc.invalidateQueries({ queryKey: ['tutors-all'] });
      qc.invalidateQueries({ queryKey: ['superuser-overview'] });
    } catch (err) {
      notify(extractApiError(err), 'error');
    }
  };

  const onEdit = async (values: z.infer<typeof tutorEditSchema>) => {
    if (!editing) return;
    try {
      await api.patch(`/admin/tutors/${editing.id}/`, values);
      notify('Tutor updated.', 'success');
      setModalOpen(false);
      qc.invalidateQueries({ queryKey: ['admin-tutors'] });
      qc.invalidateQueries({ queryKey: ['tutors-all'] });
      qc.invalidateQueries({ queryKey: ['superuser-overview'] });
    } catch (err) {
      notify(extractApiError(err), 'error');
    }
  };

  const toggleMutation = useMutation({
    mutationFn: async (id: string) => (await api.post(`/admin/tutors/${id}/toggle-active/`)).data,
    onSuccess: () => {
      notify('Tutor status updated.', 'success');
      qc.invalidateQueries({ queryKey: ['admin-tutors'] });
      qc.invalidateQueries({ queryKey: ['tutors-all'] });
      qc.invalidateQueries({ queryKey: ['superuser-overview'] });
    },
    onError: (err) => notify(extractApiError(err), 'error'),
  });

  const assignBatchMutation = useMutation({
    mutationFn: async ({ tutorId, batchId }: { tutorId: string; batchId: string }) =>
      (await api.post<TutorRecord>(`/admin/tutors/${tutorId}/assign-batches/`, { batch_ids: [batchId] })).data,
    onSuccess: (updated) => {
      notify('Batch assigned to tutor.', 'success');
      setSelectedBatchId('');
      setBatchModalTutor(updated);
      qc.invalidateQueries({ queryKey: ['admin-tutors'] });
      qc.invalidateQueries({ queryKey: ['tutors-all'] });
      qc.invalidateQueries({ queryKey: ['superuser-overview'] });
      qc.invalidateQueries({ queryKey: ['batches'] });
      qc.invalidateQueries({ queryKey: ['tutor-dashboard'] });
      qc.invalidateQueries({ queryKey: ['tutor-batches'] });
      qc.invalidateQueries({ queryKey: ['auth-notifications'] });
    },
    onError: (err) => notify(extractApiError(err), 'error'),
  });

  const removeBatchMutation = useMutation({
    mutationFn: async ({ tutorId, batchId }: { tutorId: string; batchId: string }) =>
      (await api.post<TutorRecord>(`/admin/tutors/${tutorId}/remove-batch/`, { batch_id: batchId })).data,
    onSuccess: (updated) => {
      notify('Tutor removed from batch.', 'success');
      setBatchModalTutor(updated);
      qc.invalidateQueries({ queryKey: ['admin-tutors'] });
      qc.invalidateQueries({ queryKey: ['tutors-all'] });
      qc.invalidateQueries({ queryKey: ['superuser-overview'] });
      qc.invalidateQueries({ queryKey: ['batches'] });
      qc.invalidateQueries({ queryKey: ['tutor-dashboard'] });
      qc.invalidateQueries({ queryKey: ['tutor-batches'] });
    },
    onError: (err) => notify(extractApiError(err), 'error'),
  });

  const assignedSet = new Set((batchModalTutor?.assigned_batches || []).map((b) => b.batch_id));
  const availableBatchOptions = (batchesQuery.data || [])
    .filter((b) => b.lifecycle_status !== 'CANCELLED' && b.lifecycle_status !== 'COMPLETED' && !assignedSet.has(b.id))
    .map((b) => ({ value: b.id, label: `${b.college_name} · ${b.name} (${b.code})` }));

  return (
    <div className="space-y-5">
      <PageHeader
        title="Tutors"
        description="Manage tutor accounts and their multi-batch academic assignments."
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
            Create Tutor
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
            placeholder="Search tutor name or email..."
          />
        </div>

        {isLoading ? (
          <LoadingState />
        ) : isError ? (
          <ErrorState message={extractApiError(error)} onRetry={refetch} />
        ) : (
          <>
            <BulkActionBar selectedCount={tutorSel.selectedIds.size} onClear={tutorSel.clearSelection}>
              <Button
                size="sm"
                variant="outline"
                loading={bulkBusy}
                onClick={async () => {
                  setBulkBusy(true);
                  const res = await Promise.allSettled(
                    Array.from(tutorSel.selectedIds).map((id) => api.post(`/admin/tutors/${id}/toggle-active/`))
                  );
                  const ok = res.filter((r) => r.status === 'fulfilled').length;
                  const fail = res.length - ok;
                  setBulkBusy(false);
                  if (ok > 0) notify(`Updated status for ${ok} tutor(s).`, 'success');
                  if (fail > 0) notify(`${fail} tutor(s) could not be updated.`, 'error');
                  tutorSel.clearSelection();
                  qc.invalidateQueries({ queryKey: ['admin-tutors'] });
                  qc.invalidateQueries({ queryKey: ['tutors-all'] });
                }}
                icon={<Power className="h-3.5 w-3.5" />}
              >
                Toggle Status
              </Button>
              <Button
                size="sm"
                variant="danger"
                onClick={() => setDeleteIds(Array.from(tutorSel.selectedIds))}
                icon={<Trash2 className="h-3.5 w-3.5" />}
              >
                Delete Selected ({tutorSel.selectedIds.size})
              </Button>
            </BulkActionBar>
            <DataTable
              rowKey={(r) => r.id}
              data={data?.results || []}
              selectable
              selectedIds={tutorSel.selectedIds}
              onToggleRow={tutorSel.toggleRow}
              onToggleAllPage={tutorSel.toggleAllPage}
              emptyTitle="No tutors found"
              emptyDescription="Create tutor accounts and allocate them to batches."
              columns={[
                {
                  key: 'tutor',
                  header: 'Tutor',
                  render: (r) => (
                    <div>
                      <p className="font-semibold text-slate-900">{r.full_name}</p>
                      <p className="text-xs text-slate-500">{r.email}</p>
                    </div>
                  ),
                },
                {
                  key: 'batches',
                  header: 'Assigned Batches',
                  render: (r) =>
                    r.assigned_batches.length === 0 ? (
                      <span className="text-xs text-slate-400">Unassigned</span>
                    ) : (
                      <div className="flex flex-wrap gap-1">
                        {r.assigned_batches.map((b) => (
                          <span key={b.batch_id} className="px-2 py-0.5 rounded-md bg-slate-100 text-[11px] font-medium text-slate-700">
                            {b.batch_name}
                          </span>
                        ))}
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
                    const isSuspended = r.onboarding_status === 'SUSPENDED';
                    return (
                      <div className="flex flex-wrap items-center justify-end gap-1.5">
                        <Button size="sm" variant="secondary" onClick={() => setBatchModalTutor(r)} icon={<Layers className="h-3.5 w-3.5" />}>
                          Batches
                        </Button>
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
                          <Button size="sm" variant="outline" onClick={() => setPwdTarget(r)} icon={<KeyRound className="h-3.5 w-3.5" />}>
                            Reset Pwd
                          </Button>
                        )}
                        <Button size="sm" variant="ghost" onClick={() => toggleMutation.mutate(r.id)} icon={<Power className="h-3.5 w-3.5" />}>
                          {isSuspended ? 'Reactivate' : 'Suspend'}
                        </Button>
                        <Button size="sm" variant="ghost" onClick={() => setDeleteIds([r.id])} icon={<Trash2 className="h-3.5 w-3.5 text-rose-600" />}>
                          Delete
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

      <Modal open={modalOpen} onClose={() => setModalOpen(false)} title={editing ? 'Edit Tutor' : 'Create Tutor Account'}>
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
              <Button type="submit" loading={createForm.formState.isSubmitting}>Create Tutor</Button>
            </div>
          </form>
        )}
      </Modal>

      <SetPasswordModal
        open={Boolean(pwdTarget)}
        onClose={() => setPwdTarget(null)}
        accountName={pwdTarget?.full_name || ''}
        accountEmail={pwdTarget?.email || ''}
        roleLabel="Tutor"
        endpoint={pwdTarget ? `/admin/tutors/${pwdTarget.id}/reset-password/` : ''}
        onSuccess={() => qc.invalidateQueries({ queryKey: ['admin-tutors'] })}
      />

      <Modal
        open={Boolean(batchModalTutor)}
        onClose={() => setBatchModalTutor(null)}
        title={`Batch Allocations — ${batchModalTutor?.full_name || ''}`}
      >
        <div className="space-y-4">
          <div className="flex items-end gap-2">
            <div className="flex-1">
              <Select
                label="Add Batch"
                placeholder="Select batch..."
                value={selectedBatchId}
                onChange={(e) => setSelectedBatchId(e.target.value)}
                options={availableBatchOptions}
              />
            </div>
            <Button
              disabled={!selectedBatchId || !batchModalTutor}
              loading={assignBatchMutation.isPending}
              onClick={() => batchModalTutor && assignBatchMutation.mutate({ tutorId: batchModalTutor.id, batchId: selectedBatchId })}
            >
              Assign
            </Button>
          </div>

          <div className="border border-slate-200 rounded-xl divide-y divide-slate-100">
            {(batchModalTutor?.assigned_batches || []).length === 0 ? (
              <p className="p-4 text-xs text-slate-500 text-center">No batches currently assigned.</p>
            ) : (
              batchModalTutor?.assigned_batches.map((b) => (
                <div key={b.batch_id} className="px-3.5 py-2.5 flex items-center justify-between gap-3">
                  <div>
                    <p className="text-sm font-medium text-slate-900">{b.batch_name}</p>
                    <p className="text-xs text-slate-500">{b.college_name} · {b.department_name} ({b.batch_code})</p>
                  </div>
                  <Button
                    size="sm"
                    variant="outline"
                    loading={removeBatchMutation.isPending}
                    onClick={() => batchModalTutor && removeBatchMutation.mutate({ tutorId: batchModalTutor.id, batchId: b.batch_id })}
                  >
                    Remove
                  </Button>
                </div>
              ))
            )}
          </div>
        </div>
      </Modal>

      <DeleteConfirmationModal
        open={Boolean(deleteIds)}
        onClose={() => setDeleteIds(null)}
        title={deleteIds && deleteIds.length > 1 ? `Delete ${deleteIds.length} Tutors` : 'Delete Tutor'}
        entityLabel="Tutor"
        ids={deleteIds ?? []}
        previewEndpoint="/admin/tutors/delete-preview/"
        confirmEndpoint="/admin/tutors/bulk-delete/"
        requirePhrase={(deleteIds?.length ?? 0) > 1}
        onSuccess={() => {
          notify('Tutor(s) permanently deleted.', 'success');
          tutorSel.clearSelection();
          ['admin-tutors', 'tutors-all', 'batches', 'batches-all', 'admin-overview', 'superuser-overview', 'tutor-dashboard', 'tutor-batches'].forEach((k) =>
            qc.invalidateQueries({ queryKey: [k] })
          );
        }}
      />
    </div>
  );
}
