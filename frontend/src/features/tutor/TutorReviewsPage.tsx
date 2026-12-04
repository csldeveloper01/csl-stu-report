import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { CheckCircle2, ExternalLink, Lock, MessageSquareWarning } from 'lucide-react';
import { api, extractApiError } from '../../api/client';
import { useAuth } from '../../context/AuthContext';
import { useToast } from '../../context/ToastContext';
import { Button } from '../../components/ui/Button';
import { Card } from '../../components/ui/Card';
import { Textarea } from '../../components/ui/Input';
import { Modal } from '../../components/ui/Modal';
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
}

type ReviewTarget =
  | { kind: 'coding'; id: string; title: string; approveValue: 'VERIFIED' }
  | { kind: 'topic'; id: string; title: string; approveValue: 'COMPLETED' }
  | { kind: 'project'; id: string; title: string; approveValue: 'APPROVED' };

export function TutorReviewsPage() {
  const { user } = useAuth();
  const { notify } = useToast();
  const qc = useQueryClient();
  const [tab, setTab] = useState<'coding' | 'topics' | 'projects'>('coding');
  const [decisionTarget, setDecisionTarget] = useState<{ target: ReviewTarget; decision: string } | null>(null);
  const [feedback, setFeedback] = useState('');

  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['tutor-reviews-hub'],
    queryFn: async () => (await api.get<ReviewHubResponse>('/tutor/reviews/')).data,
  });

  const lockMutation = useMutation({
    mutationFn: async ({ kind, id }: { kind: 'coding' | 'topic' | 'project'; id: string }) => {
      const path =
        kind === 'coding'
          ? `/tutor/coding/submissions/${id}/acquire-lock/`
          : kind === 'topic'
            ? `/tutor/courses/approvals/${id}/acquire-lock/`
            : `/tutor/projects/submissions/${id}/acquire-lock/`;
      return (await api.post(path)).data;
    },
    onSuccess: () => {
      notify('Review lock acquired.', 'success');
      qc.invalidateQueries({ queryKey: ['tutor-reviews-hub'] });
    },
    onError: (err) => notify(extractApiError(err), 'error'),
  });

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

  if (isLoading) return <LoadingState message="Loading pending reviews..." />;
  if (isError) return <ErrorState message={extractApiError(error)} onRetry={refetch} />;
  if (!data) return null;

  return (
    <div className="space-y-6">
      <PageHeader
        title="Review Queue"
        description="Verify daily coding submissions, approve course topic completions, and review project attempts with concurrent lock protection."
      />

      <div className="flex flex-wrap gap-2 border-b border-slate-200 pb-3">
        <Button size="sm" variant={tab === 'coding' ? 'primary' : 'outline'} onClick={() => setTab('coding')}>
          Coding Submissions ({data.coding.length})
        </Button>
        <Button size="sm" variant={tab === 'topics' ? 'primary' : 'outline'} onClick={() => setTab('topics')}>
          Course Topics ({data.topics.length})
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
            {data.coding.map((c) => {
              const lockedByOther = Boolean(c.locked_by && c.locked_by !== user?.id);
              return (
                <Card key={c.id} className="p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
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
                  <div className="flex flex-wrap items-center gap-2">
                    {!c.locked_by && (
                      <Button size="sm" variant="outline" onClick={() => lockMutation.mutate({ kind: 'coding', id: c.id })} icon={<Lock className="h-3.5 w-3.5" />}>
                        Lock
                      </Button>
                    )}
                    <Button
                      size="sm"
                      disabled={lockedByOther}
                      onClick={() => {
                        setFeedback('');
                        setDecisionTarget({ target: { kind: 'coding', id: c.id, title: `${c.student_name} — ${c.platform} #${c.slot_number}`, approveValue: 'VERIFIED' }, decision: 'VERIFIED' });
                      }}
                      icon={<CheckCircle2 className="h-3.5 w-3.5" />}
                    >
                      Verify
                    </Button>
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={lockedByOther}
                      onClick={() => {
                        setFeedback('');
                        setDecisionTarget({ target: { kind: 'coding', id: c.id, title: `${c.student_name} — ${c.platform} #${c.slot_number}`, approveValue: 'VERIFIED' }, decision: 'CHANGES_REQUESTED' });
                      }}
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
                    {!t.locked_by && (
                      <Button size="sm" variant="outline" onClick={() => lockMutation.mutate({ kind: 'topic', id: t.id })} icon={<Lock className="h-3.5 w-3.5" />}>
                        Lock
                      </Button>
                    )}
                    <Button
                      size="sm"
                      disabled={lockedByOther}
                      onClick={() => {
                        setFeedback('');
                        setDecisionTarget({ target: { kind: 'topic', id: t.id, title: `${t.student_name} — ${t.topic_title}`, approveValue: 'COMPLETED' }, decision: 'COMPLETED' });
                      }}
                    >
                      Approve
                    </Button>
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={lockedByOther}
                      onClick={() => {
                        setFeedback('');
                        setDecisionTarget({ target: { kind: 'topic', id: t.id, title: `${t.student_name} — ${t.topic_title}`, approveValue: 'COMPLETED' }, decision: 'CHANGES_REQUESTED' });
                      }}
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

      {tab === 'projects' && (
        data.projects.length === 0 ? (
          <EmptyState title="No pending project reviews" description="No submitted or resubmitted projects awaiting review." />
        ) : (
          <div className="space-y-3">
            {data.projects.map((p) => {
              const latest = p.submissions[0];
              if (!latest) return null;
              const lockedByOther = Boolean(latest.locked_by && latest.locked_by !== user?.id);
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
                    {!latest.locked_by && (
                      <Button size="sm" variant="outline" onClick={() => lockMutation.mutate({ kind: 'project', id: latest.id })} icon={<Lock className="h-3.5 w-3.5" />}>
                        Start Review
                      </Button>
                    )}
                    <Button
                      size="sm"
                      disabled={lockedByOther}
                      onClick={() => {
                        setFeedback('');
                        setDecisionTarget({ target: { kind: 'project', id: latest.id, title: `${p.project_title} — ${p.student_name}`, approveValue: 'APPROVED' }, decision: 'APPROVED' });
                      }}
                    >
                      Approve
                    </Button>
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={lockedByOther}
                      onClick={() => {
                        setFeedback('');
                        setDecisionTarget({ target: { kind: 'project', id: latest.id, title: `${p.project_title} — ${p.student_name}`, approveValue: 'APPROVED' }, decision: 'CHANGES_REQUESTED' });
                      }}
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
        onClose={() => setDecisionTarget(null)}
        title={decisionTarget?.decision === 'CHANGES_REQUESTED' ? 'Request Changes' : 'Confirm Approval'}
        description={decisionTarget?.target.title}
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
            <Button variant="outline" type="button" onClick={() => setDecisionTarget(null)}>Cancel</Button>
            <Button type="submit" loading={reviewMutation.isPending}>
              {decisionTarget?.decision === 'CHANGES_REQUESTED' ? 'Send Change Request' : 'Confirm'}
            </Button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
