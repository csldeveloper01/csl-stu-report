import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { BookOpen, Code2, FolderGit2, ShieldCheck } from 'lucide-react';
import { api, extractApiError } from '../../api/client';
import { Button } from '../../components/ui/Button';
import { Card, CardContent, CardHeader, CardTitle, StatCard } from '../../components/ui/Card';
import { PageHeader } from '../../components/ui/PageHeader';
import { StatusBadge } from '../../components/ui/Badge';
import { AttendanceCalendarCard } from '../../components/shared/AttendanceCalendarCard';
import { BatchTimelineBar } from '../../components/shared/BatchLifecycleBadge';
import { ErrorState, LoadingState } from '../../components/ui/States';

interface StudentDashboardResponse {
  student: {
    full_name: string;
    organisational_context: {
      registration_number: string;
      batch_name: string;
      batch_code: string;
      department_name: string;
      college_name: string;
    };
  };
  today_coding: {
    date: string;
    is_working_day: boolean;
    leetcode: { required: number; submitted: number; verified: number; remaining: number };
    hackerrank: { required: number; submitted: number; verified: number; remaining: number };
    totals: { required: number; submitted: number; verified: number; remaining: number };
  };
  coding_stats: {
    lifetime_verified: number;
    active_verified: number;
    decayed_verified: number;
    pending_review: number;
    changes_requested: number;
    missed_slots: number;
    missed_days: number;
    decay_window_days: number;
  };
  course_summary: {
    assigned_courses: number;
    total_topics: number;
    approved_topics: number;
    pending_approvals: number;
    changes_requested: number;
    overall_completion_percentage: number;
    courses: Array<{
      assignment_id: string;
      title: string;
      approved_topics: number;
      total_topics: number;
      official_completion_percentage: number;
    }>;
  };
  project_summary: {
    total: number;
    assigned: number;
    pending_review: number;
    changes_requested: number;
    approved: number;
  };
  recent_coding_submissions: Array<{
    id: string;
    date: string;
    platform: string;
    slot_number: number;
    status: string;
    tutor_feedback: string;
    submitted_at: string;
  }>;
}

