import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { CheckCircle2, ExternalLink, Eye, Lock, XCircle } from 'lucide-react';
import { api, extractApiError } from '../../api/client';
import { useAuth } from '../../context/AuthContext';
import { useToast } from '../../context/ToastContext';
import type { PaginatedResponse, StudentRecord } from '../../types';
import { StatusBadge } from '../ui/Badge';
import { Button } from '../ui/Button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '../ui/Card';
import { Select, Textarea } from '../ui/Input';
import { ConfirmDialog, Modal } from '../ui/Modal';
import { EmptyState, ErrorState, LoadingState } from '../ui/States';
import { Pagination, SearchFilterBar } from '../ui/Table';

export interface TutorCodingSubmissionRow {
  id: string;
  student_id: string;
  student_name: string;
  student_email: string | null;
  student_mobile_number?: string;
  registration_number: string;
  batch: string;
  batch_name: string;
  batch_code: string;
  date: string;
  platform: 'LEETCODE' | 'HACKERRANK' | string;
  slot_number: number;
  problem_title: string;
  submission_url: string;
  submitted_at: string;
  status: string;
  effective_status: string;
  is_decayed: boolean;
  expires_at: string | null;
  verified_by_name: string | null;
  verified_at: string | null;
  reviewed_by_name: string | null;
  reviewed_at: string | null;
  tutor_feedback: string;
  locked_by: string | null;
  locked_by_name: string | null;
  lock_expires_at: string | null;
  review_history: Array<{
    id: string;
    event_type: string;
    actor_name: string;
    actor_role: string;
    submission_url: string;
    feedback: string;
    created_at: string;
  }>;
}

