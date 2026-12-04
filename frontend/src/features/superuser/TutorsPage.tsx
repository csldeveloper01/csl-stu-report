import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { z } from 'zod';
import { Copy, KeyRound, Layers, Pencil, Plus, Power } from 'lucide-react';
import { api, extractApiError } from '../../api/client';
import { useToast } from '../../context/ToastContext';
import type { Batch, PaginatedResponse, TutorRecord } from '../../types';
import { Button } from '../../components/ui/Button';
import { Card } from '../../components/ui/Card';
import { Input, Select } from '../../components/ui/Input';
import { Modal } from '../../components/ui/Modal';
import { PageHeader } from '../../components/ui/PageHeader';
import { StatusBadge } from '../../components/ui/Badge';
import { DataTable, Pagination, SearchFilterBar } from '../../components/ui/Table';
import { ErrorState, LoadingState } from '../../components/ui/States';

const tutorSchema = z.object({
  full_name: z.string().min(2, 'Full name is required.'),
  email: z.string().email('Valid email is required.'),
});

export function TutorsPage() {
  const { notify } = useToast();
  const qc = useQueryClient();
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(1);
  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<TutorRecord | null>(null);
  const [batchModalTutor, setBatchModalTutor] = useState<TutorRecord | null>(null);
  const [selectedBatchId, setSelectedBatchId] = useState('');
  const [setupUrl, setSetupUrl] = useState<string | null>(null);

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

  const {
    register,
    handleSubmit,
    reset,
    formState: { errors, isSubmitting },
  } = useForm<z.infer<typeof tutorSchema>>({ resolver: zodResolver(tutorSchema) });

  const onSubmit = async (values: z.infer<typeof tutorSchema>) => {
    try {
      if (editing) {
        await api.patch(`/admin/tutors/${editing.id}/`, values);
        notify('Tutor updated.', 'success');
      } else {
        const res = await api.post<TutorRecord>('/admin/tutors/', values);
        notify('Tutor account created.', 'success');
        if (res.data.setup_url) setSetupUrl(res.data.setup_url);
      }
      setModalOpen(false);
      qc.invalidateQueries({ queryKey: ['admin-tutors'] });
    } catch (err) {
      notify(extractApiError(err), 'error');
    }
  };

  const toggleMutation = useMutation({
    mutationFn: async (id: string) => (await api.post(`/admin/tutors/${id}/toggle-active/`)).data,
    onSuccess: () => {
      notify('Tutor status updated.', 'success');
      qc.invalidateQueries({ queryKey: ['admin-tutors'] });
    },
    onError: (err) => notify(extractApiError(err), 'error'),
  });

  const resetPwdMutation = useMutation({
    mutationFn: async (id: string) => (await api.post<{ setup_url: string }>(`/admin/tutors/${id}/reset-password/`)).data,
    onSuccess: (res) => {
      notify('Password reset link issued.', 'success');
      setSetupUrl(res.setup_url);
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
    },
    onError: (err) => notify(extractApiError(err), 'error'),
  });

  const assignedSet = new Set((batchModalTutor?.assigned_batches || []).map((b) => b.batch_id));
  const availableBatchOptions = (batchesQuery.data || [])
    .filter((b) => b.is_active && !assignedSet.has(b.id))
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
              reset({ full_name: '', email: '' });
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
            <DataTable
              rowKey={(r) => r.id}
              data={data?.results || []}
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
                  render: (r) => <StatusBadge status={r.is_active ? 'ACTIVE' : 'INACTIVE'} />,
                },
                {
                  key: 'actions',
                  header: 'Actions',
                  className: 'text-right',
                  render: (r) => (
                    <div className="flex flex-wrap items-center justify-end gap-1.5">
                      <Button size="sm" variant="secondary" onClick={() => setBatchModalTutor(r)} icon={<Layers className="h-3.5 w-3.5" />}>
                        Batches
                      </Button>
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={() => {
                          setEditing(r);
                          reset({ full_name: r.full_name, email: r.email });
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

      <Modal open={modalOpen} onClose={() => setModalOpen(false)} title={editing ? 'Edit Tutor' : 'Create Tutor Account'}>
        <form onSubmit={handleSubmit(onSubmit)} className="space-y-4">
          <Input label="Full Name" error={errors.full_name?.message} {...register('full_name')} />
          <Input label="Email Address" type="email" error={errors.email?.message} {...register('email')} />
          <div className="flex justify-end gap-2 pt-2">
            <Button variant="outline" type="button" onClick={() => setModalOpen(false)}>Cancel</Button>
            <Button type="submit" loading={isSubmitting}>{editing ? 'Save Changes' : 'Create Tutor'}</Button>
          </div>
        </form>
      </Modal>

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
