import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ArrowLeft, BookOpen, CheckCircle2, ChevronDown, ChevronUp, Users } from 'lucide-react';
import { api, extractApiError } from '../../api/client';
import { useToast } from '../../context/ToastContext';
import { StatusBadge } from '../ui/Badge';
import { Button } from '../ui/Button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '../ui/Card';
import { Textarea } from '../ui/Input';
import { Modal } from '../ui/Modal';
import { EmptyState, ErrorState, LoadingState } from '../ui/States';

interface BatchCourseSummary {
  assignment_id: string;
  batch_id: string;
  batch_name: string;
  batch_code: string;
  department_name: string;
  college_name: string;
  course_id: string;
  course_title: string;
  course_description: string;
  total_students: number;
  total_topics: number;
  topics_completed_count: number;
  topics_eligible_count: number;
  topics_awaiting_count: number;
  overall_course_progress: number;
  is_course_completed: boolean;
  threshold_percentage: number;
}

interface StudentTopicEntry {
  student_id: string;
  full_name: string;
  registration_number: string;
  email: string;
  status: string;
  submitted_at: string | null;
  student_notes: string;
}

interface BatchTopicDetail {
  topic_id: string;
  title: string;
  description: string;
  learning_content: string;
  order_index: number;
  subtopics: Array<{ id: string; title: string; content: string; order_index: number }>;
  batch_completion: {
    id: string;
    status: 'AWAITING_THRESHOLD' | 'ELIGIBLE_FOR_APPROVAL' | 'COMPLETED';
    submitted_students_count: number;
    total_students_count: number;
    completion_percentage: number;
    can_approve: boolean;
    approved_by: string | null;
    approved_by_name: string | null;
    approved_at: string | null;
    notes: string;
    history: Array<{
      id: string;
      event_type: string;
      actor_name: string | null;
      submitted_students_count: number;
      total_students_count: number;
      completion_percentage: number;
      notes: string;
      created_at: string;
    }>;
  };
  submitted_students: StudentTopicEntry[];
  pending_students: StudentTopicEntry[];
}

interface BatchCourseDetail extends BatchCourseSummary {
  topics: BatchTopicDetail[];
}

