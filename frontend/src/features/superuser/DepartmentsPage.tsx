import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { z } from 'zod';
import { Pencil, Plus, Power, Trash2 } from 'lucide-react';
import { api, extractApiError } from '../../api/client';
import { useToast } from '../../context/ToastContext';
import type { College, Department, PaginatedResponse } from '../../types';
import { DeleteConfirmationModal } from '../../components/shared/DeleteConfirmationModal';
import { Button } from '../../components/ui/Button';
import { Card } from '../../components/ui/Card';
import { Input, Select } from '../../components/ui/Input';
import { Modal } from '../../components/ui/Modal';
import { PageHeader } from '../../components/ui/PageHeader';
import { StatusBadge } from '../../components/ui/Badge';
import { BulkActionBar, DataTable, Pagination, SearchFilterBar, useBulkSelection } from '../../components/ui/Table';
import { ErrorState, LoadingState } from '../../components/ui/States';

const deptSchema = z.object({
  college: z.string().min(1, 'Select a college.'),
  name: z.string().min(2, 'Department name is required.'),
  code: z.string().min(1, 'Department code is required.').max(32),
});

export function DepartmentsPage() {
  const { notify } = useToast();
  const qc = useQueryClient();
  const [search, setSearch] = useState('');
  const [collegeFilter, setCollegeFilter] = useState('');
  const [page, setPage] = useState(1);
  const { selectedIds, toggleRow, toggleAllPage, clearSelection } = useBulkSelection([search, collegeFilter, page]);
  const [bulkBusy, setBulkBusy] = useState(false);
  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<Department | null>(null);
  const [deleteIds, setDeleteIds] = useState<string[] | null>(null);

  const collegesQuery = useQuery({
    queryKey: ['colleges-all'],
    queryFn: async () => (await api.get<PaginatedResponse<College>>('/organisations/colleges/', { params: { page_size: 100 } })).data.results,
  });

  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['departments', search, collegeFilter, page],
    queryFn: async () => {
      const params: Record<string, string | number> = { page };
      if (search) params.search = search;
      if (collegeFilter) params.college = collegeFilter;
      return (await api.get<PaginatedResponse<Department>>('/organisations/departments/', { params })).data;
    },
  });

  const {
    register,
    handleSubmit,
    reset,
    formState: { errors, isSubmitting },
  } = useForm<z.infer<typeof deptSchema>>({ resolver: zodResolver(deptSchema) });

  const openCreate = () => {
    setEditing(null);
    reset({ college: collegeFilter || '', name: '', code: '' });
    setModalOpen(true);
  };

  const openEdit = (dept: Department) => {
    setEditing(dept);
    reset({ college: dept.college, name: dept.name, code: dept.code });
    setModalOpen(true);
  };

  const onSubmit = async (values: z.infer<typeof deptSchema>) => {
    try {
      if (editing) {
        await api.patch(`/organisations/departments/${editing.id}/`, values);
        notify('Department updated.', 'success');
      } else {
        await api.post('/organisations/departments/', values);
        notify('Department created.', 'success');
      }
      setModalOpen(false);
      qc.invalidateQueries({ queryKey: ['departments'] });
    } catch (err) {
      notify(extractApiError(err), 'error');
    }
  };

  const toggleMutation = useMutation({
    mutationFn: async (id: string) => (await api.post(`/organisations/departments/${id}/toggle-active/`)).data,
    onSuccess: () => {
      notify('Department status updated.', 'success');
      qc.invalidateQueries({ queryKey: ['departments'] });
    },
    onError: (err) => notify(extractApiError(err), 'error'),
  });

  const collegeOptions = (collegesQuery.data || []).map((c) => ({ value: c.id, label: `${c.name} (${c.code})` }));

  return (
    <div className="space-y-5">
      <PageHeader
        title="Departments"
        description="Manage academic departments within colleges."
        actions={
          <Button onClick={openCreate} icon={<Plus className="h-4 w-4" />}>
            Create Department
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
            placeholder="Search department or college..."
          >
            <Select
              value={collegeFilter}
              onChange={(e) => {
                setCollegeFilter(e.target.value);
                setPage(1);
              }}
              placeholder="All Colleges"
              options={collegeOptions}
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
                    Array.from(selectedIds).map((id) => api.post(`/organisations/departments/${id}/toggle-active/`))
                  );
                  const ok = res.filter((r) => r.status === 'fulfilled').length;
                  const fail = res.length - ok;
                  setBulkBusy(false);
                  if (ok > 0) notify(`Updated status for ${ok} department(s).`, 'success');
                  if (fail > 0) notify(`${fail} department(s) could not be updated.`, 'error');
                  clearSelection();
                  qc.invalidateQueries({ queryKey: ['departments'] });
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
              emptyTitle="No departments found"
              emptyDescription="Create a department under an active college."
              columns={[
                {
                  key: 'name',
                  header: 'Department',
                  render: (r) => (
                    <div>
                      <p className="font-semibold text-slate-900">{r.name}</p>
                      <p className="text-xs font-mono text-slate-500">{r.code}</p>
                    </div>
                  ),
                },
                {
                  key: 'college',
                  header: 'College',
                  render: (r) => (
                    <span className="text-sm text-slate-700">
                      {r.college_name} <span className="text-xs font-mono text-slate-400">({r.college_code})</span>
                    </span>
                  ),
                },
                {
                  key: 'counts',
                  header: 'Cohorts',
                  render: (r) => (
                    <span className="text-xs text-slate-600 tabular-nums">
                      {r.batches_count} batches · {r.students_count} students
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

      <Modal open={modalOpen} onClose={() => setModalOpen(false)} title={editing ? 'Edit Department' : 'Create Department'}>
        <form onSubmit={handleSubmit(onSubmit)} className="space-y-4">
          <Select
            label="College"
            placeholder="Select College"
            options={collegeOptions}
            error={errors.college?.message}
            disabled={Boolean(editing && editing.batches_count > 0)}
            {...register('college')}
          />
          <Input label="Department Name" placeholder="e.g. Computer Science & Engineering" error={errors.name?.message} {...register('name')} />
          <Input label="Department Code" placeholder="e.g. CSE" error={errors.code?.message} {...register('code')} />
          <div className="flex justify-end gap-2 pt-2">
            <Button variant="outline" type="button" onClick={() => setModalOpen(false)}>
              Cancel
            </Button>
            <Button type="submit" loading={isSubmitting}>
              {editing ? 'Save Changes' : 'Create Department'}
            </Button>
          </div>
        </form>
      </Modal>

      <DeleteConfirmationModal
        open={Boolean(deleteIds)}
        onClose={() => setDeleteIds(null)}
        title={deleteIds && deleteIds.length > 1 ? `Delete ${deleteIds.length} Departments` : 'Delete Department'}
        entityLabel="Department"
        ids={deleteIds ?? []}
        previewEndpoint="/organisations/departments/delete-preview/"
        confirmEndpoint="/organisations/departments/bulk-delete/"
        requirePhrase
        onSuccess={() => {
          notify('Department(s) and dependent records permanently deleted.', 'success');
          clearSelection();
          ['departments', 'colleges', 'batches', 'batches-all', 'batches-by-dept', 'admin-students', 'admin-overview', 'superuser-overview'].forEach((k) =>
            qc.invalidateQueries({ queryKey: [k] })
          );
        }}
      />
    </div>
  );
}
