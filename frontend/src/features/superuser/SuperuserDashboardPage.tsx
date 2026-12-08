import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { Building2, FileSpreadsheet, GraduationCap, Layers, Users } from 'lucide-react';
import { api, extractApiError } from '../../api/client';
import { Card, CardContent, CardHeader, CardTitle, StatCard } from '../../components/ui/Card';
import { PageHeader } from '../../components/ui/PageHeader';
import { ErrorState, LoadingState } from '../../components/ui/States';
import { StatusBadge } from '../../components/ui/Badge';
import { Button } from '../../components/ui/Button';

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

export function SuperuserDashboardPage() {
  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['admin-overview'],
    queryFn: async () => (await api.get<OverviewResponse>('/admin/overview/')).data,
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
    </div>
  );
}
