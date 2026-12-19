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

function getBatchTodayIso(tz?: string): string {
  try {
    return new Intl.DateTimeFormat('en-CA', { timeZone: tz || 'Asia/Kolkata' }).format(new Date());
  } catch {
    return new Date().toLocaleDateString('en-CA');
  }
}

export function TutorSelfAttendancePage() {
  const { notify } = useToast();
  const qc = useQueryClient();
  const todayIso = getBatchTodayIso();

  const [selectedBatchId, setSelectedBatchId] = useState('');

  // Photo upload state
  const [photoFiles, setPhotoFiles] = useState<File[]>([]);
  const [uploadProgress, setUploadProgress] = useState<number | null>(null);
  const [uploadedPhoto, setUploadedPhoto] = useState<UploadedPhotoResponse | null>(null);

  // Daily activity planning state
  const [selectedCourseId, setSelectedCourseId] = useState('');
  const [selectedSubtopicIds, setSelectedSubtopicIds] = useState<string[]>([]);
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

  const courseDetailQuery = useQuery({
    queryKey: ['tutor-course-detail', selectedCourseId],
    enabled: Boolean(selectedCourseId),
    queryFn: async () =>
      (
        await api.get<{
          id: string;
          title: string;
          topics?: Array<{
            id: string;
            title: string;
            subtopics?: Array<{ id: string; title: string }>;
          }>;
        }>(`/tutor/courses/${selectedCourseId}/`)
      ).data,
  });

  const submitMutation = useMutation({
    mutationFn: async () =>
      (
        await api.post('/tutor/attendance/submissions/', {
          batch_id: isNoBatch ? null : selectedBatchId,
          date: selectedDate,
          course_id: isNoBatch ? null : selectedCourseId || null,
          subtopic_ids: isNoBatch ? [] : selectedSubtopicIds,
          assessment_work: assessmentWork.trim(),
          project_work: projectWork.trim(),
          activity_description: activityNotes.trim(),
          photo_evidence_id: uploadedPhoto!.id,
        })
      ).data,
    onSuccess: () => {
      notify('Tutor attendance submitted for manual Super Admin verification.', 'success');
      setPhotoFiles([]);
      setUploadedPhoto(null);
      setUploadProgress(null);
      setSelectedCourseId('');
      setSelectedSubtopicIds([]);
      setAssessmentWork('');
      setProjectWork('');
      setActivityNotes('');
      qc.invalidateQueries({ queryKey: ['tutor-attendance-submissions'] });
      qc.invalidateQueries({ queryKey: ['student-dashboard'] });
    },
    onError: (err) => notify(extractApiError(err), 'error'),
  });

  const curriculumTopics = Array.isArray(courseDetailQuery.data?.topics) ? courseDetailQuery.data.topics : [];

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
  const isNoBatch = selectedBatchId === '__NO_BATCH__';
  const selectedBatch = isNoBatch ? undefined : batches.find((b) => b.id === selectedBatchId);
  const batchToday = getBatchTodayIso(selectedBatch?.timezone);
  const selectedDate = inspectedDate;
  const isToday = selectedDate === batchToday;
  const isFuture = selectedDate > batchToday;
  const alreadySubmitted = inspectedRecords.some(
    (r) => (r.batch_id || '__NO_BATCH__') === selectedBatchId
  );
  const isModuleLocked = !isToday || alreadySubmitted;

  const canSubmit = Boolean(
    !isModuleLocked &&
      selectedBatchId &&
      uploadedPhoto &&
      (selectedCourseId ||
        selectedSubtopicIds.length > 0 ||
        assessmentWork.trim().length >= 3 ||
        projectWork.trim().length >= 3 ||
        activityNotes.trim().length >= 3)
  );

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
              {isModuleLocked && (
                <div className="rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900">
                  {alreadySubmitted
                    ? `Attendance for ${selectedDate} has already been submitted and is locked.`
                    : isFuture
                      ? `Attendance can only be submitted for today (${batchToday}). Future dates are locked.`
                      : `Attendance for past date ${selectedDate} is locked. View historical records in the calendar panel.`}
                </div>
              )}

              <div className="grid gap-3 sm:grid-cols-2">
                <Select
                  label="Assigned Batch"
                  value={selectedBatchId}
                  disabled={isModuleLocked}
                  onChange={(e) => {
                    const nextBatchId = e.target.value;
                    setSelectedBatchId(nextBatchId);
                    if (nextBatchId === '__NO_BATCH__') {
                      setSelectedCourseId('');
                      setSelectedSubtopicIds([]);
                    }
                  }}
                  options={[
                    ...batches.map((b) => ({
                      value: b.id,
                      label: `${b.name} (${b.code})`,
                    })),
                    { value: '__NO_BATCH__', label: 'No Batch' },
                  ]}
                />
                <Input
                  label="Selected Date"
                  type="date"
                  value={selectedDate}
                  disabled
                  readOnly
                />
              </div>

              <DragDropFileUpload
                label="Attendance Photograph (JPEG, PNG, WebP · max 5 MB · 36h retention)"
                hint="Drag & drop your photo, browse, or capture on mobile"
                accept="image/jpeg,image/png,image/webp"
                allowedExtensions={['jpg', 'jpeg', 'png', 'webp']}
                maxSizeMb={5}
                capture="environment"
                disabled={isModuleLocked}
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
                <p className="text-xs font-semibold text-slate-800">Daily Activity Planning (Curriculum-Based)</p>
                {!isNoBatch && (
                  <>
                    {courses.length > 0 && (
                      <Select
                        label="Assigned Course (Optional)"
                        placeholder="Select a course to pick subtopics..."
                        value={selectedCourseId}
                        disabled={isModuleLocked}
                        onChange={(e) => {
                          setSelectedCourseId(e.target.value);
                          setSelectedSubtopicIds([]);
                        }}
                        options={courses.map((c) => ({ value: c.id, label: c.title }))}
                      />
                    )}

                    {selectedCourseId && courseDetailQuery.isLoading && (
                      <p className="text-xs text-slate-500">Loading course curriculum...</p>
                    )}

                    {curriculumTopics.length > 0 && (
                      <div className="space-y-2 rounded-xl border border-slate-200 bg-slate-50/70 p-3 max-h-56 overflow-y-auto">
                        <p className="text-xs font-medium text-slate-700">
                          Select Subtopics ({selectedSubtopicIds.length} selected)
                        </p>
                        {curriculumTopics.map((topic) => (
                          <div key={topic.id} className="space-y-1">
                            <p className="text-[11px] font-semibold text-slate-800">{topic.title}</p>
                            <div className="flex flex-col gap-1.5 pl-3">
                              {(topic.subtopics || []).length === 0 ? (
                                <p className="text-[11px] italic text-slate-400">
                                  No subtopics added under this topic.
                                </p>
                              ) : (
                                (topic.subtopics || []).map((st) => {
                                  const checked = selectedSubtopicIds.includes(st.id);
                                  return (
                                    <label
                                      key={st.id}
                                      className={`inline-flex items-center gap-2 rounded-lg border px-2.5 py-1.5 text-xs transition ${
                                        isModuleLocked ? 'opacity-60 cursor-not-allowed' : 'cursor-pointer'
                                      } ${
                                        checked
                                          ? 'border-indigo-600 bg-indigo-50 text-indigo-800 font-medium'
                                          : 'border-slate-200 bg-white text-slate-700 hover:bg-slate-50'
                                      }`}
                                    >
                                      <input
                                        type="checkbox"
                                        className="h-4 w-4 rounded border-slate-300 text-indigo-600 focus:ring-indigo-500 cursor-pointer"
                                        checked={checked}
                                        disabled={isModuleLocked}
                                        onChange={() => {
                                          if (isModuleLocked) return;
                                          setSelectedSubtopicIds((prev) =>
                                            prev.includes(st.id)
                                              ? prev.filter((id) => id !== st.id)
                                              : [...prev, st.id]
                                          );
                                        }}
                                      />
                                      <span>{st.title}</span>
                                    </label>
                                  );
                                })
                              )}
                            </div>
                          </div>
                        ))}
                      </div>
                    )}
                  </>
                )}

                <div className="grid gap-3 sm:grid-cols-2">
                  <Input
                    label="Assessment Work (Optional)"
                    placeholder="e.g. Weekly Coding Quiz 2"
                    value={assessmentWork}
                    disabled={isModuleLocked}
                    onChange={(e) => setAssessmentWork(e.target.value)}
                  />
                  <Input
                    label="Project Work (Optional)"
                    placeholder="e.g. API Integration Review"
                    value={projectWork}
                    disabled={isModuleLocked}
                    onChange={(e) => setProjectWork(e.target.value)}
                  />
                </div>

                <Textarea
                  label="Activity Description"
                  rows={2}
                  placeholder="Describe today's teaching plan or session notes..."
                  value={activityNotes}
                  disabled={isModuleLocked}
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
                  onClick={() => {
                    if (!isModuleLocked) submitMutation.mutate();
                  }}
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
