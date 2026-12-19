import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { CheckCircle2, Eye, XCircle } from 'lucide-react';
import { api, extractApiError } from '../../api/client';
import { useToast } from '../../context/ToastContext';
import { StatusBadge } from '../ui/Badge';
import { Button } from '../ui/Button';
import { Textarea } from '../ui/Input';
import { Modal } from '../ui/Modal';
import { ErrorState, LoadingState } from '../ui/States';

interface AdminTutorSubmission {
  id: string;
  tutor_name: string;
  tutor_email: string;
  batch_name: string;
  batch_code: string;
  date: string;
  session_type: string;
  activity_plan: string;
  status: string;
  submitted_at: string;
  review_reason: string;
  photo_evidence?: {
    id: string;
    original_filename: string;
    expires_at: string;
    photo_available: boolean;
    photo_expired: boolean;
  } | null;
}

export function TutorAttendanceReviewSection() {
  const { notify } = useToast();
  const qc = useQueryClient();
  const [selected, setSelected] = useState<AdminTutorSubmission | null>(null);
  const [photoUrl, setPhotoUrl] = useState<string | null>(null);
  const [photoError, setPhotoError] = useState('');
  const [rejectReason, setRejectReason] = useState('');

  const listQuery = useQuery({
    queryKey: ['admin-tutor-attendance-submissions'],
    queryFn: async () => (await api.get<AdminTutorSubmission[]>('/admin/attendance/tutor-submissions/')).data,
  });

  const openSubmission = async (sub: AdminTutorSubmission) => {
    setSelected(sub);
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

  const reviewMutation = useMutation({
    mutationFn: async ({ id, decision, reason }: { id: string; decision: 'APPROVED' | 'REJECTED'; reason: string }) =>
      (await api.post(`/admin/attendance/tutor-submissions/${id}/review/`, { decision, reason })).data,
    onSuccess: () => {
      notify('Tutor attendance decision saved.', 'success');
      setSelected(null);
      qc.invalidateQueries({ queryKey: ['admin-tutor-attendance-submissions'] });
    },
    onError: (err) => notify(extractApiError(err), 'error'),
  });

  if (listQuery.isLoading) return <LoadingState message="Loading tutor attendance submissions..." />;
  if (listQuery.isError) return <ErrorState message={extractApiError(listQuery.error)} onRetry={listQuery.refetch} />;

  const items = Array.isArray(listQuery.data) ? listQuery.data : [];
  if (items.length === 0) {
    return <p className="text-xs text-slate-500">No tutor attendance submissions recorded yet.</p>;
  }

  return (
    <>
      <div className="space-y-2">
        {items.slice(0, 10).map((s) => (
          <div
            key={s.id}
            className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-slate-50/70 px-3.5 py-2.5 text-xs"
          >
            <div>
              <p className="font-semibold text-slate-900">
                {s.tutor_name} · {s.batch_name} ({s.batch_code})
              </p>
              <p className="text-slate-500">
                {s.date} · {s.session_type} · {s.activity_plan.slice(0, 80)}
              </p>
            </div>
            <div className="flex items-center gap-2">
              <StatusBadge status={s.status} />
              <Button size="sm" variant="outline" icon={<Eye className="h-3.5 w-3.5" />} onClick={() => openSubmission(s)}>
                Review
              </Button>
            </div>
          </div>
        ))}
      </div>

      <Modal
        open={Boolean(selected)}
        onClose={() => setSelected(null)}
        title={selected ? `Tutor Attendance Review — ${selected.tutor_name}` : 'Review'}
        description={selected ? `${selected.batch_name} · ${selected.date} (${selected.session_type})` : undefined}
        maxWidth="max-w-xl"
      >
        {selected && (
          <div className="space-y-4 text-xs">
            <div className="rounded-xl border border-slate-200 bg-slate-50 p-3 space-y-1">
              <p><strong>Status:</strong> {selected.status}</p>
              <p><strong>Activity Plan:</strong> {selected.activity_plan}</p>
              {selected.review_reason && (
                <p><strong>Previous Decision Note:</strong> {selected.review_reason}</p>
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
                onClick={() => reviewMutation.mutate({ id: selected.id, decision: 'REJECTED', reason: rejectReason.trim() })}
                icon={<XCircle className="h-4 w-4" />}
              >
                Reject
              </Button>
              <Button
                size="sm"
                loading={reviewMutation.isPending}
                onClick={() => reviewMutation.mutate({ id: selected.id, decision: 'APPROVED', reason: rejectReason.trim() })}
                icon={<CheckCircle2 className="h-4 w-4" />}
              >
                Approve Attendance
              </Button>
            </div>
          </div>
        )}
      </Modal>
    </>
  );
}
