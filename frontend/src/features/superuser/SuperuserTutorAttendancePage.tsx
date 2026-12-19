import { useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { CalendarDays, CheckCircle2, ChevronLeft, ChevronRight, Eye, XCircle } from 'lucide-react';
import { api, extractApiError } from '../../api/client';
import { useToast } from '../../context/ToastContext';
import { StatusBadge } from '../../components/ui/Badge';
import { Button } from '../../components/ui/Button';
import { Card, CardContent, CardHeader, CardTitle, StatCard } from '../../components/ui/Card';
import { Textarea } from '../../components/ui/Input';
import { Modal } from '../../components/ui/Modal';
import { PageHeader } from '../../components/ui/PageHeader';
import { ErrorState, LoadingState } from '../../components/ui/States';

interface AdminTutorSubmission {
  id: string;
  tutor_id: string;
  tutor_name: string;
  tutor_email: string;
  batch_id: string;
  batch_name: string;
  batch_code: string;
  date: string;
  session_type: string;
  activity_plan: string;
  status: string;
  submitted_at: string;
  reviewed_by_name: string | null;
  reviewed_at: string | null;
  review_reason: string;
  photo_evidence?: {
    id: string;
    original_filename: string;
    expires_at: string;
    photo_available: boolean;
    photo_expired: boolean;
  } | null;
}

const MONTH_NAMES = [
  'January', 'February', 'March', 'April', 'May', 'June',
  'July', 'August', 'September', 'October', 'November', 'December',
];

export function SuperuserTutorAttendancePage() {
  const { notify } = useToast();
  const qc = useQueryClient();
  const todayIso = new Date().toLocaleDateString('en-CA');
  const [year, setYear] = useState(() => new Date().getFullYear());
  const [month, setMonth] = useState(() => new Date().getMonth() + 1);
  const [selectedDate, setSelectedDate] = useState(todayIso);

  const [reviewTarget, setReviewTarget] = useState<AdminTutorSubmission | null>(null);
  const [photoUrl, setPhotoUrl] = useState<string | null>(null);
  const [photoError, setPhotoError] = useState('');
  const [rejectReason, setRejectReason] = useState('');

  const listQuery = useQuery({
    queryKey: ['admin-tutor-attendance-submissions'],
    queryFn: async () => (await api.get<AdminTutorSubmission[]>('/admin/attendance/tutor-submissions/')).data,
  });

  const reviewMutation = useMutation({
    mutationFn: async ({ id, decision, reason }: { id: string; decision: 'APPROVED' | 'REJECTED'; reason: string }) =>
      (await api.post(`/admin/attendance/tutor-submissions/${id}/review/`, { decision, reason })).data,
    onSuccess: () => {
      notify('Tutor attendance decision saved.', 'success');
      setReviewTarget(null);
      qc.invalidateQueries({ queryKey: ['admin-tutor-attendance-submissions'] });
    },
    onError: (err) => notify(extractApiError(err), 'error'),
  });

  const openReview = async (sub: AdminTutorSubmission) => {
    setReviewTarget(sub);
    setPhotoUrl(null);
    setPhotoError('');
    setRejectReason('');
    if (sub.photo_evidence?.photo_available) {
      try {
        const res = await api.get<{ url: string }>(`/admin/attendance/tutor-submissions/${sub.id}/photo/`);
        setPhotoUrl(res.data.url);
      } catch (err) {
        setPhotoError(extractApiError(err));
      }
    } else {
      setPhotoError('Attendance photograph has expired (36-hour retention) and is no longer available.');
    }
  };

  const monthPrefix = `${year}-${String(month).padStart(2, '0')}`;
  const items = Array.isArray(listQuery.data) ? listQuery.data : [];

  const monthItems = useMemo(
    () => items.filter((s) => s.date.startsWith(monthPrefix)),
    [items, monthPrefix]
  );

  const byDate = useMemo(() => {
    const map: Record<string, AdminTutorSubmission[]> = {};
    for (const s of monthItems) {
      (map[s.date] ??= []).push(s);
    }
    return map;
  }, [monthItems]);

  const summary = useMemo(() => {
    let pending = 0;
    let approved = 0;
    let rejected = 0;
    let expired = 0;
    for (const s of monthItems) {
      if (s.status === 'PENDING_VERIFICATION') pending += 1;
      else if (s.status === 'APPROVED') approved += 1;
      else if (s.status === 'REJECTED') rejected += 1;
      else if (s.status === 'EXPIRED_EVIDENCE') expired += 1;
    }
    return { total: monthItems.length, pending, approved, rejected, expired };
  }, [monthItems]);

  const daysInMonth = new Date(year, month, 0).getDate();
  const firstWeekday = new Date(year, month - 1, 1).getDay();
  const dayRecords = items.filter((s) => s.date === selectedDate);

  const prevMonth = () => {
    if (month === 1) {
      setYear((y) => y - 1);
      setMonth(12);
    } else {
      setMonth((m) => m - 1);
    }
  };

  const nextMonth = () => {
    if (month === 12) {
      setYear((y) => y + 1);
      setMonth(1);
    } else {
      setMonth((m) => m + 1);
    }
  };

  const goToday = () => {
    const now = new Date();
    setYear(now.getFullYear());
    setMonth(now.getMonth() + 1);
    setSelectedDate(todayIso);
  };

  return (
    <div className="space-y-6">
      <PageHeader
        title="Tutor Attendance"
        description="Monthly tutor attendance calendar, daily activity plans, and manual photograph verification."
      />

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
        <StatCard label="Month Submissions" value={summary.total} icon={<CalendarDays className="h-5 w-5" />} />
        <StatCard label="Pending Verification" value={summary.pending} />
        <StatCard label="Approved" value={summary.approved} />
        <StatCard label="Rejected" value={summary.rejected} />
        <StatCard label="Expired Evidence" value={summary.expired} />
      </div>

      {listQuery.isLoading ? (
        <LoadingState message="Loading tutor attendance..." />
      ) : listQuery.isError ? (
        <ErrorState message={extractApiError(listQuery.error)} onRetry={listQuery.refetch} />
      ) : (
        <div className="grid gap-6 lg:grid-cols-5">
          <Card className="lg:col-span-3">
            <CardHeader className="flex flex-row items-center justify-between gap-2">
              <CardTitle>
                {MONTH_NAMES[month - 1]} {year}
              </CardTitle>
              <div className="flex items-center gap-1.5">
                <Button size="sm" variant="outline" onClick={prevMonth} icon={<ChevronLeft className="h-4 w-4" />}>
                  Prev
                </Button>
                <Button size="sm" variant="outline" onClick={goToday}>
                  Today
                </Button>
                <Button size="sm" variant="outline" onClick={nextMonth} icon={<ChevronRight className="h-4 w-4" />}>
                  Next
                </Button>
              </div>
            </CardHeader>
            <CardContent>
              <div className="grid grid-cols-7 gap-1.5 text-center text-[11px] font-semibold text-slate-500 mb-2">
                {['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'].map((d) => (
                  <div key={d}>{d}</div>
                ))}
              </div>
              <div className="grid grid-cols-7 gap-1.5">
                {Array.from({ length: firstWeekday }).map((_, idx) => (
                  <div key={`empty-${idx}`} className="h-14 rounded-lg bg-slate-50/50" />
                ))}
                {Array.from({ length: daysInMonth }).map((_, idx) => {
                  const day = idx + 1;
                  const iso = `${monthPrefix}-${String(day).padStart(2, '0')}`;
                  const recs = byDate[iso] || [];
                  const isSelected = iso === selectedDate;
                  const hasPending = recs.some((r) => r.status === 'PENDING_VERIFICATION');
                  const hasRejected = recs.some((r) => r.status === 'REJECTED');
                  const hasApproved = recs.some((r) => r.status === 'APPROVED');

                  return (
                    <button
                      key={iso}
                      type="button"
                      onClick={() => setSelectedDate(iso)}
                      className={`h-14 rounded-xl border p-1.5 text-left transition cursor-pointer flex flex-col justify-between ${
                        isSelected
                          ? 'border-slate-900 bg-slate-900 text-white'
                          : recs.length > 0
                            ? 'border-slate-200 bg-white hover:bg-slate-50'
                            : 'border-slate-100 bg-slate-50/40 text-slate-400 hover:bg-slate-50'
                      }`}
                    >
                      <span className="text-xs font-semibold">{day}</span>
                      {recs.length > 0 && (
                        <div className="flex items-center gap-1">
                          <span className="text-[10px] font-medium">{recs.length}</span>
                          {hasPending && <span className="h-2 w-2 rounded-full bg-amber-400" />}
                          {hasApproved && <span className="h-2 w-2 rounded-full bg-emerald-500" />}
                          {hasRejected && <span className="h-2 w-2 rounded-full bg-rose-500" />}
                        </div>
                      )}
                    </button>
                  );
                })}
              </div>
            </CardContent>
          </Card>

          <Card className="lg:col-span-2">
            <CardHeader>
              <CardTitle>Submissions on {selectedDate}</CardTitle>
            </CardHeader>
            <CardContent className="space-y-3">
              {dayRecords.length === 0 ? (
                <p className="text-xs text-slate-500">No tutor attendance submissions for {selectedDate}.</p>
              ) : (
                dayRecords.map((s) => (
                  <div key={s.id} className="rounded-xl border border-slate-200 bg-slate-50/70 p-3 space-y-2 text-xs">
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <p className="font-semibold text-slate-900">{s.tutor_name}</p>
                        <p className="text-slate-500">
                          {s.batch_name} ({s.batch_code}) · {s.session_type}
                        </p>
                        <p className="text-[11px] text-slate-400">
                          Submitted: {new Date(s.submitted_at).toLocaleTimeString()}
                        </p>
                      </div>
                      <StatusBadge status={s.status} />
                    </div>
                    <p className="text-slate-700 whitespace-pre-line">{s.activity_plan}</p>
                    {s.review_reason && (
                      <p className="text-slate-600">
                        <strong>Review Note:</strong> {s.review_reason}
                      </p>
                    )}
                    <div className="flex justify-end">
                      <Button
                        size="sm"
                        variant="outline"
                        icon={<Eye className="h-3.5 w-3.5" />}
                        onClick={() => openReview(s)}
                      >
                        Review &amp; Photo
                      </Button>
                    </div>
                  </div>
                ))
              )}
            </CardContent>
          </Card>
        </div>
      )}

      <Modal
        open={Boolean(reviewTarget)}
        onClose={() => setReviewTarget(null)}
        title={reviewTarget ? `Tutor Attendance Review — ${reviewTarget.tutor_name}` : 'Review'}
        description={reviewTarget ? `${reviewTarget.batch_name} · ${reviewTarget.date} (${reviewTarget.session_type})` : undefined}
        maxWidth="max-w-xl"
      >
        {reviewTarget && (
          <div className="space-y-4 text-xs">
            <div className="rounded-xl border border-slate-200 bg-slate-50 p-3 space-y-1">
              <p><strong>Status:</strong> {reviewTarget.status}</p>
              <p><strong>Planned Activities:</strong> {reviewTarget.activity_plan}</p>
              {reviewTarget.reviewed_by_name && (
                <p>
                  <strong>Reviewed By:</strong> {reviewTarget.reviewed_by_name}{' '}
                  {reviewTarget.reviewed_at ? `(${new Date(reviewTarget.reviewed_at).toLocaleString()})` : ''}
                </p>
              )}
              {reviewTarget.review_reason && (
                <p><strong>Decision Note:</strong> {reviewTarget.review_reason}</p>
              )}
            </div>

            {photoUrl ? (
              <div className="overflow-hidden rounded-xl border border-slate-200 bg-slate-900">
                <img src={photoUrl} alt="Tutor attendance evidence" className="max-h-72 w-full object-contain" />
              </div>
            ) : (
              <div className="rounded-xl border border-amber-200 bg-amber-50 p-3 text-amber-900">
                {photoError || 'Photograph unavailable.'}
              </div>
            )}

            <Textarea
              label="Review Note / Rejection Reason"
              rows={2}
              placeholder="Required when rejecting..."
              value={rejectReason}
              onChange={(e) => setRejectReason(e.target.value)}
            />

            <div className="flex justify-end gap-2">
              <Button
                variant="danger"
                size="sm"
                disabled={!rejectReason.trim()}
                loading={reviewMutation.isPending}
                onClick={() =>
                  reviewMutation.mutate({ id: reviewTarget.id, decision: 'REJECTED', reason: rejectReason.trim() })
                }
                icon={<XCircle className="h-4 w-4" />}
              >
                Reject
              </Button>
              <Button
                size="sm"
                loading={reviewMutation.isPending}
                onClick={() =>
                  reviewMutation.mutate({ id: reviewTarget.id, decision: 'APPROVED', reason: rejectReason.trim() })
                }
                icon={<CheckCircle2 className="h-4 w-4" />}
              >
                Approve Attendance
              </Button>
            </div>
          </div>
        )}
      </Modal>
    </div>
  );
}
