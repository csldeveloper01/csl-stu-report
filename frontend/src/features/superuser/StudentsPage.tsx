import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { z } from 'zod';
import { ArrowRightLeft, Check, Copy, Eye, FileSpreadsheet, KeyRound, Pencil, Plus, Power, ShieldAlert, Trash2 } from 'lucide-react';
import { api, extractApiError } from '../../api/client';
import { useToast } from '../../context/ToastContext';
import type { Batch, College, PaginatedResponse, StudentProfileDetailsPayload, StudentRecord } from '../../types';
import { DeleteConfirmationModal } from '../../components/shared/DeleteConfirmationModal';
import { Button } from '../../components/ui/Button';
import { Card } from '../../components/ui/Card';
import { Input, Select, Textarea } from '../../components/ui/Input';
import { Modal } from '../../components/ui/Modal';
import { PageHeader } from '../../components/ui/PageHeader';
import { AccountLifecycleBadge } from '../../components/ui/Badge';
import { SetPasswordModal } from '../../components/ui/PasswordFields';
import { StudentDetailsView } from '../../components/shared/StudentDetailsView';
import { BulkActionBar, DataTable, Pagination, SearchFilterBar, useBulkSelection } from '../../components/ui/Table';
import { ErrorState, LoadingState } from '../../components/ui/States';

const optionalEmailSchema = z
  .string()
  .trim()
  .refine((val) => val === '' || /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(val), 'Enter a valid email address or leave blank.');

const optionalMobileSchema = z
  .string()
  .trim()
  .refine((val) => val === '' || val.replace(/\D/g, '').length >= 10, 'Mobile number must contain at least 10 digits if provided.');

const studentCreateSchema = z.object({
  full_name: z
    .string()
    .min(2, 'Student name is required.')
    .refine(
      (val) => val.replace(/[^a-zA-Z]/g, '').length >= 3,
      'Full name must contain at least 3 alphabetic characters to generate the initial password.'
    ),
  registration_number: z
    .string()
    .trim()
    .refine(
      (val) => val.replace(/\s+/g, '').length >= 4,
      'Registration number must contain at least 4 characters (excluding spaces).'
    ),
  batch: z.string().min(1, 'Select a permanent batch.'),
  department: z.string().optional().default(''),
});

const studentEditSchema = z.object({
  full_name: z.string().min(2, 'Student name is required.'),
  email: optionalEmailSchema.optional().default(''),
  mobile_number: optionalMobileSchema.optional().default(''),
});

const batchCorrectionSchema = z.object({
  batch_id: z.string().min(1, 'Select target batch.'),
  reason: z.string().min(10, 'Provide a clear audit reason (min 10 characters).'),
  confirm_correction: z.literal(true, { message: 'You must confirm this administrative correction.' }),
});