export function BatchCourseCompletionTab() {
  const { notify } = useToast();
  const qc = useQueryClient();

  const [selectedAssignmentId, setSelectedAssignmentId] = useState<string | null>(null);
  const [expandedTopics, setExpandedTopics] = useState<Record<string, boolean>>({});
  const [approveTarget, setApproveTarget] = useState<{ topicId: string; title: string; countLabel: string } | null>(null);
  const [approvalNotes, setApprovalNotes] = useState('');

  const listQuery = useQuery({
    queryKey: ['tutor-batch-course-completions'],
    queryFn: async () => (await api.get<BatchCourseSummary[]>('/tutor/courses/batch-completions/')).data,
  });

  const detailQuery = useQuery({
    queryKey: ['tutor-batch-course-completion-detail', selectedAssignmentId],
    enabled: Boolean(selectedAssignmentId),
    queryFn: async () =>
      (await api.get<BatchCourseDetail>(`/tutor/courses/batch-completions/${selectedAssignmentId}/`)).data,
  });

  const approveMutation = useMutation({
    mutationFn: async () => {
      if (!selectedAssignmentId || !approveTarget) return;
      return (
        await api.post(
          `/tutor/courses/batch-completions/${selectedAssignmentId}/topics/${approveTarget.topicId}/approve/`,
          { notes: approvalNotes.trim() }
        )
      ).data;
    },
    onSuccess: () => {
      notify('Topic marked as complete for the batch.', 'success');
      setApproveTarget(null);
      setApprovalNotes('');
      qc.invalidateQueries({ queryKey: ['tutor-batch-course-completions'] });
      qc.invalidateQueries({ queryKey: ['tutor-batch-course-completion-detail', selectedAssignmentId] });
      qc.invalidateQueries({ queryKey: ['tutor-dashboard'] });
    },
    onError: (err) => notify(extractApiError(err), 'error'),
  });

  const toggleExpanded = (topicId: string) => {
    setExpandedTopics((prev) => ({ ...prev, [topicId]: !prev[topicId] }));
  };

  if (selectedAssignmentId) {
    if (detailQuery.isLoading) return <LoadingState message="Loading batch course topic breakdown..." />;
    if (detailQuery.isError) return <ErrorState message={extractApiError(detailQuery.error)} onRetry={detailQuery.refetch} />;
    const detail = detailQuery.data;
    if (!detail) return null;

    return (
      <div className="space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <Button
            size="sm"
            variant="outline"
            icon={<ArrowLeft className="h-3.5 w-3.5" />}
            onClick={() => setSelectedAssignmentId(null)}
          >
            Back to All Assigned Courses
          </Button>
          <div className="flex items-center gap-2 text-xs font-semibold">
            <StatusBadge
              status={detail.is_course_completed ? 'COMPLETED' : 'IN_PROGRESS'}
              label={detail.is_course_completed ? 'Course Completed' : `${detail.overall_course_progress}% Topics Approved`}
            />
          </div>
        </div>

        <Card>
          <CardHeader>
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <CardTitle>{detail.course_title}</CardTitle>
                <CardDescription>
                  {detail.batch_name} (<span className="font-mono">{detail.batch_code}</span>) · {detail.total_students} active students · {detail.total_topics} topics
                </CardDescription>
              </div>
              <div className="text-right text-xs tabular-nums">
                <p className="font-bold text-slate-900 text-base">{detail.overall_course_progress}%</p>
                <p className="text-slate-500">
                  {detail.topics_completed_count}/{detail.total_topics} topics approved
                </p>
              </div>
            </div>
          </CardHeader>
          <CardContent className="space-y-3">
            <div className="h-2.5 rounded-full bg-slate-100 overflow-hidden">
              <div
                className="h-full bg-slate-900 rounded-full transition-all"
                style={{ width: `${detail.overall_course_progress}%` }}
              />
            </div>
            <div className="flex flex-wrap gap-4 text-xs text-slate-600">
              <span>Completed Topics: <strong className="text-emerald-700">{detail.topics_completed_count}</strong></span>
              <span>Eligible (&ge;75%): <strong className="text-indigo-700">{detail.topics_eligible_count}</strong></span>
              <span>Awaiting Threshold: <strong className="text-amber-700">{detail.topics_awaiting_count}</strong></span>
            </div>
          </CardContent>
        </Card>

        <div className="space-y-4">
          {detail.topics.map((topic, idx) => {
            const bc = topic.batch_completion;
            const expanded = Boolean(expandedTopics[topic.topic_id]);
            const pctDisplay = `${bc.submitted_students_count}/${bc.total_students_count} students — ${bc.completion_percentage}%`;
            return (
              <Card key={topic.topic_id}>
                <CardHeader className="flex flex-col lg:flex-row lg:items-start justify-between gap-4">
                  <div className="space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <CardTitle className="text-base">
                        {idx + 1}. {topic.title}
                      </CardTitle>
                      <StatusBadge status={bc.status} />
                    </div>
                    {topic.description && <CardDescription>{topic.description}</CardDescription>}
                    <p className="text-xs font-medium text-slate-700 tabular-nums pt-1">
                      {pctDisplay} ·{' '}
                      {bc.status === 'COMPLETED'
                        ? 'Approved'
                        : bc.can_approve
                          ? 'Eligible for approval'
                          : 'Awaiting threshold (75% required)'}
                    </p>
                  </div>

                  <div className="flex flex-wrap items-center gap-2 shrink-0">
                    {bc.can_approve && (
                      <Button
                        size="sm"
                        icon={<CheckCircle2 className="h-3.5 w-3.5" />}
                        onClick={() => {
                          setApprovalNotes('');
                          setApproveTarget({
                            topicId: topic.topic_id,
                            title: topic.title,
                            countLabel: pctDisplay,
                          });
                        }}
                      >
                        Mark Topic as Complete
                      </Button>
                    )}
                    <Button
                      size="sm"
                      variant="outline"
                      icon={expanded ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
                      onClick={() => toggleExpanded(topic.topic_id)}
                    >
                      {expanded ? 'Hide Students' : 'View Student Submissions'}
                    </Button>
                  </div>
                </CardHeader>

                <CardContent className="space-y-3">
                  <div className="h-2 rounded-full bg-slate-100 overflow-hidden">
                    <div
                      className={`h-full rounded-full transition-all ${
                        bc.status === 'COMPLETED'
                          ? 'bg-emerald-600'
                          : bc.can_approve
                            ? 'bg-indigo-600'
                            : 'bg-amber-500'
                      }`}
                      style={{ width: `${Math.min(bc.completion_percentage, 100)}%` }}
                    />
                  </div>

                  {bc.status === 'COMPLETED' && bc.approved_by_name && (
                    <div className="p-3 rounded-xl bg-emerald-50 border border-emerald-200 text-xs text-emerald-900">
                      Marked complete by <strong>{bc.approved_by_name}</strong>
                      {bc.approved_at ? ` on ${new Date(bc.approved_at).toLocaleString()}` : ''}.
                      {bc.notes ? ` Notes: ${bc.notes}` : ''}
                    </div>
                  )}

                  {topic.subtopics.length > 0 && (
                    <div className="pt-1">
                      <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-500 mb-1.5">
                        Subtopics ({topic.subtopics.length})
                      </p>
                      <div className="flex flex-wrap gap-1.5">
                        {topic.subtopics.map((sub, sIdx) => (
                          <span
                            key={sub.id}
                            className="inline-flex items-center px-2.5 py-1 rounded-lg bg-slate-50 border border-slate-200 text-xs text-slate-700"
                          >
                            {idx + 1}.{sIdx + 1} {sub.title}
                          </span>
                        ))}
                      </div>
                    </div>
                  )}

                  {expanded && (
                    <div className="space-y-4 pt-3 border-t border-slate-100">
                      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                        <div className="p-3 rounded-xl border border-emerald-200 bg-emerald-50/40 space-y-2">
                          <p className="text-xs font-semibold text-emerald-900">
                            Submitted Students ({topic.submitted_students.length})
                          </p>
                          {topic.submitted_students.length === 0 ? (
                            <p className="text-xs text-slate-500">No students have submitted this topic yet.</p>
                          ) : (
                            <ul className="space-y-1.5 text-xs">
                              {topic.submitted_students.map((st) => (
                                <li key={st.student_id} className="flex items-start justify-between gap-2 text-slate-700">
                                  <div>
                                    <span className="font-semibold text-slate-900">{st.full_name}</span>{' '}
                                    <span className="font-mono text-slate-500">({st.registration_number})</span>
                                    {st.student_notes && <p className="text-[11px] text-slate-500">{st.student_notes}</p>}
                                  </div>
                                  <StatusBadge status={st.status} />
                                </li>
                              ))}
                            </ul>
                          )}
                        </div>

                        <div className="p-3 rounded-xl border border-amber-200 bg-amber-50/40 space-y-2">
                          <p className="text-xs font-semibold text-amber-900">
                            Not Submitted ({topic.pending_students.length})
                          </p>
                          {topic.pending_students.length === 0 ? (
                            <p className="text-xs text-emerald-800">Every active student in the batch has submitted.</p>
                          ) : (
                            <ul className="space-y-1.5 text-xs">
                              {topic.pending_students.map((st) => (
                                <li key={st.student_id} className="flex items-center justify-between gap-2 text-slate-700">
                                  <div>
                                    <span className="font-medium text-slate-900">{st.full_name}</span>{' '}
                                    <span className="font-mono text-slate-500">({st.registration_number})</span>
                                  </div>
                                  <StatusBadge status={st.status} />
                                </li>
                              ))}
                            </ul>
                          )}
                        </div>
                      </div>

                      {bc.history && bc.history.length > 0 && (
                        <div className="space-y-1.5">
                          <p className="text-xs font-semibold text-slate-700">Topic Approval History</p>
                          <div className="rounded-xl border border-slate-200 bg-slate-50 divide-y divide-slate-100 text-xs">
                            {bc.history.map((h) => (
                              <div key={h.id} className="px-3 py-2 flex items-center justify-between gap-3">
                                <div>
                                  <span className="font-semibold text-slate-800">{h.event_type}</span>
                                  {h.actor_name ? ` · ${h.actor_name}` : ''}
                                  <span className="text-slate-500"> ({h.submitted_students_count}/{h.total_students_count}, {h.completion_percentage}%)</span>
                                  {h.notes && <p className="text-slate-600 mt-0.5">{h.notes}</p>}
                                </div>
                                <span className="text-[11px] text-slate-400 shrink-0">
                                  {new Date(h.created_at).toLocaleString()}
                                </span>
                              </div>
                            ))}
                          </div>
                        </div>
                      )}
                    </div>
                  )}
                </CardContent>
              </Card>
            );
          })}
        </div>

        <Modal
          open={Boolean(approveTarget)}
          onClose={() => setApproveTarget(null)}
          title={`Mark Topic as Complete — ${approveTarget?.title || ''}`}
          description={`Confirm batch-level topic completion for ${detail.batch_name} (${approveTarget?.countLabel || ''}).`}
        >
          <form
            onSubmit={(e) => {
              e.preventDefault();
              approveMutation.mutate();
            }}
            className="space-y-4"
          >
            <div className="p-3 rounded-xl bg-indigo-50 border border-indigo-200 text-xs text-indigo-950">
              All students in <strong>{detail.batch_name}</strong> will see this topic marked Complete, while individual student submission records remain preserved.
            </div>
            <Textarea
              label="Approval Notes (optional)"
              rows={3}
              placeholder="Optional remarks about topic completion..."
              value={approvalNotes}
              onChange={(e) => setApprovalNotes(e.target.value)}
            />
            <div className="flex justify-end gap-2">
              <Button variant="outline" type="button" onClick={() => setApproveTarget(null)}>
                Cancel
              </Button>
              <Button type="submit" loading={approveMutation.isPending}>
                Confirm Topic Completion
              </Button>
            </div>
          </form>
        </Modal>
      </div>
    );
  }

  if (listQuery.isLoading) return <LoadingState message="Loading batch course completions..." />;
  if (listQuery.isError) return <ErrorState message={extractApiError(listQuery.error)} onRetry={listQuery.refetch} />;

  const items = listQuery.data || [];

  return (
    <div className="space-y-4">
      {items.length === 0 ? (
        <EmptyState
          title="No courses assigned to your batches yet"
          description="Assign a course to one of your batches under Courses to track batch-wise 75% topic completion."
        />
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {items.map((item) => (
            <Card key={item.assignment_id} className="flex flex-col justify-between">
              <CardHeader>
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <CardTitle>{item.batch_name}</CardTitle>
                    <CardDescription>
                      <span className="font-mono">{item.batch_code}</span> · {item.course_title}
                    </CardDescription>
                  </div>
                  <StatusBadge
                    status={item.is_course_completed ? 'COMPLETED' : item.topics_eligible_count > 0 ? 'ELIGIBLE_FOR_APPROVAL' : 'AWAITING_THRESHOLD'}
                    label={
                      item.is_course_completed
                        ? 'Completed'
                        : item.topics_eligible_count > 0
                          ? `${item.topics_eligible_count} Eligible`
                          : 'In Progress'
                    }
                  />
                </div>
              </CardHeader>
              <CardContent className="space-y-4">
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-xs">
                  <div className="p-2.5 rounded-xl bg-slate-50 border border-slate-200">
                    <p className="text-slate-500 flex items-center gap-1"><Users className="h-3 w-3" /> Students</p>
                    <p className="font-bold text-slate-900 mt-0.5 tabular-nums">{item.total_students}</p>
                  </div>
                  <div className="p-2.5 rounded-xl bg-emerald-50 border border-emerald-200">
                    <p className="text-emerald-800">Completed</p>
                    <p className="font-bold text-emerald-950 mt-0.5 tabular-nums">{item.topics_completed_count}/{item.total_topics}</p>
                  </div>
                  <div className="p-2.5 rounded-xl bg-indigo-50 border border-indigo-200">
                    <p className="text-indigo-800">Eligible (&ge;75%)</p>
                    <p className="font-bold text-indigo-950 mt-0.5 tabular-nums">{item.topics_eligible_count}</p>
                  </div>
                  <div className="p-2.5 rounded-xl bg-amber-50 border border-amber-200">
                    <p className="text-amber-800">Awaiting</p>
                    <p className="font-bold text-amber-950 mt-0.5 tabular-nums">{item.topics_awaiting_count}</p>
                  </div>
                </div>

                <div className="space-y-1">
                  <div className="flex justify-between text-xs font-medium">
                    <span className="text-slate-600">Overall Course Progress</span>
                    <span className="font-bold text-slate-900 tabular-nums">{item.overall_course_progress}%</span>
                  </div>
                  <div className="h-2 rounded-full bg-slate-100 overflow-hidden">
                    <div
                      className="h-full bg-slate-900 rounded-full"
                      style={{ width: `${item.overall_course_progress}%` }}
                    />
                  </div>
                </div>

                <Button
                  className="w-full"
                  variant={item.topics_eligible_count > 0 ? 'primary' : 'outline'}
                  icon={<BookOpen className="h-4 w-4" />}
                  onClick={() => setSelectedAssignmentId(item.assignment_id)}
                >
                  Open Course Topics ({item.total_topics})
                </Button>
              </CardContent>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}
