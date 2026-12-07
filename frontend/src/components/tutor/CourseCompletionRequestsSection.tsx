import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { CheckCircle2, Eye, Lock, XCircle } from 'lucide-react';
import { api, extractApiError } from '../../api/client';
import { useAuth } from '../../context/AuthContext';
import { useToast } from '../../context/ToastContext';
import type { PaginatedResponse } from '../../types';
import { StatusBadge } from '../ui/Badge';
import { Button } from '../ui/Button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '../ui/Card';
import { Select, Textarea } from '../ui/Input';
import { ConfirmDialog, Modal } from '../ui/Modal';
import { EmptyState, ErrorState, LoadingState } from '../ui/States';
import { Pagination, SearchFilterBar } from '../ui/Table';

export interface CourseCompletionRow {
  id: string;
  assignment: string;
  student_id: string;
  student_name: string;
  student_email: string | null;
  student_mobile_number?: string;
  registration_number: string;
  batch_id: string;
  batch_name: string;
  batch_code: string;
  course_id: string;
  course_title: string;
  status: string;
  student_notes: string;
  submitted_at: string | null;
  reviewed_by_name: string | null;
  reviewed_at: string | null;
  approved_by_name: string | null;
  approved_at: string | null;
  tutor_feedback: string;
  locked_by: string | null;
  locked_by_name: string | null;
  lock_expires_at: string | null;
  course_progress: {
    total_topics: number;
    approved_topics: number;
    pending_topics: number;
    official_completion_percentage: number;
  };
  history: Array<{
    id: string;
    event_type: string;
    actor_name: string;
    actor_role: string;
    notes: string;
    created_at: string;
  }>;
}

interface CourseCompletionTopicSummary {
  topic_id: string;
  title: string;
  status: string;
  submitted_at: string | null;
  reviewed_at: string | null;
}

interface CourseCompletionDetail extends CourseCompletionRow {
  completed_topics: CourseCompletionTopicSummary[];
  pending_topics: CourseCompletionTopicSummary[];
  changes_requested_topics: CourseCompletionTopicSummary[];
  not_started_topics: CourseCompletionTopicSummary[];
  overall_completion_percentage: number;
}

