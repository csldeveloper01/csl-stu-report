import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { z } from 'zod';
import { ArrowRightLeft, Eye, FileSpreadsheet, KeyRound, Pencil, Plus, Power } from 'lucide-react';
import { api, extractApiError } from '../../api/client';
import { useToast } from '../../context/ToastContext';
import type { Batch, PaginatedResponse, StudentProfileDetailsPayload, StudentRecord } from '../../types';
import { Button } from '../../components/ui/Button';
import { Card } from '../../components/ui/Card';
import { Input, Select, Textarea } from '../../components/ui/Input';
import { Modal } from '../../components/ui/Modal';
import { PageHeader } from '../../components/ui/PageHeader';
import { AccountLifecycleBadge } from '../../components/ui/Badge';
import { PasswordCreationFields, SetPasswordModal } from '../../components/ui/PasswordFields';
import { StudentDetailsView } from '../../components/shared/StudentDetailsView';
import { DataTable, Pagination, SearchFilterBar } from '../../components/ui/Table';
import { ErrorState, LoadingState } from '../../components/ui/States';

const studentCreateSchema = z
  .object({
    full_name: z.string().min(2, 'Student name is required.'),
    email: z.string().email('Valid email is required.'),
    registration_number: z.string().min(2, 'Registration number is required.'),
    mobile_number: z.string().optional(),
    batch: z.string().min(1, 'Select a permanent batch.'),
    password: z.string().min(8, 'Password must be at least 8 characters.'),
    confirm_password: z.string().min(8, 'Please confirm the password.'),
  })
  .refine((d) => d.password === d.confirm_password, {
    message: 'Passwords do not match.',
    path: ['confirm_password'],
  });

