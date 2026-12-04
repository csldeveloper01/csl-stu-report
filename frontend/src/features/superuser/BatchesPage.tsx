import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { z } from 'zod';
import { Pencil, Plus, Power, Users } from 'lucide-react';
import { api, extractApiError } from '../../api/client';
import { useToast } from '../../context/ToastContext';
import type { Batch, Department, PaginatedResponse, TutorRecord } from '../../types';
import { Button } from '../../components/ui/Button';
import { Card } from '../../components/ui/Card';
import { Input, Select } from '../../components/ui/Input';
import { Modal } from '../../components/ui/Modal';
import { PageHeader } from '../../components/ui/PageHeader';
import { StatusBadge } from '../../components/ui/Badge';
import { DataTable, Pagination, SearchFilterBar } from '../../components/ui/Table';
import { ErrorState, LoadingState } from '../../components/ui/States';

const batchSchema = z.object({
  department: z.string().min(1, 'Select a department.'),
  name: z.string().min(2, 'Batch name is required.'),
  timezone: z.string().min(2, 'Timezone is required.'),
});

interface AssignedTutorItem {
  id: string;
  full_name: string;
  email: string;
  is_active_user: boolean;
  assigned_at: string;
}

export function BatchesPage() {
  const { notify } = useToast();
  const qc = useQueryClient();
  const [search, setSearch] = useState('');
  const [deptFilter, setDeptFilter] = useState('');
  const [page, setPage] = useState(1);
  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<Batch | null>(null);
  const [tutorModalBatch, setTutorModalBatch] = useState<Batch | null>(null);
  const [selectedTutorId, setSelectedTutorId] = useState('');

  const deptsQuery = useQuery({
    queryKey: ['departments-all'],
    queryFn: async () => (await api.get<PaginatedResponse<Department>>('/organisations/departments/', { params: { page_size: 100 } })).data.results,
  });

  const tutorsQuery = useQuery({
    queryKey: ['tutors-all'],
    queryFn: async () => (await api.get<PaginatedResponse<TutorRecord>>('/admin/tutors/', { params: { page_size: 100, is_active: 'true' } })).data.results,
  });

  const batchTutorsQuery = useQuery({
    queryKey: ['batch-tutors', tutorModalBatch?.id],
    enabled: Boolean(tutorModalBatch),
    queryFn: async () => (await api.get<AssignedTutorItem[]>(`/organisations/batches/${tutorModalBatch!.id}/tutors/`)).data,
  });

  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['batches', search, deptFilter, page],
    queryFn: async () => {
      const params: Record<string, string | number> = { page };
      if (search) params.search = search;
      if (deptFilter) params.department = deptFilter;
      return (await api.get<PaginatedResponse<Batch>>('/organisations/batches/', { params })).data;
    },
  });

  const {
    register,
    handleSubmit,
    reset,
    formState: { errors, isSubmitting },
  } = useForm<z.infer<typeof batchSchema>>({ resolver: zodResolver(batchSchema) });

  const openCreate = () => {
    setEditing(null);
    reset({ department: deptFilter || '', name: '', timezone: 'Asia/Kolkata' });
    setModalOpen(true);
  };

  const openEdit = (b: Batch) => {
    setEditing(b);
    reset({ department: b.department, name: b.name, timezone: b.timezone });
    setModalOpen(true);
  };

  const onSubmit = async (values: z.infer<typeof batchSchema>) => {
    try {
      if (editing) {
        await api.patch(`/organisations/batches/${editing.id}/`, values);
        notify('Batch updated. Stable batch code preserved.', 'success');
      } else {
        await api.post('/organisations/batches/', values);
        notify('Batch created with generated unique batch code.', 'success');
      }
      setModalOpen(false);
      qc.invalidateQueries({ queryKey: ['batches'] });
    } catch (err) {
      notify(extractApiError(err), 'error');
    }
  };

  const toggleMutation = useMutation({
    mutationFn: async (id: string) => (await api.post(`/organisations/batches/${id}/toggle-active/`)).data,
    onSuccess: () => {
      notify('Batch status updated.', 'success');
      qc.invalidateQueries({ queryKey: ['batches'] });
    },
    onError: (err) => notify(extractApiError(err), 'error'),
  });

  const assignTutorMutation = useMutation({
    mutationFn: async ({ batchId, tutorId }: { batchId: string; tutorId: string }) =>
      (await api.post(`/organisations/batches/${batchId}/assign-tutors/`, { tutor_ids: [tutorId] })).data,
    onSuccess: () => {
      notify('Tutor assigned to batch.', 'success');
      setSelectedTutorId('');
      qc.invalidateQueries({ queryKey: ['batch-tutors', tutorModalBatch?.id] });
      qc.invalidateQueries({ queryKey: ['batches'] });
    },
    onError: (err) => notify(extractApiError(err), 'error'),
  });

  const removeTutorMutation = useMutation({
    mutationFn: async ({ batchId, tutorId }: { batchId: string; tutorId: string }) =>
      (await api.post(`/organisations/batches/${batchId}/remove-tutor/`, { tutor_id: tutorId })).data,
    onSuccess: () => {
      notify('Tutor removed from batch. Previous review history preserved.', 'success');
      qc.invalidateQueries({ queryKey: ['batch-tutors', tutorModalBatch?.id] });
      qc.invalidateQueries({ queryKey: ['batches'] });
    },
    onError: (err) => notify(extractApiError(err), 'error'),
  });

  const deptOptions = (deptsQuery.data || []).map((d) => ({
    value: d.id,
    label: `${d.college_code} · ${d.name} (${d.code})`,
  }));

  const assignedIds = new Set((batchTutorsQuery.data || []).map((t) => t.id));
  const availableTutors = (tutorsQuery.data || [])
    .filter((t) => !assignedIds.has(t.id))
    .map((t) => ({ value: t.id, label: `${t.full_name} (${t.email})` }));

  return (
    <div className="space-y-5">
      <PageHeader
        title="Batches"
        description="Manage cohorts, backend-generated batch codes, and multi-tutor allocations."
        actions={
          <Button onClick={openCreate} icon={<Plus className="h-4 w-4" />}>
            Create Batch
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
            placeholder="Search batch name, code, or college..."
          >
            <Select
              value={deptFilter}
              onChange={(e) => {
                setDeptFilter(e.target.value);
                setPage(1);
              }}
              placeholder="All Departments"
              options={deptOptions}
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
              emptyTitle="No batches found"
              emptyDescription="Create a batch under a department to start allocating students and tutors."
              columns={[
                {
                  key: 'batch',
                  header: 'Batch',
                  render: (r) => (
                    <div>
                      <p className="font-semibold text-slate-900">{r.name}</p>
                      <p className="text-xs font-mono text-slate-500">{r.code}</p>
                    </div>
                  ),
                },
                {
                  key: 'org',
                  header: 'College & Department',
                  render: (r) => (
                    <div>
                      <p className="text-sm text-slate-800">{r.department_name}</p>
                      <p className="text-xs text-slate-500">{r.college_name}</p>
                    </div>
                  ),
                },
                {
                  key: 'counts',
                  header: 'Allocation',
                  render: (r) => (
                    <span className="text-xs text-slate-600 tabular-nums">
                      {r.students_count} students · {r.tutors_count} tutors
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
                    <div className="flex items-center justify-end gap-1.5">
                      <Button size="sm" variant="secondary" onClick={() => setTutorModalBatch(r)} icon={<Users className="h-3.5 w-3.5" />}>
                        Tutors
                      </Button>
                      <Button size="sm" variant="outline" onClick={() => openEdit(r)} icon={<Pencil className="h-3.5 w-3.5" />}>
                        Edit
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

      <Modal open={modalOpen} onClose={() => setModalOpen(false)} title={editing ? 'Edit Batch' : 'Create Batch'}>
        <form onSubmit={handleSubmit(onSubmit)} className="space-y-4">
          {editing && (
            <div className="p-3 rounded-xl bg-slate-50 border border-slate-200 text-xs text-slate-600">
              Immutable Batch Code: <strong className="font-mono text-slate-900">{editing.code}</strong>
            </div>
          )}
          <Select
            label="Department"
            placeholder="Select Department"
            options={deptOptions}
            error={errors.department?.message}
            disabled={Boolean(editing && editing.students_count > 0)}
            {...register('department')}
          />
          <Input label="Batch Name" placeholder="e.g. 2026 Cohort A" error={errors.name?.message} {...register('name')} />
          <Input label="Batch Timezone" placeholder="Asia/Kolkata" error={errors.timezone?.message} {...register('timezone')} />
          <div className="flex justify-end gap-2 pt-2">
            <Button variant="outline" type="button" onClick={() => setModalOpen(false)}>
              Cancel
            </Button>
            <Button type="submit" loading={isSubmitting}>
              {editing ? 'Save Changes' : 'Create Batch'}
            </Button>
          </div>
        </form>
      </Modal>

      <Modal
        open={Boolean(tutorModalBatch)}
        onClose={() => setTutorModalBatch(null)}
        title={`Assigned Tutors — ${tutorModalBatch?.name || ''}`}
        description={`Batch Code: ${tutorModalBatch?.code || ''}. Multiple tutors share equal academic permissions.`}
        maxWidth="max-w-lg"
      >
        <div className="space-y-5">
          <div className="flex items-end gap-2">
            <div className="flex-1">
              <Select
                label="Assign Tutor"
                placeholder="Select an active tutor..."
                value={selectedTutorId}
                onChange={(e) => setSelectedTutorId(e.target.value)}
                options={availableTutors}
              />
            </div>
            <Button
              disabled={!selectedTutorId || !tutorModalBatch}
              loading={assignTutorMutation.isPending}
              onClick={() => tutorModalBatch && assignTutorMutation.mutate({ batchId: tutorModalBatch.id, tutorId: selectedTutorId })}
            >
              Assign
            </Button>
          </div>

          <div className="border border-slate-200 rounded-xl divide-y divide-slate-100">
            {batchTutorsQuery.isLoading ? (
              <p className="p-4 text-xs text-slate-500">Loading assigned tutors...</p>
            ) : (batchTutorsQuery.data || []).length === 0 ? (
              <p className="p-4 text-xs text-slate-500 text-center">No tutors currently assigned to this batch.</p>
            ) : (
              (batchTutorsQuery.data || []).map((t) => (
                <div key={t.id} className="px-3.5 py-2.5 flex items-center justify-between">
                  <div>
                    <p className="text-sm font-medium text-slate-900">{t.full_name}</p>
                    <p className="text-xs text-slate-500">{t.email}</p>
                  </div>
                  <Button
                    size="sm"
                    variant="outline"
                    loading={removeTutorMutation.isPending}
                    onClick={() => tutorModalBatch && removeTutorMutation.mutate({ batchId: tutorModalBatch.id, tutorId: t.id })}
                  >
                    Remove
                  </Button>
                </div>
              ))
            )}
          </div>
        </div>
      </Modal>
    </div>
  );
}
