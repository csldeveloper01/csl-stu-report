import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ExternalLink, Lock } from 'lucide-react';
import { api, extractApiError } from '../../api/client';
import { useAuth } from '../../context/AuthContext';
import { useToast } from '../../context/ToastContext';
import type { PaginatedResponse } from '../../types';
import { Button } from '../../components/ui/Button';
import { Card } from '../../components/ui/Card';
import { Select, Textarea } from '../../components/ui/Input';
import { Modal } from '../../components/ui/Modal';
import { PageHeader } from '../../components/ui/PageHeader';
import { StatusBadge } from '../../components/ui/Badge';
import { DataTable, Pagination, SearchFilterBar } from '../../components/ui/Table';
import { ErrorState, LoadingState } from '../../components/ui/States';

interface TutorCodingRow {
  id: string;
  student_name: string;
  registration_number: string;
  batch_name: string;
  date: string;
  platform: string;
  slot_number: number;
  submission_url: string;
  status: string;
  effective_status: string;
  locked_by: string | null;
  locked_by_name: string | null;
  tutor_feedback: string;
}

export function TutorDailyCodingPage() {
  const { user } = useAuth();
  const { notify } = useToast();
  const qc = useQueryClient();

  const [search, setSearch] = useState('');
  const [batchFilter, setBatchFilter] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [platformFilter, setPlatformFilter] = useState('');
  const [page, setPage] = useState(1);

  const [reviewItem, setReviewItem] = useState<{ row: TutorCodingRow; decision: 'VERIFIED' | 'CHANGES_REQUESTED' } | null>(null);
  const [feedback, setFeedback] = useState('');

  const batchesQuery = useQuery({
    queryKey: ['tutor-batches'],
    queryFn: async () => (await api.get<Array<{ id: string; name: string; code: string }>>('/tutor/batches/')).data,
  });

  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['tutor-coding-submissions', search, batchFilter, statusFilter, platformFilter, page],
    queryFn: async () => {
      const params: Record<string, string | number> = { page };
      if (search) params.search = search;
      if (batchFilter) params.batch = batchFilter;
      if (statusFilter) params.status = statusFilter;
      if (platformFilter) params.platform = platformFilter;
      return (await api.get<PaginatedResponse<TutorCodingRow>>('/tutor/coding/submissions/', { params })).data;
    },
  });

  const lockMutation = useMutation({
    mutationFn: async (id: string) => (await api.post(`/tutor/coding/submissions/${id}/acquire-lock/`)).data,
    onSuccess: () => {
      notify('Review lock acquired.', 'success');
      qc.invalidateQueries({ queryKey: ['tutor-coding-submissions'] });
    },
    onError: (err) => notify(extractApiError(err), 'error'),
  });

  const reviewMutation = useMutation({
    mutationFn: async () => {
      if (!reviewItem) return;
      return (
        await api.post(`/tutor/coding/submissions/${reviewItem.row.id}/review/`, {
          decision: reviewItem.decision,
          feedback,
        })
      ).data;
    },
    onSuccess: () => {
      notify('Coding submission decision saved.', 'success');
      setReviewItem(null);
      setFeedback('');
      qc.invalidateQueries({ queryKey: ['tutor-coding-submissions'] });
      qc.invalidateQueries({ queryKey: ['tutor-dashboard'] });
      qc.invalidateQueries({ queryKey: ['tutor-reviews-hub'] });
    },
    onError: (err) => notify(extractApiError(err), 'error'),
  });

  return (
    <div className="space-y-5">
      <PageHeader
        title="Daily Coding Verification"
        description="Inspect and manually verify LeetCode & HackerRank submissions across your assigned batches."
      />

      <Card>
        <div className="p-4 border-b border-slate-100">
          <SearchFilterBar
            search={search}
            onSearchChange={(v) => {
              setSearch(v);
              setPage(1);
            }}
            placeholder="Search student name, reg no, or URL..."
          >
            <Select
              value={batchFilter}
              onChange={(e) => {
                setBatchFilter(e.target.value);
                setPage(1);
              }}
              placeholder="All Batches"
              options={(batchesQuery.data || []).map((b) => ({ value: b.id, label: b.name }))}
            />
            <Select
              value={platformFilter}
              onChange={(e) => {
                setPlatformFilter(e.target.value);
                setPage(1);
              }}
              placeholder="All Platforms"
              options={[
                { value: 'LEETCODE', label: 'LeetCode' },
                { value: 'HACKERRANK', label: 'HackerRank' },
              ]}
            />
            <Select
              value={statusFilter}
              onChange={(e) => {
                setStatusFilter(e.target.value);
                setPage(1);
              }}
              placeholder="All Statuses"
              options={[
                { value: 'PENDING_REVIEW', label: 'Pending Review' },
                { value: 'VERIFIED', label: 'Verified' },
                { value: 'CHANGES_REQUESTED', label: 'Changes Requested' },
              ]}
            />
          </SearchFilterBar>
        </div>

        {isLoading ? (
          <LoadingState />
        ) : isError ? (
          <ErrorState message={extractApiError(error)} onRetry={refetch} />
        ) : (
          <>
            <DataTable
              rowKey={(r) => r.id}
              data={data?.results || []}
              emptyTitle="No coding submissions match your filters"
              columns={[
                {
                  key: 'student',
                  header: 'Student',
                  render: (r) => (
                    <div>
                      <p className="font-semibold text-slate-900">{r.student_name}</p>
                      <p className="text-xs text-slate-500">
                        <span className="font-mono">{r.registration_number}</span> · {r.batch_name}
                      </p>
                    </div>
                  ),
                },
                {
                  key: 'slot',
                  header: 'Slot',
                  render: (r) => (
                    <div className="text-xs">
                      <p className="font-medium text-slate-900">{r.platform} #{r.slot_number}</p>
                      <p className="font-mono text-slate-500">{r.date}</p>
                    </div>
                  ),
                },
                {
                  key: 'url',
                  header: 'Solution Link',
                  render: (r) => (
                    <a href={r.submission_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-xs text-[#114b9a] hover:underline max-w-xs truncate">
                      {r.submission_url} <ExternalLink className="h-3 w-3 shrink-0" />
                    </a>
                  ),
                },
                {
                  key: 'status',
                  header: 'Status',
                  render: (r) => (
                    <div className="flex flex-col gap-1 items-start">
                      <StatusBadge status={r.effective_status} />
                      {r.locked_by_name && (
                        <span className="text-[11px] text-slate-500 flex items-center gap-1">
                          <Lock className="h-3 w-3" /> {r.locked_by_name}
                        </span>
                      )}
                    </div>
                  ),
                },
                {
                  key: 'actions',
                  header: 'Actions',
                  className: 'text-right',
                  render: (r) => {
                    if (r.status !== 'PENDING_REVIEW') {
                      return <span className="text-xs text-slate-400">Reviewed</span>;
                    }
                    const lockedOther = Boolean(r.locked_by && r.locked_by !== user?.id);
                    return (
                      <div className="flex items-center justify-end gap-1.5">
                        {!r.locked_by && (
                          <Button size="sm" variant="ghost" onClick={() => lockMutation.mutate(r.id)} icon={<Lock className="h-3.5 w-3.5" />}>
                            Lock
                          </Button>
                        )}
                        <Button
                          size="sm"
                          disabled={lockedOther}
                          onClick={() => {
                            setFeedback('');
                            setReviewItem({ row: r, decision: 'VERIFIED' });
                          }}
                        >
                          Verify
                        </Button>
                        <Button
                          size="sm"
                          variant="outline"
                          disabled={lockedOther}
                          onClick={() => {
                            setFeedback('');
                            setReviewItem({ row: r, decision: 'CHANGES_REQUESTED' });
                          }}
                        >
                          Changes
                        </Button>
                      </div>
                    );
                  },
                },
              ]}
            />
            <Pagination page={page} totalCount={data?.count || 0} onPageChange={setPage} />
          </>
        )}
      </Card>

      <Modal
        open={Boolean(reviewItem)}
        onClose={() => setReviewItem(null)}
        title={reviewItem?.decision === 'VERIFIED' ? 'Verify Coding Submission' : 'Request Changes'}
        description={reviewItem ? `${reviewItem.row.student_name} · ${reviewItem.row.platform} #${reviewItem.row.slot_number}` : undefined}
      >
        <form
          onSubmit={(e) => {
            e.preventDefault();
            reviewMutation.mutate();
          }}
          className="space-y-4"
        >
          <Textarea
            label={reviewItem?.decision === 'CHANGES_REQUESTED' ? 'Feedback (Required)' : 'Feedback (Optional)'}
            required={reviewItem?.decision === 'CHANGES_REQUESTED'}
            rows={3}
            value={feedback}
            onChange={(e) => setFeedback(e.target.value)}
          />
          <div className="flex justify-end gap-2">
            <Button variant="outline" type="button" onClick={() => setReviewItem(null)}>Cancel</Button>
            <Button type="submit" loading={reviewMutation.isPending}>Confirm</Button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