export function StudentsPage() {
  const { notify } = useToast();
  const qc = useQueryClient();
  const [search, setSearch] = useState('');
  const [batchFilter, setBatchFilter] = useState('');
  const [page, setPage] = useState(1);
  const stuSel = useBulkSelection([search, batchFilter, page]);
  const [bulkBusy, setBulkBusy] = useState(false);

  const [createOpen, setCreateOpen] = useState(false);
  const [createCollegeId, setCreateCollegeId] = useState('');
  const [createdCredentials, setCreatedCredentials] = useState<{
    full_name: string;
    registration_number: string;
    generated_initial_password: string;
  } | null>(null);
  const [copiedCredential, setCopiedCredential] = useState(false);
  const [pwdTarget, setPwdTarget] = useState<StudentRecord | null>(null);
  const [deleteIds, setDeleteIds] = useState<string[] | null>(null);
  const [detailTarget, setDetailTarget] = useState<StudentRecord | null>(null);
  const [editing, setEditing] = useState<StudentRecord | null>(null);
  const [correcting, setCorrecting] = useState<StudentRecord | null>(null);
  const [regNoTarget, setRegNoTarget] = useState<StudentRecord | null>(null);
  const [newRegNo, setNewRegNo] = useState('');
  const [regNoReason, setRegNoReason] = useState('');
  const [regNoConfirmed, setRegNoConfirmed] = useState(false);

  const studentDetailQuery = useQuery({
    queryKey: ['admin-student-details', detailTarget?.id],
    enabled: Boolean(detailTarget),
    queryFn: async () =>
      (await api.get<StudentProfileDetailsPayload>(`/admin/students/${detailTarget!.id}/profile-details/`)).data,
  });

  const collegesQuery = useQuery({
    queryKey: ['colleges-all'],
    queryFn: async () => (await api.get<PaginatedResponse<College>>('/organisations/colleges/', { params: { page_size: 100 } })).data?.results ?? [],
  });

  const batchesQuery = useQuery({
    queryKey: ['batches-all'],
    queryFn: async () => (await api.get<PaginatedResponse<Batch>>('/organisations/batches/', { params: { page_size: 100 } })).data?.results ?? [],
  });

  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['admin-students', search, batchFilter, page],
    queryFn: async () => {
      const params: Record<string, string | number> = { page };
      if (search) params.search = search;
      if (batchFilter) params.batch = batchFilter;
      return (await api.get<PaginatedResponse<StudentRecord>>('/admin/students/', { params })).data;
    },
  });

  const createForm = useForm({ resolver: zodResolver(studentCreateSchema) });
  const editForm = useForm({ resolver: zodResolver(studentEditSchema) });
  const corrForm = useForm<z.infer<typeof batchCorrectionSchema>>({ resolver: zodResolver(batchCorrectionSchema) });

  const onCreate = async (values: z.infer<typeof studentCreateSchema>) => {
    try {
      const payload = {
        full_name: values.full_name.trim(),
        registration_number: values.registration_number.trim().toUpperCase(),
        batch: values.batch,
        ...(values.department ? { department: values.department } : {}),
      };
      const res = await api.post<StudentRecord>('/admin/students/', payload);
      notify('Student account created with deterministic first-login credentials.', 'success');
      setCreateOpen(false);
      createForm.reset();
      if (res.data.generated_initial_password) {
        setCopiedCredential(false);
        setCreatedCredentials({
          full_name: res.data.full_name,
          registration_number: res.data.registration_number,
          generated_initial_password: res.data.generated_initial_password,
        });
      }
      qc.invalidateQueries({ queryKey: ['admin-students'] });
      qc.invalidateQueries({ queryKey: ['batches'] });
      qc.invalidateQueries({ queryKey: ['batches-all'] });
      qc.invalidateQueries({ queryKey: ['superuser-overview'] });
      qc.invalidateQueries({ queryKey: ['tutor-dashboard'] });
      qc.invalidateQueries({ queryKey: ['tutor-batches'] });
      qc.invalidateQueries({ queryKey: ['college-admin-overview'] });
    } catch (err) {
      notify(extractApiError(err), 'error');
    }
  };

  const onEdit = async (values: z.infer<typeof studentEditSchema>) => {
    if (!editing) return;
    try {
      await api.patch(`/admin/students/${editing.id}/`, {
        full_name: values.full_name.trim(),
        email: values.email?.trim() ? values.email.trim() : null,
        mobile_number: values.mobile_number?.trim() || '',
      });
      notify('Student account updated.', 'success');
      setEditing(null);
      qc.invalidateQueries({ queryKey: ['admin-students'] });
      qc.invalidateQueries({ queryKey: ['batches'] });
      qc.invalidateQueries({ queryKey: ['batches-all'] });
      qc.invalidateQueries({ queryKey: ['superuser-overview'] });
      qc.invalidateQueries({ queryKey: ['tutor-dashboard'] });
      qc.invalidateQueries({ queryKey: ['tutor-batches'] });
      qc.invalidateQueries({ queryKey: ['college-admin-overview'] });
    } catch (err) {
      notify(extractApiError(err), 'error');
    }
  };

  const updateRegNoMutation = useMutation({
    mutationFn: async () => {
      if (!regNoTarget) return;
      return (
        await api.post<StudentRecord>(`/admin/students/${regNoTarget.id}/update-registration-number/`, {
          registration_number: newRegNo.trim(),
          reason: regNoReason.trim(),
        })
      ).data;
    },
    onSuccess: (updated) => {
      notify('Registration number updated (one-time allowance used).', 'success');
      setRegNoTarget(null);
      setNewRegNo('');
      setRegNoReason('');
      setRegNoConfirmed(false);
      if (updated && detailTarget?.id === updated.id) {
        setDetailTarget(updated);
      }
      qc.invalidateQueries({ queryKey: ['admin-students'] });
      qc.invalidateQueries({ queryKey: ['admin-student-details'] });
      qc.invalidateQueries({ queryKey: ['batches'] });
      qc.invalidateQueries({ queryKey: ['batches-all'] });
      qc.invalidateQueries({ queryKey: ['superuser-overview'] });
      qc.invalidateQueries({ queryKey: ['tutor-dashboard'] });
      qc.invalidateQueries({ queryKey: ['tutor-batches'] });
      qc.invalidateQueries({ queryKey: ['college-admin-overview'] });
    },
    onError: (err) => notify(extractApiError(err), 'error'),
  });

  const onCorrectBatch = async (values: z.infer<typeof batchCorrectionSchema>) => {
    if (!correcting) return;
    try {
      await api.post(`/admin/students/${correcting.id}/correct-batch/`, values);
      notify('Batch allocation corrected and recorded in audit log.', 'success');
      setCorrecting(null);
      corrForm.reset();
      qc.invalidateQueries({ queryKey: ['admin-students'] });
      qc.invalidateQueries({ queryKey: ['batches'] });
      qc.invalidateQueries({ queryKey: ['batches-all'] });
      qc.invalidateQueries({ queryKey: ['superuser-overview'] });
      qc.invalidateQueries({ queryKey: ['tutor-dashboard'] });
      qc.invalidateQueries({ queryKey: ['tutor-batches'] });
      qc.invalidateQueries({ queryKey: ['college-admin-overview'] });
    } catch (err) {
      notify(extractApiError(err), 'error');
    }
  };

  const toggleMutation = useMutation({
    mutationFn: async (id: string) => (await api.post(`/admin/students/${id}/toggle-active/`)).data,
    onSuccess: () => {
      notify('Student account status updated.', 'success');
      qc.invalidateQueries({ queryKey: ['admin-students'] });
      qc.invalidateQueries({ queryKey: ['batches'] });
      qc.invalidateQueries({ queryKey: ['batches-all'] });
      qc.invalidateQueries({ queryKey: ['superuser-overview'] });
      qc.invalidateQueries({ queryKey: ['tutor-dashboard'] });
      qc.invalidateQueries({ queryKey: ['tutor-batches'] });
      qc.invalidateQueries({ queryKey: ['college-admin-overview'] });
    },
    onError: (err) => notify(extractApiError(err), 'error'),
  });

  const batchOptions = (batchesQuery.data || [])
    .map((b) => ({
      value: b.id,
      label: `${b.college_name} · ${b.name} (${b.code})${b.lifecycle_status && b.lifecycle_status !== 'ACTIVE' ? ` [${b.lifecycle_status}]` : ''}`,
    }));

  return (
    <div className="space-y-5">
      <PageHeader
        title="Student Accounts"
        description="Manage student identities, permanent batch allocations, and direct account credentials."
        actions={
          <>
            <Link to="/admin/imports">
              <Button variant="outline" icon={<FileSpreadsheet className="h-4 w-4" />}>
                Import CSV / XLSX
              </Button>
            </Link>
            <Button
              onClick={() => {
                setCreateCollegeId('');
                createForm.reset({ full_name: '', registration_number: '', batch: batchFilter || '' });
                setCreateOpen(true);
              }}
              icon={<Plus className="h-4 w-4" />}
            >
              Add Student
            </Button>
          </>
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
            placeholder="Search registration number, name, batch..."
          >
            <Select
              value={batchFilter}
              onChange={(e) => {
                setBatchFilter(e.target.value);
                setPage(1);
              }}
              placeholder="All Batches"
              options={batchOptions}
            />
          </SearchFilterBar>
        </div>

        {isLoading ? (
          <LoadingState />
        ) : isError ? (
          <ErrorState message={extractApiError(error)} onRetry={refetch} />
        ) : (
          <>
            <BulkActionBar selectedCount={stuSel.selectedIds.size} onClear={stuSel.clearSelection}>
              <Button
                size="sm"
                variant="outline"
                loading={bulkBusy}
                onClick={async () => {
                  setBulkBusy(true);
                  const res = await Promise.allSettled(
                    Array.from(stuSel.selectedIds).map((id) => api.post(`/admin/students/${id}/toggle-active/`))
                  );
                  const ok = res.filter((r) => r.status === 'fulfilled').length;
                  const fail = res.length - ok;
                  setBulkBusy(false);
                  if (ok > 0) notify(`Updated status for ${ok} student(s).`, 'success');
                  if (fail > 0) notify(`${fail} student(s) could not be updated.`, 'error');
                  stuSel.clearSelection();
                  qc.invalidateQueries({ queryKey: ['admin-students'] });
                  qc.invalidateQueries({ queryKey: ['superuser-overview'] });
                }}
                icon={<Power className="h-3.5 w-3.5" />}
              >
                Toggle Status
              </Button>
              <Button
                size="sm"
                variant="danger"
                onClick={() => setDeleteIds(Array.from(stuSel.selectedIds))}
                icon={<Trash2 className="h-3.5 w-3.5" />}
              >
                Delete Selected ({stuSel.selectedIds.size})
              </Button>
            </BulkActionBar>
            <DataTable
              rowKey={(r) => r.id}
              data={data?.results || []}
              selectable
              selectedIds={stuSel.selectedIds}
              onToggleRow={stuSel.toggleRow}
              onToggleAllPage={stuSel.toggleAllPage}
              emptyTitle="No students found"
              emptyDescription="Create a student account or import a roster via CSV/XLSX."
              columns={[
                {
                  key: 'student',
                  header: 'Student',
                  render: (r) => (
                    <div>
                      <p className="font-semibold text-slate-900">{r.full_name}</p>
                      <p className="text-xs text-slate-500">
                        <span className="font-mono font-semibold text-slate-700">{r.registration_number}</span>
                        {r.registration_number_updated && (
                          <span className="ml-1.5 inline-flex items-center rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-medium text-amber-800">
                            Updated once
                          </span>
                        )}
                        {r.email ? ` · ${r.email}` : ''}
                      </p>
                      {r.mobile_number && (
                        <p className="text-xs font-mono text-slate-600 mt-0.5">Mob: {r.mobile_number}</p>
                      )}
                    </div>
                  ),
                },
                {
                  key: 'org',
                  header: 'Batch & Courses',
                  render: (r) => (
                    <div>
                      <p className="text-sm font-medium text-slate-800">{r.batch_name}</p>
                      <p className="text-xs text-slate-500">
                        {r.college_name} · {r.department_name}
                      </p>
                      {r.assigned_courses && r.assigned_courses.length > 0 && (
                        <p className="text-[11px] text-slate-600 mt-0.5">
                          Courses: {r.assigned_courses.map((c) => c.title).join(', ')}
                        </p>
                      )}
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
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={() => setDetailTarget(r)}
                          icon={<Eye className="h-3.5 w-3.5" />}
                        >
                          View Details
                        </Button>
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={() => {
                            setEditing(r);
                            editForm.reset({
                              full_name: r.full_name,
                              email: r.email || '',
                              mobile_number: r.mobile_number || '',
                            });
                          }}
                          icon={<Pencil className="h-3.5 w-3.5" />}
                        >
                          Edit
                        </Button>
                        <Button
                          size="sm"
                          variant="outline"
                          disabled={Boolean(r.registration_number_updated)}
                          title={
                            r.registration_number_updated
                              ? `Already updated once from ${r.original_registration_number}`
                              : 'Update registration number (allowed once)'
                          }
                          onClick={() => {
                            setRegNoTarget(r);
                            setNewRegNo(r.registration_number);
                            setRegNoReason('');
                            setRegNoConfirmed(false);
                          }}
                        >
                          {r.registration_number_updated ? 'Reg No Locked' : 'Update Reg No'}
                        </Button>
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={() => {
                            setCorrecting(r);
                            corrForm.reset({ batch_id: '', reason: '', confirm_correction: undefined as unknown as true });
                          }}
                          icon={<ArrowRightLeft className="h-3.5 w-3.5" />}
                        >
                          Correct Batch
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

      <Modal open={createOpen} onClose={() => setCreateOpen(false)} title="Create Student Account">
        <form onSubmit={createForm.handleSubmit(onCreate)} className="space-y-4">
          <div className="p-3 rounded-xl bg-indigo-50 border border-indigo-200 text-xs text-indigo-900 space-y-1">
            <p className="font-semibold">Automatic Initial Password &amp; Mandatory Password Change</p>
            <p>
              Students sign in using their <strong>Registration Number</strong>. An initial password is automatically generated using{' '}
              <span className="font-mono font-semibold">Last 4 of RegNo + &quot;-&quot; + First 3 letters of Full Name</span>{' '}
              (e.g. <span className="font-mono">1048-Aru</span>) and must be changed on first sign-in.
            </p>
          </div>
          <Input label="Full Name" placeholder="e.g. Arun Kumar" error={createForm.formState.errors.full_name?.message} {...createForm.register('full_name')} />
          <Input label="Registration Number" placeholder="e.g. 26CS1048" error={createForm.formState.errors.registration_number?.message} {...createForm.register('registration_number')} />
          <Select
            label="College / Organization (Filter)"
            placeholder="All Colleges"
            value={createCollegeId}
            onChange={(e) => {
              setCreateCollegeId(e.target.value);
              createForm.setValue('batch', '');
            }}
            options={(collegesQuery.data || [])
              .filter((c) => c.is_active)
              .map((c) => ({ value: c.id, label: `${c.name} (${c.code})` }))}
          />
          <Select
            label="Permanent Batch"
            placeholder="Select Batch"
            options={(batchesQuery.data || [])
              .filter((b) => b.is_active && (!createCollegeId || b.college_id === createCollegeId))
              .map((b) => ({ value: b.id, label: `${b.college_name} · ${b.name} (${b.code})` }))}
            error={createForm.formState.errors.batch?.message}
            {...createForm.register('batch', {
              onChange: (e) => {
                const chosen = (batchesQuery.data || []).find((b) => b.id === e.target.value);
                const depts = chosen?.departments || [];
                createForm.setValue('department', depts.length === 1 ? depts[0].id : '');
              },
            })}
          />
          {(() => {
            const chosenBatch = (batchesQuery.data || []).find((b) => b.id === createForm.watch('batch'));
            const batchDepts = chosenBatch?.departments || [];
            if (!chosenBatch || batchDepts.length === 0) return null;
            return (
              <Select
                label={batchDepts.length > 1 ? 'Student Department *' : 'Student Department'}
                placeholder="Select Department"
                options={batchDepts.map((d) => ({ value: d.id, label: `${d.name} (${d.code})` }))}
                error={createForm.formState.errors.department?.message}
                {...createForm.register('department')}
              />
            );
          })()}

          <div className="flex justify-end gap-2 pt-2">
            <Button variant="outline" type="button" onClick={() => setCreateOpen(false)}>Cancel</Button>
            <Button type="submit" loading={createForm.formState.isSubmitting}>Create Student</Button>
          </div>
        </form>
      </Modal>

      <Modal
        open={Boolean(createdCredentials)}
        onClose={() => setCreatedCredentials(null)}
        title="Student Credentials Created"
        description="Share these initial credentials securely with the student."
      >
        {createdCredentials && (
          <div className="space-y-4">
            <div className="p-3.5 rounded-xl bg-amber-50 border border-amber-200 text-xs text-amber-900 flex items-start gap-2.5">
              <ShieldAlert className="h-4 w-4 text-amber-700 shrink-0 mt-0.5" />
              <p>
                This initial password is shown <strong>only once</strong> and is never stored in plaintext or retrievable later. The student will be forced to set a new password immediately after signing in.
              </p>
            </div>
            <div className="rounded-xl border border-slate-200 bg-slate-50 p-4 space-y-2.5 text-sm">
              <div className="flex items-center justify-between gap-4">
                <span className="text-slate-500 text-xs">Student Name</span>
                <span className="font-semibold text-slate-900">{createdCredentials.full_name}</span>
              </div>
              <div className="flex items-center justify-between gap-4">
                <span className="text-slate-500 text-xs">Registration Number</span>
                <span className="font-mono font-semibold text-slate-900">{createdCredentials.registration_number}</span>
              </div>
              <div className="flex items-center justify-between gap-4 pt-2 border-t border-slate-200">
                <span className="text-slate-500 text-xs">Initial Password</span>
                <span className="font-mono font-bold text-base text-indigo-700 select-all" data-testid="generated-initial-password">
                  {createdCredentials.generated_initial_password}
                </span>
              </div>
            </div>
            <div className="flex justify-end gap-2">
              <Button
                type="button"
                variant="outline"
                icon={copiedCredential ? <Check className="h-4 w-4 text-emerald-600" /> : <Copy className="h-4 w-4" />}
                onClick={async () => {
                  try {
                    await navigator.clipboard?.writeText(
                      `Registration No: ${createdCredentials.registration_number}\nInitial Password: ${createdCredentials.generated_initial_password}`
                    );
                    setCopiedCredential(true);
                  } catch {
                    notify('Copy to clipboard unavailable in this browser.', 'info');
                  }
                }}
              >
                {copiedCredential ? 'Copied' : 'Copy Credentials'}
              </Button>
              <Button type="button" onClick={() => setCreatedCredentials(null)}>
                Done
              </Button>
            </div>
          </div>
        )}
      </Modal>

      <Modal open={Boolean(editing)} onClose={() => setEditing(null)} title="Edit Student Identity" description="Batch allocation is permanent and registration number uses the one-time update action.">
        <form onSubmit={editForm.handleSubmit(onEdit)} className="space-y-4">
          <Input label="Full Name" error={editForm.formState.errors.full_name?.message} {...editForm.register('full_name')} />
          <div className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-600">
            Registration Number: <strong className="font-mono text-slate-900">{editing?.registration_number}</strong>{' '}
            {editing?.registration_number_updated ? '(Already updated once — locked)' : '(Use "Update Reg No" for one-time change)'}
          </div>
          <Input label="Email Address (optional)" type="email" placeholder="Optional for students" error={editForm.formState.errors.email?.message} {...editForm.register('email')} />
          <Input label="Mobile Number (optional)" placeholder="Optional, e.g. 9876543210" error={editForm.formState.errors.mobile_number?.message} {...editForm.register('mobile_number')} />
          <div className="flex justify-end gap-2 pt-2">
            <Button variant="outline" type="button" onClick={() => setEditing(null)}>Cancel</Button>
            <Button type="submit" loading={editForm.formState.isSubmitting}>Save Changes</Button>
          </div>
        </form>
      </Modal>

      <Modal
        open={Boolean(regNoTarget)}
        onClose={() => setRegNoTarget(null)}
        title="One-Time Registration Number Update"
        description={regNoTarget ? `Update registration number for ${regNoTarget.full_name}. This can only be performed once.` : undefined}
      >
        <div className="space-y-4">
          <div className="rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900">
            Current Registration Number: <strong className="font-mono">{regNoTarget?.registration_number}</strong>.
            Once updated, this student&apos;s registration number is permanently locked against further changes.
          </div>
          <Input
            label="New Registration Number *"
            placeholder="e.g. 26CS1049"
            value={newRegNo}
            onChange={(e) => setNewRegNo(e.target.value)}
          />
          <Textarea
            label="Audit Reason *"
            rows={2}
            placeholder="Explain why the registration number needs one-time correction..."
            value={regNoReason}
            onChange={(e) => setRegNoReason(e.target.value)}
          />
          <label className="flex items-start gap-2 text-xs text-slate-700 cursor-pointer">
            <input
              type="checkbox"
              className="mt-0.5"
              checked={regNoConfirmed}
              onChange={(e) => setRegNoConfirmed(e.target.checked)}
            />
            <span>
              I confirm this one-time registration number correction. Further edits will be permanently locked.
            </span>
          </label>
          <div className="flex justify-end gap-2 pt-2">
            <Button variant="outline" type="button" onClick={() => setRegNoTarget(null)}>Cancel</Button>
            <Button
              variant="danger"
              loading={updateRegNoMutation.isPending}
              disabled={
                !newRegNo.trim() ||
                !regNoReason.trim() ||
                !regNoConfirmed ||
                newRegNo.trim().toUpperCase() === regNoTarget?.registration_number
              }
              onClick={() => updateRegNoMutation.mutate()}
            >
              Confirm One-Time Update
            </Button>
          </div>
        </div>
      </Modal>

      <Modal
        open={Boolean(correcting)}
        onClose={() => setCorrecting(null)}
        title="Controlled Administrative Batch Correction"
        description={correcting ? `Correct initial batch allocation for ${correcting.full_name} (${correcting.registration_number}).` : undefined}
      >
        <form onSubmit={corrForm.handleSubmit(onCorrectBatch)} className="space-y-4">
          <div className="p-3 rounded-xl bg-amber-50 border border-amber-200 text-xs text-amber-900">
            Current batch: <strong>{correcting?.batch_name} ({correcting?.batch_code})</strong>. This action is strictly audited.
          </div>
          <Select
            label="Corrected Batch"
            placeholder="Select Target Batch"
            options={batchOptions.filter((b) => b.value !== correcting?.batch)}
            error={corrForm.formState.errors.batch_id?.message}
            {...corrForm.register('batch_id')}
          />
          <Textarea
            label="Audit Reason"
            rows={3}
            placeholder="Explain why the initial allocation needs correction..."
            error={corrForm.formState.errors.reason?.message}
            {...corrForm.register('reason')}
          />
          <label className="flex items-start gap-2 text-xs text-slate-700 cursor-pointer">
            <input type="checkbox" className="mt-0.5" {...corrForm.register('confirm_correction')} />
            <span>I confirm this is an administrative allocation correction and should be logged in the audit trail.</span>
          </label>
          {corrForm.formState.errors.confirm_correction && (
            <p className="text-xs text-rose-600">{corrForm.formState.errors.confirm_correction.message}</p>
          )}
          <div className="flex justify-end gap-2 pt-2">
            <Button variant="outline" type="button" onClick={() => setCorrecting(null)}>Cancel</Button>
            <Button type="submit" variant="danger" loading={corrForm.formState.isSubmitting}>Apply Batch Correction</Button>
          </div>
        </form>
      </Modal>

      <SetPasswordModal
        open={Boolean(pwdTarget)}
        onClose={() => setPwdTarget(null)}
        accountName={pwdTarget?.full_name || ''}
        accountEmail={pwdTarget?.email || pwdTarget?.registration_number || ''}
        roleLabel="Student"
        endpoint={pwdTarget ? `/admin/students/${pwdTarget.id}/reset-password/` : ''}
        onSuccess={() => qc.invalidateQueries({ queryKey: ['admin-students'] })}
      />

      <Modal
        open={Boolean(detailTarget)}
        onClose={() => setDetailTarget(null)}
        title={detailTarget ? `Student Details — ${detailTarget.full_name}` : 'Student Details'}
        description={detailTarget ? `${detailTarget.registration_number} · ${detailTarget.batch_name}` : undefined}
        maxWidth="max-w-4xl"
      >
        {studentDetailQuery.isLoading ? (
          <LoadingState message="Loading complete student profile..." />
        ) : studentDetailQuery.isError ? (
          <ErrorState message={extractApiError(studentDetailQuery.error)} onRetry={studentDetailQuery.refetch} />
        ) : studentDetailQuery.data ? (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-xs">
              <div>
                <span className="text-slate-500">Registration Number: </span>
                <strong className="font-mono text-slate-900">{studentDetailQuery.data.student.registration_number}</strong>
                {studentDetailQuery.data.student.registration_number_updated && (
                  <span className="ml-2 text-slate-600">
                    (One-time correction used · Original: <span className="font-mono">{studentDetailQuery.data.student.original_registration_number}</span>)
                  </span>
                )}
              </div>
              <Button
                size="sm"
                variant="outline"
                disabled={Boolean(studentDetailQuery.data.student.registration_number_updated)}
                onClick={() => {
                  if (!detailTarget) return;
                  setRegNoTarget(detailTarget);
                  setNewRegNo(studentDetailQuery.data.student.registration_number);
                  setRegNoReason('');
                  setRegNoConfirmed(false);
                }}
              >
                {studentDetailQuery.data.student.registration_number_updated ? 'Reg No Locked' : 'Update Reg No (One-Time)'}
              </Button>
            </div>
            <StudentDetailsView data={studentDetailQuery.data} />
          </div>
        ) : null}
      </Modal>

      <DeleteConfirmationModal
        open={Boolean(deleteIds)}
        onClose={() => setDeleteIds(null)}
        title={deleteIds && deleteIds.length > 1 ? `Delete ${deleteIds.length} Students` : 'Delete Student'}
        entityLabel="Student"
        ids={deleteIds ?? []}
        previewEndpoint="/admin/students/delete-preview/"
        confirmEndpoint="/admin/students/bulk-delete/"
        requirePhrase={(deleteIds?.length ?? 0) > 1}
        onSuccess={() => {
          notify('Student(s) and dependent academic records permanently deleted.', 'success');
          stuSel.clearSelection();
          ['admin-students', 'batches', 'batches-all', 'colleges', 'departments', 'admin-overview', 'superuser-overview'].forEach((k) =>
            qc.invalidateQueries({ queryKey: [k] })
          );
        }}
      />
    </div>
  );
}
