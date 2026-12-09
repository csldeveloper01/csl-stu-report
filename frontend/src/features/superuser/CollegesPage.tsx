import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { z } from 'zod';
import { Eye, Pencil, Plus, Power, Trash2 } from 'lucide-react';
import { api, extractApiError } from '../../api/client';
import { useToast } from '../../context/ToastContext';
import type { College, CollegeAdminRecord, Department, PaginatedResponse } from '../../types';
import { DeleteConfirmationModal } from '../../components/shared/DeleteConfirmationModal';
import { Button } from '../../components/ui/Button';
import { Card } from '../../components/ui/Card';
import { Input, Select } from '../../components/ui/Input';
import { Modal } from '../../components/ui/Modal';
import { PageHeader } from '../../components/ui/PageHeader';
import { StatusBadge } from '../../components/ui/Badge';
import { BulkActionBar, DataTable, Pagination, SearchFilterBar, useBulkSelection } from '../../components/ui/Table';
import { ErrorState, LoadingState } from '../../components/ui/States';

const collegeSchema = z.object({
  name: z.string().min(2, 'College name is required.'),
  code: z.string().min(2, 'Unique college code is required.').max(32),
});

export function CollegesPage() {
  const { notify } = useToast();
  const qc = useQueryClient();
  const [search, setSearch] = useState('');
  const [activeFilter, setActiveFilter] = useState('');
  const [page, setPage] = useState(1);
  const { selectedIds, toggleRow, toggleAllPage, clearSelection } = useBulkSelection([search, activeFilter, page]);
  const [bulkBusy, setBulkBusy] = useState(false);
  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<College | null>(null);
  const [detailCollegeId, setDetailCollegeId] = useState<string | null>(null);
  const [deleteIds, setDeleteIds] = useState<string[] | null>(null);

  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['colleges', search, activeFilter, page],
    queryFn: async () => {
      const params: Record<string, string | number> = { page };
      if (search) params.search = search;
      if (activeFilter) params.is_active = activeFilter;
      return (await api.get<PaginatedResponse<College>>('/organisations/colleges/', { params })).data;
    },
  });

  const detailQuery = useQuery({
    queryKey: ['college-detail', detailCollegeId],
    enabled: Boolean(detailCollegeId),
    queryFn: async () =>
      (
        await api.get<{
          college: College;
          departments: Department[];
          college_admins: CollegeAdminRecord[];
        }>(`/organisations/colleges/${detailCollegeId}/details/`)
      ).data,
  });

  const {
    register,
    handleSubmit,
    reset,
    formState: { errors, isSubmitting },
  } = useForm<z.infer<typeof collegeSchema>>({ resolver: zodResolver(collegeSchema) });

  const openCreate = () => {
    setEditing(null);
    reset({ name: '', code: '' });
    setModalOpen(true);
  };

  const openEdit = (col: College) => {
    setEditing(col);
    reset({ name: col.name, code: col.code });
    setModalOpen(true);
  };

  const onSubmit = async (values: z.infer<typeof collegeSchema>) => {
    try {
      if (editing) {
        await api.patch(`/organisations/colleges/${editing.id}/`, values);
        notify('College updated.', 'success');
      } else {
        await api.post('/organisations/colleges/', values);
        notify('College created.', 'success');
      }
      setModalOpen(false);
      qc.invalidateQueries({ queryKey: ['colleges'] });
    } catch (err) {
      notify(extractApiError(err), 'error');
    }
  };

  const toggleMutation = useMutation({
    mutationFn: async (id: string) => (await api.post(`/organisations/colleges/${id}/toggle-active/`)).data,
    onSuccess: () => {
      notify('College status updated.', 'success');
      qc.invalidateQueries({ queryKey: ['colleges'] });
    },
    onError: (err) => notify(extractApiError(err), 'error'),
  });

  return (
    <div className="space-y-5">
      <PageHeader
        title="Colleges"
        description="Manage partner colleges. Codes must be unique and historical records are preserved via deactivation."
        actions={
          <Button onClick={openCreate} icon={<Plus className="h-4 w-4" />}>
            Create College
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
            placeholder="Search by college name or code..."
          >
            <Select
              value={activeFilter}
              onChange={(e) => {
                setActiveFilter(e.target.value);
                setPage(1);
              }}
              placeholder="All statuses"
              options={[
                { value: 'true', label: 'Active' },
                { value: 'false', label: 'Inactive' },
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
            <BulkActionBar selectedCount={selectedIds.size} onClear={clearSelection}>
              <Button
                size="sm"
                variant="outline"
                loading={bulkBusy}
                onClick={async () => {
                  setBulkBusy(true);
                  const res = await Promise.allSettled(
                    Array.from(selectedIds).map((id) => api.post(`/organisations/colleges/${id}/toggle-active/`))
                  );
                  const ok = res.filter((r) => r.status === 'fulfilled').length;
                  const fail = res.length - ok;
                  setBulkBusy(false);
                  if (ok > 0) notify(`Updated status for ${ok} college(s).`, 'success');
                  if (fail > 0) notify(`${fail} college(s) could not be updated.`, 'error');
                  clearSelection();
                  qc.invalidateQueries({ queryKey: ['colleges'] });
                }}
                icon={<Power className="h-3.5 w-3.5" />}
              >
                Toggle Status
              </Button>
              <Button
                size="sm"
                variant="danger"
                onClick={() => setDeleteIds(Array.from(selectedIds))}
                icon={<Trash2 className="h-3.5 w-3.5" />}
              >
                Delete Selected ({selectedIds.size})
              </Button>
            </BulkActionBar>
            <DataTable
              rowKey={(r) => r.id}
              data={data?.results || []}
              selectable
              selectedIds={selectedIds}
              onToggleRow={toggleRow}
              onToggleAllPage={toggleAllPage}
              emptyTitle="No colleges found"
              emptyDescription="Create your first college to start building the organisational hierarchy."
              columns={[
                {
                  key: 'name',
                  header: 'College',
                  render: (r) => (
                    <div>
                      <p className="font-semibold text-slate-900">{r.name}</p>
                      <p className="text-xs font-mono text-slate-500">{r.code}</p>
                    </div>
                  ),
                },
                {
                  key: 'counts',
                  header: 'Structure',
                  render: (r) => (
                    <span className="text-xs text-slate-600 tabular-nums">
                      {r.departments_count} depts · {r.batches_count} batches · {r.students_count} students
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
                      <Button size="sm" variant="ghost" onClick={() => setDetailCollegeId(r.id)} icon={<Eye className="h-3.5 w-3.5" />}>
                        Details
                      </Button>
                      <Button size="sm" variant="outline" onClick={() => openEdit(r)} icon={<Pencil className="h-3.5 w-3.5" />}>
                        Edit
                      </Button>
                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={() => toggleMutation.mutate(r.id)}
                        icon={<Power className="h-3.5 w-3.5" />}
                      >
                        {r.is_active ? 'Deactivate' : 'Activate'}
                      </Button>
                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={() => setDeleteIds([r.id])}
                        icon={<Trash2 className="h-3.5 w-3.5 text-rose-600" />}
                      >
                        Delete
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

      <Modal
        open={modalOpen}
        onClose={() => setModalOpen(false)}
        title={editing ? 'Edit College' : 'Create College'}
      >
        <form onSubmit={handleSubmit(onSubmit)} className="space-y-4">
          <Input label="College Name" placeholder="e.g. CSL Institute of Technology" error={errors.name?.message} {...register('name')} />
          <Input label="Unique College Code" placeholder="e.g. CSLIT" error={errors.code?.message} {...register('code')} />
          <div className="flex justify-end gap-2 pt-2">
            <Button variant="outline" type="button" onClick={() => setModalOpen(false)}>
              Cancel
            </Button>
            <Button type="submit" loading={isSubmitting}>
              {editing ? 'Save Changes' : 'Create College'}
            </Button>
          </div>
        </form>
      </Modal>

      <Modal
        open={Boolean(detailCollegeId)}
        onClose={() => setDetailCollegeId(null)}
        title={detailQuery.data?.college.name || 'College Details'}
        description={detailQuery.data ? `Code: ${detailQuery.data.college.code}` : undefined}
        maxWidth="max-w-2xl"
      >
        {detailQuery.isLoading ? (
          <LoadingState />
        ) : detailQuery.isError ? (
          <ErrorState message={extractApiError(detailQuery.error)} />
        ) : detailQuery.data ? (
          <div className="space-y-5">
            <div>
              <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-500 mb-2">
                Departments ({detailQuery.data.departments.length})
              </h4>
              {detailQuery.data.departments.length === 0 ? (
                <p className="text-xs text-slate-500">No departments created yet.</p>
              ) : (
                <div className="divide-y divide-slate-100 border border-slate-200 rounded-xl">
                  {detailQuery.data.departments.map((d) => (
                    <div key={d.id} className="px-3.5 py-2.5 flex items-center justify-between text-sm">
                      <div>
                        <span className="font-medium text-slate-900">{d.name}</span>
                        <span className="ml-2 text-xs font-mono text-slate-500">{d.code}</span>
                      </div>
                      <span className="text-xs text-slate-500">
                        {d.batches_count} batches · {d.students_count} students
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </div>

            <div>
              <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-500 mb-2">
                Assigned College Admins ({detailQuery.data.college_admins.length})
              </h4>
              {detailQuery.data.college_admins.length === 0 ? (
                <p className="text-xs text-slate-500">No College Admins assigned yet.</p>
              ) : (
                <div className="divide-y divide-slate-100 border border-slate-200 rounded-xl">
                  {detailQuery.data.college_admins.map((ca) => (
                    <div key={ca.id} className="px-3.5 py-2.5 flex items-center justify-between text-sm">
                      <div>
                        <p className="font-medium text-slate-900">{ca.full_name}</p>
                        <p className="text-xs text-slate-500">{ca.email}</p>
                      </div>
                      <StatusBadge status={ca.is_active ? 'ACTIVE' : 'INACTIVE'} />
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        ) : null}
      </Modal>

      <DeleteConfirmationModal
        open={Boolean(deleteIds)}
        onClose={() => setDeleteIds(null)}
        title={deleteIds && deleteIds.length > 1 ? `Delete ${deleteIds.length} Colleges` : 'Delete College'}
        entityLabel="College"
        ids={deleteIds ?? []}
        previewEndpoint="/organisations/colleges/delete-preview/"
        confirmEndpoint="/organisations/colleges/bulk-delete/"
        requirePhrase
        onSuccess={() => {
          notify('College(s) and dependent records permanently deleted.', 'success');
          clearSelection();
          ['colleges', 'colleges-all', 'departments', 'batches', 'batches-all', 'batches-by-dept', 'admin-students', 'admin-tutors', 'college-admins', 'admin-overview', 'superuser-overview'].forEach((k) =>
            qc.invalidateQueries({ queryKey: [k] })
          );
        }}
      />
    </div>
  );
}
