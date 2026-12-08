import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { AlertTriangle, BookOpen, Building2, Code2, FolderGit2, GraduationCap } from 'lucide-react';
import { api, extractApiError } from '../../api/client';
import { Card, CardContent, CardHeader, CardTitle, StatCard } from '../../components/ui/Card';
import { PageHeader } from '../../components/ui/PageHeader';
import { ErrorState, LoadingState } from '../../components/ui/States';

interface CollegeOverviewData {
  college: { id: string; name: string; code: string };
  metrics: {
    total_students: number;
    active_students: number;
    total_departments: number;
    total_batches: number;
  };
  coding_progress: {
    total: number;
    verified: number;
    active_verified: number;
    decayed: number;
    pending: number;
    verification_rate: number;
  };
  course_progress: {
    assigned_course_batches: number;
    approved_topics: number;
    expected_topic_completions: number;
    pending_approvals: number;
    completion_rate: number;
  };
  project_progress: {
    total: number;
    approved: number;
    pending: number;
    changes_requested: number;
    approval_rate: number;
  };
  students_requiring_attention: Array<{
    student_id: string;
    full_name: string;
    registration_number: string;
    department_name: string;
    batch_name: string;
    reasons: string[];
  }>;
}

export function CollegeAdminOverviewPage() {
  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['college-admin-overview'],
    queryFn: async () => (await api.get<CollegeOverviewData>('/college-admin/overview/')).data,
  });

  if (isLoading) return <LoadingState message="Loading college overview..." />;
  if (isError) return <ErrorState message={extractApiError(error)} onRetry={refetch} />;
  if (!data) return null;

  return (
    <div className="space-y-6">
      <PageHeader
        title={`${data.college.name} (${data.college.code})`}
        description="Read-only academic monitoring and analytics scoped strictly to your college."
      />

      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-4">
        <StatCard
          label="Students"
          value={data.metrics.total_students}
          subtext={`${data.metrics.active_students} active`}
          icon={<GraduationCap className="h-5 w-5" />}
        />
        <StatCard
          label="Depts & Batches"
          value={`${data.metrics.total_departments} / ${data.metrics.total_batches}`}
          icon={<Building2 className="h-5 w-5" />}
        />
        <StatCard
          label="Coding Verification"
          value={`${data.coding_progress.verification_rate}%`}
          subtext={`${data.coding_progress.verified} verified (${data.coding_progress.active_verified} active)`}
          icon={<Code2 className="h-5 w-5" />}
        />
        <StatCard
          label="Course Completion"
          value={`${data.course_progress.completion_rate}%`}
          subtext={`${data.course_progress.approved_topics} approved topics`}
          icon={<BookOpen className="h-5 w-5" />}
        />
        <StatCard
          label="Project Approval"
          value={`${data.project_progress.approval_rate}%`}
          subtext={`${data.project_progress.approved}/${data.project_progress.total} approved`}
          icon={<FolderGit2 className="h-5 w-5" />}
        />
      </div>

      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <AlertTriangle className="h-4 w-4 text-amber-600" />
            Students Requiring Attention
          </CardTitle>
        </CardHeader>
        <CardContent className="p-0 divide-y divide-slate-100">
          {data.students_requiring_attention.length === 0 ? (
            <p className="p-6 text-sm text-slate-500 text-center">No flagged students in your college.</p>
          ) : (
            data.students_requiring_attention.map((s) => (
              <Link
                key={s.student_id}
                to={`/college-admin/students/${s.student_id}`}
                className="px-5 py-3 flex items-center justify-between gap-3 hover:bg-slate-50 transition"
              >
                <div>
                  <p className="text-sm font-semibold text-slate-900">
                    {s.full_name} <span className="font-mono text-xs text-slate-500">({s.registration_number})</span>
                  </p>
                  <p className="text-xs text-amber-700">{s.reasons.join(' · ')}</p>
                </div>
                <span className="text-xs text-slate-500">
                  {s.department_name} · {s.batch_name}
                </span>
              </Link>
            ))
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader className="flex flex-row items-center justify-between">
          <CardTitle>Attendance &amp; Assessments Summary</CardTitle>
          <Link to="/college-admin/assessments" className="text-xs font-medium text-[#114b9a] hover:underline">
            View Assessments
          </Link>
        </CardHeader>
        <CardContent>
          {(() => {
            const extra = data as unknown as {
              attendance_summary?: {
                overall_percentage: number;
                sessions_recorded: number;
              };
              assessments_summary?: {
                total_assessments: number;
              };
            };
            return (
              <div className="grid gap-3 sm:grid-cols-3">
                <div className="rounded-xl border border-slate-200 bg-slate-50 p-3">
                  <p className="text-xs text-slate-500">College Attendance Rate</p>
                  <p className="mt-1 text-lg font-bold text-slate-900">
                    {extra.attendance_summary?.overall_percentage ?? 0}%
                  </p>
                </div>
                <div className="rounded-xl border border-slate-200 bg-slate-50 p-3">
                  <p className="text-xs text-slate-500">Attendance Sessions Recorded</p>
                  <p className="mt-1 text-lg font-bold text-slate-900">
                    {extra.attendance_summary?.sessions_recorded ?? 0}
                  </p>
                </div>
                <div className="rounded-xl border border-slate-200 bg-slate-50 p-3">
                  <p className="text-xs text-slate-500">Assessments Conducted</p>
                  <p className="mt-1 text-lg font-bold text-slate-900">
                    {extra.assessments_summary?.total_assessments ?? 0}
                  </p>
                </div>
              </div>
            );
          })()}
        </CardContent>
      </Card>
    </div>
  );
}
