import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useParams } from 'react-router-dom';
import { ArrowLeft, CheckCircle2 } from 'lucide-react';
import { api, extractApiError } from '../../api/client';
import { useToast } from '../../context/ToastContext';
import { Button } from '../../components/ui/Button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '../../components/ui/Card';
import { Textarea } from '../../components/ui/Input';
import { Modal } from '../../components/ui/Modal';
import { PageHeader } from '../../components/ui/PageHeader';
import { StatusBadge } from '../../components/ui/Badge';
import { EmptyState, ErrorState, LoadingState } from '../../components/ui/States';

interface StudentCourseItem {
  assignment_id: string;
  course_id: string;
  title: string;
  description: string;
  learning_objectives: string;
  created_by_name: string;
  total_topics: number;
  approved_topics: number;
  pending_approvals: number;
  changes_requested: number;
  not_started_topics?: number;
  official_completion_percentage: number;
  completion_status: string;
  completion_request_id?: string | null;
  completion_submitted_at?: string | null;
  completion_approved_at?: string | null;
  completion_approved_by_name?: string | null;
  completion_feedback?: string;
}

export function StudentCoursesPage() {
  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['student-courses'],
    queryFn: async () => (await api.get<StudentCourseItem[]>('/student/courses/')).data,
  });

  if (isLoading) return <LoadingState message="Loading your assigned courses..." />;
  if (isError) return <ErrorState message={extractApiError(error)} onRetry={refetch} />;

  const courses = data || [];

  return (
    <div className="space-y-6">
      <PageHeader
        title="My Courses"
        description="Official course completion reflects only topics approved by your batch tutors and final course sign-off."
      />
      {courses.length === 0 ? (
        <EmptyState title="No courses assigned yet" description="Courses assigned to your batch will appear here." />
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {courses.map((c) => (
            <Card key={c.assignment_id} className="flex flex-col justify-between">
              <CardHeader className="flex flex-row items-start justify-between gap-2">
                <div>
                  <CardTitle>{c.title}</CardTitle>
                  <CardDescription>Created by {c.created_by_name}</CardDescription>
                </div>
                <StatusBadge status={c.completion_status || 'IN_PROGRESS'} />
              </CardHeader>
              <CardContent className="space-y-4">
                <p className="text-sm text-slate-600 line-clamp-2">{c.description}</p>
                <div className="space-y-1.5">
                  <div className="flex justify-between text-xs font-medium">
                    <span className="text-slate-600">
                      {c.approved_topics} / {c.total_topics} topics approved
                    </span>
                    <span className="text-slate-900 font-bold tabular-nums">{c.official_completion_percentage}%</span>
                  </div>
                  <div className="h-2 rounded-full bg-slate-100 overflow-hidden">
                    <div className="h-full bg-slate-900 rounded-full" style={{ width: `${c.official_completion_percentage}%` }} />
                  </div>
                  <p className="text-[11px] text-slate-500">
                    Pending approval: {c.pending_approvals} · Changes requested: {c.changes_requested}
                  </p>
                </div>
                <Link to={`/student/courses/${c.assignment_id}`}>
                  <Button variant="outline" className="w-full">Open Curriculum</Button>
                </Link>
              </CardContent>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}

interface CourseDetailResponse {
  assignment_id: string;
  title: string;
  description: string;
  learning_objectives: string;
  created_by_name: string;
  stats: {
    total_topics: number;
    approved_topics: number;
    pending_approvals: number;
    changes_requested: number;
    not_started_topics: number;
    official_completion_percentage: number;
  };
  completion_request: {
    id: string | null;
    status: string;
    student_notes: string;
    submitted_at: string | null;
    reviewed_at: string | null;
    reviewed_by_name: string | null;
    approved_at: string | null;
    approved_by_name: string | null;
    tutor_feedback: string;
    history: Array<{
      id: string;
      event_type: string;
      actor_name: string;
      actor_role: string;
      notes: string;
      created_at: string;
    }>;
  };
  topics: Array<{
    id: string;
    title: string;
    description: string;
    learning_content: string;
    subtopics: Array<{ id: string; title: string; content: string }>;
    batch_completion?: {
      status: string;
      submitted_students_count: number;
      total_students_count: number;
      completion_percentage: number;
      approved_by_name: string | null;
      approved_at: string | null;
    };
    progress: {
      status: string;
      student_notes: string;
      tutor_feedback: string;
      reviewed_by_name: string | null;
    };
  }>;
}

export function StudentCourseDetailPage() {
  const { assignmentId } = useParams();
  const { notify } = useToast();
  const qc = useQueryClient();
  const [topicModal, setTopicModal] = useState<{ id: string; title: string } | null>(null);
  const [notes, setNotes] = useState('');
  const [courseModalOpen, setCourseModalOpen] = useState(false);
  const [courseNotes, setCourseNotes] = useState('');

  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['student-course-detail', assignmentId],
    queryFn: async () => (await api.get<CourseDetailResponse>(`/student/courses/${assignmentId}/`)).data,
  });

  const completeMutation = useMutation({
    mutationFn: async () => {
      if (!topicModal) return;
      return (await api.post(`/student/courses/${assignmentId}/topics/${topicModal.id}/complete/`, { student_notes: notes })).data;
    },
    onSuccess: () => {
      notify('Topic completion requested. Awaiting tutor approval.', 'success');
      setTopicModal(null);
      setNotes('');
      qc.invalidateQueries({ queryKey: ['student-course-detail', assignmentId] });
      qc.invalidateQueries({ queryKey: ['student-courses'] });
      qc.invalidateQueries({ queryKey: ['student-dashboard'] });
    },
    onError: (err) => notify(extractApiError(err), 'error'),
  });

  const courseCompletionMutation = useMutation({
    mutationFn: async () => {
      return (await api.post(`/student/courses/${assignmentId}/request-completion/`, { student_notes: courseNotes })).data;
    },
    onSuccess: () => {
      notify('Course completion request submitted for tutor approval.', 'success');
      setCourseModalOpen(false);
      setCourseNotes('');
      qc.invalidateQueries({ queryKey: ['student-course-detail', assignmentId] });
      qc.invalidateQueries({ queryKey: ['student-courses'] });
      qc.invalidateQueries({ queryKey: ['student-dashboard'] });
    },
    onError: (err) => notify(extractApiError(err), 'error'),
  });

  if (isLoading) return <LoadingState message="Loading course curriculum..." />;
  if (isError) return <ErrorState message={extractApiError(error)} onRetry={refetch} />;
  if (!data) return null;

  const comp = data.completion_request || {
    id: null,
    status: 'IN_PROGRESS',
    student_notes: '',
    submitted_at: null,
    reviewed_at: null,
    reviewed_by_name: null,
    approved_at: null,
    approved_by_name: null,
    tutor_feedback: '',
    history: [],
  };
  const allTopicsDoneOrPending =
    data.stats.total_topics > 0 &&
    data.stats.not_started_topics === 0 &&
    data.stats.changes_requested === 0;
  const canSubmitCourseCompletion =
    allTopicsDoneOrPending && (comp.status === 'IN_PROGRESS' || comp.status === 'CHANGES_REQUESTED');

  return (
    <div className="space-y-6">
      <div>
        <Link to="/student/courses" className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-600 hover:text-slate-900 mb-3">
          <ArrowLeft className="h-3.5 w-3.5" /> Back to My Courses
        </Link>
        <PageHeader
          title={data.title}
          description={data.description}
          actions={
            <div className="flex flex-wrap items-center gap-2">
              <StatusBadge status={comp.status} />
              <div className="px-4 py-2 rounded-xl bg-white border border-slate-200 text-xs font-semibold text-slate-900 tabular-nums">
                Official Completion: {data.stats.official_completion_percentage}% ({data.stats.approved_topics}/{data.stats.total_topics})
              </div>
            </div>
          }
        />
      </div>

      {data.learning_objectives && (
        <Card className="p-4 bg-slate-50/70">
          <p className="text-xs font-semibold uppercase text-slate-500">Learning Objectives</p>
          <p className="text-sm text-slate-700 mt-1 whitespace-pre-wrap">{data.learning_objectives}</p>
        </Card>
      )}

      <Card>
        <CardHeader className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <CardTitle className="text-base">Course Completion Verification</CardTitle>
            <CardDescription>
              Courses require explicit tutor approval after all required topics are completed.
            </CardDescription>
          </div>
          {canSubmitCourseCompletion && (
            <Button onClick={() => setCourseModalOpen(true)} icon={<CheckCircle2 className="h-4 w-4" />}>
              {comp.status === 'CHANGES_REQUESTED' ? 'Resubmit Course Completion' : 'Submit Course Completion Request'}
            </Button>
          )}
        </CardHeader>
        <CardContent className="space-y-3 text-sm">
          {comp.status === 'COMPLETED' ? (
            <div className="p-3 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-900 text-xs">
              Approved by <strong>{comp.approved_by_name || 'Tutor'}</strong>
              {comp.approved_at ? ` on ${new Date(comp.approved_at).toLocaleString()}` : ''}.
              {comp.tutor_feedback ? ` Notes: ${comp.tutor_feedback}` : ''}
            </div>
          ) : comp.status === 'PENDING_TUTOR_APPROVAL' ? (
            <div className="p-3 rounded-xl bg-amber-50 border border-amber-200 text-amber-900 text-xs">
              Course completion request submitted
              {comp.submitted_at ? ` on ${new Date(comp.submitted_at).toLocaleString()}` : ''}. Awaiting tutor approval.
            </div>
          ) : comp.status === 'CHANGES_REQUESTED' ? (
            <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-rose-900 text-xs">
              <strong>Returned by {comp.reviewed_by_name || 'Tutor'}:</strong> {comp.tutor_feedback || 'Please review topic requirements and resubmit.'}
            </div>
          ) : !allTopicsDoneOrPending ? (
            <p className="text-xs text-slate-500">
              Submit all required course topics ({data.stats.total_topics - data.stats.not_started_topics - data.stats.changes_requested}/{data.stats.total_topics} submitted/approved) to unlock final course completion request.
            </p>
          ) : (
            <p className="text-xs text-slate-600">
              All required topics are completed or submitted. You can now submit this course for final tutor approval.
            </p>
          )}
        </CardContent>
      </Card>

      <div className="space-y-4">
        {data.topics.map((t, idx) => {
          const isBatchCompleted = t.batch_completion?.status === 'COMPLETED';
          const canRequest =
            !isBatchCompleted && (t.progress.status === 'NOT_STARTED' || t.progress.status === 'CHANGES_REQUESTED');
          return (
            <Card key={t.id}>
              <CardHeader className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <CardTitle>
                    {idx + 1}. {t.title}
                  </CardTitle>
                  {t.description && <CardDescription>{t.description}</CardDescription>}
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  {isBatchCompleted ? (
                    <StatusBadge status="COMPLETED" label="Completed (Batch Approved)" />
                  ) : (
                    <StatusBadge status={t.progress.status} />
                  )}
                  {canRequest && (
                    <Button size="sm" onClick={() => setTopicModal({ id: t.id, title: t.title })} icon={<CheckCircle2 className="h-3.5 w-3.5" />}>
                      {t.progress.status === 'CHANGES_REQUESTED' ? 'Resubmit Completion' : 'Mark Completed'}
                    </Button>
                  )}
                </div>
              </CardHeader>
              <CardContent className="space-y-3">
                {isBatchCompleted && t.batch_completion?.approved_by_name && (
                  <div className="p-2.5 rounded-xl bg-emerald-50 border border-emerald-200 text-xs text-emerald-900">
                    Marked complete for batch by <strong>{t.batch_completion.approved_by_name}</strong>
                    {t.batch_completion.approved_at ? ` on ${new Date(t.batch_completion.approved_at).toLocaleString()}` : ''}.
                    {' '}Your individual status: <span className="font-semibold">{t.progress.status.replace(/_/g, ' ')}</span>
                  </div>
                )}
                {t.learning_content && (
                  <div className="text-sm text-slate-700 whitespace-pre-wrap">{t.learning_content}</div>
                )}
                {t.subtopics.length > 0 && (
                  <div className="space-y-2 pt-2 border-t border-slate-100">
                    <p className="text-xs font-semibold uppercase text-slate-500">Subtopics</p>
                    <div className="space-y-2">
                      {t.subtopics.map((sub, sIdx) => (
                        <div key={sub.id} className="p-3 rounded-xl bg-slate-50 border border-slate-200">
                          <p className="text-xs font-semibold text-slate-900">
                            {idx + 1}.{sIdx + 1} {sub.title}
                          </p>
                          {sub.content && <p className="text-xs text-slate-600 mt-1 whitespace-pre-wrap">{sub.content}</p>}
                        </div>
                      ))}
                    </div>
                  </div>
                )}
                {t.progress.tutor_feedback && (
                  <div className="p-3 rounded-xl bg-amber-50/70 border border-amber-200 text-xs text-amber-950">
                    <strong>Tutor Feedback ({t.progress.reviewed_by_name}):</strong> {t.progress.tutor_feedback}
                  </div>
                )}
              </CardContent>
            </Card>
          );
        })}
      </div>

      <Modal
        open={Boolean(topicModal)}
        onClose={() => setTopicModal(null)}
        title={`Request Completion — ${topicModal?.title || ''}`}
        description="Your tutor must approve this topic before it counts toward official course completion."
      >
        <form
          onSubmit={(e) => {
            e.preventDefault();
            completeMutation.mutate();
          }}
          className="space-y-4"
        >
          <Textarea
            label="Completion Notes (optional)"
            rows={3}
            placeholder="Summarize key takeaways or exercises completed..."
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
          />
          <div className="flex justify-end gap-2">
            <Button variant="outline" type="button" onClick={() => setTopicModal(null)}>Cancel</Button>
            <Button type="submit" loading={completeMutation.isPending}>Submit for Tutor Approval</Button>
          </div>
        </form>
      </Modal>

      <Modal
        open={courseModalOpen}
        onClose={() => setCourseModalOpen(false)}
        title={`Submit Course Completion — ${data.title}`}
        description="Your batch tutor will verify all topics and approve official course completion."
      >
        <form
          onSubmit={(e) => {
            e.preventDefault();
            courseCompletionMutation.mutate();
          }}
          className="space-y-4"
        >
          <Textarea
            label="Completion Summary (optional)"
            rows={3}
            placeholder="Share a summary of your overall course completion..."
            value={courseNotes}
            onChange={(e) => setCourseNotes(e.target.value)}
          />
          <div className="flex justify-end gap-2">
            <Button variant="outline" type="button" onClick={() => setCourseModalOpen(false)}>Cancel</Button>
            <Button type="submit" loading={courseCompletionMutation.isPending}>Submit Course Request</Button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