const studentEditSchema = z.object({
  full_name: z.string().min(2, 'Student name is required.'),
  email: z.string().email('Valid email is required.'),
  registration_number: z.string().min(2, 'Registration number is required.'),
  mobile_number: z.string().optional(),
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

  const [createOpen, setCreateOpen] = useState(false);
  const [showCreatePwd, setShowCreatePwd] = useState(false);
  const [pwdTarget, setPwdTarget] = useState<StudentRecord | null>(null);
  const [detailTarget, setDetailTarget] = useState<StudentRecord | null>(null);
  const [editing, setEditing] = useState<StudentRecord | null>(null);
  const [correcting, setCorrecting] = useState<StudentRecord | null>(null);

  const studentDetailQuery = useQuery({
    queryKey: ['admin-student-details', detailTarget?.id],
    enabled: Boolean(detailTarget),
    queryFn: async () =>
      (await api.get<StudentProfileDetailsPayload>(`/admin/students/${detailTarget!.id}/profile-details/`)).data,
  });

  const batchesQuery = useQuery({
    queryKey: ['batches-all'],
    queryFn: async () => (await api.get<PaginatedResponse<Batch>>('/organisations/batches/', { params: { page_size: 100 } })).data.results,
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

  const createForm = useForm<z.infer<typeof studentCreateSchema>>({ resolver: zodResolver(studentCreateSchema) });
  const editForm = useForm<z.infer<typeof studentEditSchema>>({ resolver: zodResolver(studentEditSchema) });
  const corrForm = useForm<z.infer<typeof batchCorrectionSchema>>({ resolver: zodResolver(batchCorrectionSchema) });

  const onCreate = async (values: z.infer<typeof studentCreateSchema>) => {
    try {
      await api.post<StudentRecord>('/admin/students/', values);
      notify('Student account created and active for immediate sign-in.', 'success');
      setCreateOpen(false);
      createForm.reset();
      qc.invalidateQueries({ queryKey: ['admin-students'] });
    } catch (err) {
      notify(extractApiError(err), 'error');
    }
  };

  const onEdit = async (values: z.infer<typeof studentEditSchema>) => {
    if (!editing) return;
    try {
      await api.patch(`/admin/students/${editing.id}/`, values);
      notify('Student account updated.', 'success');
      setEditing(null);
      qc.invalidateQueries({ queryKey: ['admin-students'] });
    } catch (err) {
      notify(extractApiError(err), 'error');
    }
  };

  const onCorrectBatch = async (values: z.infer<typeof batchCorrectionSchema>) => {
    if (!correcting) return;
    try {
      await api.post(`/admin/students/${correcting.id}/correct-batch/`, values);
      notify('Batch allocation corrected and recorded in audit log.', 'success');
      setCorrecting(null);
      corrForm.reset();
      qc.invalidateQueries({ queryKey: ['admin-students'] });
    } catch (err) {
      notify(extractApiError(err), 'error');
    }
  };

  const toggleMutation = useMutation({
    mutationFn: async (id: string) => (await api.post(`/admin/students/${id}/toggle-active/`)).data,
    onSuccess: () => {
      notify('Student account status updated.', 'success');
      qc.invalidateQueries({ queryKey: ['admin-students'] });
    },
    onError: (err) => notify(extractApiError(err), 'error'),
  });

  const batchOptions = (batchesQuery.data || [])
    .filter((b) => b.is_active)
    .map((b) => ({ value: b.id, label: `${b.college_name} · ${b.name} (${b.code})` }));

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
                setShowCreatePwd(false);
                createForm.reset({ full_name: '', email: '', registration_number: '', mobile_number: '', batch: batchFilter || '', password: '', confirm_password: '' });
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
            placeholder="Search name, reg. number, email, batch..."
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
            <DataTable
              rowKey={(r) => r.id}
              data={data?.results || []}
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
                        <span className="font-mono font-medium text-slate-700">{r.registration_number}</span> · {r.email}
                      </p>
                      <p className="text-xs font-mono text-slate-600 mt-0.5">
                        {r.mobile_number ? `Mob: ${r.mobile_number}` : <span className="text-slate-400 font-sans">No mobile number</span>}
                      </p>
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
                              email: r.email,
                              registration_number: r.registration_number,
                              mobile_number: r.mobile_number || '',
                            });
                          }}
                          icon={<Pencil className="h-3.5 w-3.5" />}
                        >
                          Edit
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
          <Input label="Full Name" error={createForm.formState.errors.full_name?.message} {...createForm.register('full_name')} />
          <Input label="Registration Number" error={createForm.formState.errors.registration_number?.message} {...createForm.register('registration_number')} />
          <Input label="Mobile Number" placeholder="e.g. 9876543210" error={createForm.formState.errors.mobile_number?.message} {...createForm.register('mobile_number')} />
          <Input label="Email Address" type="email" error={createForm.formState.errors.email?.message} {...createForm.register('email')} />
          <Select label="Permanent Batch" placeholder="Select Batch" options={batchOptions} error={createForm.formState.errors.batch?.message} {...createForm.register('batch')} />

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
            <Button variant="outline" type="button" onClick={() => setCreateOpen(false)}>Cancel</Button>
            <Button type="submit" loading={createForm.formState.isSubmitting}>Create Student</Button>
          </div>
        </form>
      </Modal>

      <Modal open={Boolean(editing)} onClose={() => setEditing(null)} title="Edit Student Identity" description="Batch allocation is permanent and cannot be edited here.">
        <form onSubmit={editForm.handleSubmit(onEdit)} className="space-y-4">
          <Input label="Full Name" error={editForm.formState.errors.full_name?.message} {...editForm.register('full_name')} />
          <Input label="Registration Number" error={editForm.formState.errors.registration_number?.message} {...editForm.register('registration_number')} />
          <Input label="Mobile Number" placeholder="e.g. 9876543210" error={editForm.formState.errors.mobile_number?.message} {...editForm.register('mobile_number')} />
          <Input label="Email Address" type="email" error={editForm.formState.errors.email?.message} {...editForm.register('email')} />
          <div className="flex justify-end gap-2 pt-2">
            <Button variant="outline" type="button" onClick={() => setEditing(null)}>Cancel</Button>
            <Button type="submit" loading={editForm.formState.isSubmitting}>Save Changes</Button>
          </div>
        </form>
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
        accountEmail={pwdTarget?.email || ''}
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
          <StudentDetailsView data={studentDetailQuery.data} />
        ) : null}
      </Modal>
    </div>
  );
}
