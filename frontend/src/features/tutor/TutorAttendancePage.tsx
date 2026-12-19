import { useEffect, useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  CheckCircle2,
  Download,
  FolderOpen,
  Lock,
  ShieldAlert,
  UserCheck,
  UserX,
} from 'lucide-react';
import { api, extractApiError } from '../../api/client';
import { useToast } from '../../context/ToastContext';
import type { AttendanceSessionAvailability, Batch } from '../../types';
import { Button } from '../../components/ui/Button';
import { Card, CardContent, CardHeader, CardTitle } from '../../components/ui/Card';
import { Input, Select } from '../../components/ui/Input';
import { Modal } from '../../components/ui/Modal';
import { PageHeader } from '../../components/ui/PageHeader';
import { StatusBadge } from '../../components/ui/Badge';
import { ErrorState, LoadingState } from '../../components/ui/States';
import { BatchTimelineBar } from '../../components/shared/BatchLifecycleBadge';
import { TutorAttendancePhotoSection } from '../../components/shared/TutorAttendancePhotoSection';

interface StudentTileRow {
  student_id: string;
  full_name: string;
  registration_number: string;
  morning_present: boolean | null | undefined;
  afternoon_present: boolean | null | undefined;
  morning_laptop?: boolean | null | undefined;
  afternoon_laptop?: boolean | null | undefined;
}

interface AvailabilityResponse {
  date: string;
  today_local: string;
  timezone: string;
  is_working_day: boolean;
  batch_name: string;
  batch_code: string;
  lifecycle_status: string;
  planned_start_date: string | null;
  actual_start_date: string | null;
  end_date: string | null;
  morning: AttendanceSessionAvailability;
  afternoon: AttendanceSessionAvailability;
  students: StudentTileRow[];
}

