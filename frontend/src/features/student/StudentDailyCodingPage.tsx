import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ExternalLink, History, Send } from 'lucide-react';
import { api, extractApiError } from '../../api/client';
import { useToast } from '../../context/ToastContext';
import type { PaginatedResponse } from '../../types';
import { Button } from '../../components/ui/Button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '../../components/ui/Card';
import { Input, Select } from '../../components/ui/Input';
import { Modal } from '../../components/ui/Modal';
import { PageHeader } from '../../components/ui/PageHeader';
import { StatusBadge } from '../../components/ui/Badge';
import { DataTable, Pagination } from '../../components/ui/Table';
import { ErrorState, LoadingState } from '../../components/ui/States';

export interface CodingSlot {
  id: string | null;
  platform: 'LEETCODE' | 'HACKERRANK';
  slot_number: number;
  raw_status: string | null;
  effective_status: string;
  is_decayed: boolean;
  submission_url: string;
  submitted_at: string | null;
  verified_at: string | null;
  expires_at: string | null;
  verified_by_name: string | null;
  tutor_feedback: string;
}

export interface CodingDayDetail {
  date: string;
  timezone: string;
  today_local: string;
  is_working_day: boolean;
  is_future: boolean;
  can_submit: boolean;
  leetcode: { required: number; submitted: number; verified: number; active_verified: number; decayed: number; remaining: number };
  hackerrank: { required: number; submitted: number; verified: number; active_verified: number; decayed: number; remaining: number };
  totals: { required: number; submitted: number; verified: number; active_verified: number; decayed: number; remaining: number };
  slots: CodingSlot[];
  lifetime_stats: {
    lifetime_verified: number;
    active_verified: number;
    decayed_verified: number;
    pending_review: number;
    changes_requested: number;
    missed_slots: number;
    missed_days: number;
    decay_window_days: number;
  };
}

interface CodingHistoryItem {
  id: string;
  date: string;
  platform: string;
  slot_number: number;
  submission_url: string;
  submitted_at: string;
  status: string;
  effective_status: string;
  is_decayed: boolean;
  verified_at: string | null;
  verified_by_name: string | null;
  tutor_feedback: string;
  review_history: Array<{ id: string; event_type: string; actor_name: string; submission_url: string; feedback: string; created_at: string }>;
}

