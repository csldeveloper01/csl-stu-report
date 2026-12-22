import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { CheckCircle2, ExternalLink, Lock, MessageSquareWarning } from 'lucide-react';
import { api, extractApiError } from '../../api/client';
import { useAuth } from '../../context/AuthContext';
import { useToast } from '../../context/ToastContext';
import { CourseCompletionRequestsSection } from '../../components/tutor/CourseCompletionRequestsSection';
import { Button } from '../../components/ui/Button';
import { Card } from '../../components/ui/Card';
import { Textarea } from '../../components/ui/Input';
import { ConfirmDialog, Modal } from '../../components/ui/Modal';
import { PageHeader } from '../../components/ui/PageHeader';
import { StatusBadge } from '../../components/ui/Badge';
import { EmptyState, ErrorState, LoadingState } from '../../components/ui/States';

interface ReviewHubResponse {
  coding: Array<{
    id: string;
    student_name: string;
    registration_number: string;
    batch_name: string;
    date: string;
    platform: string;
    slot_number: number;
    submission_url: string;
    status: string;
    locked_by: string | null;
    locked_by_name: string | null;
    lock_expires_at: string | null;
  }>;
  topics: Array<{
    id: string;
    student_name: string;
    registration_number: string;
    batch_name: string;
    course_title: string;
    topic_title: string;
    student_notes: string;
    status: string;
    locked_by: string | null;
    locked_by_name: string | null;
  }>;
  projects: Array<{
    id: string;
    project_title: string;
    student_name: string;
    registration_number: string;
    batch_name: string;
    status: string;
    submissions: Array<{
      id: string;
      attempt_number: number;
      github_url: string;
      live_url: string;
      description: string;
      status: string;
      locked_by: string | null;
      locked_by_name: string | null;
    }>;
  }>;
  course_completions?: Array<{ id: string }>;
}

type ReviewTarget =
  | { kind: 'coding'; id: string; title: string }
  | { kind: 'topic'; id: string; title: string }
  | { kind: 'project'; id: string; title: string };

