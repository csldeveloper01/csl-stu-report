import { useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { z } from 'zod';
import {
  AlertTriangle,
  CalendarClock,
  CheckCircle2,
  Pencil,
  Plus,
  Rocket,
  ShieldCheck,
  Trash2,
  UserPlus,
  Users,
  XCircle,
} from 'lucide-react';
import { api, extractApiError } from '../../api/client';
import { useToast } from '../../context/ToastContext';
import type {
  Batch,
  BatchProblemRequirements,
  College,
  Department,
  PaginatedResponse,
  TutorRecord,
} from '../../types';
import { Button } from '../../components/ui/Button';
import { Card } from '../../components/ui/Card';
import { Input, Select } from '../../components/ui/Input';
import { Modal } from '../../components/ui/Modal';
import { PageHeader } from '../../components/ui/PageHeader';
import { BulkActionBar, DataTable, Pagination, SearchFilterBar, useBulkSelection } from '../../components/ui/Table';
import { ErrorState, LoadingState } from '../../components/ui/States';
import { BatchLifecycleBadge, BatchTimelineBar } from '../../components/shared/BatchLifecycleBadge';
import { BatchProblemPoolSection } from '../../components/shared/BatchProblemPoolSection';

const editBatchSchema = z.object({
  department: z.string().min(1, 'Select a department.'),
  name: z.string().min(2, 'Batch name is required.'),
  timezone: z.string().min(2, 'Timezone is required.'),
  duration_days: z.coerce
    .number()
    .int('Duration must be a whole number.')
    .min(1, 'Duration must be at least 1 day.')
    .max(3650, 'Duration cannot exceed 3650 days.'),
  planned_start_date: z.string().optional(),
});

interface AssignedTutorItem {
  id: string;
  full_name: string;
  email: string;
  is_active_user: boolean;
  assigned_at: string;
}

interface PreparationResponse {
  batch: Batch;
  assigned_tutors: AssignedTutorItem[];
  requirements: BatchProblemRequirements;
  import_jobs: Array<{
    id: string;
    original_filename: string;
    status: string;
    created_count: number;
    duplicate_count: number;
    invalid_count: number;
    uploaded_by_name: string;
    created_at: string;
  }>;
}

export function BatchesPage() {
  const { notify } = useToast();
  const qc = useQueryClient();
  const [search, setSearch] = useState('');
  const [deptFilter, setDeptFilter] = useState('');
  const [lifecycleFilter, setLifecycleFilter] = useState('');
  const [page, setPage] = useState(1);

  // Edit modal
  const [editModalOpen, setEditModalOpen] = useState(false);
  const [editing, setEditing] = useState<Batch | null>(null);

  // Tutors modal
  const [tutorModalBatch, setTutorModalBatch] = useState<Batch | null>(null);
  const [selectedTutorId, setSelectedTutorId] = useState('');

  // Preparation & Activation modal
  const [prepBatch, setPrepBatch] = useState<Batch | null>(null);
  const [actualStartDate, setActualStartDate] = useState('');

  // Bulk / Single Delete modal
  const { selectedIds, toggleRow, toggleAllPage, clearSelection } = useBulkSelection([
    search,
    deptFilter,
    lifecycleFilter,
    page,
  ]);
  const [deleteTargetIds, setDeleteTargetIds] = useState<string[] | null>(null);
  const [deleteResults, setDeleteResults] = useState<{
    deleted_count: number;
    failed_count: number;
    results: Array<{ id: string; name: string; status: string; message: string }>;
  } | null>(null);

  // 4-step Batch Wizard state
  const [wizardOpen, setWizardOpen] = useState(false);
  const [wizardStep, setWizardStep] = useState<1 | 2 | 3 | 4>(1);
  const [wizCollegeId, setWizCollegeId] = useState('');
  const [wizDepartmentId, setWizDepartmentId] = useState('');
  const [wizName, setWizName] = useState('');
  const [wizTimezone, setWizTimezone] = useState('Asia/Kolkata');
  const [wizPlannedStart, setWizPlannedStart] = useState('');
  const [wizDurationDays, setWizDurationDays] = useState('45');
  const [wizTutorIds, setWizTutorIds] = useState<string[]>([]);
  const [showInlineTutorForm, setShowInlineTutorForm] = useState(false);
  const [newTutorName, setNewTutorName] = useState('');
  const [newTutorEmail, setNewTutorEmail] = useState('');
  const [newTutorPassword, setNewTutorPassword] = useState('');
  const [inlineTutorError, setInlineTutorError] = useState('');

  const addCalendarDaysInclusive = (startIso: string, duration: number): string => {
    if (!startIso || !Number.isFinite(duration) || duration < 1) return '';
    const [y, m, d] = startIso.split('-').map(Number);
    if (!y || !m || !d) return '';
    const dt = new Date(Date.UTC(y, m - 1, d + duration - 1));
    return dt.toISOString().slice(0, 10);
  };

  const parsedWizDuration = Number.parseInt(wizDurationDays, 10);
  const isWizDurationValid = Number.isInteger(parsedWizDuration) && parsedWizDuration >= 1 && parsedWizDuration <= 3650;
  const wizCalculatedEndDate = isWizDurationValid ? addCalendarDaysInclusive(wizPlannedStart, parsedWizDuration) : '';

  const collegesQuery = useQuery({
    queryKey: ['colleges-all'],
    queryFn: async () =>
      (await api.get<PaginatedResponse<College>>('/organisations/colleges/', { params: { page_size: 100 } })).data
        .results,
  });

  const deptsQuery = useQuery({
    queryKey: ['departments-all'],
    queryFn: async () =>
      (await api.get<PaginatedResponse<Department>>('/organisations/departments/', { params: { page_size: 100 } })).data
        .results,
  });

  const tutorsQuery = useQuery({
    queryKey: ['tutors-all'],
    queryFn: async () =>
      (
        await api.get<PaginatedResponse<TutorRecord>>('/admin/tutors/', {
          params: { page_size: 100, is_active: 'true' },
        })
      ).data.results,
  });

  const batchTutorsQuery = useQuery({
    queryKey: ['batch-tutors', tutorModalBatch?.id],
    enabled: Boolean(tutorModalBatch),
    queryFn: async () => (await api.get<AssignedTutorItem[]>(`/organisations/batches/${tutorModalBatch!.id}/tutors/`)).data,
  });

  const prepQuery = useQuery({
    queryKey: ['batch-preparation', prepBatch?.id],
    enabled: Boolean(prepBatch),
    queryFn: async () => (await api.get<PreparationResponse>(`/organisations/batches/${prepBatch!.id}/preparation/`)).data,
  });

  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['batches', search, deptFilter, lifecycleFilter, page],
    queryFn: async () => {
      const params: Record<string, string | number> = { page };
      if (search) params.search = search;
      if (deptFilter) params.department = deptFilter;
      if (lifecycleFilter) params.lifecycle_status = lifecycleFilter;
      return (await api.get<PaginatedResponse<Batch>>('/organisations/batches/', { params })).data;
    },
  });

  const {
    register,
    handleSubmit,
    reset,
    watch,
    formState: { errors, isSubmitting },
  } = useForm({ resolver: zodResolver(editBatchSchema) });

  const editPlannedStartWatch = watch('planned_start_date');
  const editDurationWatch = Number(watch('duration_days'));

  const openWizard = () => {
    setWizardStep(1);
    setWizCollegeId('');
    setWizDepartmentId(deptFilter || '');
    setWizName('');
    setWizTimezone('Asia/Kolkata');
    setWizPlannedStart('');
    setWizDurationDays('45');
    setWizTutorIds([]);
    setShowInlineTutorForm(false);
    setNewTutorName('');
    setNewTutorEmail('');
    setNewTutorPassword('');
    setInlineTutorError('');
    setWizardOpen(true);
  };

  const openEdit = (b: Batch) => {
    setEditing(b);
    reset({
      department: b.department,
      name: b.name,
      timezone: b.timezone,
      duration_days: b.duration_days || 45,
      planned_start_date: b.planned_start_date || '',
    });
    setEditModalOpen(true);
  };

  const openPreparation = (b: Batch) => {
    setPrepBatch(b);
    setActualStartDate(b.actual_start_date || b.planned_start_date || new Date().toISOString().slice(0, 10));
  };

  const onEditSubmit = async (values: z.infer<typeof editBatchSchema>) => {
    if (!editing) return;
    try {
      await api.patch(`/organisations/batches/${editing.id}/`, {
        department: values.department,
        name: values.name.trim(),
        timezone: values.timezone.trim(),
        duration_days: values.duration_days,
        planned_start_date: values.planned_start_date ? values.planned_start_date : null,
      });
      notify('Batch updated. End date recalculated automatically.', 'success');
      setEditModalOpen(false);
      qc.invalidateQueries({ queryKey: ['batches'] });
      qc.invalidateQueries({ queryKey: ['batch-preparation', editing.id] });
      qc.invalidateQueries({ queryKey: ['superuser-overview'] });
      qc.invalidateQueries({ queryKey: ['tutor-dashboard'] });
      qc.invalidateQueries({ queryKey: ['tutor-batches'] });
    } catch (err) {
      notify(extractApiError(err), 'error');
    }
  };

  const bulkDeleteMutation = useMutation({
    mutationFn: async (ids: string[]) =>
      (
        await api.post<{
          deleted_count: number;
          failed_count: number;
          results: Array<{ id: string; name: string; status: string; message: string }>;
        }>('/organisations/batches/bulk-delete/', { ids })
      ).data,
    onSuccess: (res) => {
      setDeleteResults(res);
      if (res.deleted_count > 0) {
        notify(`${res.deleted_count} batch(es) permanently deleted.`, 'success');
        clearSelection();
        qc.invalidateQueries({ queryKey: ['batches'] });
        qc.invalidateQueries({ queryKey: ['batches-by-dept'] });
        qc.invalidateQueries({ queryKey: ['superuser-overview'] });
        qc.invalidateQueries({ queryKey: ['tutor-dashboard'] });
        qc.invalidateQueries({ queryKey: ['tutor-batches'] });
      }
      if (res.failed_count > 0) {
        notify(`${res.failed_count} batch(es) could not be deleted due to protection rules.`, 'error');
      }
    },
    onError: (err) => notify(extractApiError(err), 'error'),
  });

  const wizardCreateMutation = useMutation({
    mutationFn: async () =>
      (
        await api.post('/organisations/batches/wizard/', {
          college_id: wizCollegeId || undefined,
          department_id: wizDepartmentId,
          name: wizName.trim(),
          timezone: wizTimezone.trim(),
          planned_start_date: wizPlannedStart || undefined,
          duration_days: parsedWizDuration,
          tutor_ids: wizTutorIds,
        })
      ).data,
    onSuccess: () => {
      notify('Batch created in INACTIVE preparation state. Assigned tutors have been notified.', 'success');
      setWizardOpen(false);
      qc.invalidateQueries({ queryKey: ['batches'] });
      qc.invalidateQueries({ queryKey: ['superuser-overview'] });
      qc.invalidateQueries({ queryKey: ['tutor-dashboard'] });
      qc.invalidateQueries({ queryKey: ['tutor-batches'] });
      qc.invalidateQueries({ queryKey: ['auth-notifications'] });
    },
    onError: (err) => notify(extractApiError(err), 'error'),
  });

  const inlineCreateTutorMutation = useMutation({
    mutationFn: async () => {
      setInlineTutorError('');
      return (
        await api.post<TutorRecord>('/admin/tutors/', {
          full_name: newTutorName.trim(),
          email: newTutorEmail.trim().toLowerCase(),
          password: newTutorPassword,
          confirm_password: newTutorPassword,
          is_active: true,
        })
      ).data;
    },
    onSuccess: (created) => {
      notify(`Tutor ${created.full_name} created and selected.`, 'success');
      qc.setQueryData<TutorRecord[]>(['tutors-all'], (old) => {
        const list = old || [];
        return list.some((t) => t.id === created.id) ? list : [created, ...list];
      });
      setWizTutorIds((prev) => Array.from(new Set([...prev, created.id])));
      setShowInlineTutorForm(false);
      setNewTutorName('');
      setNewTutorEmail('');
      setNewTutorPassword('');
      setInlineTutorError('');
      qc.invalidateQueries({ queryKey: ['tutors-all'] });
      qc.invalidateQueries({ queryKey: ['admin-tutors'] });
      qc.invalidateQueries({ queryKey: ['superuser-overview'] });
    },
    onError: (err) => {
      const msg = extractApiError(err);
      setInlineTutorError(msg);
      notify(msg, 'error');
    },
  });

  const activateMutation = useMutation({
    mutationFn: async ({ id, actual_start_date }: { id: string; actual_start_date: string }) =>
      (await api.post(`/organisations/batches/${id}/activate/`, { actual_start_date })).data,
    onSuccess: (_data, vars) => {
      notify('Batch activated! Randomized student problem assignments have been generated.', 'success');
      setPrepBatch(null);
      qc.invalidateQueries({ queryKey: ['batches'] });
      qc.invalidateQueries({ queryKey: ['batch-preparation', vars.id] });
      qc.invalidateQueries({ queryKey: ['superuser-overview'] });
      qc.invalidateQueries({ queryKey: ['tutor-dashboard'] });
      qc.invalidateQueries({ queryKey: ['tutor-batches'] });
    },
    onError: (err) => notify(extractApiError(err), 'error'),
  });

  const cancelMutation = useMutation({
    mutationFn: async (id: string) => (await api.post(`/organisations/batches/${id}/cancel/`)).data,
    onSuccess: (_data, id) => {
      notify('Batch cancelled.', 'success');
      setPrepBatch(null);
      qc.invalidateQueries({ queryKey: ['batches'] });
      qc.invalidateQueries({ queryKey: ['batch-preparation', id] });
      qc.invalidateQueries({ queryKey: ['superuser-overview'] });
      qc.invalidateQueries({ queryKey: ['tutor-dashboard'] });
      qc.invalidateQueries({ queryKey: ['tutor-batches'] });
    },
    onError: (err) => notify(extractApiError(err), 'error'),
  });

  const completeExpiredMutation = useMutation({
    mutationFn: async () => (await api.post('/organisations/batches/complete-expired/')).data as { completed_count: number },
    onSuccess: (res) => {
      notify(
        res.completed_count > 0
          ? `${res.completed_count} expired batch(es) transitioned to COMPLETED.`
          : 'All active batch timelines are up to date.',
        'success'
      );
      qc.invalidateQueries({ queryKey: ['batches'] });
      qc.invalidateQueries({ queryKey: ['superuser-overview'] });
      qc.invalidateQueries({ queryKey: ['tutor-dashboard'] });
      qc.invalidateQueries({ queryKey: ['tutor-batches'] });
    },
    onError: (err) => notify(extractApiError(err), 'error'),
  });

  const assignTutorMutation = useMutation({
    mutationFn: async ({ batchId, tutorId }: { batchId: string; tutorId: string }) =>
      (await api.post(`/organisations/batches/${batchId}/assign-tutors/`, { tutor_ids: [tutorId] })).data,
    onSuccess: () => {
      notify('Tutor assigned to batch and notified to import problems.', 'success');
      setSelectedTutorId('');
      qc.invalidateQueries({ queryKey: ['batch-tutors', tutorModalBatch?.id] });
      qc.invalidateQueries({ queryKey: ['batches'] });
      qc.invalidateQueries({ queryKey: ['tutor-dashboard'] });
      qc.invalidateQueries({ queryKey: ['tutor-batches'] });
      qc.invalidateQueries({ queryKey: ['auth-notifications'] });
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

  const wizardDeptOptions = useMemo(() => {
    return (deptsQuery.data || [])
      .filter((d) => !wizCollegeId || d.college === wizCollegeId)
      .map((d) => ({
        value: d.id,
        label: `${d.college_code} · ${d.name} (${d.code})`,
      }));
  }, [deptsQuery.data, wizCollegeId]);

  const assignedIds = new Set((batchTutorsQuery.data || []).map((t) => t.id));
  const availableTutors = (tutorsQuery.data || [])
    .filter((t) => !assignedIds.has(t.id))
    .map((t) => ({ value: t.id, label: `${t.full_name} (${t.email})` }));

  const selectedDeptObj = (deptsQuery.data || []).find((d) => d.id === wizDepartmentId);

  return (
    <div className="space-y-5">
      <PageHeader
        title="Batches"
        description="Guided batch creation, problem pool readiness validation, lifecycle activation, and tutor allocations."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Button
              variant="outline"
              onClick={() => completeExpiredMutation.mutate()}
              loading={completeExpiredMutation.isPending}
              icon={<CalendarClock className="h-4 w-4" />}
            >
              Sync Expired Batches
            </Button>
            <Button onClick={openWizard} icon={<Plus className="h-4 w-4" />}>
              Create Batch (Wizard)
            </Button>
          </div>
        }
      />

      <Card>
        <div className="border-b border-slate-100 p-4">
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
            <Select
              value={lifecycleFilter}
              onChange={(e) => {
                setLifecycleFilter(e.target.value);
                setPage(1);
              }}
              placeholder="All Lifecycle States"
              options={[
                { value: 'INACTIVE', label: 'Inactive (Prep)' },
                { value: 'ACTIVE', label: 'Active' },
                { value: 'COMPLETED', label: 'Completed' },
                { value: 'CANCELLED', label: 'Cancelled' },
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
                onClick={() => {
                  setDeleteResults(null);
                  setDeleteTargetIds(Array.from(selectedIds));
                }}
                icon={<Trash2 className="h-3.5 w-3.5 text-rose-600" />}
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
              emptyTitle="No batches found"
              emptyDescription="Launch the batch wizard to create a new cohort with timeline and tutor assignments."
              columns={[
                {
                  key: 'batch',
                  header: 'Batch & Timeline',
                  render: (r) => (
                    <div className="space-y-1">
                      <div>
                        <p className="font-semibold text-slate-900">{r.name}</p>
                        <p className="font-mono text-xs text-slate-500">{r.code}</p>
                      </div>
                      <p className="text-[11px] text-slate-500">
                        {r.actual_start_date
                          ? `Active: ${r.actual_start_date} -> ${r.end_date || '—'}`
                          : r.planned_start_date
                            ? `Planned: ${r.planned_start_date} -> ${r.end_date || '—'}`
                            : 'No timeline set'}
                      </p>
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
                    <span className="text-xs tabular-nums text-slate-600">
                      {r.students_count} students · {r.tutors_count} tutors
                    </span>
                  ),
                },
                {
                  key: 'status',
                  header: 'Lifecycle',
                  render: (r) => <BatchLifecycleBadge status={r.lifecycle_status} />,
                },
                {
                  key: 'actions',
                  header: 'Actions',
                  className: 'text-right',
                  render: (r) => (
                    <div className="flex flex-wrap items-center justify-end gap-1.5">
                      {(r.lifecycle_status === 'INACTIVE' || r.lifecycle_status === 'DRAFT') ? (
                        <Button
                          size="sm"
                          variant="primary"
                          onClick={() => openPreparation(r)}
                          icon={<Rocket className="h-3.5 w-3.5" />}
                        >
                          Prepare / Activate
                        </Button>
                      ) : (
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={() => openPreparation(r)}
                          icon={<CalendarClock className="h-3.5 w-3.5" />}
                        >
                          Timeline / Pool
                        </Button>
                      )}
                      <Button
                        size="sm"
                        variant="secondary"
                        onClick={() => setTutorModalBatch(r)}
                        icon={<Users className="h-3.5 w-3.5" />}
                      >
                        Tutors
                      </Button>
                      {(r.lifecycle_status === 'INACTIVE' || r.lifecycle_status === 'DRAFT') && (
                        <>
                          <Button
                            size="sm"
                            variant="outline"
                            onClick={() => openEdit(r)}
                            icon={<Pencil className="h-3.5 w-3.5" />}
                          >
                            Edit
                          </Button>
                          <Button
                            size="sm"
                            variant="ghost"
                            onClick={() => {
                              setDeleteResults(null);
                              setDeleteTargetIds([r.id]);
                            }}
                            icon={<Trash2 className="h-3.5 w-3.5 text-rose-600" />}
                          >
                            Delete
                          </Button>
                        </>
                      )}
                    </div>
                  ),
                },
              ]}
            />
            <Pagination page={page} totalCount={data?.count || 0} onPageChange={setPage} />
          </>
        )}
      </Card>

      {/* 4-Step Batch Creation Wizard */}
      <Modal
        open={wizardOpen}
        onClose={() => setWizardOpen(false)}
        title={`Create Batch Wizard — Step ${wizardStep} of 4`}
        description="Creates the batch in INACTIVE preparation state until tutors import the required problem pool."
        maxWidth="max-w-2xl"
      >
        <div className="space-y-5">
          <div className="grid grid-cols-4 gap-2 text-xs font-medium">
            {['1. Cohort Info', '2. Timeline', '3. Assign Tutors', '4. Review'].map((label, idx) => {
              const stepNum = (idx + 1) as 1 | 2 | 3 | 4;
              const active = wizardStep === stepNum;
              const done = wizardStep > stepNum;
              return (
                <div
                  key={label}
                  className={`rounded-lg border px-2.5 py-2 text-center ${
                    active
                      ? 'border-[#114b9a] bg-sky-50 text-[#114b9a]'
                      : done
                        ? 'border-emerald-200 bg-emerald-50 text-emerald-800'
                        : 'border-slate-200 bg-slate-50 text-slate-500'
                  }`}
                >
                  {label}
                </div>
              );
            })}
          </div>

          {wizardStep === 1 && (
            <div className="space-y-4">
              <Select
                label="College (Optional Filter)"
                placeholder="All Colleges"
                value={wizCollegeId}
                onChange={(e) => {
                  setWizCollegeId(e.target.value);
                  setWizDepartmentId('');
                }}
                options={(collegesQuery.data || []).map((c) => ({
                  value: c.id,
                  label: `${c.name} (${c.code})`,
                }))}
              />
              <Select
                label="Department"
                placeholder="Select Department"
                value={wizDepartmentId}
                onChange={(e) => setWizDepartmentId(e.target.value)}
                options={wizardDeptOptions}
              />
              <Input
                label="Batch Name"
                placeholder="e.g. 2026 Placement Cohort A"
                value={wizName}
                onChange={(e) => setWizName(e.target.value)}
              />
              <Input
                label="Batch Timezone"
                placeholder="Asia/Kolkata"
                value={wizTimezone}
                onChange={(e) => setWizTimezone(e.target.value)}
              />
            </div>
          )}

          {wizardStep === 2 && (
            <div className="space-y-4">
              <div className="grid gap-4 sm:grid-cols-2">
                <Input
                  label="Duration (Calendar Days) *"
                  type="number"
                  min={1}
                  max={3650}
                  step={1}
                  placeholder="e.g. 45"
                  value={wizDurationDays}
                  onChange={(e) => setWizDurationDays(e.target.value)}
                />
                <Input
                  label="Planned Opening Date (Optional)"
                  type="date"
                  value={wizPlannedStart}
                  onChange={(e) => setWizPlannedStart(e.target.value)}
                />
              </div>
              {wizDurationDays && !isWizDurationValid && (
                <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">
                  Duration must be a positive whole number between 1 and 3650 days.
                </div>
              )}
              <div className="rounded-xl border border-slate-200 bg-slate-50 px-4 py-3 text-xs">
                <span className="text-slate-500">Calculated Completion Date (Read-Only): </span>
                <strong className="text-slate-900">
                  {wizCalculatedEndDate || 'Not configured yet (set opening date later in Edit Batch or at Activation)'}
                </strong>
                {wizCalculatedEndDate && (
                  <p className="mt-1 text-[11px] text-slate-500">
                    Opening date counts as Day 1. When activated later, the final completion date recalculates from the
                    actual opening date.
                  </p>
                )}
              </div>
              <div className="rounded-lg border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-xs text-slate-600">
                Each working day requires <strong>3 LeetCode</strong> and <strong>3 HackerRank</strong> problems in the
                batch pool before activation.
              </div>
            </div>
          )}

          {wizardStep === 3 && (
            <div className="space-y-4">
              <div className="flex items-center justify-between">
                <p className="text-xs text-slate-600">Select existing tutors or create a new tutor inline:</p>
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => setShowInlineTutorForm((v) => !v)}
                  icon={<UserPlus className="h-3.5 w-3.5" />}
                >
                  {showInlineTutorForm ? 'Close New Tutor Form' : 'Create New Tutor'}
                </Button>
              </div>

              {showInlineTutorForm && (
                <div className="space-y-3 rounded-xl border border-slate-200 bg-slate-50 p-3.5">
                  <div className="grid gap-3 sm:grid-cols-3">
                    <Input
                      label="Full Name"
                      placeholder="Tutor Name"
                      value={newTutorName}
                      onChange={(e) => setNewTutorName(e.target.value)}
                    />
                    <Input
                      label="Email"
                      type="email"
                      placeholder="tutor@csl.edu"
                      value={newTutorEmail}
                      onChange={(e) => setNewTutorEmail(e.target.value)}
                    />
                    <Input
                      label="Initial Password"
                      type="password"
                      placeholder="Min 8 chars"
                      value={newTutorPassword}
                      onChange={(e) => setNewTutorPassword(e.target.value)}
                    />
                  </div>
                  {inlineTutorError && (
                    <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">
                      {inlineTutorError}
                    </div>
                  )}
                  <div className="flex justify-end">
                    <Button
                      size="sm"
                      disabled={
                        inlineCreateTutorMutation.isPending ||
                        newTutorName.trim().length < 2 ||
                        !newTutorEmail.trim() ||
                        newTutorPassword.length < 8
                      }
                      loading={inlineCreateTutorMutation.isPending}
                      onClick={() => inlineCreateTutorMutation.mutate()}
                    >
                      Save & Select Tutor
                    </Button>
                  </div>
                </div>
              )}

              <div className="max-h-56 divide-y divide-slate-100 overflow-y-auto rounded-xl border border-slate-200">
                {(tutorsQuery.data || []).map((t) => {
                  const checked = wizTutorIds.includes(t.id);
                  return (
                    <label
                      key={t.id}
                      className="flex cursor-pointer items-center justify-between px-3.5 py-2.5 text-sm hover:bg-slate-50"
                    >
                      <div>
                        <p className="font-medium text-slate-900">{t.full_name}</p>
                        <p className="text-xs text-slate-500">{t.email}</p>
                      </div>
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() =>
                          setWizTutorIds((prev) =>
                            checked ? prev.filter((id) => id !== t.id) : [...prev, t.id]
                          )
                        }
                        className="h-4 w-4 accent-[#114b9a]"
                      />
                    </label>
                  );
                })}
              </div>
            </div>
          )}

          {wizardStep === 4 && (
            <div className="space-y-3 rounded-xl border border-slate-200 bg-slate-50 p-4 text-sm">
              <div className="flex items-center justify-between">
                <span className="text-slate-500">Department</span>
                <span className="font-semibold text-slate-900">
                  {selectedDeptObj ? `${selectedDeptObj.college_name} · ${selectedDeptObj.name}` : '—'}
                </span>
              </div>
              <div className="flex items-center justify-between">
                <span className="text-slate-500">Batch Name & Timezone</span>
                <span className="font-semibold text-slate-900">
                  {wizName} ({wizTimezone})
                </span>
              </div>
              <div className="flex items-center justify-between">
                <span className="text-slate-500">Planned Timeline</span>
                <span className="font-semibold text-slate-900">
                  {wizPlannedStart
                    ? `${wizPlannedStart} → ${wizCalculatedEndDate} (${parsedWizDuration} days)`
                    : `${parsedWizDuration} days (opening date not configured yet)`}
                </span>
              </div>
              <div className="flex items-center justify-between">
                <span className="text-slate-500">Assigned Tutors</span>
                <span className="font-semibold text-slate-900">{wizTutorIds.length} selected</span>
              </div>
              <div className="flex items-center justify-between border-t border-slate-200 pt-2">
                <span className="text-slate-500">Initial Lifecycle Status</span>
                <BatchLifecycleBadge status="INACTIVE" />
              </div>
            </div>
          )}

          <div className="flex items-center justify-between border-t border-slate-100 pt-3">
            <Button
              variant="outline"
              disabled={wizardStep === 1}
              onClick={() => setWizardStep((s) => (s > 1 ? ((s - 1) as 1 | 2 | 3 | 4) : s))}
            >
              Back
            </Button>
            {wizardStep < 4 ? (
              <Button
                disabled={
                  (wizardStep === 1 && (!wizDepartmentId || wizName.trim().length < 2)) ||
                  (wizardStep === 2 && !isWizDurationValid)
                }
                onClick={() => setWizardStep((s) => (s < 4 ? ((s + 1) as 1 | 2 | 3 | 4) : s))}
              >
                Next
              </Button>
            ) : (
              <Button
                loading={wizardCreateMutation.isPending}
                onClick={() => wizardCreateMutation.mutate()}
                icon={<CheckCircle2 className="h-4 w-4" />}
              >
                Create Inactive Batch
              </Button>
            )}
          </div>
        </div>
      </Modal>

      {/* Preparation & Activation Modal */}
      <Modal
        open={Boolean(prepBatch)}
        onClose={() => setPrepBatch(null)}
        title={`Batch Preparation — ${prepBatch?.name || ''}`}
        description={`Code: ${prepBatch?.code || ''}. Validate working-day problem pools before activation.`}
        maxWidth="max-w-2xl"
      >
        {prepQuery.isLoading ? (
          <LoadingState />
        ) : prepQuery.isError ? (
          <ErrorState message={extractApiError(prepQuery.error)} onRetry={prepQuery.refetch} />
        ) : prepQuery.data ? (
          <div className="space-y-4">
            <BatchTimelineBar
              lifecycleStatus={prepQuery.data.batch.lifecycle_status}
              plannedStart={prepQuery.data.batch.planned_start_date}
              actualStart={prepQuery.data.batch.actual_start_date}
              endDate={prepQuery.data.batch.end_date}
            />

            <div className="grid gap-3 sm:grid-cols-3">
              <div className="rounded-xl border border-slate-200 bg-slate-50 p-3">
                <p className="text-xs text-slate-500">Working Days</p>
                <p className="mt-1 text-lg font-bold text-slate-900">{prepQuery.data.requirements.working_days}</p>
              </div>
              <div className="rounded-xl border border-slate-200 bg-slate-50 p-3">
                <p className="text-xs text-slate-500">LeetCode Pool</p>
                <p className="mt-1 text-lg font-bold text-slate-900">
                  {prepQuery.data.requirements.imported_leetcode} / {prepQuery.data.requirements.required_leetcode}
                </p>
              </div>
              <div className="rounded-xl border border-slate-200 bg-slate-50 p-3">
                <p className="text-xs text-slate-500">HackerRank Pool</p>
                <p className="mt-1 text-lg font-bold text-slate-900">
                  {prepQuery.data.requirements.imported_hackerrank} / {prepQuery.data.requirements.required_hackerrank}
                </p>
              </div>
            </div>

            {!prepQuery.data.requirements.is_ready ? (
              <div className="rounded-xl border border-amber-200 bg-amber-50 p-3.5 text-xs text-amber-900">
                <div className="flex items-center gap-2 font-semibold">
                  <AlertTriangle className="h-4 w-4" />
                  Activation Blocked — Problem Pool Shortages
                </div>
                <ul className="mt-1.5 list-disc space-y-0.5 pl-5">
                  {prepQuery.data.requirements.shortages.map((s) => (
                    <li key={s}>{s}</li>
                  ))}
                </ul>
              </div>
            ) : (
              <div className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-xs font-medium text-emerald-900">
                <ShieldCheck className="h-4 w-4 shrink-0" />
                Problem pool meets 100% of working-day requirements. Ready to activate.
              </div>
            )}

            {prepBatch && (
              <BatchProblemPoolSection
                key={prepBatch.id}
                batchId={prepBatch.id}
                compact
                onImported={() => prepQuery.refetch()}
              />
            )}

            {(prepQuery.data.batch.lifecycle_status === 'INACTIVE' ||
              prepQuery.data.batch.lifecycle_status === 'DRAFT') && (
              <div className="flex flex-wrap items-end justify-between gap-3 border-t border-slate-100 pt-3">
                <div className="space-y-1">
                  <div className="w-56">
                    <Input
                      label="Actual Opening Date"
                      type="date"
                      value={actualStartDate}
                      onChange={(e) => setActualStartDate(e.target.value)}
                    />
                  </div>
                  {prepQuery.data.batch.duration_days && actualStartDate && (
                    <p className="text-[11px] text-slate-500">
                      Calculated Completion Date:{' '}
                      <strong className="text-slate-800">
                        {addCalendarDaysInclusive(actualStartDate, prepQuery.data.batch.duration_days)}
                      </strong>{' '}
                      ({prepQuery.data.batch.duration_days} days)
                    </p>
                  )}
                </div>
                <div className="flex items-center gap-2">
                  <Button
                    variant="outline"
                    loading={cancelMutation.isPending}
                    onClick={() => prepBatch && cancelMutation.mutate(prepBatch.id)}
                    icon={<XCircle className="h-4 w-4" />}
                  >
                    Cancel Batch
                  </Button>
                  <Button
                    disabled={!prepQuery.data.requirements.is_ready || !actualStartDate}
                    loading={activateMutation.isPending}
                    onClick={() =>
                      prepBatch && activateMutation.mutate({ id: prepBatch.id, actual_start_date: actualStartDate })
                    }
                    icon={<Rocket className="h-4 w-4" />}
                  >
                    Activate Batch
                  </Button>
                </div>
              </div>
            )}
          </div>
        ) : null}
      </Modal>

      {/* Edit Batch Modal */}
      <Modal open={editModalOpen} onClose={() => setEditModalOpen(false)} title="Edit Batch">
        <form onSubmit={handleSubmit(onEditSubmit)} className="space-y-4">
          {editing && (
            <div className="rounded-xl border border-slate-200 bg-slate-50 p-3 text-xs text-slate-600">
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
          <Input
            label="Batch Timezone"
            placeholder="Asia/Kolkata"
            error={errors.timezone?.message}
            {...register('timezone')}
          />
          <div className="grid gap-3 sm:grid-cols-2">
            <Input
              label="Duration (Calendar Days)"
              type="number"
              min={1}
              max={3650}
              error={errors.duration_days?.message}
              {...register('duration_days')}
            />
            <Input
              label="Planned Opening Date"
              type="date"
              error={errors.planned_start_date?.message}
              {...register('planned_start_date')}
            />
          </div>
          <div className="rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-xs text-slate-600">
            Calculated Completion Date (Read-Only):{' '}
            <strong className="text-slate-900">
              {editPlannedStartWatch && Number.isInteger(editDurationWatch) && editDurationWatch >= 1
                ? addCalendarDaysInclusive(editPlannedStartWatch, editDurationWatch)
                : 'Not configured yet'}
            </strong>
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <Button variant="outline" type="button" onClick={() => setEditModalOpen(false)}>
              Cancel
            </Button>
            <Button type="submit" loading={isSubmitting}>
              Save Changes
            </Button>
          </div>
        </form>
      </Modal>

      {/* Safe Batch Deletion Confirmation & Per-Record Results Modal */}
      <Modal
        open={Boolean(deleteTargetIds)}
        onClose={() => {
          setDeleteTargetIds(null);
          setDeleteResults(null);
        }}
        title={
          deleteTargetIds && deleteTargetIds.length > 1
            ? `Delete ${deleteTargetIds.length} Selected Batches`
            : 'Delete Batch'
        }
        description="Only unactivated DRAFT/INACTIVE batches with zero students or academic records can be permanently deleted."
      >
        {deleteResults ? (
          <div className="space-y-4">
            <div className="text-xs text-slate-700">
              Deleted: <strong className="text-emerald-700">{deleteResults.deleted_count}</strong> · Protected /
              Rejected: <strong className="text-rose-700">{deleteResults.failed_count}</strong>
            </div>
            <div className="max-h-56 divide-y divide-slate-100 overflow-y-auto rounded-xl border border-slate-200 text-xs">
              {deleteResults.results.map((res) => (
                <div key={res.id} className="px-3 py-2">
                  <p className="font-semibold text-slate-900">
                    {res.name}{' '}
                    <span className={res.status === 'DELETED' ? 'text-emerald-700' : 'text-rose-700'}>
                      ({res.status})
                    </span>
                  </p>
                  <p className="text-slate-600">{res.message}</p>
                </div>
              ))}
            </div>
            <div className="flex justify-end">
              <Button
                onClick={() => {
                  setDeleteTargetIds(null);
                  setDeleteResults(null);
                }}
              >
                Close
              </Button>
            </div>
          </div>
        ) : (
          <div className="space-y-4">
            <div className="rounded-xl border border-amber-200 bg-amber-50 p-3.5 text-xs text-amber-900">
              You have selected <strong>{deleteTargetIds?.length || 0}</strong> batch(es). Permanent deletion cannot be
              undone. Batches with students, courses, problem pools, or attendance/assessments will be safely rejected.
            </div>
            <div className="flex justify-end gap-2">
              <Button variant="outline" onClick={() => setDeleteTargetIds(null)}>
                Cancel
              </Button>
              <Button
                loading={bulkDeleteMutation.isPending}
                onClick={() => deleteTargetIds && bulkDeleteMutation.mutate(deleteTargetIds)}
                icon={<Trash2 className="h-4 w-4" />}
              >
                Confirm Permanent Delete
              </Button>
            </div>
          </div>
        )}
      </Modal>

      {/* Tutors Allocation Modal */}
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
              onClick={() =>
                tutorModalBatch && assignTutorMutation.mutate({ batchId: tutorModalBatch.id, tutorId: selectedTutorId })
              }
            >
              Assign
            </Button>
          </div>

          <div className="divide-y divide-slate-100 rounded-xl border border-slate-200">
            {batchTutorsQuery.isLoading ? (
              <p className="p-4 text-xs text-slate-500">Loading assigned tutors...</p>
            ) : (batchTutorsQuery.data || []).length === 0 ? (
              <p className="p-4 text-center text-xs text-slate-500">No tutors currently assigned to this batch.</p>
            ) : (
              (batchTutorsQuery.data || []).map((t) => (
                <div key={t.id} className="flex items-center justify-between px-3.5 py-2.5">
                  <div>
                    <p className="text-sm font-medium text-slate-900">{t.full_name}</p>
                    <p className="text-xs text-slate-500">{t.email}</p>
                  </div>
                  <Button
                    size="sm"
                    variant="outline"
                    loading={removeTutorMutation.isPending}
                    onClick={() =>
                      tutorModalBatch && removeTutorMutation.mutate({ batchId: tutorModalBatch.id, tutorId: t.id })
                    }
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