export function StudentDailyCodingPage() {
  const { notify } = useToast();
  const qc = useQueryClient();
  const [selectedDate, setSelectedDate] = useState('');
  const [slotModal, setSlotModal] = useState<CodingSlot | null>(null);
  const [urlInput, setUrlInput] = useState('');
  const [historyPage, setHistoryPage] = useState(1);
  const [platformFilter, setPlatformFilter] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [historyDetail, setHistoryDetail] = useState<CodingHistoryItem | null>(null);

  const dayQuery = useQuery({
    queryKey: ['student-coding-day', selectedDate],
    queryFn: async () => {
      const params = selectedDate ? { date: selectedDate } : {};
      return (await api.get<CodingDayDetail>('/student/coding/today/', { params })).data;
    },
  });

  const historyQuery = useQuery({
    queryKey: ['student-coding-history', historyPage, platformFilter, statusFilter],
    queryFn: async () => {
      const params: Record<string, string | number> = { page: historyPage };
      if (platformFilter) params.platform = platformFilter;
      if (statusFilter) params.status = statusFilter;
      return (await api.get<PaginatedResponse<CodingHistoryItem>>('/student/coding/history/', { params })).data;
    },
  });

  const submitMutation = useMutation({
    mutationFn: async (payload: { date: string; platform: string; slot_number: number; submission_url: string }) =>
      (await api.post('/student/coding/submit/', payload)).data,
    onSuccess: () => {
      notify('Solution submitted for manual tutor verification.', 'success');
      setSlotModal(null);
      setUrlInput('');
      qc.invalidateQueries({ queryKey: ['student-coding-day'] });
      qc.invalidateQueries({ queryKey: ['student-coding-history'] });
      qc.invalidateQueries({ queryKey: ['student-dashboard'] });
    },
    onError: (err) => notify(extractApiError(err), 'error'),
  });

  const openSlotSubmit = (slot: CodingSlot) => {
    setSlotModal(slot);
    setUrlInput(slot.submission_url || '');
  };

  const dayData = dayQuery.data;

  return (
    <div className="space-y-6">
      <PageHeader
        title="Daily Coding Tracker"
        description="Submit 3 LeetCode + 3 HackerRank solution links per working day. Tutors manually verify each submission; verified work decays after 45 days."
        actions={
          <div className="flex items-center gap-2">
            <Input
              type="date"
              value={selectedDate || dayData?.date || ''}
              onChange={(e) => setSelectedDate(e.target.value)}
              aria-label="Select coding date"
            />
          </div>
        }
      />

      {dayQuery.isLoading ? (
        <LoadingState message="Loading daily coding slots..." />
      ) : dayQuery.isError ? (
        <ErrorState message={extractApiError(dayQuery.error)} onRetry={dayQuery.refetch} />
      ) : dayData ? (
        <>
          <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
            <Card className="p-4">
              <p className="text-xs font-medium text-slate-500 uppercase">LeetCode ({dayData.date})</p>
              <p className="mt-1 text-lg font-bold text-slate-900 tabular-nums">
                {dayData.leetcode.verified} / {dayData.leetcode.required} Verified
              </p>
              <p className="text-xs text-slate-500 mt-0.5">
                {dayData.leetcode.submitted} submitted · {dayData.leetcode.remaining} remaining
              </p>
            </Card>
            <Card className="p-4">
              <p className="text-xs font-medium text-slate-500 uppercase">HackerRank ({dayData.date})</p>
              <p className="mt-1 text-lg font-bold text-slate-900 tabular-nums">
                {dayData.hackerrank.verified} / {dayData.hackerrank.required} Verified
              </p>
              <p className="text-xs text-slate-500 mt-0.5">
                {dayData.hackerrank.submitted} submitted · {dayData.hackerrank.remaining} remaining
              </p>
            </Card>
            <Card className="p-4">
              <p className="text-xs font-medium text-slate-500 uppercase">Daily Total</p>
              <p className="mt-1 text-lg font-bold text-slate-900 tabular-nums">
                {dayData.totals.verified} / {dayData.totals.required} Verified
              </p>
              <p className="text-xs text-slate-500 mt-0.5">
                Deadline: 11:59 PM ({dayData.timezone})
              </p>
            </Card>
            <Card className="p-4 bg-slate-900 text-white border-slate-900">
              <p className="text-xs font-medium text-slate-300 uppercase">45-Day Decay Window</p>
              <p className="mt-1 text-lg font-bold tabular-nums">{dayData.lifetime_stats.active_verified} Active Verified</p>
              <p className="text-xs text-slate-300 mt-0.5">
                Lifetime: {dayData.lifetime_stats.lifetime_verified} · Decayed: {dayData.lifetime_stats.decayed_verified}
              </p>
            </Card>
          </div>

          <Card>
            <CardHeader className="flex flex-row items-center justify-between">
              <div>
                <CardTitle>6 Daily Submission Slots — {dayData.date}</CardTitle>
                <CardDescription>
                  {dayData.is_working_day
                    ? dayData.is_future
                      ? 'Future working day — submissions open on that date.'
                      : dayData.date < dayData.today_local
                        ? 'Past working day — assigned unfinished problems remain open for late submission.'
                        : 'Working day — submit independent LeetCode & HackerRank links.'
                    : 'Configured non-working day — no coding obligation generated.'}
                </CardDescription>
              </div>
              <StatusBadge status={dayData.is_working_day ? 'ACTIVE' : 'NON_WORKING'} label={dayData.is_working_day ? 'Working Day' : 'Non-Working Day'} />
            </CardHeader>
            <CardContent className="grid grid-cols-1 md:grid-cols-2 gap-4">
              {dayData.slots.map((slot) => {
                const canInteract =
                  slot.effective_status === 'CHANGES_REQUESTED' ||
                  (slot.effective_status === 'NOT_SUBMITTED' && dayData.can_submit && dayData.date <= dayData.today_local) ||
                  (slot.effective_status === 'MISSED' && dayData.can_submit);
                return (
                  <div
                    key={`${slot.platform}-${slot.slot_number}`}
                    className="p-4 rounded-xl border border-slate-200 flex flex-col justify-between gap-3 bg-slate-50/40"
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <p className="text-sm font-semibold text-slate-900">
                          {slot.platform === 'LEETCODE' ? 'LeetCode' : 'HackerRank'} ·{' '}
                          {(slot as CodingSlot & { assigned_problem_label?: string }).assigned_problem_label ||
                            `Problem ${slot.slot_number}`}
                        </p>
                        {(slot as CodingSlot & { assigned_problem_url?: string | null }).assigned_problem_url ? (
                          <a
                            href={(slot as CodingSlot & { assigned_problem_url?: string }).assigned_problem_url}
                            target="_blank"
                            rel="noreferrer"
                            className="mt-1 inline-flex items-center gap-1 text-xs font-medium text-emerald-700 hover:underline break-all"
                          >
                            Open Assigned Problem
                            <ExternalLink className="h-3 w-3 shrink-0" />
                          </a>
                        ) : slot.effective_status === 'NOT_ASSIGNED' ? (
                          <p className="mt-1 text-xs text-slate-500">No problem assigned for this slot</p>
                        ) : null}
                        {slot.submission_url ? (
                          <a
                            href={slot.submission_url}
                            target="_blank"
                            rel="noreferrer"
                            className="inline-flex items-center gap-1 text-xs text-[#114b9a] hover:underline mt-1 break-all"
                          >
                            {slot.submission_url}
                            <ExternalLink className="h-3 w-3 shrink-0" />
                          </a>
                        ) : (
                          <p className="text-xs text-slate-500 mt-1">No link submitted yet</p>
                        )}
                      </div>
                      <StatusBadge
                        status={slot.effective_status}
                        label={slot.effective_status === 'MISSED' ? 'Overdue / Incomplete' : undefined}
                      />
                    </div>

                    {slot.tutor_feedback && (
                      <div className="p-2.5 rounded-lg bg-white border border-slate-200 text-xs text-slate-700">
                        <strong className="text-slate-900">Tutor feedback:</strong> {slot.tutor_feedback}
                      </div>
                    )}

                    <div className="flex items-center justify-between text-[11px] text-slate-500">
                      <span>
                        {slot.verified_at
                          ? `Verified ${new Date(slot.verified_at).toLocaleDateString()}${slot.is_decayed ? ' (Decayed after 45d)' : ''}`
                          : slot.submitted_at
                            ? `Submitted ${new Date(slot.submitted_at).toLocaleTimeString()}`
                            : slot.effective_status === 'MISSED'
                              ? 'Overdue — still open to submit'
                              : 'Awaiting submission'}
                      </span>
                      {canInteract && (
                        <Button size="sm" onClick={() => openSlotSubmit(slot)} icon={<Send className="h-3.5 w-3.5" />}>
                          {slot.effective_status === 'CHANGES_REQUESTED'
                            ? 'Resubmit'
                            : slot.effective_status === 'MISSED'
                              ? 'Submit Solution'
                              : 'Submit Link'}
                        </Button>
                      )}
                    </div>
                  </div>
                );
              })}
            </CardContent>
          </Card>
        </>
      ) : null}

      <Card>
        <CardHeader className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
          <CardTitle>Submission History</CardTitle>
          <div className="flex items-center gap-2">
            <Select
              value={platformFilter}
              onChange={(e) => {
                setPlatformFilter(e.target.value);
                setHistoryPage(1);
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
                setHistoryPage(1);
              }}
              placeholder="All Statuses"
              options={[
                { value: 'PENDING_REVIEW', label: 'Pending Review' },
                { value: 'VERIFIED', label: 'Verified' },
                { value: 'CHANGES_REQUESTED', label: 'Changes Requested' },
              ]}
            />
          </div>
        </CardHeader>
        {historyQuery.isLoading ? (
          <LoadingState />
        ) : historyQuery.isError ? (
          <ErrorState message={extractApiError(historyQuery.error)} onRetry={historyQuery.refetch} />
        ) : (
          <>
            <DataTable
              rowKey={(r) => r.id}
              data={historyQuery.data?.results || []}
              emptyTitle="No coding history yet"
              columns={[
                { key: 'date', header: 'Date', render: (r) => <span className="font-mono text-xs">{r.date}</span> },
                { key: 'slot', header: 'Slot', render: (r) => `${r.platform} #${r.slot_number}` },
                {
                  key: 'url',
                  header: 'Solution URL',
                  render: (r) => (
                    <a href={r.submission_url} target="_blank" rel="noreferrer" className="text-xs text-[#114b9a] hover:underline block max-w-xs truncate">
                      {r.submission_url}
                    </a>
                  ),
                },
                { key: 'status', header: 'Status', render: (r) => <StatusBadge status={r.effective_status} /> },
                {
                  key: 'hist',
                  header: 'Review Log',
                  className: 'text-right',
                  render: (r) => (
                    <Button size="sm" variant="ghost" onClick={() => setHistoryDetail(r)} icon={<History className="h-3.5 w-3.5" />}>
                      History ({r.review_history.length})
                    </Button>
                  ),
                },
              ]}
            />
            <Pagination page={historyPage} totalCount={historyQuery.data?.count || 0} onPageChange={setHistoryPage} />
          </>
        )}
      </Card>

      <Modal
        open={Boolean(slotModal)}
        onClose={() => setSlotModal(null)}
        title={`Submit ${slotModal?.platform === 'LEETCODE' ? 'LeetCode' : 'HackerRank'} Slot #${slotModal?.slot_number || ''}`}
        description={`Date: ${dayData?.date || ''}`}
      >
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (!slotModal || !dayData) return;
            submitMutation.mutate({
              date: dayData.date,
              platform: slotModal.platform,
              slot_number: slotModal.slot_number,
              submission_url: urlInput,
            });
          }}
          className="space-y-4"
        >
          <Input
            label="Solution / Problem URL"
            type="url"
            required
            placeholder={slotModal?.platform === 'LEETCODE' ? 'https://leetcode.com/problems/...' : 'https://www.hackerrank.com/challenges/...'}
            value={urlInput}
            onChange={(e) => setUrlInput(e.target.value)}
          />
          <div className="flex justify-end gap-2">
            <Button variant="outline" type="button" onClick={() => setSlotModal(null)}>Cancel</Button>
            <Button type="submit" loading={submitMutation.isPending}>Submit for Verification</Button>
          </div>
        </form>
      </Modal>

      <Modal open={Boolean(historyDetail)} onClose={() => setHistoryDetail(null)} title="Submission Review Timeline">
        {historyDetail && (
          <div className="space-y-3">
            {historyDetail.review_history.map((ev) => (
              <div key={ev.id} className="p-3 rounded-xl border border-slate-200 text-xs space-y-1">
                <div className="flex items-center justify-between">
                  <StatusBadge status={ev.event_type} />
                  <span className="text-slate-400">{new Date(ev.created_at).toLocaleString()}</span>
                </div>
                <p className="text-slate-700">Actor: <strong>{ev.actor_name}</strong></p>
                <p className="text-[#114b9a] break-all">{ev.submission_url}</p>
                {ev.feedback && <p className="text-slate-600">Feedback: {ev.feedback}</p>}
              </div>
            ))}
          </div>
        )}
      </Modal>
    </div>
  );
}