export function TutorReviewsPage() {
  const { user } = useAuth();
  const { notify } = useToast();
  const qc = useQueryClient();
  const [tab, setTab] = useState<'coding' | 'topics' | 'completions' | 'projects'>('coding');
  const [lockingId, setLockingId] = useState<string | null>(null);
  const [decisionTarget, setDecisionTarget] = useState<{ target: ReviewTarget; decision: string } | null>(null);
  const [feedback, setFeedback] = useState('');
  const [selectedCodingIds, setSelectedCodingIds] = useState<string[]>([]);
  const [bulkConfirmOpen, setBulkConfirmOpen] = useState(false);
  const [bulkResult, setBulkResult] = useState<{
    approved_count: number;
    skipped_count: number;
    failed_count: number;
    approved_ids: string[];
    skipped: Array<{ id: string; reason: string }>;
    failed: Array<{ id: string; reason: string }>;
  } | null>(null);

  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['tutor-reviews-hub'],
    queryFn: async () => (await api.get<ReviewHubResponse>('/tutor/reviews/')).data,
  });

  const startReview = async (target: ReviewTarget, decision: string) => {
    setLockingId(target.id);
    try {
      const lockPath =
        target.kind === 'coding'
          ? `/tutor/coding/submissions/${target.id}/acquire-lock/`
          : target.kind === 'topic'
            ? `/tutor/courses/approvals/${target.id}/acquire-lock/`
            : `/tutor/projects/submissions/${target.id}/acquire-lock/`;
      await api.post(lockPath);
      setFeedback('');
      setDecisionTarget({ target, decision });
      qc.invalidateQueries({ queryKey: ['tutor-reviews-hub'] });
    } catch (err) {
      notify(extractApiError(err), 'error');
    } finally {
      setLockingId(null);
    }
  };

  const cancelReview = async () => {
    const t = decisionTarget?.target;
    setDecisionTarget(null);
    if (t) {
      try {
        const releasePath =
          t.kind === 'coding'
            ? `/tutor/coding/submissions/${t.id}/release-lock/`
            : t.kind === 'topic'
              ? `/tutor/courses/approvals/${t.id}/release-lock/`
              : `/tutor/projects/submissions/${t.id}/release-lock/`;
        await api.post(releasePath);
        qc.invalidateQueries({ queryKey: ['tutor-reviews-hub'] });
      } catch {
        // Ignore release errors on cancel
      }
    }
  };

  const reviewMutation = useMutation({
    mutationFn: async () => {
      if (!decisionTarget) return;
      const { target, decision } = decisionTarget;
      const path =
        target.kind === 'coding'
          ? `/tutor/coding/submissions/${target.id}/review/`
          : target.kind === 'topic'
            ? `/tutor/courses/approvals/${target.id}/review/`
            : `/tutor/projects/submissions/${target.id}/review/`;
      return (await api.post(path, { decision, feedback })).data;
    },
    onSuccess: () => {
      notify('Review decision saved.', 'success');
      setDecisionTarget(null);
      setFeedback('');
      qc.invalidateQueries({ queryKey: ['tutor-reviews-hub'] });
      qc.invalidateQueries({ queryKey: ['tutor-dashboard'] });
      qc.invalidateQueries({ queryKey: ['tutor-coding-submissions'] });
      qc.invalidateQueries({ queryKey: ['tutor-project-assignments'] });
    },
    onError: (err) => notify(extractApiError(err), 'error'),
  });

  const bulkApproveCodingMutation = useMutation({
    mutationFn: async (ids: string[]) =>
      (
        await api.post<{
          approved_count: number;
          skipped_count: number;
          failed_count: number;
          approved_ids: string[];
          skipped: Array<{ id: string; reason: string }>;
          failed: Array<{ id: string; reason: string }>;
        }>('/tutor/coding/submissions/bulk-approve/', { submission_ids: ids })
      ).data,
    onSuccess: (res) => {
      setBulkConfirmOpen(false);
      setBulkResult(res);
      const parts = [`Approved ${res.approved_count}`];
      if (res.skipped_count > 0) parts.push(`${res.skipped_count} skipped`);
      if (res.failed_count > 0) parts.push(`${res.failed_count} failed`);
      notify(parts.join(', ') + '.', res.failed_count > 0 ? 'error' : 'success');
      const approvedSet = new Set(res.approved_ids);
      setSelectedCodingIds((prev) => prev.filter((id) => !approvedSet.has(id) && res.failed.some((f) => f.id === id)));
      qc.invalidateQueries({ queryKey: ['tutor-reviews-hub'] });
      qc.invalidateQueries({ queryKey: ['tutor-dashboard'] });
      qc.invalidateQueries({ queryKey: ['tutor-coding-submissions'] });
    },
    onError: (err) => {
      setBulkConfirmOpen(false);
      notify(extractApiError(err), 'error');
    },
  });

  if (isLoading) return <LoadingState message="Loading pending reviews..." />;
  if (isError) return <ErrorState message={extractApiError(error)} onRetry={refetch} />;
  if (!data) return null;

  const eligibleCoding = data.coding.filter((c) => !(c.locked_by && c.locked_by !== user?.id));
  const allCodingSelected =
    eligibleCoding.length > 0 && eligibleCoding.every((c) => selectedCodingIds.includes(c.id));

  return (
    <div className="space-y-6">
      <PageHeader
        title="Review Queue"
        description="Verify daily coding submissions, approve course topic completions, and review project attempts with atomic review locking."
      />

      <div className="flex flex-wrap gap-2 border-b border-slate-200 pb-3">
        <Button size="sm" variant={tab === 'coding' ? 'primary' : 'outline'} onClick={() => setTab('coding')}>
          Coding Submissions ({data.coding.length})
        </Button>
        <Button size="sm" variant={tab === 'topics' ? 'primary' : 'outline'} onClick={() => setTab('topics')}>
          Course Topics ({data.topics.length})
        </Button>
        <Button size="sm" variant={tab === 'completions' ? 'primary' : 'outline'} onClick={() => setTab('completions')}>
          Course Completions ({data.course_completions?.length ?? 0})
        </Button>
        <Button size="sm" variant={tab === 'projects' ? 'primary' : 'outline'} onClick={() => setTab('projects')}>
          Project Submissions ({data.projects.length})
        </Button>
      </div>

      {tab === 'coding' && (
        data.coding.length === 0 ? (
          <EmptyState title="No pending coding reviews" description="All submitted coding links in your batches have been reviewed." />
        ) : (
          <div className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-sm">
              <label className="inline-flex items-center gap-2 cursor-pointer font-medium text-slate-700">
                <input
                  type="checkbox"
                  className="h-4 w-4 rounded border-slate-300 text-indigo-600 focus:ring-indigo-500 cursor-pointer"
                  checked={allCodingSelected}
                  disabled={eligibleCoding.length === 0 || bulkApproveCodingMutation.isPending}
                  onChange={() => {
                    if (allCodingSelected) {
                      setSelectedCodingIds([]);
                    } else {
                      setSelectedCodingIds(eligibleCoding.map((c) => c.id));
                    }
                  }}
                />
                <span>
                  {selectedCodingIds.length > 0
                    ? `${selectedCodingIds.length} submission${selectedCodingIds.length === 1 ? '' : 's'} selected`
                    : `Select all eligible (${eligibleCoding.length})`}
                </span>
              </label>
              {selectedCodingIds.length > 0 && (
                <div className="flex items-center gap-2">
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={bulkApproveCodingMutation.isPending}
                    onClick={() => setSelectedCodingIds([])}
                  >
                    Clear Selection
                  </Button>
                  <Button
                    size="sm"
                    disabled={bulkApproveCodingMutation.isPending}
                    loading={bulkApproveCodingMutation.isPending}
                    onClick={() => setBulkConfirmOpen(true)}
                    icon={<CheckCircle2 className="h-3.5 w-3.5" />}
                  >
                    Approve Selected
                  </Button>
                </div>
              )}
            </div>

            {bulkResult && (
              <div
                className={`rounded-xl border px-4 py-3 text-xs space-y-1.5 ${
                  bulkResult.failed_count > 0
                    ? 'border-amber-200 bg-amber-50 text-amber-950'
                    : 'border-emerald-200 bg-emerald-50 text-emerald-950'
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <p className="font-semibold">
                    Bulk approval complete: {bulkResult.approved_count} approved
                    {bulkResult.skipped_count > 0 ? `, ${bulkResult.skipped_count} skipped` : ''}
                    {bulkResult.failed_count > 0 ? `, ${bulkResult.failed_count} failed` : ''}
                  </p>
                  <button
                    type="button"
                    className="text-[11px] underline opacity-80 hover:opacity-100"
                    onClick={() => setBulkResult(null)}
                  >
                    Dismiss
                  </button>
                </div>
                {bulkResult.skipped.length > 0 && (
                  <ul className="list-disc pl-4 space-y-0.5">
                    {bulkResult.skipped.map((item) => (
                      <li key={`skip-${item.id}`}>
                        Skipped <span className="font-mono">{item.id.slice(0, 8)}</span>: {item.reason}
                      </li>
                    ))}
                  </ul>
                )}
                {bulkResult.failed.length > 0 && (
                  <ul className="list-disc pl-4 space-y-0.5 text-red-800">
                    {bulkResult.failed.map((item) => (
                      <li key={`fail-${item.id}`}>
                        Failed <span className="font-mono">{item.id.slice(0, 8)}</span>: {item.reason}
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            )}

            {data.coding.map((c) => {
              const lockedByOther = Boolean(c.locked_by && c.locked_by !== user?.id);
              const busyRow = lockingId === c.id;
              const isChecked = selectedCodingIds.includes(c.id);
              return (
                <Card key={c.id} className="p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
                  <div className="flex items-start gap-3">
                    <input
                      type="checkbox"
                      aria-label={`Select submission ${c.student_name} ${c.platform} #${c.slot_number}`}
                      className="mt-1 h-4 w-4 rounded border-slate-300 text-indigo-600 focus:ring-indigo-500 cursor-pointer disabled:cursor-not-allowed disabled:opacity-40"
                      checked={isChecked}
                      disabled={lockedByOther || bulkApproveCodingMutation.isPending}
                      onChange={() =>
                        setSelectedCodingIds((prev) =>
                          prev.includes(c.id) ? prev.filter((id) => id !== c.id) : [...prev, c.id]
                        )
                      }
                    />
                    <div className="space-y-1">
                    <div className="flex items-center gap-2">
                      <span className="font-semibold text-sm text-slate-900">{c.student_name}</span>
                      <span className="text-xs font-mono text-slate-500">({c.registration_number})</span>
                      <StatusBadge status={c.status} />
                      {c.locked_by_name && (
                        <span className="inline-flex items-center gap-1 text-[11px] px-2 py-0.5 rounded-full bg-slate-100 text-slate-700">
                          <Lock className="h-3 w-3" /> Locked by {c.locked_by_name}
                        </span>
                      )}
                    </div>
                    <p className="text-xs text-slate-500">
                      {c.batch_name} · {c.platform} Slot #{c.slot_number} · {c.date}
                    </p>
                    <a href={c.submission_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-xs text-[#114b9a] hover:underline break-all">
                      {c.submission_url} <ExternalLink className="h-3 w-3" />
                    </a>
                    </div>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <Button
                      size="sm"
                      disabled={lockedByOther}
                      loading={busyRow}
                      onClick={() => startReview({ kind: 'coding', id: c.id, title: `${c.student_name} — ${c.platform} #${c.slot_number}` }, 'VERIFIED')}
                      icon={<CheckCircle2 className="h-3.5 w-3.5" />}
                    >
                      Verify
                    </Button>
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={lockedByOther}
                      loading={busyRow}
                      onClick={() => startReview({ kind: 'coding', id: c.id, title: `${c.student_name} — ${c.platform} #${c.slot_number}` }, 'CHANGES_REQUESTED')}
                      icon={<MessageSquareWarning className="h-3.5 w-3.5" />}
                    >
                      Request Changes
                    </Button>
                  </div>
                </Card>
              );
            })}
          </div>
        )
      )}

      {tab === 'topics' && (
        data.topics.length === 0 ? (
          <EmptyState title="No pending topic approvals" description="All course completion requests have been handled." />
        ) : (
          <div className="space-y-3">
            {data.topics.map((t) => {
              const lockedByOther = Boolean(t.locked_by && t.locked_by !== user?.id);
              const busyRow = lockingId === t.id;
              return (
                <Card key={t.id} className="p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
                  <div className="space-y-1">
                    <div className="flex items-center gap-2">
                      <span className="font-semibold text-sm text-slate-900">{t.student_name}</span>
                      <span className="text-xs font-mono text-slate-500">({t.registration_number})</span>
                      <StatusBadge status={t.status} />
                      {t.locked_by_name && (
                        <span className="inline-flex items-center gap-1 text-[11px] px-2 py-0.5 rounded-full bg-slate-100 text-slate-700">
                          <Lock className="h-3 w-3" /> {t.locked_by_name}
                        </span>
                      )}
                    </div>
                    <p className="text-xs text-slate-700">
                      <strong>{t.course_title}</strong> → {t.topic_title} ({t.batch_name})
                    </p>
                    {t.student_notes && <p className="text-xs text-slate-500">Student notes: {t.student_notes}</p>}
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <Button
                      size="sm"
                      disabled={lockedByOther}
                      loading={busyRow}
                      onClick={() => startReview({ kind: 'topic', id: t.id, title: `${t.student_name} — ${t.topic_title}` }, 'COMPLETED')}
                    >
                      Approve
                    </Button>
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={lockedByOther}
                      loading={busyRow}
                      onClick={() => startReview({ kind: 'topic', id: t.id, title: `${t.student_name} — ${t.topic_title}` }, 'CHANGES_REQUESTED')}
                    >
                      Request Changes
                    </Button>
                  </div>
                </Card>
              );
            })}
          </div>
        )
      )}

      {tab === 'completions' && <CourseCompletionRequestsSection />}

      {tab === 'projects' && (
        data.projects.length === 0 ? (
          <EmptyState title="No pending project reviews" description="No submitted or resubmitted projects awaiting review." />
        ) : (
          <div className="space-y-3">
            {data.projects.map((p) => {
              const latest = p.submissions[0];
              if (!latest) return null;
              const lockedByOther = Boolean(latest.locked_by && latest.locked_by !== user?.id);
              const busyRow = lockingId === latest.id;
              return (
                <Card key={p.id} className="p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
                  <div className="space-y-1">
                    <div className="flex items-center gap-2">
                      <span className="font-semibold text-sm text-slate-900">{p.project_title}</span>
                      <StatusBadge status={latest.status} />
                      <span className="text-xs text-slate-500">Attempt #{latest.attempt_number}</span>
                      {latest.locked_by_name && (
                        <span className="inline-flex items-center gap-1 text-[11px] px-2 py-0.5 rounded-full bg-slate-100 text-slate-700">
                          <Lock className="h-3 w-3" /> {latest.locked_by_name}
                        </span>
                      )}
                    </div>
                    <p className="text-xs text-slate-600">
                      {p.student_name} ({p.registration_number}) · {p.batch_name}
                    </p>
                    <p className="text-xs text-slate-700">{latest.description}</p>
                    <div className="flex gap-3 text-xs text-[#114b9a]">
                      {latest.github_url && (
                        <a href={latest.github_url} target="_blank" rel="noreferrer" className="hover:underline">GitHub Repo</a>
                      )}
                      {latest.live_url && (
                        <a href={latest.live_url} target="_blank" rel="noreferrer" className="hover:underline">Project Link</a>
                      )}
                    </div>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <Button
                      size="sm"
                      disabled={lockedByOther}
                      loading={busyRow}
                      onClick={() => startReview({ kind: 'project', id: latest.id, title: `${p.project_title} — ${p.student_name}` }, 'APPROVED')}
                    >
                      Approve
                    </Button>
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={lockedByOther}
                      loading={busyRow}
                      onClick={() => startReview({ kind: 'project', id: latest.id, title: `${p.project_title} — ${p.student_name}` }, 'CHANGES_REQUESTED')}
                    >
                      Request Changes
                    </Button>
                  </div>
                </Card>
              );
            })}
          </div>
        )
      )}

      <Modal
        open={Boolean(decisionTarget)}
        onClose={cancelReview}
        title={decisionTarget?.decision === 'CHANGES_REQUESTED' ? 'Request Changes' : 'Confirm Approval'}
        description={decisionTarget ? `${decisionTarget.target.title} (Review lock held)` : undefined}
      >
        <form
          onSubmit={(e) => {
            e.preventDefault();
            reviewMutation.mutate();
          }}
          className="space-y-4"
        >
          <Textarea
            label={decisionTarget?.decision === 'CHANGES_REQUESTED' ? 'Feedback (Required)' : 'Feedback (Optional)'}
            required={decisionTarget?.decision === 'CHANGES_REQUESTED'}
            rows={3}
            placeholder="Enter clear guidance or verification notes..."
            value={feedback}
            onChange={(e) => setFeedback(e.target.value)}
          />
          <div className="flex justify-end gap-2">
            <Button variant="outline" type="button" onClick={cancelReview}>Cancel</Button>
            <Button type="submit" loading={reviewMutation.isPending}>
              {decisionTarget?.decision === 'CHANGES_REQUESTED' ? 'Send Change Request' : 'Confirm'}
            </Button>
          </div>
        </form>
      </Modal>

      <ConfirmDialog
        open={bulkConfirmOpen}
        onClose={() => {
          if (!bulkApproveCodingMutation.isPending) setBulkConfirmOpen(false);
        }}
        onConfirm={() => {
          if (selectedCodingIds.length > 0 && !bulkApproveCodingMutation.isPending) {
            bulkApproveCodingMutation.mutate(selectedCodingIds);
          }
        }}
        title="Approve Selected Submissions"
        message={`Are you sure you want to approve ${selectedCodingIds.length} coding submission${selectedCodingIds.length === 1 ? '' : 's'}?`}
        confirmLabel="Approve Selected"
        variant="primary"
        loading={bulkApproveCodingMutation.isPending}
      />
    </div>
  );
}
