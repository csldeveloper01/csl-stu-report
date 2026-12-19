import { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { AlertTriangle, Building2, Clock, FileSpreadsheet, GraduationCap, Layers, RotateCcw, Users } from 'lucide-react';
import { api, extractApiError } from '../../api/client';
import { useToast } from '../../context/ToastContext';
import { Card, CardContent, CardHeader, CardTitle, StatCard } from '../../components/ui/Card';
import { PageHeader } from '../../components/ui/PageHeader';
import { ErrorState, LoadingState } from '../../components/ui/States';
import { StatusBadge } from '../../components/ui/Badge';
import { Button } from '../../components/ui/Button';
import { Input } from '../../components/ui/Input';
import { Modal } from '../../components/ui/Modal';
import { TutorAttendanceReviewSection } from '../../components/shared/TutorAttendanceReviewSection';

interface OverviewResponse {
  metrics: {
    colleges_total: number;
    colleges_active: number;
    departments_total: number;
    batches_total: number;
    batches_active: number;
    students_total: number;
    students_active: number;
    tutors_total: number;
    tutors_active: number;
    college_admins_total: number;
  };
  recent_imports: Array<{
    id: string;
    original_filename: string;
    status: string;
    created_count: number;
    total_rows: number;
    created_at: string;
  }>;
  recent_audit_logs: Array<{
    id: string;
    actor_email: string;
    action: string;
    target_type: string;
    created_at: string;
  }>;
}

interface ResetPreviewResponse {
  dependencies: Record<string, number>;
  preserved: string[];
}

export function SuperuserDashboardPage() {
  const { notify } = useToast();
  const qc = useQueryClient();
  const [resetModalOpen, setResetModalOpen] = useState(false);
  const [resetPhrase, setResetPhrase] = useState('');

  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['admin-overview'],
    queryFn: async () => (await api.get<OverviewResponse>('/admin/overview/')).data,
  });

  const resetPreviewQuery = useQuery({
    queryKey: ['admin-reset-preview'],
    queryFn: async () => (await api.get<ResetPreviewResponse>('/admin/danger-zone/reset-preview/')).data,
    enabled: resetModalOpen,
  });

  const resetExecuteMutation = useMutation({
    mutationFn: async () =>
      (
        await api.post('/admin/danger-zone/reset-execute/', {
          confirm: true,
          confirmation_phrase: resetPhrase.trim(),
        })
      ).data,
    onSuccess: () => {
      notify('Global academic data reset completed. Organisational records and audit logs were preserved.', 'success');
      setResetModalOpen(false);
      setResetPhrase('');
      ['admin-overview', 'superuser-overview', 'batches', 'batches-all', 'admin-students', 'colleges', 'departments', 'admin-tutors', 'imports'].forEach((k) =>
        qc.invalidateQueries({ queryKey: [k] })
      );
    },
    onError: (err) => notify(extractApiError(err, 'Failed to execute academic data reset.'), 'error'),
  });

  if (isLoading) return <LoadingState message="Loading platform overview..." />;
  if (isError) return <ErrorState message={extractApiError(error)} onRetry={refetch} />;
  if (!data) return null;

  const { metrics } = data;

  return (
    <div className="space-y-6">
      <PageHeader
        title="Platform Administration"
        description="Manage colleges, departments, batches, accounts, and student imports. Academic operations are isolated to Tutors."
        actions={
          <Link to="/admin/imports">
            <Button variant="secondary" icon={<FileSpreadsheet className="h-4 w-4" />}>
              Import Students
            </Button>
          </Link>
        }
      />

      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <StatCard
          label="Colleges"
          value={metrics.colleges_total}
          subtext={`${metrics.colleges_active} active`}
          icon={<Building2 className="h-5 w-5" />}
        />
        <StatCard
          label="Departments & Batches"
          value={`${metrics.departments_total} / ${metrics.batches_total}`}
          subtext={`${metrics.batches_active} active batches`}
          icon={<Layers className="h-5 w-5" />}
        />
        <StatCard
          label="Students"
          value={metrics.students_total}
          subtext={`${metrics.students_active} active accounts`}
          icon={<GraduationCap className="h-5 w-5" />}
        />
        <StatCard
          label="Tutors & Admins"
          value={`${metrics.tutors_total} / ${metrics.college_admins_total}`}
          subtext={`${metrics.tutors_active} active tutors`}
          icon={<Users className="h-5 w-5" />}
        />
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <Card>
          <CardHeader className="flex flex-row items-center justify-between">
            <CardTitle>Recent Student Imports</CardTitle>
            <Link to="/admin/imports" className="text-xs font-medium text-[#114b9a] hover:underline">
              View all
            </Link>
          </CardHeader>
          <CardContent className="divide-y divide-slate-100 p-0">
            {data.recent_imports.length === 0 ? (
              <p className="p-6 text-sm text-slate-500 text-center">No import jobs recorded yet.</p>
            ) : (
              data.recent_imports.map((imp) => (
                <div key={imp.id} className="px-5 py-3.5 flex items-center justify-between gap-3">
                  <div className="min-w-0">
                    <p className="text-sm font-medium text-slate-900 truncate">{imp.original_filename}</p>
                    <p className="text-xs text-slate-500">
                      {imp.created_count} of {imp.total_rows} students created
                    </p>
                  </div>
                  <StatusBadge status={imp.status} />
                </div>
              ))
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="flex flex-row items-center justify-between">
            <CardTitle>Recent Audit Activity</CardTitle>
            <Link to="/admin/audit" className="text-xs font-medium text-[#114b9a] hover:underline">
              Full log
            </Link>
          </CardHeader>
          <CardContent className="divide-y divide-slate-100 p-0">
            {data.recent_audit_logs.length === 0 ? (
              <p className="p-6 text-sm text-slate-500 text-center">No audit activity yet.</p>
            ) : (
              data.recent_audit_logs.map((log) => (
                <div key={log.id} className="px-5 py-3 flex items-center justify-between gap-3">
                  <div className="min-w-0">
                    <p className="text-xs font-semibold text-slate-900 truncate">{log.action.replace(/_/g, ' ')}</p>
                    <p className="text-xs text-slate-500 truncate">
                      {log.actor_email || 'System'} · {log.target_type}
                    </p>
                  </div>
                  <span className="text-[11px] text-slate-400 whitespace-nowrap">
                    {new Date(log.created_at).toLocaleString()}
                  </span>
                </div>
              ))
            )}
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader className="flex flex-row items-center justify-between">
          <CardTitle>Batch Lifecycle, Attendance & Assessments</CardTitle>
          <Link to="/admin/batches" className="text-xs font-medium text-[#114b9a] hover:underline">
            Manage Batches
          </Link>
        </CardHeader>
        <CardContent>
          {(() => {
            const m = data.metrics as unknown as Record<string, number>;
            return (
              <div className="grid gap-3 sm:grid-cols-3 lg:grid-cols-6">
                <div className="rounded-xl border border-slate-200 bg-slate-50 p-3">
                  <p className="text-xs text-slate-500">Inactive (Prep)</p>
                  <p className="mt-1 text-lg font-bold text-slate-900">{m.batches_inactive ?? 0}</p>
                </div>
                <div className="rounded-xl border border-amber-200 bg-amber-50 p-3">
                  <p className="text-xs text-amber-800">Awaiting Problems</p>
                  <p className="mt-1 text-lg font-bold text-amber-900">{m.batches_awaiting_problems ?? 0}</p>
                </div>
                <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-3">
                  <p className="text-xs text-emerald-800">Ready to Activate</p>
                  <p className="mt-1 text-lg font-bold text-emerald-900">{m.batches_ready_for_activation ?? 0}</p>
                </div>
                <div className="rounded-xl border border-slate-200 bg-slate-50 p-3">
                  <p className="text-xs text-slate-500">Completed / Ending &le;7d</p>
                  <p className="mt-1 text-lg font-bold text-slate-900">
                    {m.batches_completed ?? 0} / {m.batches_nearing_completion ?? 0}
                  </p>
                </div>
                <div className="rounded-xl border border-slate-200 bg-slate-50 p-3">
                  <p className="text-xs text-slate-500">Overall Attendance</p>
                  <p className="mt-1 text-lg font-bold text-slate-900">
                    {m.overall_attendance_percentage ?? 0}% ({m.attendance_sessions_total ?? 0} sess.)
                  </p>
                </div>
                <div className="rounded-xl border border-slate-200 bg-slate-50 p-3">
                  <p className="text-xs text-slate-500">Total Assessments</p>
                  <p className="mt-1 text-lg font-bold text-slate-900">{m.assessments_total ?? 0}</p>
                </div>
              </div>
            );
          })()}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <Clock className="h-5 w-5 text-indigo-600" />
            Global Attendance Schedule
          </CardTitle>
        </CardHeader>
        <CardContent>
          <AttendanceScheduleSettingsCard />
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <Users className="h-5 w-5 text-indigo-600" />
            Tutor Attendance Verification
          </CardTitle>
        </CardHeader>
        <CardContent>
          <TutorAttendanceReviewSection />
        </CardContent>
      </Card>

      <Card className="border-red-200 bg-red-50/40">
        <CardHeader className="flex flex-row items-center justify-between">
          <div>
            <CardTitle className="flex items-center gap-2 text-red-900">
              <AlertTriangle className="h-5 w-5 text-red-600" />
              Danger Zone — Global Academic Data Reset
            </CardTitle>
            <p className="mt-1 text-xs text-red-800">
              Permanently reset all batches, students, submissions, attendance, assessments, and import jobs while preserving Colleges, Departments, Staff accounts, and Security Audit Logs.
            </p>
          </div>
          <Button
            variant="danger"
            onClick={() => {
              setResetPhrase('');
              setResetModalOpen(true);
            }}
            icon={<RotateCcw className="h-4 w-4" />}
          >
            Reset Academic Data
          </Button>
        </CardHeader>
      </Card>

      <Modal
        open={resetModalOpen}
        onClose={() => setResetModalOpen(false)}
        title="Danger Zone: Reset All Academic Data"
      >
        <div className="space-y-4">
          <div className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-900">
            <p className="font-semibold">This action cannot be undone.</p>
            <p className="mt-1 text-xs text-red-800">
              All batches, student accounts, coding submissions, attendance sessions, assessments, and import jobs will be permanently deleted.
            </p>
          </div>

          {resetPreviewQuery.isLoading ? (
            <p className="text-sm text-slate-600">Loading reset impact preview...</p>
          ) : resetPreviewQuery.isError ? (
            <div className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700">
              {extractApiError(resetPreviewQuery.error, 'Could not load reset preview.')}
            </div>
          ) : resetPreviewQuery.data ? (
            <div className="space-y-3">
              <div className="grid grid-cols-2 gap-2 rounded-lg border border-slate-200 bg-slate-50 p-2.5 text-xs">
                {Object.entries(resetPreviewQuery.data.dependencies).map(([k, v]) => (
                  <div key={k} className="flex items-center justify-between rounded bg-white px-2.5 py-1.5 ring-1 ring-slate-200">
                    <span className="capitalize text-slate-600">{k.replace(/_/g, ' ')}</span>
                    <span className="font-semibold text-red-700">{v}</span>
                  </div>
                ))}
              </div>
              <div className="rounded-lg border border-emerald-200 bg-emerald-50 p-2.5 text-xs text-emerald-900">
                <p className="font-semibold">Preserved:</p>
                <p className="mt-0.5">{resetPreviewQuery.data.preserved.join(' · ')}</p>
              </div>
            </div>
          ) : null}

          <div>
            <label className="mb-1 block text-xs font-medium text-slate-700">
              Type <span className="font-semibold text-slate-900">RESET ALL ACADEMIC DATA</span> to confirm
            </label>
            <Input
              value={resetPhrase}
              onChange={(e) => setResetPhrase(e.target.value)}
              placeholder="RESET ALL ACADEMIC DATA"
            />
          </div>

          <div className="flex justify-end gap-2 pt-2">
            <Button variant="outline" onClick={() => setResetModalOpen(false)} disabled={resetExecuteMutation.isPending}>
              Cancel
            </Button>
            <Button
              variant="danger"
              disabled={
                resetPreviewQuery.isLoading ||
                resetPreviewQuery.isError ||
                resetExecuteMutation.isPending ||
                resetPhrase.trim() !== 'RESET ALL ACADEMIC DATA'
              }
              onClick={() => resetExecuteMutation.mutate()}
              icon={<RotateCcw className="h-4 w-4" />}
            >
              {resetExecuteMutation.isPending ? 'Resetting...' : 'Execute Global Reset'}
            </Button>
          </div>
        </div>
      </Modal>
    </div>
  );
}

function AttendanceScheduleSettingsCard() {
  const { notify } = useToast();
  const qc = useQueryClient();
  const [mOpen, setMOpen] = useState('08:30');
  const [mClose, setMClose] = useState('12:00');
  const [aOpen, setAOpen] = useState('13:00');
  const [aClose, setAClose] = useState('18:00');

  const scheduleQuery = useQuery({
    queryKey: ['attendance-schedule'],
    queryFn: async () =>
      (
        await api.get<{
          morning_open_time: string;
          morning_close_time: string;
          afternoon_open_time: string;
          afternoon_close_time: string;
        }>('/attendance/schedule/')
      ).data,
  });

  useEffect(() => {
    if (scheduleQuery.data) {
      setMOpen(scheduleQuery.data.morning_open_time);
      setMClose(scheduleQuery.data.morning_close_time);
      setAOpen(scheduleQuery.data.afternoon_open_time);
      setAClose(scheduleQuery.data.afternoon_close_time);
    }
  }, [scheduleQuery.data]);

  const saveMutation = useMutation({
    mutationFn: async () =>
      (
        await api.put('/attendance/schedule/', {
          morning_open_time: mOpen,
          morning_close_time: mClose,
          afternoon_open_time: aOpen,
          afternoon_close_time: aClose,
        })
      ).data,
    onSuccess: () => {
      notify('Global attendance schedule updated.', 'success');
      qc.invalidateQueries({ queryKey: ['attendance-schedule'] });
      qc.invalidateQueries({ queryKey: ['tutor-attendance'] });
    },
    onError: (err) => notify(extractApiError(err), 'error'),
  });

  if (scheduleQuery.isLoading) return <LoadingState message="Loading attendance schedule..." />;
  if (scheduleQuery.isError) return <ErrorState message={extractApiError(scheduleQuery.error)} onRetry={scheduleQuery.refetch} />;

  return (
    <div className="space-y-4">
      <p className="text-xs text-slate-500">
        Configure global morning and afternoon attendance windows (in each batch&apos;s configured timezone). Opening time is inclusive; closing time is exclusive.
      </p>
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Input label="Morning opens at" type="time" value={mOpen} onChange={(e) => setMOpen(e.target.value)} />
        <Input label="Morning closes at" type="time" value={mClose} onChange={(e) => setMClose(e.target.value)} />
        <Input label="Afternoon opens at" type="time" value={aOpen} onChange={(e) => setAOpen(e.target.value)} />
        <Input label="Afternoon closes at" type="time" value={aClose} onChange={(e) => setAClose(e.target.value)} />
      </div>
      <div className="flex justify-end">
        <Button size="sm" loading={saveMutation.isPending} onClick={() => saveMutation.mutate()}>
          Save Schedule
        </Button>
      </div>
    </div>
  );
}