export function CourseCompletionRequestsSection({
  title = 'Course Completion Requests',
  description = 'Review and approve course-level completion requests submitted by students in your assigned batches.',
  defaultStatus = 'PENDING_TUTOR_APPROVAL',
}: {
  title?: string;
  description?: string;
  defaultStatus?: string;
}) {
  const { user } = useAuth();
  const { notify } = useToast();
  const qc = useQueryClient();

  const [search, setSearch] = useState('');
  const [batchFilter, setBatchFilter] = useState('');
  const [statusFilter, setStatusFilter] = useState(defaultStatus);
  const [page, setPage] = useState(1);

  const [busyId, setBusyId] = useState<string | null>(null);
  const [detail, setDetail] = useState<CourseCompletionDetail | null>(null);
  const [lockedByMe, setLockedByMe] = useState(false);
  const [feedback, setFeedback] = useState('');
  const [confirmAction, setConfirmAction] = useState<'COMPLETED' | 'REJECTED' | null>(null);

  const batchesQuery = useQuery({
    queryKey: ['tutor-batches'],
    queryFn: async () => (await api.get<Array<{ id: string; name: string; code: string }>>('/tutor/batches/')).data,
  });

  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['tutor-course-completions', search, batchFilter, statusFilter, page],
    queryFn: async () => {
      const params: Record<string, string | number> = { page };
      if (search) params.search = search;
      if (batchFilter) params['assignment__batch'] = batchFilter;
      if (statusFilter) params.status = statusFilter;
      return (await api.get<PaginatedResponse<CourseCompletionRow>>('/tutor/courses/completions/', { params })).data;
    },
  });

  const openReviewModal = async (row: CourseCompletionRow) => {
    setBusyId(row.id);
    let acquired = false;
    try {
      if (row.status === 'PENDING_TUTOR_APPROVAL') {
        await api.post(`/tutor/courses/completions/${row.id}/acquire-lock/`);
        acquired = true;
      }
      const res = (await api.get<CourseCompletionDetail>(`/tutor/courses/completions/${row.id}/`)).data;
      setLockedByMe(acquired);
      setFeedback(res.tutor_feedback || '');
      setDetail(res);
      qc.invalidateQueries({ queryKey: ['tutor-course-completions'] });
    } catch (err) {
      if (acquired) {
        await api.post(`/tutor/courses/completions/${row.id}/release-lock/`).catch(() => {});
      }
      notify(extractApiError(err), 'error');
    } finally {
      setBusyId(null);
    }
  };

  const closeModal = async () => {
    const id = detail?.id;
    const shouldRelease = lockedByMe;
    setDetail(null);
    setConfirmAction(null);
    setLockedByMe(false);
    setFeedback('');
    if (id && shouldRelease) {
      await api.post(`/tutor/courses/completions/${id}/release-lock/`).catch(() => {});
      qc.invalidateQueries({ queryKey: ['tutor-course-completions'] });
    }
  };

  const decisionMutation = useMutation({
    mutationFn: async (decision: 'COMPLETED' | 'REJECTED') => {
      if (!detail) return;
      return (
        await api.post(`/tutor/courses/completions/${detail.id}/review/`, {
          decision,
          feedback: feedback.trim(),
        })
      ).data;
    },
    onSuccess: (_res, decision) => {
      notify(
        decision === 'COMPLETED'
          ? 'Course completion approved and recorded.'
          : 'Course completion request returned to student for correction.',
        'success'
      );
      setConfirmAction(null);
      setDetail(null);
      setLockedByMe(false);
      setFeedback('');
      qc.invalidateQueries({ queryKey: ['tutor-course-completions'] });
      qc.invalidateQueries({ queryKey: ['tutor-dashboard'] });
      qc.invalidateQueries({ queryKey: ['tutor-reviews-hub'] });
      qc.invalidateQueries({ queryKey: ['tutor-students'] });
    },
    onError: (err) => {
      setConfirmAction(null);
      notify(extractApiError(err), 'error');
    },
  });

  const handleRequestDecision = (decision: 'COMPLETED' | 'REJECTED') => {
    if (decision === 'REJECTED' && !feedback.trim()) {
      notify('Please provide a reason or feedback before rejecting the request.', 'error');
      return;
    }
    setConfirmAction(decision);
  };

  const rows = data?.results || [];

  return (
    <Card>
      <CardHeader className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
        <div>
          <CardTitle>{title}</CardTitle>
          <CardDescription>{description}</CardDescription>
        </div>
        <span className="text-xs font-semibold text-slate-600 tabular-nums">
          {data?.count ?? 0} request{data?.count === 1 ? '' : 's'}
        </span>
      </CardHeader>
      <CardContent className="space-y-4">
        <SearchFilterBar
          search={search}
          onSearchChange={(v) => {
            setSearch(v);
            setPage(1);
          }}
          placeholder="Search student, reg no, or course..."
        >
          <Select
            value={batchFilter}
            onChange={(e) => {
              setBatchFilter(e.target.value);
              setPage(1);
            }}
            options={[
              { value: '', label: 'All Assigned Batches' },
              ...(batchesQuery.data || []).map((b) => ({ value: b.id, label: `${b.name} (${b.code})` })),
            ]}
          />
          <Select
            value={statusFilter}
            onChange={(e) => {
              setStatusFilter(e.target.value);
              setPage(1);
            }}
            options={[
              { value: 'PENDING_TUTOR_APPROVAL', label: 'Pending Approval' },
              { value: 'COMPLETED', label: 'Completed' },
              { value: 'CHANGES_REQUESTED', label: 'Rejected / Returned' },
              { value: '', label: 'All Statuses' },
            ]}
          />
        </SearchFilterBar>

        {isLoading ? (
          <LoadingState message="Loading course completion requests..." />
        ) : isError ? (
          <ErrorState message={extractApiError(error)} onRetry={refetch} />
        ) : rows.length === 0 ? (
          <EmptyState
            title="No course completion requests"
            description="No student course completion requests match the selected filter."
          />
        ) : (
          <div className="overflow-x-auto rounded-xl border border-slate-200">
            <table className="min-w-full divide-y divide-slate-200 text-sm">
              <thead className="bg-slate-50 text-left text-xs font-semibold uppercase tracking-wide text-slate-600">
                <tr>
                  <th className="px-4 py-3">Student</th>
                  <th className="px-4 py-3">Reg No</th>
                  <th className="px-4 py-3">Batch</th>
                  <th className="px-4 py-3">Course</th>
                  <th className="px-4 py-3">Topic Progress</th>
                  <th className="px-4 py-3">Requested</th>
                  <th className="px-4 py-3">Status</th>
                  <th className="px-4 py-3 text-right">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 bg-white">
                {rows.map((r) => {
                  const lockedByOther = Boolean(r.locked_by && r.locked_by !== user?.id);
                  return (
                    <tr key={r.id} className="hover:bg-slate-50/80">
                      <td className="px-4 py-3">
                        <p className="font-semibold text-slate-900">{r.student_name}</p>
                        {(r.student_mobile_number || r.student_email) && (
                          <p className="text-xs text-slate-500">{r.student_mobile_number || r.student_email}</p>
                        )}
                      </td>
                      <td className="px-4 py-3 font-mono text-xs text-slate-700">{r.registration_number}</td>
                      <td className="px-4 py-3 text-xs text-slate-700">{r.batch_name}</td>
                      <td className="px-4 py-3 font-medium text-slate-900">{r.course_title}</td>
                      <td className="px-4 py-3 text-xs tabular-nums text-slate-700">
                        {r.course_progress.approved_topics}/{r.course_progress.total_topics} approved ({r.course_progress.official_completion_percentage}%)
                      </td>
                      <td className="px-4 py-3 text-xs text-slate-500">
                        {r.submitted_at ? new Date(r.submitted_at).toLocaleDateString() : '—'}
                      </td>
                      <td className="px-4 py-3">
                        <div className="flex flex-col gap-1 items-start">
                          <StatusBadge status={r.status} />
                          {r.locked_by_name && (
                            <span className="inline-flex items-center gap-1 text-[11px] text-slate-600">
                              <Lock className="h-3 w-3" /> {r.locked_by_name}
                            </span>
                          )}
                        </div>
                      </td>
                      <td className="px-4 py-3 text-right">
                        <Button
                          size="sm"
                          variant={r.status === 'PENDING_TUTOR_APPROVAL' ? 'primary' : 'outline'}
                          disabled={lockedByOther && r.status === 'PENDING_TUTOR_APPROVAL'}
                          loading={busyId === r.id}
                          onClick={() => openReviewModal(r)}
                          icon={<Eye className="h-3.5 w-3.5" />}
                        >
                          {r.status === 'PENDING_TUTOR_APPROVAL' ? 'Review' : 'Details'}
                        </Button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}

        {data && (
          <Pagination page={page} totalCount={data.count} pageSize={25} onPageChange={setPage} />
        )}
      </CardContent>

      <Modal
        open={Boolean(detail)}
        onClose={closeModal}
        title={detail ? `Course Completion Review — ${detail.course_title}` : 'Course Completion Review'}
        description={detail ? `${detail.student_name} (${detail.registration_number}) · ${detail.batch_name}` : ''}
        maxWidth="max-w-3xl"
      >
        {detail && (
          <div className="space-y-5">
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 p-3.5 rounded-xl bg-slate-50 border border-slate-200 text-xs">
              <div>
                <p className="text-slate-500">Student</p>
                <p className="font-semibold text-slate-900">{detail.student_name}</p>
                <p className="font-mono text-slate-700">{detail.registration_number}</p>
                {detail.student_email && <p className="text-slate-600">{detail.student_email}</p>}
                {detail.student_mobile_number && <p className="text-slate-600">Mobile: {detail.student_mobile_number}</p>}
              </div>
              <div className="space-y-1">
                <p className="text-slate-500">Course Progress</p>
                <div className="flex items-center gap-2">
                  <StatusBadge status={detail.status} />
                  <span className="font-semibold text-slate-900 tabular-nums">
                    {detail.overall_completion_percentage}% ({detail.course_progress.approved_topics}/{detail.course_progress.total_topics} topics approved)
                  </span>
                </div>
                {detail.approved_by_name && (
                  <p className="text-emerald-700">
                    Approved by {detail.approved_by_name}
                    {detail.approved_at ? ` on ${new Date(detail.approved_at).toLocaleString()}` : ''}
                  </p>
                )}
              </div>
            </div>

            {detail.student_notes && (
              <div className="p-3 rounded-xl bg-white border border-slate-200 text-xs">
                <p className="font-semibold text-slate-700 mb-1">Student Submission Notes</p>
                <p className="text-slate-600 whitespace-pre-wrap">{detail.student_notes}</p>
              </div>
            )}

            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <div className="p-3 rounded-xl border border-emerald-200 bg-emerald-50/40 space-y-2">
                <p className="text-xs font-semibold text-emerald-900">
                  Completed / Approved Topics ({detail.completed_topics.length})
                </p>
                {detail.completed_topics.length === 0 ? (
                  <p className="text-xs text-slate-500">No topics officially approved yet.</p>
                ) : (
                  <ul className="space-y-1 text-xs text-slate-700 list-disc pl-4">
                    {detail.completed_topics.map((t) => (
                      <li key={t.topic_id}>{t.title}</li>
                    ))}
                  </ul>
                )}
              </div>

              <div className="p-3 rounded-xl border border-amber-200 bg-amber-50/40 space-y-2">
                <p className="text-xs font-semibold text-amber-900">
                  Pending / Unapproved Topics ({detail.pending_topics.length + detail.changes_requested_topics.length + detail.not_started_topics.length})
                </p>
                {detail.pending_topics.length + detail.changes_requested_topics.length + detail.not_started_topics.length === 0 ? (
                  <p className="text-xs text-emerald-800">All course topics are already approved.</p>
                ) : (
                  <ul className="space-y-1 text-xs text-slate-700">
                    {detail.pending_topics.map((t) => (
                      <li key={t.topic_id} className="flex items-center justify-between gap-2">
                        <span>{t.title}</span>
                        <StatusBadge status={t.status} />
                      </li>
                    ))}
                    {detail.changes_requested_topics.map((t) => (
                      <li key={t.topic_id} className="flex items-center justify-between gap-2">
                        <span>{t.title}</span>
                        <StatusBadge status={t.status} />
                      </li>
                    ))}
                    {detail.not_started_topics.map((t) => (
                      <li key={t.topic_id} className="flex items-center justify-between gap-2">
                        <span>{t.title}</span>
                        <StatusBadge status={t.status} />
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </div>

            {detail.history && detail.history.length > 0 && (
              <div className="space-y-1.5">
                <p className="text-xs font-semibold text-slate-700">Completion History</p>
                <div className="max-h-36 overflow-y-auto divide-y divide-slate-100 rounded-xl border border-slate-200 bg-slate-50/60 text-xs">
                  {detail.history.map((h) => (
                    <div key={h.id} className="px-3 py-2 flex items-start justify-between gap-2">
                      <div>
                        <span className="font-semibold text-slate-800">{h.event_type}</span> · {h.actor_name}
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

            {detail.status === 'PENDING_TUTOR_APPROVAL' ? (
              <div className="space-y-3 pt-2 border-t border-slate-200">
                <Textarea
                  label="Tutor Feedback / Rejection Reason"
                  rows={3}
                  placeholder="Optional note when approving, or required correction reason when rejecting..."
                  value={feedback}
                  onChange={(e) => setFeedback(e.target.value)}
                />
                <div className="flex flex-wrap items-center justify-end gap-2">
                  <Button variant="outline" type="button" onClick={closeModal}>
                    Cancel
                  </Button>
                  <Button
                    variant="danger"
                    type="button"
                    onClick={() => handleRequestDecision('REJECTED')}
                    icon={<XCircle className="h-4 w-4" />}
                  >
                    Reject / Request Correction
                  </Button>
                  <Button
                    type="button"
                    onClick={() => handleRequestDecision('COMPLETED')}
                    icon={<CheckCircle2 className="h-4 w-4" />}
                  >
                    Approve Completion
                  </Button>
                </div>
              </div>
            ) : (
              <div className="flex justify-end pt-2 border-t border-slate-200">
                <Button variant="outline" onClick={closeModal}>Close</Button>
              </div>
            )}
          </div>
        )}
      </Modal>

      <ConfirmDialog
        open={Boolean(confirmAction)}
        onClose={() => setConfirmAction(null)}
        onConfirm={() => {
          if (confirmAction) decisionMutation.mutate(confirmAction);
        }}
        title={confirmAction === 'COMPLETED' ? 'Approve Course Completion' : 'Reject Course Completion Request'}
        message={
          confirmAction === 'COMPLETED'
            ? `Confirm approving ${detail?.student_name}'s completion of "${detail?.course_title}"? Pending topics will be finalized and official progress will update to 100%.`
            : `Return "${detail?.course_title}" to ${detail?.student_name} for correction with your feedback?`
        }
        confirmLabel={confirmAction === 'COMPLETED' ? 'Confirm Approval' : 'Confirm Rejection'}
        variant={confirmAction === 'COMPLETED' ? 'primary' : 'danger'}
        loading={decisionMutation.isPending}
      />
    </Card>
  );
}