export function CodingVerificationSection({
  title = 'Coding Verification',
  description = 'Inspect and verify LeetCode and HackerRank problem links submitted by students in your batches.',
  defaultStatus = 'PENDING_REVIEW',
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
  const [studentFilter, setStudentFilter] = useState('');
  const [platformFilter, setPlatformFilter] = useState('');
  const [statusFilter, setStatusFilter] = useState(defaultStatus);
  const [page, setPage] = useState(1);

  const [busyId, setBusyId] = useState<string | null>(null);
  const [selected, setSelected] = useState<TutorCodingSubmissionRow | null>(null);
  const [lockedByMe, setLockedByMe] = useState(false);
  const [feedback, setFeedback] = useState('');
  const [confirmDecision, setConfirmDecision] = useState<'VERIFIED' | 'CHANGES_REQUESTED' | null>(null);
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [selectAllMatching, setSelectAllMatching] = useState(false);
  const [bulkConfirmOpen, setBulkConfirmOpen] = useState(false);
  const [bulkResult, setBulkResult] = useState<{
    approved_count: number;
    skipped_count: number;
    failed_count: number;
    approved_ids: string[];
    skipped: Array<{ id: string; reason: string }>;
    failed: Array<{ id: string; reason: string }>;
  } | null>(null);

  const batchesQuery = useQuery({
    queryKey: ['tutor-batches'],
    queryFn: async () => (await api.get<Array<{ id: string; name: string; code: string }>>('/tutor/batches/')).data,
  });

  const studentsQuery = useQuery({
    queryKey: ['tutor-students-filter', batchFilter],
    queryFn: async () => {
      const params: Record<string, string | number> = { page_size: 200 };
      if (batchFilter) params.batch = batchFilter;
      return (await api.get<PaginatedResponse<StudentRecord>>('/tutor/students/', { params })).data;
    },
  });

  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['tutor-coding-submissions', search, batchFilter, studentFilter, platformFilter, statusFilter, page],
    queryFn: async () => {
      const params: Record<string, string | number> = { page };
      if (search) params.search = search;
      if (batchFilter) params.batch = batchFilter;
      if (studentFilter) params.student = studentFilter;
      if (platformFilter) params.platform = platformFilter;
      if (statusFilter) params.status = statusFilter;
      return (await api.get<PaginatedResponse<TutorCodingSubmissionRow>>('/tutor/coding/submissions/', { params })).data;
    },
  });

  const openInspectionModal = async (
    row: TutorCodingSubmissionRow,
    immediateConfirm?: 'VERIFIED' | 'CHANGES_REQUESTED'
  ) => {
    setBusyId(row.id);
    let acquired = false;
    try {
      const lockedByOther = Boolean(row.locked_by && row.locked_by !== user?.id);
      if (row.status === 'PENDING_REVIEW' && !lockedByOther) {
        await api.post(`/tutor/coding/submissions/${row.id}/acquire-lock/`);
        acquired = true;
      }
      const detail = (await api.get<TutorCodingSubmissionRow>(`/tutor/coding/submissions/${row.id}/`)).data;
      setLockedByMe(acquired);
      setFeedback(detail.tutor_feedback || '');
      setSelected(detail);
      if (immediateConfirm === 'VERIFIED' && detail.status === 'PENDING_REVIEW' && acquired) {
        setConfirmDecision('VERIFIED');
      }
      qc.invalidateQueries({ queryKey: ['tutor-coding-submissions'] });
    } catch (err) {
      if (acquired) {
        await api.post(`/tutor/coding/submissions/${row.id}/release-lock/`).catch(() => {});
      }
      notify(extractApiError(err), 'error');
    } finally {
      setBusyId(null);
    }
  };

  const closeModal = async () => {
    const id = selected?.id;
    const shouldRelease = lockedByMe;
    setSelected(null);
    setConfirmDecision(null);
    setLockedByMe(false);
    setFeedback('');
    if (id && shouldRelease) {
      await api.post(`/tutor/coding/submissions/${id}/release-lock/`).catch(() => {});
      qc.invalidateQueries({ queryKey: ['tutor-coding-submissions'] });
    }
  };

  const verifyMutation = useMutation({
    mutationFn: async (decision: 'VERIFIED' | 'CHANGES_REQUESTED') => {
      if (!selected) return;
      return (
        await api.post(`/tutor/coding/submissions/${selected.id}/review/`, {
          decision,
          feedback: feedback.trim(),
        })
      ).data;
    },
    onSuccess: (_res, decision) => {
      notify(
        decision === 'VERIFIED'
          ? 'Coding problem submission verified.'
          : 'Coding submission rejected and returned with feedback.',
        'success'
      );
      setConfirmDecision(null);
      setSelected(null);
      setLockedByMe(false);
      setFeedback('');
      qc.invalidateQueries({ queryKey: ['tutor-coding-submissions'] });
      qc.invalidateQueries({ queryKey: ['tutor-dashboard'] });
      qc.invalidateQueries({ queryKey: ['tutor-reviews-hub'] });
      qc.invalidateQueries({ queryKey: ['tutor-students'] });
    },
    onError: (err) => {
      setConfirmDecision(null);
      notify(extractApiError(err), 'error');
    },
  });

  const handleDirectApprove = async (row: TutorCodingSubmissionRow) => {
    if (busyId === row.id) return;
    setBusyId(row.id);
    let acquired = false;
    try {
      const lockedByOther = Boolean(row.locked_by && row.locked_by !== user?.id);
      if (row.status === 'PENDING_REVIEW' && !lockedByOther) {
        await api.post(`/tutor/coding/submissions/${row.id}/acquire-lock/`);
        acquired = true;
      }
      await api.post(`/tutor/coding/submissions/${row.id}/review/`, {
        decision: 'VERIFIED',
        feedback: '',
      });
      notify('Coding problem submission verified.', 'success');
      qc.invalidateQueries({ queryKey: ['tutor-coding-submissions'] });
      qc.invalidateQueries({ queryKey: ['tutor-dashboard'] });
      qc.invalidateQueries({ queryKey: ['tutor-reviews-hub'] });
      qc.invalidateQueries({ queryKey: ['tutor-students'] });
    } catch (err) {
      if (acquired) {
        await api.post(`/tutor/coding/submissions/${row.id}/release-lock/`).catch(() => {});
      }
      notify(extractApiError(err), 'error');
    } finally {
      setBusyId(null);
    }
  };

  const handleRequestDecision = (decision: 'VERIFIED' | 'CHANGES_REQUESTED') => {
    if (decision === 'VERIFIED') {
      if (!verifyMutation.isPending) {
        verifyMutation.mutate('VERIFIED');
      }
      return;
    }
    if (!feedback.trim()) {
      notify('A rejection reason is required when rejecting a coding submission.', 'error');
      return;
    }
    setConfirmDecision('CHANGES_REQUESTED');
  };

  const bulkApproveMutation = useMutation({
    mutationFn: async (payload: { ids?: string[]; allMatching?: boolean }) =>
      (
        await api.post<{
          approved_count: number;
          skipped_count: number;
          failed_count: number;
          approved_ids: string[];
          skipped: Array<{ id: string; reason: string }>;
          failed: Array<{ id: string; reason: string }>;
        }>(
          '/tutor/coding/submissions/bulk-approve/',
          payload.allMatching
            ? {
                select_all_matching: true,
                filters: {
                  batch: batchFilter || undefined,
                  student: studentFilter || undefined,
                  platform: platformFilter || undefined,
                  search: search || undefined,
                },
              }
            : { submission_ids: payload.ids || [] }
        )
      ).data,
    onSuccess: (res) => {
      setBulkConfirmOpen(false);
      setSelectAllMatching(false);
      setBulkResult(res);
      const parts = [`Approved ${res.approved_count}`];
      if (res.skipped_count > 0) parts.push(`${res.skipped_count} skipped`);
      if (res.failed_count > 0) parts.push(`${res.failed_count} failed`);
      notify(parts.join(', ') + '.', res.failed_count > 0 ? 'error' : 'success');
      const approvedSet = new Set(res.approved_ids);
      setSelectedIds((prev) => prev.filter((id) => !approvedSet.has(id) && res.failed.some((f) => f.id === id)));
      qc.invalidateQueries({ queryKey: ['tutor-coding-submissions'] });
      qc.invalidateQueries({ queryKey: ['tutor-dashboard'] });
      qc.invalidateQueries({ queryKey: ['tutor-reviews-hub'] });
      qc.invalidateQueries({ queryKey: ['tutor-students'] });
    },
    onError: (err) => {
      setBulkConfirmOpen(false);
      notify(extractApiError(err), 'error');
    },
  });

  const rows = data?.results || [];
  const isRowEligible = (r: TutorCodingSubmissionRow) =>
    r.status === 'PENDING_REVIEW' && !(r.locked_by && r.locked_by !== user?.id);
  const eligibleRows = rows.filter(isRowEligible);
  const allEligibleSelected =
    selectAllMatching || (eligibleRows.length > 0 && eligibleRows.every((r) => selectedIds.includes(r.id)));

  const toggleRow = (id: string) => {
    setSelectAllMatching(false);
    setSelectedIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  };

  const toggleSelectAll = () => {
    if (allEligibleSelected) {
      setSelectAllMatching(false);
      setSelectedIds((prev) => prev.filter((id) => !eligibleRows.some((r) => r.id === id)));
    } else {
      setSelectAllMatching(false);
      setSelectedIds((prev) => Array.from(new Set([...prev, ...eligibleRows.map((r) => r.id)])));
    }
  };

  const clearSelection = () => {
    setSelectAllMatching(false);
    setSelectedIds([]);
  };

  const selectedLockedByOther = Boolean(selected?.locked_by && selected.locked_by !== user?.id);

  return (
    <Card>
      <CardHeader className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
        <div>
          <CardTitle>{title}</CardTitle>
          <CardDescription>{description}</CardDescription>
        </div>
        <span className="text-xs font-semibold text-slate-600 tabular-nums">
          {data?.count ?? 0} submission{data?.count === 1 ? '' : 's'}
        </span>
      </CardHeader>

      <CardContent className="space-y-4">
        <SearchFilterBar
          search={search}
          onSearchChange={(v) => {
            setSearch(v);
            setSelectedIds([]);
            setPage(1);
          }}
          placeholder="Search student, reg no, problem title, or URL..."
        >
          <Select
            value={batchFilter}
            onChange={(e) => {
              setBatchFilter(e.target.value);
              setStudentFilter('');
              setSelectedIds([]);
              setPage(1);
            }}
            options={[
              { value: '', label: 'All Batches' },
              ...(batchesQuery.data || []).map((b) => ({ value: b.id, label: `${b.name} (${b.code})` })),
            ]}
          />
          <Select
            value={studentFilter}
            onChange={(e) => {
              setStudentFilter(e.target.value);
              setSelectedIds([]);
              setPage(1);
            }}
            options={[
              { value: '', label: 'All Students' },
              ...(studentsQuery.data?.results || []).map((s) => ({
                value: s.id,
                label: `${s.full_name} (${s.registration_number})`,
              })),
            ]}
          />
          <Select
            value={platformFilter}
            onChange={(e) => {
              setPlatformFilter(e.target.value);
              setSelectedIds([]);
              setPage(1);
            }}
            options={[
              { value: '', label: 'All Platforms' },
              { value: 'LEETCODE', label: 'LeetCode' },
              { value: 'HACKERRANK', label: 'HackerRank' },
            ]}
          />
          <Select
            value={statusFilter}
            onChange={(e) => {
              setStatusFilter(e.target.value);
              setSelectedIds([]);
              setPage(1);
            }}
            options={[
              { value: 'PENDING_REVIEW', label: 'Pending Verification' },
              { value: 'VERIFIED', label: 'Verified' },
              { value: 'CHANGES_REQUESTED', label: 'Rejected' },
              { value: '', label: 'All Statuses' },
            ]}
          />
        </SearchFilterBar>

        {(selectedIds.length > 0 || selectAllMatching) && (
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-indigo-200 bg-indigo-50 px-4 py-2.5 text-sm">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-medium text-indigo-900">
                {selectAllMatching
                  ? `All matching pending submissions selected across all pages (${data?.count ?? 0})`
                  : `${selectedIds.length} submission${selectedIds.length === 1 ? '' : 's'} selected`}
              </span>
              {!selectAllMatching && data && data.count > selectedIds.length && statusFilter === 'PENDING_REVIEW' && (
                <button
                  type="button"
                  className="text-xs font-semibold text-indigo-700 underline hover:text-indigo-900"
                  onClick={() => setSelectAllMatching(true)}
                >
                  Select all {data.count} matching submissions across all pages
                </button>
              )}
            </div>
            <div className="flex items-center gap-2">
              <Button
                size="sm"
                variant="outline"
                disabled={bulkApproveMutation.isPending}
                onClick={clearSelection}
              >
                Clear Selection
              </Button>
              <Button
                size="sm"
                disabled={bulkApproveMutation.isPending}
                loading={bulkApproveMutation.isPending}
                onClick={() => setBulkConfirmOpen(true)}
                icon={<CheckCircle2 className="h-3.5 w-3.5" />}
              >
                Approve Selected
              </Button>
            </div>
          </div>
        )}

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

        {isLoading ? (
          <LoadingState message="Loading coding submissions..." />
        ) : isError ? (
          <ErrorState message={extractApiError(error)} onRetry={refetch} />
        ) : rows.length === 0 ? (
          <EmptyState
            title="No coding submissions found"
            description="No LeetCode or HackerRank submissions match the selected filters."
          />
        ) : (
          <div className="overflow-x-auto rounded-xl border border-slate-200">
            <table className="min-w-full divide-y divide-slate-200 text-sm">
              <thead className="bg-slate-50 text-left text-xs font-semibold uppercase tracking-wide text-slate-600">
                <tr>
                  <th className="w-10 px-4 py-3">
                    <input
                      type="checkbox"
                      aria-label="Select all eligible submissions on this page"
                      title="Select all eligible pending submissions on this page"
                      className="h-4 w-4 rounded border-slate-300 text-indigo-600 focus:ring-indigo-500 cursor-pointer disabled:cursor-not-allowed"
                      checked={allEligibleSelected}
                      disabled={eligibleRows.length === 0 || bulkApproveMutation.isPending}
                      onChange={toggleSelectAll}
                    />
                  </th>
                  <th className="px-4 py-3">Student</th>
                  <th className="px-4 py-3">Batch</th>
                  <th className="px-4 py-3">Platform</th>
                  <th className="px-4 py-3">Problem Title &amp; Link</th>
                  <th className="px-4 py-3">Submitted</th>
                  <th className="px-4 py-3">Status</th>
                  <th className="px-4 py-3 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 bg-white">
                {rows.map((r) => {
                  const lockedByOther = Boolean(r.locked_by && r.locked_by !== user?.id);
                  const canVerify = r.status === 'PENDING_REVIEW' && !lockedByOther;
                  return (
                    <tr key={r.id} className="hover:bg-slate-50/80">
                      <td className="px-4 py-3">
                        <input
                          type="checkbox"
                          aria-label={`Select submission ${r.problem_title} by ${r.student_name}`}
                          className="h-4 w-4 rounded border-slate-300 text-indigo-600 focus:ring-indigo-500 cursor-pointer disabled:cursor-not-allowed disabled:opacity-40"
                          checked={selectAllMatching || selectedIds.includes(r.id)}
                          disabled={!canVerify || bulkApproveMutation.isPending}
                          onChange={() => toggleRow(r.id)}
                        />
                      </td>
                      <td className="px-4 py-3">
                        <p className="font-semibold text-slate-900">{r.student_name}</p>
                        <p className="text-xs font-mono text-slate-500">{r.registration_number}</p>
                      </td>
                      <td className="px-4 py-3 text-xs text-slate-700">{r.batch_name}</td>
                      <td className="px-4 py-3">
                        <span className="inline-flex items-center px-2 py-0.5 rounded-md bg-slate-100 text-slate-800 text-xs font-semibold">
                          {r.platform === 'LEETCODE' ? 'LeetCode' : 'HackerRank'} #{r.slot_number}
                        </span>
                      </td>
                      <td className="px-4 py-3 max-w-xs">
                        <p className="font-medium text-slate-900 truncate">{r.problem_title}</p>
                        <a
                          href={r.submission_url}
                          target="_blank"
                          rel="noreferrer"
                          className="inline-flex items-center gap-1 text-xs text-[#114b9a] hover:underline break-all"
                        >
                          <span className="truncate max-w-[230px]">{r.submission_url}</span>
                          <ExternalLink className="h-3 w-3 shrink-0" />
                        </a>
                      </td>
                      <td className="px-4 py-3 text-xs text-slate-600">
                        <div>{r.date}</div>
                        <div className="text-[11px] text-slate-400">
                          {new Date(r.submitted_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}
                        </div>
                      </td>
                      <td className="px-4 py-3">
                        <div className="flex flex-col gap-1 items-start">
                          <StatusBadge status={r.effective_status || r.status} />
                          {r.locked_by_name && (
                            <span className="inline-flex items-center gap-1 text-[11px] text-slate-600">
                              <Lock className="h-3 w-3" /> {r.locked_by_name}
                            </span>
                          )}
                        </div>
                      </td>
                      <td className="px-4 py-3 text-right">
                        <div className="flex items-center justify-end gap-1.5">
                          <Button
                            size="sm"
                            variant="outline"
                            loading={busyId === r.id}
                            onClick={() => openInspectionModal(r)}
                            icon={<Eye className="h-3.5 w-3.5" />}
                          >
                            {r.status === 'PENDING_REVIEW' ? 'Inspect' : 'Details'}
                          </Button>
                          {r.status === 'PENDING_REVIEW' && (
                            <>
                              <Button
                                size="sm"
                                disabled={!canVerify || busyId === r.id}
                                loading={busyId === r.id}
                                onClick={() => handleDirectApprove(r)}
                                icon={<CheckCircle2 className="h-3.5 w-3.5" />}
                              >
                                Accept
                              </Button>
                              <Button
                                size="sm"
                                variant="danger"
                                disabled={!canVerify}
                                loading={busyId === r.id}
                                onClick={() => openInspectionModal(r, 'CHANGES_REQUESTED')}
                                icon={<XCircle className="h-3.5 w-3.5" />}
                              >
                                Reject
                              </Button>
                            </>
                          )}
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}

        {data && (
          <Pagination
            page={page}
            totalCount={data.count}
            pageSize={25}
            onPageChange={setPage}
          />
        )}
      </CardContent>

      <Modal
        open={Boolean(selected)}
        onClose={closeModal}
        title={selected ? `Coding Submission — ${selected.problem_title}` : 'Coding Submission'}
        description={selected ? `${selected.student_name} (${selected.registration_number}) · ${selected.batch_name}` : ''}
        maxWidth="max-w-2xl"
      >
        {selected && (
          <div className="space-y-4">
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 p-3.5 rounded-xl bg-slate-50 border border-slate-200 text-xs">
              <div className="space-y-1">
                <p className="text-slate-500">Student</p>
                <p className="font-semibold text-slate-900">{selected.student_name}</p>
                <p className="font-mono text-slate-700">{selected.registration_number}</p>
                {selected.student_email && <p className="text-slate-600">{selected.student_email}</p>}
                {selected.student_mobile_number && <p className="text-slate-600">Mobile: {selected.student_mobile_number}</p>}
              </div>
              <div className="space-y-1">
                <p className="text-slate-500">Submission Metadata</p>
                <p className="font-semibold text-slate-900">
                  {selected.platform === 'LEETCODE' ? 'LeetCode' : 'HackerRank'} · Slot #{selected.slot_number}
                </p>
                <p className="text-slate-600">
                  Date: {selected.date} · Submitted {new Date(selected.submitted_at).toLocaleString()}
                </p>
                <div className="flex items-center gap-2 pt-0.5">
                  <StatusBadge status={selected.effective_status || selected.status} />
                  {selected.verified_by_name && (
                    <span className="text-emerald-700">by {selected.verified_by_name}</span>
                  )}
                </div>
              </div>
            </div>

            <div className="p-3.5 rounded-xl border border-slate-200 bg-white space-y-1.5">
              <p className="text-xs font-semibold text-slate-700">Problem URL</p>
              <a
                href={selected.submission_url}
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center gap-1.5 text-sm font-medium text-[#114b9a] hover:underline break-all"
              >
                {selected.submission_url}
                <ExternalLink className="h-4 w-4 shrink-0" />
              </a>
            </div>

            {selectedLockedByOther && (
              <div className="p-3 rounded-xl bg-amber-50 border border-amber-200 text-xs text-amber-900 flex items-center gap-2">
                <Lock className="h-4 w-4 shrink-0" />
                Currently locked for review by {selected.locked_by_name}. Verification actions are paused until released.
              </div>
            )}

            {selected.review_history && selected.review_history.length > 0 && (
              <div className="space-y-1.5">
                <p className="text-xs font-semibold text-slate-700">Review History</p>
                <div className="max-h-32 overflow-y-auto divide-y divide-slate-100 rounded-xl border border-slate-200 bg-slate-50/60 text-xs">
                  {selected.review_history.map((h) => (
                    <div key={h.id} className="px-3 py-2 flex items-start justify-between gap-2">
                      <div>
                        <span className="font-semibold text-slate-800">{h.event_type}</span> · {h.actor_name}
                        {h.feedback && <p className="text-slate-600 mt-0.5">{h.feedback}</p>}
                      </div>
                      <span className="text-[11px] text-slate-400 shrink-0">
                        {new Date(h.created_at).toLocaleString()}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {selected.status === 'PENDING_REVIEW' && !selectedLockedByOther ? (
              <div className="space-y-3 pt-2 border-t border-slate-200">
                <Textarea
                  label="Verification Notes / Rejection Reason"
                  rows={3}
                  placeholder="Optional note when verifying, or required rejection reason when rejecting..."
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
                    onClick={() => handleRequestDecision('CHANGES_REQUESTED')}
                    icon={<XCircle className="h-4 w-4" />}
                  >
                    Reject
                  </Button>
                  <Button
                    type="button"
                    onClick={() => handleRequestDecision('VERIFIED')}
                    icon={<CheckCircle2 className="h-4 w-4" />}
                  >
                    Accept / Verify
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
        open={Boolean(confirmDecision)}
        onClose={() => setConfirmDecision(null)}
        onConfirm={() => {
          if (confirmDecision) verifyMutation.mutate(confirmDecision);
        }}
        title={confirmDecision === 'VERIFIED' ? 'Verify Coding Submission' : 'Reject Coding Submission'}
        message={
          confirmDecision === 'VERIFIED'
            ? `Verify ${selected?.student_name}'s ${selected?.platform === 'LEETCODE' ? 'LeetCode' : 'HackerRank'} submission "${selected?.problem_title}" and count it toward coding completion?`
            : `Reject ${selected?.student_name}'s coding submission "${selected?.problem_title}" and return your feedback to the student?`
        }
        confirmLabel={confirmDecision === 'VERIFIED' ? 'Confirm Verification' : 'Confirm Rejection'}
        variant={confirmDecision === 'VERIFIED' ? 'primary' : 'danger'}
        loading={verifyMutation.isPending}
      />
      <ConfirmDialog
        open={bulkConfirmOpen}
        onClose={() => {
          if (!bulkApproveMutation.isPending) setBulkConfirmOpen(false);
        }}
        onConfirm={() => {
          if (!bulkApproveMutation.isPending && (selectAllMatching || selectedIds.length > 0)) {
            bulkApproveMutation.mutate(
              selectAllMatching ? { allMatching: true } : { ids: selectedIds }
            );
          }
        }}
        title="Approve Selected Submissions"
        message={
          selectAllMatching
            ? `Are you sure you want to approve all ${data?.count ?? 0} matching pending coding submissions across all pages?`
            : `Are you sure you want to approve ${selectedIds.length} coding submission${selectedIds.length === 1 ? '' : 's'}?`
        }
        confirmLabel="Approve Selected"
        variant="primary"
        loading={bulkApproveMutation.isPending}
      />
    </Card>
  );
}
