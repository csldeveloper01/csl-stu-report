import { ExternalLink } from 'lucide-react';
import type { StudentProfileDetailsPayload } from '../../types';
import { AccountLifecycleBadge, StatusBadge } from '../ui/Badge';
import { Card, CardContent, CardHeader, CardTitle, StatCard } from '../ui/Card';
import { DataTable } from '../ui/Table';
import { AttendanceCalendarCard } from './AttendanceCalendarCard';
import { BatchTimelineBar } from './BatchLifecycleBadge';

export function StudentDetailsView({ data }: { data: StudentProfileDetailsPayload }) {
  const { student, coding_stats, coding_platform_breakdown, recent_coding_submissions = [], courses, projects } = data;

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <Card>
          <CardHeader className="pb-2">
            <CardTitle className="text-sm">Personal Information</CardTitle>
          </CardHeader>
          <CardContent className="grid grid-cols-2 gap-y-2.5 gap-x-4 text-xs">
            <div>
              <p className="text-slate-500">Full Name</p>
              <p className="font-semibold text-slate-900 mt-0.5">{student.full_name}</p>
            </div>
            <div>
              <p className="text-slate-500">Registration Number</p>
              <p className="font-mono font-semibold text-slate-900 mt-0.5">{student.registration_number}</p>
              {student.registration_number_updated ? (
                <p className="mt-0.5 text-[11px] text-amber-700">
                  Changed once from <span className="font-mono">{student.original_registration_number}</span>
                  {student.registration_number_changed_at
                    ? ` on ${new Date(student.registration_number_changed_at).toLocaleDateString()}`
                    : ''}
                  {student.registration_number_changed_by_name
                    ? ` by ${student.registration_number_changed_by_name}`
                    : ''}
                </p>
              ) : (
                <p className="mt-0.5 text-[11px] text-slate-400">One-time update available</p>
              )}
            </div>
            {student.email && (
              <div>
                <p className="text-slate-500">Email Address</p>
                <p className="font-medium text-slate-800 mt-0.5 break-all">{student.email}</p>
              </div>
            )}
            {student.mobile_number && (
              <div>
                <p className="text-slate-500">Mobile Number</p>
                <p className="font-mono font-medium text-slate-900 mt-0.5">{student.mobile_number}</p>
              </div>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="pb-2">
            <CardTitle className="text-sm">Academic &amp; Account Information</CardTitle>
          </CardHeader>
          <CardContent className="grid grid-cols-2 gap-y-2.5 gap-x-4 text-xs">
            <div>
              <p className="text-slate-500">Assigned Batch</p>
              <p className="font-semibold text-slate-900 mt-0.5">
                {student.batch_name} <span className="font-mono text-slate-500">({student.batch_code})</span>
              </p>
            </div>
            <div>
              <p className="text-slate-500">Department &amp; College</p>
              <p className="font-medium text-slate-800 mt-0.5">
                {student.department_name} · {student.college_name}
              </p>
            </div>
            <div>
              <p className="text-slate-500">Account Status</p>
              <div className="mt-1">
                <AccountLifecycleBadge onboardingStatus={student.onboarding_status} isActive={student.is_active} />
              </div>
            </div>
            <div>
              <p className="text-slate-500">Account Created</p>
              <p className="font-medium text-slate-800 mt-0.5">
                {student.created_at ? new Date(student.created_at).toLocaleDateString() : '—'}
              </p>
            </div>
          </CardContent>
        </Card>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <StatCard
          label="Active Verified (45d)"
          value={coding_stats.active_verified}
          subtext={`Lifetime verified: ${coding_stats.lifetime_verified}`}
        />
        <StatCard label="Pending Verification" value={coding_stats.pending_review} />
        <StatCard label="Decayed (>45d)" value={coding_stats.decayed_verified} />
        <StatCard label="Missed Working Days" value={coding_stats.missed_days} />
      </div>

      {coding_platform_breakdown && (
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          {(['LEETCODE', 'HACKERRANK'] as const).map((platform) => {
            const p = coding_platform_breakdown[platform];
            return (
              <Card key={platform} className="p-4 flex items-center justify-between text-xs">
                <div>
                  <p className="font-semibold text-sm text-slate-900">
                    {platform === 'LEETCODE' ? 'LeetCode Activity' : 'HackerRank Activity'}
                  </p>
                  <p className="text-slate-500 mt-0.5">
                    {p.total} total submitted · {p.rejected} rejected
                  </p>
                </div>
                <div className="flex items-center gap-2 tabular-nums">
                  <StatusBadge status="VERIFIED" label={`${p.verified} Verified`} />
                  <StatusBadge status="PENDING_REVIEW" label={`${p.pending} Pending`} />
                </div>
              </Card>
            );
          })}
        </div>
      )}

      {data.batch_timeline && (
        <Card className="p-4">
          <p className="mb-2 text-xs font-semibold uppercase text-slate-500">Batch Lifecycle &amp; Timeline</p>
          <BatchTimelineBar
            lifecycleStatus={data.batch_timeline.lifecycle_status}
            plannedStart={data.batch_timeline.planned_start_date}
            actualStart={data.batch_timeline.actual_start_date}
            endDate={data.batch_timeline.end_date}
          />
          {typeof coding_stats.total_assigned === 'number' && coding_stats.total_assigned > 0 && (
            <p className="mt-2 text-xs text-slate-600">
              Assigned Problem Pool Progress:{' '}
              <strong className="text-slate-900">
                {coding_stats.completed_assigned ?? 0} / {coding_stats.total_assigned}
              </strong>{' '}
              completed (LC: {coding_stats.completed_leetcode ?? 0}/{coding_stats.assigned_leetcode ?? 0} · HR:{' '}
              {coding_stats.completed_hackerrank ?? 0}/{coding_stats.assigned_hackerrank ?? 0})
            </p>
          )}
        </Card>
      )}

      <AttendanceCalendarCard attendance={data.attendance} />

      {data.assessments && data.assessments.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle>Assessment Results ({data.assessments.length})</CardTitle>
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
                  {data.assessments.map((a) => (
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

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <Card>
          <CardHeader>
            <CardTitle>Assigned Courses &amp; Progress</CardTitle>
          </CardHeader>
          <CardContent className="space-y-3">
            {courses.length === 0 ? (
              <p className="text-sm text-slate-500">No courses assigned to batch.</p>
            ) : (
              courses.map((c) => (
                <div key={c.assignment_id} className="p-3 rounded-xl border border-slate-200 flex items-center justify-between gap-3 text-sm">
                  <div>
                    <p className="font-semibold text-slate-900">{c.title}</p>
                    <p className="text-xs text-slate-500">
                      {c.approved_topics} / {c.total_topics} topics approved ({c.official_completion_percentage}%)
                    </p>
                  </div>
                  <StatusBadge status={c.completion_status || (c.official_completion_percentage === 100 ? 'COMPLETED' : 'IN_PROGRESS')} />
                </div>
              ))
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Assigned Projects</CardTitle>
          </CardHeader>
          <CardContent className="space-y-3">
            {projects.length === 0 ? (
              <p className="text-sm text-slate-500">No individual projects assigned.</p>
            ) : (
              projects.map((p) => {
                const attemptCount = p.attempts ?? p.submissions?.length ?? 0;
                return (
                  <div key={p.id} className="p-3 rounded-xl border border-slate-200 flex items-center justify-between gap-3 text-sm">
                    <div>
                      <p className="font-semibold text-slate-900">{p.project_title}</p>
                      <p className="text-xs text-slate-500">{attemptCount} submission attempt(s)</p>
                    </div>
                    <StatusBadge status={p.status} />
                  </div>
                );
              })
            )}
          </CardContent>
        </Card>
      </div>

      {recent_coding_submissions.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle>Recent Coding Submissions</CardTitle>
          </CardHeader>
          <DataTable
            rowKey={(r) => r.id}
            data={recent_coding_submissions}
            emptyTitle="No coding submissions yet"
            columns={[
              { key: 'date', header: 'Date', render: (r) => <span className="font-mono text-xs">{r.date}</span> },
              {
                key: 'slot',
                header: 'Platform & Problem',
                render: (r) => (
                  <div className="text-xs">
                    <p className="font-medium text-slate-900">
                      {r.platform} #{r.slot_number}
                    </p>
                    {r.problem_title && <p className="text-slate-500">{r.problem_title}</p>}
                  </div>
                ),
              },
              {
                key: 'url',
                header: 'Submission URL',
                render: (r) => (
                  <a
                    href={r.submission_url}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1 text-xs text-[#114b9a] hover:underline max-w-xs truncate"
                  >
                    {r.submission_url} <ExternalLink className="h-3 w-3 shrink-0" />
                  </a>
                ),
              },
              { key: 'status', header: 'Status', render: (r) => <StatusBadge status={r.effective_status || r.status} /> },
            ]}
          />
        </Card>
      )}
    </div>
  );
}
