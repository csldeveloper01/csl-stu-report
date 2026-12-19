import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Camera, CheckCircle2, Clock } from 'lucide-react';
import { api, extractApiError } from '../../api/client';
import { useToast } from '../../context/ToastContext';
import { Button } from '../ui/Button';
import { Card, CardContent, CardHeader, CardTitle } from '../ui/Card';
import { DragDropFileUpload } from '../ui/DragDropFileUpload';
import { StatusBadge } from '../ui/Badge';
import { Textarea } from '../ui/Input';

interface UploadedPhotoResponse {
  id: string;
  original_filename: string;
  content_type: string;
  file_size: number;
  uploaded_at: string;
  expires_at: string;
}

interface TutorSubmissionItem {
  id: string;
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

export function TutorAttendancePhotoSection({
  batchId,
  date,
  sessionType,
}: {
  batchId: string;
  date: string;
  sessionType: 'MORNING' | 'AFTERNOON';
}) {
  const { notify } = useToast();
  const qc = useQueryClient();
  const [photoFiles, setPhotoFiles] = useState<File[]>([]);
  const [uploadProgress, setUploadProgress] = useState<number | null>(null);
  const [uploadedPhoto, setUploadedPhoto] = useState<UploadedPhotoResponse | null>(null);
  const [activityPlan, setActivityPlan] = useState('');

  const submissionsQuery = useQuery({
    queryKey: ['tutor-attendance-submissions'],
    queryFn: async () => (await api.get<TutorSubmissionItem[]>('/tutor/attendance/submissions/')).data,
  });

  const uploadMutation = useMutation({
    mutationFn: async (fileToUpload: File) => {
      const fd = new FormData();
      fd.append('photo', fileToUpload);
      if (batchId) fd.append('batch_id', batchId);
      if (date) fd.append('date', date);
      setUploadProgress(0);
      return (
        await api.post<UploadedPhotoResponse>('/tutor/attendance/photo-upload/', fd, {
          headers: { 'Content-Type': 'multipart/form-data' },
          onUploadProgress: (evt) => {
            if (evt.total) {
              setUploadProgress(Math.round((evt.loaded * 100) / evt.total));
            }
          },
        })
      ).data;
    },
    onSuccess: (res) => {
      setUploadProgress(100);
      setUploadedPhoto(res);
      notify('Attendance photograph uploaded (retained for 36 hours).', 'success');
    },
    onError: (err) => {
      setUploadProgress(null);
      setUploadedPhoto(null);
      notify(extractApiError(err), 'error');
    },
  });

  const submitMutation = useMutation({
    mutationFn: async () =>
      (
        await api.post('/tutor/attendance/submissions/', {
          batch_id: batchId,
          date,
          session_type: sessionType,
          activity_plan: activityPlan.trim(),
          photo_evidence_id: uploadedPhoto!.id,
        })
      ).data,
    onSuccess: () => {
      notify('Tutor attendance submitted for manual Super Admin verification.', 'success');
      setPhotoFiles([]);
      setUploadedPhoto(null);
      setUploadProgress(null);
      setActivityPlan('');
      qc.invalidateQueries({ queryKey: ['tutor-attendance-submissions'] });
    },
    onError: (err) => notify(extractApiError(err), 'error'),
  });

  const currentSubmitted = (submissionsQuery.data || []).find(
    (s) => s.date === date && s.session_type === sessionType
  );

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2 text-base">
          <Camera className="h-4 w-4 text-indigo-600" />
          Tutor Daily Attendance &amp; Photograph Evidence
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        {currentSubmitted ? (
          <div className="rounded-xl border border-slate-200 bg-slate-50 p-3.5 text-xs space-y-1.5">
            <div className="flex items-center justify-between gap-2">
              <span className="font-semibold text-slate-900">
                {currentSubmitted.batch_name} · {currentSubmitted.date} ({currentSubmitted.session_type})
              </span>
              <StatusBadge status={currentSubmitted.status} />
            </div>
            <p className="text-slate-600">Activity: {currentSubmitted.activity_plan}</p>
            {currentSubmitted.review_reason && (
              <p className="text-slate-700">
                <strong>Admin Note:</strong> {currentSubmitted.review_reason}
              </p>
            )}
          </div>
        ) : (
          <div className="space-y-3">
            <DragDropFileUpload
              label="Attendance Photograph (JPEG, PNG, WebP · max 5 MB · auto-deleted after 36 hours)"
              hint="Drag & drop your photo, browse, or take a photo on mobile"
              accept="image/jpeg,image/png,image/webp"
              allowedExtensions={['jpg', 'jpeg', 'png', 'webp']}
              maxSizeMb={5}
              capture="environment"
              files={photoFiles}
              onFilesChange={(next) => {
                setPhotoFiles(next);
                setUploadedPhoto(null);
                setUploadProgress(null);
                if (next[0]) uploadMutation.mutate(next[0]);
              }}
              progress={uploadProgress}
              status={
                uploadMutation.isPending
                  ? 'uploading'
                  : uploadMutation.isError
                    ? 'error'
                    : uploadedPhoto
                      ? 'success'
                      : 'idle'
              }
              statusMessage={
                uploadMutation.isError
                  ? extractApiError(uploadMutation.error)
                  : uploadedPhoto
                    ? `Uploaded securely (${uploadedPhoto.original_filename}). Expires in 36h.`
                    : undefined
              }
              onRetry={() => {
                if (photoFiles[0]) uploadMutation.mutate(photoFiles[0]);
              }}
            />

            <Textarea
              label="Daily Activity Selection / Session Plan *"
              rows={2}
              placeholder="Describe the session activity, topics covered, or coding lab plan..."
              value={activityPlan}
              onChange={(e) => setActivityPlan(e.target.value)}
            />

            <div className="flex items-center justify-between gap-3">
              <span className="inline-flex items-center gap-1 text-[11px] text-slate-500">
                <Clock className="h-3.5 w-3.5" />
                Requires manual Super Admin verification
              </span>
              <Button
                size="sm"
                disabled={!batchId || !uploadedPhoto || activityPlan.trim().length < 3}
                loading={submitMutation.isPending}
                onClick={() => submitMutation.mutate()}
                icon={<CheckCircle2 className="h-4 w-4" />}
              >
                Submit Tutor Attendance
              </Button>
            </div>
          </div>
        )}
      </CardContent>
    </Card>
  );
}
