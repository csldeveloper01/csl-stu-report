import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { AlertTriangle, Award, BookOpen, CheckSquare, Code2, FolderGit2, GraduationCap, Layers } from 'lucide-react';
import { api, extractApiError } from '../../api/client';
import { BatchCourseCompletionTab } from '../../components/tutor/BatchCourseCompletionTab';
import { CodingVerificationSection } from '../../components/tutor/CodingVerificationSection';
import { CourseCompletionRequestsSection } from '../../components/tutor/CourseCompletionRequestsSection';
import { Button } from '../../components/ui/Button';
import { Card, CardContent, CardHeader, CardTitle, StatCard } from '../../components/ui/Card';
import { PageHeader } from '../../components/ui/PageHeader';
import { StatusBadge } from '../../components/ui/Badge';
import { EmptyState, ErrorState, LoadingState } from '../../components/ui/States';
import { BatchLifecycleBadge } from '../../components/shared/BatchLifecycleBadge';

interface ActionNeededItem {
  id: string;
  category: string;
  priority: 'HIGH' | 'MEDIUM' | 'NORMAL';
  title: string;
  description: string;
  batch_id: string | null;
  batch_name: string | null;
  count: number;
  deadline_hint: string | null;
  action_url: string;
}

interface TutorDashboardData {
  assigned_batches: Array<{
    id: string;
    name: string;
    code: string;
    department_name: string;
    college_name: string;
    students_count: number;
  }>;
  action_needed?: ActionNeededItem[];
  metrics: {
    assigned_batches_count: number;
    total_students: number;
    pending_coding_reviews: number;
    pending_project_reviews: number;
    pending_course_approvals: number;
    pending_course_completions?: number;
    coding_verification_rate: number;
    project_approval_rate: number;
  };
  recent_activity: Array<{
    type: string;
    id: string;
    student_name: string;
    registration_number: string;
    batch_name: string;
    summary: string;
    status: string;
    timestamp: string;
  }>;
  students_requiring_attention: Array<{
    student_id: string;
    full_name: string;
    registration_number: string;
    batch_name: string;
    reasons: string[];
  }>;
}