export function StudentDashboardPage() {
  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['student-dashboard'],
    queryFn: async () => (await api.get<StudentDashboardResponse>('/student/dashboard/')).data,
  });

  if (isLoading) return <LoadingState message="Loading your academic dashboard..." />;
  if (isError) return <ErrorState message={extractApiError(error)} onRetry={refetch} />;
  if (!data) return null;

  const ctx = data.student.organisational_context;

  return (
    <div className="space-y-6">
      <PageHeader
        title={`Welcome, ${data.student.full_name}`}
        description={`${ctx.registration_number} · ${ctx.batch_name} (${ctx.batch_code}) · ${ctx.department_name}, ${ctx.college_name}`}
        actions={
          <Link to="/student/coding">
            <Button variant="secondary" icon={<Code2 className="h-4 w-4" />}>
              Today&apos;s 6 Coding Slots
            </Button>
          </Link>
        }
      />

      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <StatCard
          label="Today's Coding"
          value={data.today_coding.is_working_day ? `${data.today_coding.totals.verified} / ${data.today_coding.totals.required}` : 'Non-Working'}
          subtext={
            data.today_coding.is_working_day
              ? `${data.today_coding.totals.submitted} submitted · ${data.today_coding.totals.remaining} remaining`
              : 'No daily obligation today'
          }
          icon={<Code2 className="h-5 w-5" />}
        />
        <StatCard
          label="Active Verified (45d)"
          value={data.coding_stats.active_verified}
          subtext={`Lifetime: ${data.coding_stats.lifetime_verified} · Decayed: ${data.coding_stats.decayed_verified}`}
          icon={<ShieldCheck className="h-5 w-5" />}
        />
        <StatCard
          label="Course Completion"
          value={`${data.course_summary.overall_completion_percentage}%`}
          subtext={`${data.course_summary.approved_topics}/${data.course_summary.total_topics} topics approved`}
          icon={<BookOpen className="h-5 w-5" />}
        />
        <StatCard
          label="Projects Approved"
          value={`${data.project_summary.approved} / ${data.project_summary.total}`}
          subtext={`${data.project_summary.pending_review} in review · ${data.project_summary.changes_requested} need changes`}
          icon={<FolderGit2 className="h-5 w-5" />}
        />
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <Card>
          <CardHeader className="flex flex-row items-center justify-between">
            <CardTitle>Today&apos;s Platform Breakdown ({data.today_coding.date})</CardTitle>
            <Link to="/student/coding" className="text-xs font-medium text-[#114b9a] hover:underline">
              Open Tracker
            </Link>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="grid grid-cols-2 gap-4">
              <div className="p-4 rounded-xl bg-slate-50 border border-slate-200">
                <p className="text-xs font-semibold uppercase text-slate-500">LeetCode</p>
                <p className="mt-1 text-xl font-bold text-slate-900 tabular-nums">
                  {data.today_coding.leetcode.verified} / {data.today_coding.leetcode.required} verified
                </p>
                <p className="text-xs text-slate-600 mt-1">
                  {data.today_coding.leetcode.submitted} submitted · {data.today_coding.leetcode.remaining} remaining
                </p>
              </div>
              <div className="p-4 rounded-xl bg-slate-50 border border-slate-200">
                <p className="text-xs font-semibold uppercase text-slate-500">HackerRank</p>
                <p className="mt-1 text-xl font-bold text-slate-900 tabular-nums">
                  {data.today_coding.hackerrank.verified} / {data.today_coding.hackerrank.required} verified
                </p>
                <p className="text-xs text-slate-600 mt-1">
                  {data.today_coding.hackerrank.submitted} submitted · {data.today_coding.hackerrank.remaining} remaining
                </p>
              </div>
            </div>
            <div className="text-xs text-slate-500 flex flex-wrap gap-4 pt-1">
              <span>Pending verification: <strong className="text-slate-900">{data.coding_stats.pending_review}</strong></span>
              <span>Changes requested: <strong className="text-slate-900">{data.coding_stats.changes_requested}</strong></span>
              <span>Missed working days: <strong className="text-slate-900">{data.coding_stats.missed_days}</strong></span>
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="flex flex-row items-center justify-between">
            <CardTitle>Assigned Courses</CardTitle>
            <Link to="/student/courses" className="text-xs font-medium text-[#114b9a] hover:underline">
              View All
            </Link>
          </CardHeader>
          <CardContent className="space-y-3">
            {data.course_summary.courses.length === 0 ? (
              <p className="text-sm text-slate-500">No courses assigned to your batch yet.</p>
            ) : (
              data.course_summary.courses.map((c) => (
                <div key={c.assignment_id} className="p-3.5 rounded-xl border border-slate-200 space-y-2">
                  <div className="flex items-center justify-between">
                    <Link to={`/student/courses/${c.assignment_id}`} className="text-sm font-semibold text-slate-900 hover:underline">
                      {c.title}
                    </Link>
                    <span className="text-xs font-bold text-slate-800 tabular-nums">{c.official_completion_percentage}%</span>
                  </div>
                  <div className="h-2 rounded-full bg-slate-100 overflow-hidden">
                    <div className="h-full bg-slate-900 rounded-full" style={{ width: `${c.official_completion_percentage}%` }} />
                  </div>
                  <p className="text-xs text-slate-500">
                    {c.approved_topics} of {c.total_topics} topics tutor-approved
                  </p>
                </div>
              ))
            )}
          </CardContent>
        </Card>
      </div>

      {(() => {
        const extra = data as unknown as {
          batch_timeline?: {
            lifecycle_status: string;
            planned_start_date: string | null;
            actual_start_date: string | null;
            end_date: string | null;
          } | null;
          coding_stats: {
            total_assigned?: number;
            completed_assigned?: number;
            assigned_leetcode?: number;
            completed_leetcode?: number;
            assigned_hackerrank?: number;
            completed_hackerrank?: number;
          };
          attendance?: import('../../types').AttendanceSummary;
          assessments?: Array<{
            assessment_id: string;
            title: string;
            assessment_date: string;
            maximum_marks: string | number;
            marks_obtained: string | number;
            percentage: number;
          }>;
        };
        return (
          <>
            {extra.batch_timeline && (
              <Card className="p-4">
                <p className="mb-2 text-xs font-semibold uppercase text-slate-500">Batch Lifecycle &amp; Timeline</p>
                <BatchTimelineBar
                  lifecycleStatus={extra.batch_timeline.lifecycle_status}
                  plannedStart={extra.batch_timeline.planned_start_date}
                  actualStart={extra.batch_timeline.actual_start_date}
                  endDate={extra.batch_timeline.end_date}
                />
                {typeof extra.coding_stats.total_assigned === 'number' && extra.coding_stats.total_assigned > 0 && (
                  <p className="mt-2 text-xs text-slate-600">
                    Coding Pool Progress:{' '}
                    <strong className="text-slate-900">
                      {extra.coding_stats.completed_assigned ?? 0} / {extra.coding_stats.total_assigned}
                    </strong>{' '}
                    completed (LC: {extra.coding_stats.completed_leetcode ?? 0}/
                    {extra.coding_stats.assigned_leetcode ?? 0} · HR:{' '}
                    {extra.coding_stats.completed_hackerrank ?? 0}/
                    {extra.coding_stats.assigned_hackerrank ?? 0})
                  </p>
                )}
              </Card>
            )}

            <AttendanceCalendarCard attendance={extra.attendance} />

            {extra.assessments && extra.assessments.length > 0 && (
              <Card>
                <CardHeader>
                  <CardTitle>Assessment Results ({extra.assessments.length})</CardTitle>
                </CardHeader>
                <CardContent className="p-0">
                  <div className="overflow-auto">
                    <table className="w-full text-left text-xs">
                      <thead className="border-b border-slate-100 bg-slate-50 text-slate-600">
                        <tr>
                          <th className="px-4 py-2.5">Assessment</th>
                          <th className="px-4 py-2.5">Date</th>
                          <th className="px-4 py-2.5">Marks</th>
                          <th className="px-4 py-2.5">%</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {extra.assessments.map((a) => (
                          <tr key={a.assessment_id}>
                            <td className="px-4 py-2 font-medium text-slate-900">{a.title}</td>
                            <td className="px-4 py-2 font-mono">{a.assessment_date}</td>
                            <td className="px-4 py-2 tabular-nums">
                              {a.marks_obtained} / {a.maximum_marks}
                            </td>
                            <td className="px-4 py-2 tabular-nums">{a.percentage}%</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </CardContent>
              </Card>
            )}
          </>
        );
      })()}

      <Card>
        <CardHeader>
          <CardTitle>Recent Coding Activity</CardTitle>
        </CardHeader>
        <CardContent className="p-0 divide-y divide-slate-100">
          {data.recent_coding_submissions.length === 0 ? (
            <p className="p-6 text-sm text-slate-500 text-center">No coding submissions recorded yet.</p>
          ) : (
            data.recent_coding_submissions.map((item) => (
              <div key={item.id} className="px-5 py-3.5 flex flex-wrap items-center justify-between gap-3">
                <div>
                  <p className="text-sm font-medium text-slate-900">
                    {item.platform} · Slot #{item.slot_number} <span className="text-xs text-slate-500">({item.date})</span>
                  </p>
                  {item.tutor_feedback && <p className="text-xs text-slate-600 mt-0.5">Feedback: {item.tutor_feedback}</p>}
                </div>
                <StatusBadge status={item.status} />
              </div>
            ))
          )}
        </CardContent>
      </Card>
    </div>
  );
}
