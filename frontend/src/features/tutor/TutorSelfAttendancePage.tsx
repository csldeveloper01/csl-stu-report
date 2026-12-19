import { useEffect, useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Camera, CheckCircle2, ChevronLeft, ChevronRight, Clock } from 'lucide-react';
import { api, extractApiError } from '../../api/client';
import { useToast } from '../../context/ToastContext';
import type { Batch } from '../../types';
import { StatusBadge } from '../../components/ui/Badge';
import { Button } from '../../components/ui/Button';
import { Card, CardContent, CardHeader, CardTitle } from '../../components/ui/Card';
import { DragDropFileUpload } from '../../components/ui/DragDropFileUpload';
import { Input, Select, Textarea } from '../../components/ui/Input';
import { PageHeader } from '../../components/ui/PageHeader';
import { ErrorState, LoadingState } from '../../components/ui/States';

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
  batch_id: string;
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

interface CourseItem {
  id: string;
  title: string;
  topics?: Array<{ id: string; title: string }>;
}

const MONTH_NAMES = [
  'January', 'February', 'March', 'April', 'May', 'June',
  'July', 'August', 'September', 'October', 'November', 'December',
];

export function TutorSelfAttendancePage() {
  const { notify } = useToast();
  const qc = useQueryClient();
  const todayIso = new Date().toLocaleDateString('en-CA');

  const [selectedBatchId, setSelectedBatchId] = useState('');
  const [selectedDate, setSelectedDate] = useState(todayIso);
  const [sessionType, setSessionType] = useState<'MORNING' | 'AFTERNOON'>('MORNING');

  // Photo upload state
  const [photoFiles, setPhotoFiles] = useState<File[]>([]);
  const [uploadProgress, setUploadProgress] = useState<number | null>(null);
  const [uploadedPhoto, setUploadedPhoto] = useState<UploadedPhotoResponse | null>(null);

  // Daily activity planning state
  const [selectedCourseIds, setSelectedCourseIds] = useState<string[]>([]);
  const [selectedTopicTitles, setSelectedTopicTitles] = useState<string[]>([]);
  const [assessmentWork, setAssessmentWork] = useState('');
  const [projectWork, setProjectWork] = useState('');
  const [activityNotes, setActivityNotes] = useState('');

  // Calendar state
  const [calYear, setCalYear] = useState(() => new Date().getFullYear());
  const [calMonth, setCalMonth] = useState(() => new Date().getMonth() + 1);
  const [inspectedDate, setInspectedDate] = useState(todayIso);

  const batchesQuery = useQuery({
    queryKey: ['tutor-batches'],
    queryFn: async () => {
      const res = (await api.get<Batch[] | { results?: Batch[] }>('/tutor/batches/')).data;
      return Array.isArray(res) ? res : Array.isArray(res?.results) ? res.results : [];
    },
  });

  const batches = Array.isArray(batchesQuery.data) ? batchesQuery.data : [];

  useEffect(() => {
    if (!selectedBatchId && batches.length > 0) {
      setSelectedBatchId(batches[0].id);
    }
  }, [batches, selectedBatchId]);

  const coursesQuery = useQuery({
    queryKey: ['tutor-courses'],
    queryFn: async () => {
      const res = (await api.get<CourseItem[] | { results?: CourseItem[] }>('/tutor/courses/')).data;
      return Array.isArray(res) ? res : Array.isArray(res?.results) ? res.results : [];
    },
  });

  const courses = Array.isArray(coursesQuery.data) ? coursesQuery.data : [];

  const submissionsQuery = useQuery({
    queryKey: ['tutor-attendance-submissions'],
    queryFn: async () => {
      const res = (await api.get<TutorSubmissionItem[] | { results?: TutorSubmissionItem[] }>('/tutor/attendance/submissions/')).data;
      return Array.isArray(res) ? res : Array.isArray(res?.results) ? res.results : [];
    },
  });

  const uploadMutation = useMutation({
    mutationFn: async (fileToUpload: File) => {
      const fd = new FormData();
      fd.append('photo', fileToUpload);
      if (selectedBatchId) fd.append('batch_id', selectedBatchId);
      if (selectedDate) fd.append('date', selectedDate);
      setUploadProgress(0);
      return (
        await api.post<UploadedPhotoResponse>('/tutor/attendance/photo-upload/', fd, {
          headers: { 'Content-Type': 'multipart/form-data' },
          onUploadProgress: (evt) => {
            if (evt.total) setUploadProgress(Math.round((evt.loaded * 100) / evt.total));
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

  const buildActivityPlan = () => {
    const parts: string[] = [];
    const courseNames = courses
      .filter((c) => selectedCourseIds.includes(c.id))
      .map((c) => c.title);
    if (courseNames.length > 0) parts.push(`Courses: ${courseNames.join(', ')}`);
    if (selectedTopicTitles.length > 0) parts.push(`Topics: ${selectedTopicTitles.join(', ')}`);
    if (assessmentWork.trim()) parts.push(`Assessment: ${assessmentWork.trim()}`);
    if (projectWork.trim()) parts.push(`Project: ${projectWork.trim()}`);
    if (activityNotes.trim()) parts.push(`Notes: ${activityNotes.trim()}`);
    return parts.join(' | ');
  };

  const submitMutation = useMutation({
    mutationFn: async () =>
      (
        await api.post('/tutor/attendance/submissions/', {
          batch_id: selectedBatchId,
          date: selectedDate,
          session_type: sessionType,
          activity_plan: buildActivityPlan(),
          photo_evidence_id: uploadedPhoto!.id,
        })
      ).data,
    onSuccess: () => {
      notify('Tutor attendance submitted for manual Super Admin verification.', 'success');
      setPhotoFiles([]);
      setUploadedPhoto(null);
      setUploadProgress(null);
      setSelectedCourseIds([]);
      setSelectedTopicTitles([]);
      setAssessmentWork('');
      setProjectWork('');
      setActivityNotes('');
      qc.invalidateQueries({ queryKey: ['tutor-attendance-submissions'] });
    },
    onError: (err) => notify(extractApiError(err), 'error'),
  });

  const availableTopics = useMemo(() => {
    const list: Array<{ id: string; title: string }> = [];
    for (const c of courses) {
      if (selectedCourseIds.includes(c.id) && Array.isArray(c.topics)) {
        for (const t of c.topics) list.push(t);
      }
    }
    return list;
  }, [courses, selectedCourseIds]);

  const submissions = Array.isArray(submissionsQuery.data) ? submissionsQuery.data : [];
  const monthPrefix = `${calYear}-${String(calMonth).padStart(2, '0')}`;
  const byDate = useMemo(() => {
    const map: Record<string, TutorSubmissionItem[]> = {};
    for (const s of submissions) {
      if (s.date.startsWith(monthPrefix)) {
        (map[s.date] ??= []).push(s);
      }
    }
    return map;
  }, [submissions, monthPrefix]);

  const daysInMonth = new Date(calYear, calMonth, 0).getDate();
  const firstWeekday = new Date(calYear, calMonth - 1, 1).getDay();
  const inspectedRecords = submissions.filter((s) => s.date === inspectedDate);
  const canSubmit = Boolean(selectedBatchId && uploadedPhoto && buildActivityPlan().trim().length >= 3);

  return (
    <div className="space-y-6">
      <PageHeader
        title="Tutor Attendance"
        description="Submit daily attendance photograph evidence, plan daily teaching activities, and review your attendance history."
      />

      {batchesQuery.isLoading ? (
        <LoadingState message="Loading assigned batches..." />
      ) : batchesQuery.isError ? (
        <ErrorState message={extractApiError(batchesQuery.error)} onRetry={batchesQuery.refetch} />
      ) : (
        <div className="grid gap-6 lg:grid-cols-2">
          {/* A & B: Daily Attendance Submission + Activity Planning */}
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2 text-base">
                <Camera className="h-4 w-4 text-indigo-600" />
                Daily Attendance &amp; Activity Plan
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-4">
              <div className="grid gap-3 sm:grid-cols-3">
                <Select
                  label="Assigned Batch"
                  value={selectedBatchId}
                  onChange={(e) => setSelectedBatchId(e.target.value)}
                  options={batches.map((b) => ({
                    value: b.id,
                    label: `${b.name} (${b.code})`,
                  }))}
                />
                <Input
                  label="Date"
                  type="date"
                  value={selectedDate}
                  onChange={(e) => setSelectedDate(e.target.value)}
                />
                <Select
                  label="Session"
                  value={sessionType}
                  onChange={(e) => setSessionType(e.target.value as 'MORNING' | 'AFTERNOON')}
                  options={[
                    { value: 'MORNING', label: 'Morning' },
                    { value: 'AFTERNOON', label: 'Afternoon' },
                  ]}
                />
              </div>

              <DragDropFileUpload
                label="Attendance Photograph (JPEG, PNG, WebP · max 5 MB · 36h retention)"
                hint="Drag & drop your photo, browse, or capture on mobile"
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

              <div className="space-y-3 border-t border-slate-100 pt-3">
                <p className="text-xs font-semibold text-slate-800">Daily Activity Planning</p>
                {courses.length > 0 && (
                  <div className="space-y-1.5">
                    <label className="block text-xs font-medium text-slate-700">Assigned Courses</label>
                    <div className="flex flex-wrap gap-1.5">
                      {courses.map((c) => {
                        const checked = selectedCourseIds.includes(c.id);
                        return (
                          <button
                            key={c.id}
                            type="button"
                            onClick={() =>
                              setSelectedCourseIds((prev) =>
                                checked ? prev.filter((id) => id !== c.id) : [...prev, c.id]
                              )
                            }
                            className={`rounded-lg border px-2.5 py-1 text-xs font-medium transition cursor-pointer ${
                              checked
                                ? 'border-slate-900 bg-slate-900 text-white'
                                : 'border-slate-200 bg-white text-slate-700 hover:bg-slate-50'
                            }`}
                          >
                            {c.title}
                          </button>
                        );
                      })}
                    </div>
                  </div>
                )}

                {availableTopics.length > 0 && (
                  <div className="space-y-1.5">
                    <label className="block text-xs font-medium text-slate-700">Topics</label>
                    <div className="flex flex-wrap gap-1.5">
                      {availableTopics.map((t) => {
                        const checked = selectedTopicTitles.includes(t.title);
                        return (
                          <button
                            key={t.id}
                            type="button"
                            onClick={() =>
                              setSelectedTopicTitles((prev) =>
                                checked ? prev.filter((x) => x !== t.title) : [...prev, t.title]
                              )
                            }
                            className={`rounded-lg border px-2.5 py-1 text-xs transition cursor-pointer ${
                              checked
                                ? 'border-indigo-600 bg-indigo-50 text-indigo-800 font-medium'
                                : 'border-slate-200 bg-white text-slate-600 hover:bg-slate-50'
                            }`}
                          >
                            {t.title}
                          </button>
                        );
                      })}
                    </div>
                  </div>
                )}

                <div className="grid gap-3 sm:grid-cols-2">
                  <Input
                    label="Assessment Work (Optional)"
                    placeholder="e.g. Weekly Coding Quiz 2"
                    value={assessmentWork}
                    onChange={(e) => setAssessmentWork(e.target.value)}
                  />
                  <Input
                    label="Project Work (Optional)"
                    placeholder="e.g. API Integration Review"
                    value={projectWork}
                    onChange={(e) => setProjectWork(e.target.value)}
                  />
                </div>

                <Textarea
                  label="Activity Description"
                  rows={2}
                  placeholder="Describe today's teaching plan or session notes..."
                  value={activityNotes}
                  onChange={(e) => setActivityNotes(e.target.value)}
                />
              </div>

              <div className="flex items-center justify-between gap-3 pt-1">
                <span className="inline-flex items-center gap-1 text-[11px] text-slate-500">
                  <Clock className="h-3.5 w-3.5" />
                  Verified manually by Super Admin
                </span>
                <Button
                  disabled={!canSubmit}
                  loading={submitMutation.isPending}
                  onClick={() => submitMutation.mutate()}
                  icon={<CheckCircle2 className="h-4 w-4" />}
                >
                  Submit Tutor Attendance
                </Button>
              </div>
            </CardContent>
          </Card>

          {/* C: Tutor Attendance Calendar & History */}
          <Card>
            <CardHeader className="flex flex-row items-center justify-between gap-2">
              <CardTitle>
                Attendance History — {MONTH_NAMES[calMonth - 1]} {calYear}
              </CardTitle>
              <div className="flex items-center gap-1.5">
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() =>
                    calMonth === 1 ? (setCalYear((y) => y - 1), setCalMonth(12)) : setCalMonth((m) => m - 1)
                  }
                  icon={<ChevronLeft className="h-4 w-4" />}
                >
                  Prev
                </Button>
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() =>
                    calMonth === 12 ? (setCalYear((y) => y + 1), setCalMonth(1)) : setCalMonth((m) => m + 1)
                  }
                  icon={<ChevronRight className="h-4 w-4" />}
                >
                  Next
                </Button>
              </div>
            </CardHeader>
            <CardContent className="space-y-4">
              <div className="grid grid-cols-7 gap-1 text-center text-[11px] font-semibold text-slate-500">
                {['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'].map((d) => (
                  <div key={d}>{d}</div>
                ))}
              </div>
              <div className="grid grid-cols-7 gap-1">
                {Array.from({ length: firstWeekday }).map((_, idx) => (
                  <div key={`e-${idx}`} className="h-11 rounded-lg bg-slate-50/50" />
                ))}
                {Array.from({ length: daysInMonth }).map((_, idx) => {
                  const day = idx + 1;
                  const iso = `${monthPrefix}-${String(day).padStart(2, '0')}`;
                  const recs = byDate[iso] || [];
                  const isSel = iso === inspectedDate;
                  return (
                    <button
                      key={iso}
                      type="button"
                      onClick={() => setInspectedDate(iso)}
                      className={`h-11 rounded-lg border p-1 text-left text-xs transition cursor-pointer flex flex-col justify-between ${
                        isSel
                          ? 'border-slate-900 bg-slate-900 text-white'
                          : recs.length > 0
                            ? 'border-slate-200 bg-white hover:bg-slate-50'
                            : 'border-slate-100 bg-slate-50/40 text-slate-400'
                      }`}
                    >
                      <span className="font-semibold">{day}</span>
                      {recs.length > 0 && (
                        <span className="text-[10px]">
                          {recs[0].status === 'APPROVED'
                            ? '✓'
                            : recs[0].status === 'REJECTED'
                              ? '✕'
                              : '•'}
                        </span>
                      )}
                    </button>
                  );
                })}
              </div>

              <div className="border-t border-slate-100 pt-3 space-y-2">
                <p className="text-xs font-semibold text-slate-800">Records for {inspectedDate}</p>
                {inspectedRecords.length === 0 ? (
                  <p className="text-xs text-slate-500">No attendance submitted for {inspectedDate}.</p>
                ) : (
                  inspectedRecords.map((s) => (
                    <div key={s.id} className="rounded-xl border border-slate-200 bg-slate-50 p-3 text-xs space-y-1">
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-semibold text-slate-900">
                          {s.batch_name} ({s.batch_code}) · {s.session_type}
                        </span>
                        <StatusBadge status={s.status} />
                      </div>
                      <p className="text-slate-700">{s.activity_plan}</p>
                      {s.review_reason && (
                        <p className="text-slate-600">
                          <strong>Admin Note:</strong> {s.review_reason}
                        </p>
                      )}
                      {s.photo_evidence && (
                        <p className="text-[11px] text-slate-500">
                          Photo: {s.photo_evidence.original_filename}{' '}
                          {s.photo_evidence.photo_expired ? '(Expired after 36h)' : '(Available within 36h)'}
                        </p>
                      )}
                    </div>
                  ))
                )}
              </div>
            </CardContent>
          </Card>
        </div>
      )}
    </div>
  );
}