export function TutorAttendancePage() {
  const { notify } = useToast();
  const qc = useQueryClient();
  const [selectedBatchId, setSelectedBatchId] = useState('');
  const [selectedDate, setSelectedDate] = useState(() => new Date().toISOString().slice(0, 10));
  const [sessionType, setSessionType] = useState<'MORNING' | 'AFTERNOON'>('MORNING');
  const [marks, setMarks] = useState<Record<string, boolean | null>>({});
  const [laptopMarks, setLaptopMarks] = useState<Record<string, boolean | null>>({});
  const [confirmOpen, setConfirmOpen] = useState(false);

  // Export modal
  const [exportOpen, setExportOpen] = useState(false);
  const [exportStart, setExportStart] = useState('');
  const [exportEnd, setExportEnd] = useState('');

  const batchesQuery = useQuery({
    queryKey: ['tutor-batches'],
    queryFn: async () => (await api.get<Batch[]>('/tutor/batches/')).data,
  });

  useEffect(() => {
    if (!selectedBatchId && batchesQuery.data && batchesQuery.data.length > 0) {
      setSelectedBatchId(batchesQuery.data[0].id);
    }
  }, [batchesQuery.data, selectedBatchId]);

  const availQuery = useQuery({
    queryKey: ['tutor-attendance-availability', selectedBatchId, selectedDate],
    enabled: Boolean(selectedBatchId && selectedDate),
    queryFn: async () =>
      (
        await api.get<AvailabilityResponse>(`/tutor/attendance/batches/${selectedBatchId}/availability/`, {
          params: { date: selectedDate },
        })
      ).data,
  });

  // Reset unmarked map when batch/date/session changes
  useEffect(() => {
    if (!availQuery.data) return;
    const next: Record<string, boolean | null> = {};
    const nextLaptop: Record<string, boolean | null> = {};
    for (const s of availQuery.data.students) {
      const existing = sessionType === 'MORNING' ? s.morning_present : s.afternoon_present;
      const existingLaptop = sessionType === 'MORNING' ? s.morning_laptop : s.afternoon_laptop;
      next[s.student_id] = typeof existing === 'boolean' ? existing : null;
      nextLaptop[s.student_id] = typeof existingLaptop === 'boolean' ? existingLaptop : null;
    }
    setMarks(next);
    setLaptopMarks(nextLaptop);
  }, [availQuery.data, sessionType]);

  const activeSession = availQuery.data
    ? sessionType === 'MORNING'
      ? availQuery.data.morning
      : availQuery.data.afternoon
    : null;

  const summary = useMemo(() => {
    const students = availQuery.data?.students || [];
    let present = 0;
    let absent = 0;
    let unmarked = 0;
    let withoutLaptop = 0;
    const absentees: StudentTileRow[] = [];
    const withoutLaptopStudents: StudentTileRow[] = [];
    for (const s of students) {
      const val = marks[s.student_id];
      const lap = laptopMarks[s.student_id];
      if (val === true) {
        present += 1;
        if (lap === false) {
          withoutLaptop += 1;
          withoutLaptopStudents.push(s);
        }
      } else if (val === false) {
        absent += 1;
        absentees.push(s);
      } else {
        unmarked += 1;
      }
    }
    return {
      total: students.length,
      present,
      absent,
      unmarked,
      withoutLaptop,
      absentees,
      withoutLaptopStudents,
    };
  }, [availQuery.data?.students, marks, laptopMarks]);

  const submitMutation = useMutation({
    mutationFn: async () => {
      const records = Object.entries(marks).map(([student_id, is_present]) => ({
        student_id,
        is_present,
        brought_laptop: is_present === true ? (laptopMarks[student_id] ?? null) : null,
      }));
      return (
        await api.post(`/tutor/attendance/batches/${selectedBatchId}/submit/`, {
          date: selectedDate,
          session_type: sessionType,
          confirmed: true,
          records,
        })
      ).data;
    },
    onSuccess: () => {
      notify(`${sessionType} attendance submitted and permanently locked.`, 'success');
      setConfirmOpen(false);
      qc.invalidateQueries({ queryKey: ['tutor-attendance-availability', selectedBatchId, selectedDate] });
      qc.invalidateQueries({ queryKey: ['tutor-dashboard'] });
      qc.invalidateQueries({ queryKey: ['superuser-overview'] });
      qc.invalidateQueries({ queryKey: ['college-admin-overview'] });
      qc.invalidateQueries({ queryKey: ['student-dashboard'] });
      qc.invalidateQueries({ queryKey: ['student-profile-details'] });
    },
    onError: (err) => notify(extractApiError(err), 'error'),
  });

  const handleExport = async () => {
    if (!selectedBatchId) return;
    try {
      const params: Record<string, string> = { batch_id: selectedBatchId };
      if (exportStart) params.start_date = exportStart;
      if (exportEnd) params.end_date = exportEnd;
      const res = await api.get('/tutor/attendance/export/', { params, responseType: 'blob' });
      const url = URL.createObjectURL(res.data);
      const a = document.createElement('a');
      a.href = url;
      a.download = `attendance_${availQuery.data?.batch_code || selectedBatchId}.xlsx`;
      a.click();
      URL.revokeObjectURL(url);
      setExportOpen(false);
    } catch (err) {
      notify(extractApiError(err), 'error');
    }
  };

  return (
    <div className="space-y-5">
      <PageHeader
        title="Batch Attendance"
        description="Two-session attendance (Morning & Afternoon in batch timezone) with permanent session locking."
        actions={
          <Button
            variant="outline"
            disabled={!selectedBatchId}
            onClick={() => setExportOpen(true)}
            icon={<Download className="h-4 w-4" />}
          >
            Export Attendance (.xlsx)
          </Button>
        }
      />

      <Card>
        <CardContent className="flex flex-wrap items-end justify-between gap-4">
          <div className="flex flex-wrap items-end gap-3">
            <div className="w-72">
              <Select
                label="Assigned Batch"
                value={selectedBatchId}
                onChange={(e) => setSelectedBatchId(e.target.value)}
                options={(batchesQuery.data || []).map((b) => ({
                  value: b.id,
                  label: `${b.name} (${b.code})`,
                }))}
              />
            </div>
            <div className="w-44">
              <Input
                label="Attendance Date"
                type="date"
                value={selectedDate}
                onChange={(e) => setSelectedDate(e.target.value)}
              />
            </div>
            {availQuery.data && (
              <Button
                size="sm"
                variant="outline"
                onClick={() => setSelectedDate(availQuery.data!.today_local)}
              >
                Today ({availQuery.data.today_local})
              </Button>
            )}
          </div>
          {availQuery.data && (
            <BatchTimelineBar
              lifecycleStatus={availQuery.data.lifecycle_status}
              plannedStart={availQuery.data.planned_start_date}
              actualStart={availQuery.data.actual_start_date}
              endDate={availQuery.data.end_date}
            />
          )}
        </CardContent>
      </Card>

      {availQuery.isLoading ? (
        <LoadingState />
      ) : availQuery.isError ? (
        <ErrorState message={extractApiError(availQuery.error)} onRetry={availQuery.refetch} />
      ) : availQuery.data ? (
        <>
          {/* Session Tabs */}
          <div className="grid gap-3 sm:grid-cols-2">
            {(['MORNING', 'AFTERNOON'] as const).map((sessKey) => {
              const info = sessKey === 'MORNING' ? availQuery.data.morning : availQuery.data.afternoon;
              const active = sessionType === sessKey;
              return (
                <button
                  key={sessKey}
                  type="button"
                  onClick={() => setSessionType(sessKey)}
                  className={`flex items-center justify-between rounded-xl border p-4 text-left transition ${
                    active
                      ? 'border-[#114b9a] bg-sky-50/70 ring-1 ring-[#114b9a]'
                      : 'border-slate-200 bg-white hover:bg-slate-50'
                  }`}
                >
                  <div>
                    <p className="text-sm font-semibold text-slate-900">
                      {sessKey === 'MORNING' ? 'Morning Session' : 'Afternoon Session'}
                      {(info as { open_time?: string; close_time?: string }).open_time &&
                        (info as { open_time?: string; close_time?: string }).close_time && (
                          <span className="ml-1.5 text-xs font-normal text-slate-500">
                            ({(info as { open_time?: string }).open_time}–{(info as { close_time?: string }).close_time})
                          </span>
                        )}
                    </p>
                    <p className="mt-0.5 text-xs text-slate-500">
                      {info.is_submitted
                        ? `Locked by ${info.submitted_by_name} · ${info.present_count}/${info.total_students} Present${
                            typeof info.without_laptop_count === 'number'
                              ? ` · ${info.without_laptop_count} No Laptop`
                              : ''
                          }`
                        : info.can_submit
                          ? 'Open for attendance marking'
                          : info.reason}
                    </p>
                  </div>
                  <StatusBadge
                    status={info.is_locked ? 'LOCKED' : info.can_submit ? 'ACTIVE' : 'INACTIVE'}
                    label={info.is_locked ? 'Locked' : info.can_submit ? 'Open' : 'Unavailable'}
                  />
                </button>
              );
            })}
          </div>

          {activeSession && !activeSession.can_submit && !activeSession.is_locked && (
            <div className="flex items-center gap-2 rounded-xl border border-amber-200 bg-amber-50 p-3.5 text-xs text-amber-900">
              <ShieldAlert className="h-4 w-4 shrink-0" />
              <span>{activeSession.reason}</span>
            </div>
          )}

          {activeSession?.is_locked && (
            <div className="flex items-center gap-2 rounded-xl border border-slate-200 bg-slate-100 p-3.5 text-xs text-slate-800">
              <Lock className="h-4 w-4 shrink-0" />
              <span>
                {sessionType} session on <strong>{selectedDate}</strong> was submitted by{' '}
                <strong>{activeSession.submitted_by_name}</strong> and is permanently locked.
              </span>
            </div>
          )}

          {/* Explorer-style Tile Grid */}
          <Card>
            <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-3">
              <div>
                <CardTitle className="flex items-center gap-2">
                  <FolderOpen className="h-4 w-4 text-[#114b9a]" />
                  Students ({summary.total}) — {sessionType} Session
                </CardTitle>
                <p className="mt-0.5 text-xs text-slate-500">
                  Present: <strong className="text-emerald-700">{summary.present}</strong> · Absent:{' '}
                  <strong className="text-rose-700">{summary.absent}</strong> · Unmarked:{' '}
                  <strong className="text-amber-700">{summary.unmarked}</strong> · No Laptop:{' '}
                  <strong className="text-amber-700">{summary.withoutLaptop}</strong>
                </p>
              </div>

              {activeSession?.can_submit && (
                <div className="flex flex-wrap items-center gap-2">
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() => {
                      const next: Record<string, boolean | null> = {};
                      for (const s of availQuery.data.students) next[s.student_id] = true;
                      setMarks(next);
                    }}
                    icon={<UserCheck className="h-3.5 w-3.5" />}
                  >
                    Mark All Present
                  </Button>
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() => {
                      const next: Record<string, boolean | null> = {};
                      const nextLap: Record<string, boolean | null> = {};
                      for (const s of availQuery.data.students) {
                        next[s.student_id] = false;
                        nextLap[s.student_id] = null;
                      }
                      setMarks(next);
                      setLaptopMarks(nextLap);
                    }}
                    icon={<UserX className="h-3.5 w-3.5" />}
                  >
                    Mark All Absent
                  </Button>
                  <Button
                    size="sm"
                    disabled={summary.total === 0 || summary.unmarked > 0}
                    onClick={() => setConfirmOpen(true)}
                    icon={<CheckCircle2 className="h-3.5 w-3.5" />}
                  >
                    Review & Submit
                  </Button>
                </div>
              )}
            </CardHeader>
            <CardContent>
              {availQuery.data.students.length === 0 ? (
                <p className="py-6 text-center text-sm text-slate-500">No active students enrolled in this batch.</p>
              ) : (
                <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5">
                  {availQuery.data.students.map((s) => {
                    const status = marks[s.student_id];
                    const laptopStatus = laptopMarks[s.student_id];
                    const disabled = !activeSession?.can_submit;
                    const tileClass =
                      status === true
                        ? 'border-emerald-300 bg-emerald-50/70'
                        : status === false
                          ? 'border-rose-300 bg-rose-50/70'
                          : 'border-slate-200 bg-slate-50/60';
                    return (
                      <div key={s.student_id} className={`rounded-xl border p-3 transition ${tileClass}`}>
                        <p className="truncate font-mono text-xs font-semibold text-slate-600">
                          {s.registration_number}
                        </p>
                        <p className="mt-0.5 truncate text-sm font-semibold text-slate-900" title={s.full_name}>
                          {s.full_name}
                        </p>
                        <div className="mt-2.5 grid grid-cols-2 gap-1.5">
                          <button
                            type="button"
                            disabled={disabled}
                            onClick={() => setMarks((prev) => ({ ...prev, [s.student_id]: true }))}
                            className={`rounded-lg px-2 py-1 text-xs font-semibold transition ${
                              status === true
                                ? 'bg-emerald-600 text-white'
                                : 'border border-slate-200 bg-white text-slate-700 hover:bg-emerald-50'
                            } disabled:opacity-60`}
                          >
                            Present
                          </button>
                          <button
                            type="button"
                            disabled={disabled}
                            onClick={() => {
                              setMarks((prev) => ({ ...prev, [s.student_id]: false }));
                              setLaptopMarks((prev) => ({ ...prev, [s.student_id]: null }));
                            }}
                            className={`rounded-lg px-2 py-1 text-xs font-semibold transition ${
                              status === false
                                ? 'bg-rose-600 text-white'
                                : 'border border-slate-200 bg-white text-slate-700 hover:bg-rose-50'
                            } disabled:opacity-60`}
                          >
                            Absent
                          </button>
                        </div>
                        <div className="mt-2 border-t border-slate-200/70 pt-2">
                          {status === false ? (
                            <p className="text-center text-[11px] font-medium text-slate-400">
                              Laptop: N/A (Absent)
                            </p>
                          ) : (
                            <div className="grid grid-cols-2 gap-1">
                              <button
                                type="button"
                                disabled={disabled}
                                onClick={() =>
                                  setLaptopMarks((prev) => ({
                                    ...prev,
                                    [s.student_id]: laptopStatus === true ? null : true,
                                  }))
                                }
                                className={`rounded-md px-1.5 py-1 text-[11px] font-medium transition ${
                                  laptopStatus === true
                                    ? 'bg-sky-600 text-white'
                                    : 'border border-slate-200 bg-white text-slate-600 hover:bg-sky-50'
                                } disabled:opacity-60`}
                              >
                                Brought Laptop
                              </button>
                              <button
                                type="button"
                                disabled={disabled}
                                onClick={() =>
                                  setLaptopMarks((prev) => ({
                                    ...prev,
                                    [s.student_id]: laptopStatus === false ? null : false,
                                  }))
                                }
                                className={`rounded-md px-1.5 py-1 text-[11px] font-medium transition ${
                                  laptopStatus === false
                                    ? 'bg-amber-600 text-white'
                                    : 'border border-slate-200 bg-white text-slate-600 hover:bg-amber-50'
                                } disabled:opacity-60`}
                              >
                                No Laptop
                              </button>
                            </div>
                          )}
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </CardContent>
          </Card>
        </>
      ) : null}

      {/* Mandatory Final Review Confirmation Modal */}
      <Modal
        open={confirmOpen}
        onClose={() => setConfirmOpen(false)}
        title={`Confirm & Lock ${sessionType} Attendance`}
        description={`Date: ${selectedDate}. Once submitted, this session cannot be edited or resubmitted.`}
        maxWidth="max-w-lg"
      >
        <div className="space-y-4">
          <div className="grid grid-cols-2 gap-2 text-center text-xs sm:grid-cols-4">
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-2.5">
              <p className="text-slate-500">Total</p>
              <p className="text-base font-bold text-slate-900">{summary.total}</p>
            </div>
            <div className="rounded-lg border border-emerald-200 bg-emerald-50 p-2.5">
              <p className="text-emerald-700">Present</p>
              <p className="text-base font-bold text-emerald-900">{summary.present}</p>
            </div>
            <div className="rounded-lg border border-rose-200 bg-rose-50 p-2.5">
              <p className="text-rose-700">Absent</p>
              <p className="text-base font-bold text-rose-900">{summary.absent}</p>
            </div>
            <div className="rounded-lg border border-amber-200 bg-amber-50 p-2.5">
              <p className="text-amber-700">No Laptop</p>
              <p className="text-base font-bold text-amber-900">{summary.withoutLaptop}</p>
            </div>
          </div>

          {summary.withoutLaptopStudents.length > 0 && (
            <div className="rounded-xl border border-amber-200 bg-amber-50/50 p-3">
              <p className="text-xs font-semibold text-amber-900">
                Present Without Laptop ({summary.withoutLaptopStudents.length}):
              </p>
              <ul className="mt-1.5 max-h-32 space-y-1 overflow-y-auto text-xs text-amber-800">
                {summary.withoutLaptopStudents.map((s) => (
                  <li key={s.student_id}>
                    <span className="font-mono">{s.registration_number}</span> — {s.full_name}
                  </li>
                ))}
              </ul>
            </div>
          )}

          {summary.absentees.length > 0 && (
            <div className="rounded-xl border border-rose-200 bg-rose-50/50 p-3">
              <p className="text-xs font-semibold text-rose-900">
                Marked Absent ({summary.absentees.length}):
              </p>
              <ul className="mt-1.5 max-h-40 space-y-1 overflow-y-auto text-xs text-rose-800">
                {summary.absentees.map((a) => (
                  <li key={a.student_id}>
                    <span className="font-mono">{a.registration_number}</span> — {a.full_name}
                  </li>
                ))}
              </ul>
            </div>
          )}

          <div className="flex justify-end gap-2 pt-2">
            <Button variant="outline" onClick={() => setConfirmOpen(false)}>
              Back to Review
            </Button>
            <Button
              loading={submitMutation.isPending}
              onClick={() => submitMutation.mutate()}
              icon={<Lock className="h-4 w-4" />}
            >
              Confirm & Lock Session
            </Button>
          </div>
        </div>
      </Modal>

      {selectedBatchId && (
        <TutorAttendancePhotoSection batchId={selectedBatchId} date={selectedDate} sessionType={sessionType} />
      )}

      {/* Export Excel Modal */}
      <Modal
        open={exportOpen}
        onClose={() => setExportOpen(false)}
        title="Export Attendance Workbook (.xlsx)"
        description="Leave dates empty to export the full batch timeline or today's recorded sessions."
      >
        <div className="space-y-4">
          <div className="grid gap-3 sm:grid-cols-2">
            <Input
              label="Start Date (Optional)"
              type="date"
              value={exportStart}
              onChange={(e) => setExportStart(e.target.value)}
            />
            <Input
              label="End Date (Optional)"
              type="date"
              value={exportEnd}
              onChange={(e) => setExportEnd(e.target.value)}
            />
          </div>
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={() => setExportOpen(false)}>
              Cancel
            </Button>
            <Button onClick={handleExport} icon={<Download className="h-4 w-4" />}>
              Download .xlsx
            </Button>
          </div>
        </div>
      </Modal>
    </div>
  );
}