export function TutorDashboardPage() {
  const [activeTab, setActiveTab] = useState<'overview' | 'courses-completion'>('overview');
  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['tutor-dashboard'],
    queryFn: async () => (await api.get<TutorDashboardData>('/tutor/dashboard/')).data,
  });

  if (isLoading) return <LoadingState message="Loading tutor dashboard..." />;
  if (isError) return <ErrorState message={extractApiError(error)} onRetry={refetch} />;
  if (!data) return null;

  const { metrics } = data;

  return (
    <div className="space-y-6">
      <PageHeader
        title="Tutor Dashboard"
        description="Academic overview across your currently assigned batches."
        actions={
          <Link to="/tutor/reviews">
            <Button variant="secondary" icon={<CheckSquare className="h-4 w-4" />}>
              Open Review Queue
            </Button>
          </Link>
        }
      />

      {data.assigned_batches.length === 0 ? (
        <EmptyState
          title="No batches assigned yet"
          description="Ask a platform Superuser to assign one or more batches to your tutor account."
        />
      ) : (
        <>
          <div className="flex flex-wrap gap-2 border-b border-slate-200 pb-3">
            <Button
              size="sm"
              variant={activeTab === 'overview' ? 'primary' : 'outline'}
              onClick={() => setActiveTab('overview')}
            >
              Overview
            </Button>
            <Button
              size="sm"
              variant={activeTab === 'courses-completion' ? 'primary' : 'outline'}
              onClick={() => setActiveTab('courses-completion')}
              icon={<BookOpen className="h-3.5 w-3.5" />}
            >
              Courses Completion
            </Button>
          </div>

          {activeTab === 'courses-completion' ? (
            <BatchCourseCompletionTab />
          ) : (
            <>
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-6 gap-4">
            <StatCard label="Assigned Batches" value={metrics.assigned_batches_count} icon={<Layers className="h-5 w-5" />} />
            <StatCard label="Total Students" value={metrics.total_students} icon={<GraduationCap className="h-5 w-5" />} />
            <StatCard
              label="Pending Coding"
              value={metrics.pending_coding_reviews}
              subtext={`${metrics.coding_verification_rate}% verified`}
              icon={<Code2 className="h-5 w-5" />}
            />
            <StatCard
              label="Pending Projects"
              value={metrics.pending_project_reviews}
              subtext={`${metrics.project_approval_rate}% approved`}
              icon={<FolderGit2 className="h-5 w-5" />}
            />
            <StatCard label="Pending Topics" value={metrics.pending_course_approvals} icon={<BookOpen className="h-5 w-5" />} />
            <StatCard
              label="Course Completions"
              value={metrics.pending_course_completions ?? 0}
              icon={<Award className="h-5 w-5" />}
            />
          </div>

          <Card className="border-amber-200/80">
            <CardHeader className="flex flex-row items-center justify-between">
              <CardTitle className="flex items-center gap-2">
                <AlertTriangle className="h-4 w-4 text-amber-600" />
                Action Needed ({data.action_needed?.length ?? 0})
              </CardTitle>
              <span className="text-xs text-slate-500">Live pending tasks across your assigned batches</span>
            </CardHeader>
            <CardContent className="p-0 divide-y divide-slate-100">
              {!data.action_needed || data.action_needed.length === 0 ? (
                <p className="p-5 text-sm text-emerald-700 font-medium">
                  All caught up — no urgent actions pending right now.
                </p>
              ) : (
                data.action_needed.map((item) => (
                  <div key={item.id} className="px-5 py-3.5 flex flex-wrap items-center justify-between gap-3">
                    <div className="min-w-0 space-y-0.5">
                      <div className="flex flex-wrap items-center gap-2">
                        <StatusBadge
                          status={item.priority === 'HIGH' ? 'REJECTED' : item.priority === 'MEDIUM' ? 'PENDING_REVIEW' : 'ACTIVE'}
                          label={item.priority}
                        />
                        <p className="text-sm font-semibold text-slate-900">{item.title}</p>
                        {item.batch_name && (
                          <span className="text-xs font-medium text-slate-500">· {item.batch_name}</span>
                        )}
                      </div>
                      <p className="text-xs text-slate-600">{item.description}</p>
                      {item.deadline_hint && (
                        <p className="text-[11px] font-medium text-slate-500">{item.deadline_hint}</p>
                      )}
                    </div>
                    <div className="flex items-center gap-2 shrink-0">
                      <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-semibold text-slate-700 tabular-nums">
                        {item.count}
                      </span>
                      <Link to={item.action_url}>
                        <Button size="sm" variant="outline">
                          Open
                        </Button>
                      </Link>
                    </div>
                  </div>
                ))
              )}
            </CardContent>
          </Card>

          <CourseCompletionRequestsSection />

          <CodingVerificationSection />

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
            <Card>
              <CardHeader className="flex flex-row items-center justify-between">
                <CardTitle>Assigned Batches</CardTitle>
                <Link to="/tutor/batches" className="text-xs font-medium text-[#114b9a] hover:underline">
                  Manage Schedules
                </Link>
              </CardHeader>
              <CardContent className="p-0 divide-y divide-slate-100">
                {data.assigned_batches.map((b) => {
                  const batchAny = b as typeof b & {
                    lifecycle_status?: string;
                    end_date?: string | null;
                    problem_pool_ready?: boolean;
                  };
                  return (
                    <div key={b.id} className="px-5 py-3.5 flex items-center justify-between gap-3">
                      <div className="space-y-0.5">
                        <div className="flex items-center gap-2">
                          <p className="text-sm font-semibold text-slate-900">{b.name}</p>
                          <BatchLifecycleBadge status={batchAny.lifecycle_status} />
                        </div>
                        <p className="text-xs text-slate-500">
                          <span className="font-mono">{b.code}</span> · {b.department_name}, {b.college_name}
                          {batchAny.end_date ? ` · Ends ${batchAny.end_date}` : ''}
                        </p>
                      </div>
                      <div className="flex items-center gap-2 text-xs">
                        {batchAny.lifecycle_status === 'INACTIVE' && (
                          <Link
                            to="/tutor/problems"
                            className="font-medium text-amber-700 hover:underline"
                          >
                            {batchAny.problem_pool_ready ? 'Pool Ready' : 'Import Problems'}
                          </Link>
                        )}
                        <span className="font-semibold text-slate-700 tabular-nums">{b.students_count} students</span>
                      </div>
                    </div>
                  );
                })}
              </CardContent>
            </Card>

            <Card>
              <CardHeader>
                <CardTitle className="flex items-center gap-2">
                  <AlertTriangle className="h-4 w-4 text-amber-600" />
                  Students Requiring Attention
                </CardTitle>
              </CardHeader>
              <CardContent className="p-0 divide-y divide-slate-100">
                {data.students_requiring_attention.length === 0 ? (
                  <p className="p-6 text-sm text-slate-500 text-center">All students in assigned batches are on track.</p>
                ) : (
                  data.students_requiring_attention.map((s) => (
                    <Link
                      key={s.student_id}
                      to={`/tutor/students/${s.student_id}`}
                      className="px-5 py-3 flex items-center justify-between gap-3 hover:bg-slate-50 transition"
                    >
                      <div>
                        <p className="text-sm font-semibold text-slate-900">
                          {s.full_name} <span className="text-xs font-mono text-slate-500">({s.registration_number})</span>
                        </p>
                        <p className="text-xs text-amber-700">{s.reasons.join(' · ')}</p>
                      </div>
                      <span className="text-xs text-slate-500">{s.batch_name}</span>
                    </Link>
                  ))
                )}
              </CardContent>
            </Card>
          </div>

          <Card>
            <CardHeader>
              <CardTitle>Recent Academic Activity</CardTitle>
            </CardHeader>
            <CardContent className="p-0 divide-y divide-slate-100">
              {data.recent_activity.length === 0 ? (
                <p className="p-6 text-sm text-slate-500 text-center">No recent student submissions.</p>
              ) : (
                data.recent_activity.map((act) => (
                  <div key={act.id} className="px-5 py-3 flex flex-wrap items-center justify-between gap-3">
                    <div>
                      <p className="text-sm font-medium text-slate-900">
                        {act.student_name} <span className="text-xs font-mono text-slate-500">({act.registration_number})</span>
                      </p>
                      <p className="text-xs text-slate-500">
                        {act.batch_name} · {act.summary}
                      </p>
                    </div>
                    <StatusBadge status={act.status} />
                  </div>
                ))
              )}
            </CardContent>
          </Card>
            </>
          )}
        </>
      )}
    </div>
  );
}
