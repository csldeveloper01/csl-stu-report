import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  CheckCircle2,
  ClipboardList,
  Download,
  History,
  Pencil,
  Plus,
  Upload,
} from 'lucide-react';
import { api, extractApiError } from '../../api/client';
import { useToast } from '../../context/ToastContext';
import type {
  AssessmentItem,
  AssessmentResultItem,
  Batch,
} from '../../types';
import { Button } from '../../components/ui/Button';
import { Card, CardContent, CardHeader, CardTitle } from '../../components/ui/Card';
import { DragDropFileUpload } from '../../components/ui/DragDropFileUpload';
import { Input, Select } from '../../components/ui/Input';
import { Modal } from '../../components/ui/Modal';
import { PageHeader } from '../../components/ui/PageHeader';
import { StatusBadge } from '../../components/ui/Badge';
import { ErrorState, LoadingState } from '../../components/ui/States';

interface AssessmentDetailResponse {
  assessment: AssessmentItem;
  results: AssessmentResultItem[];
  history: Array<{
    id: string;
    student_name: string;
    registration_number: string;
    previous_marks: number | null;
    new_marks: number;
    changed_by_name: string;
    reason: string;
    created_at: string;
  }>;
}

interface ImportParseResponse {
  summary: {
    total_rows: number;
    valid_rows: number;
    duplicate_rows: number;
    invalid_rows: number;
  };
  rows: Array<{
    row_number: number;
    student_id?: string;
    registration_number: string;
    student_name: string;
    marks_obtained: string | number;
    status: string;
    error_message?: string;
  }>;
}

export function TutorAssessmentsPage() {
  const { notify } = useToast();
  const qc = useQueryClient();
  const [batchFilter, setBatchFilter] = useState('');
  const [selectedAssessmentId, setSelectedAssessmentId] = useState('');

  // Create modal
  const [createOpen, setCreateOpen] = useState(false);
  const [newBatchId, setNewBatchId] = useState('');
  const [newTitle, setNewTitle] = useState('');
  const [newDate, setNewDate] = useState(() => new Date().toISOString().slice(0, 10));
  const [newMaxMarks, setNewMaxMarks] = useState('100');

  // Import state
  const [file, setFile] = useState<File | null>(null);
  const [importPreview, setImportPreview] = useState<ImportParseResponse | null>(null);

  // Edit score modal
  const [editingResult, setEditingResult] = useState<AssessmentResultItem | null>(null);
  const [editMarks, setEditMarks] = useState('');
  const [editReason, setEditReason] = useState('');

  const batchesQuery = useQuery({
    queryKey: ['tutor-batches'],
    queryFn: async () => (await api.get<Batch[]>('/tutor/batches/')).data,
  });

  const assessmentsQuery = useQuery({
    queryKey: ['tutor-assessments', batchFilter],
    queryFn: async () => {
      const params: Record<string, string> = {};
      if (batchFilter) params.batch = batchFilter;
      return (await api.get<AssessmentItem[]>('/tutor/assessments/', { params })).data;
    },
  });

  const detailQuery = useQuery({
    queryKey: ['tutor-assessment-detail', selectedAssessmentId],
    enabled: Boolean(selectedAssessmentId),
    queryFn: async () =>
      (await api.get<AssessmentDetailResponse>(`/tutor/assessments/${selectedAssessmentId}/`)).data,
  });

  const createMutation = useMutation({
    mutationFn: async () =>
      (
        await api.post<AssessmentItem>('/tutor/assessments/', {
          batch: newBatchId,
          title: newTitle,
          assessment_date: newDate,
          maximum_marks: newMaxMarks,
        })
      ).data,
    onSuccess: (created) => {
      notify('Assessment created.', 'success');
      setCreateOpen(false);
      setNewTitle('');
      setSelectedAssessmentId(created.id);
      qc.invalidateQueries({ queryKey: ['tutor-assessments'] });
      qc.invalidateQueries({ queryKey: ['tutor-dashboard'] });
      qc.invalidateQueries({ queryKey: ['ca-assessments'] });
      qc.invalidateQueries({ queryKey: ['superuser-overview'] });
    },
    onError: (err) => notify(extractApiError(err), 'error'),
  });

  const parseMarksMutation = useMutation({
    mutationFn: async () => {
      if (!file || !selectedAssessmentId) throw new Error('Select an assessment and file.');
      const fd = new FormData();
      fd.append('file', file);
      return (
        await api.post<ImportParseResponse>(`/tutor/assessments/${selectedAssessmentId}/import-parse/`, fd, {
          headers: { 'Content-Type': 'multipart/form-data' },
        })
      ).data;
    },
    onSuccess: (res) => {
      setImportPreview(res);
      notify(`Parsed ${res.summary.valid_rows} valid marks rows.`, 'success');
    },
    onError: (err) => notify(extractApiError(err), 'error'),
  });

  const confirmMarksMutation = useMutation({
    mutationFn: async () =>
      (
        await api.post(`/tutor/assessments/${selectedAssessmentId}/import-confirm/`, {
          rows: importPreview?.rows || [],
        })
      ).data,
    onSuccess: () => {
      notify('Assessment marks imported and recorded.', 'success');
      setImportPreview(null);
      setFile(null);
      qc.invalidateQueries({ queryKey: ['tutor-assessment-detail', selectedAssessmentId] });
      qc.invalidateQueries({ queryKey: ['tutor-assessments'] });
      qc.invalidateQueries({ queryKey: ['tutor-dashboard'] });
      qc.invalidateQueries({ queryKey: ['ca-assessments'] });
      qc.invalidateQueries({ queryKey: ['ca-assessment-detail', selectedAssessmentId] });
      qc.invalidateQueries({ queryKey: ['student-dashboard'] });
      qc.invalidateQueries({ queryKey: ['student-profile-details'] });
      qc.invalidateQueries({ queryKey: ['tutor-dashboard'] });
      qc.invalidateQueries({ queryKey: ['ca-assessments'] });
      qc.invalidateQueries({ queryKey: ['superuser-overview'] });
    },
    onError: (err) => notify(extractApiError(err), 'error'),
  });

  const editScoreMutation = useMutation({
    mutationFn: async () =>
      (
        await api.post(`/tutor/assessments/${selectedAssessmentId}/results/`, {
          student_id: editingResult!.student_id,
          marks_obtained: editMarks,
          reason: editReason || 'Manual tutor adjustment',
        })
      ).data,
    onSuccess: () => {
      notify('Marks updated and audit history recorded.', 'success');
      setEditingResult(null);
      setEditReason('');
      qc.invalidateQueries({ queryKey: ['tutor-assessment-detail', selectedAssessmentId] });
      qc.invalidateQueries({ queryKey: ['tutor-assessments'] });
      qc.invalidateQueries({ queryKey: ['tutor-dashboard'] });
      qc.invalidateQueries({ queryKey: ['ca-assessments'] });
      qc.invalidateQueries({ queryKey: ['ca-assessment-detail', selectedAssessmentId] });
      qc.invalidateQueries({ queryKey: ['student-dashboard'] });
      qc.invalidateQueries({ queryKey: ['student-profile-details'] });
      qc.invalidateQueries({ queryKey: ['tutor-dashboard'] });
      qc.invalidateQueries({ queryKey: ['ca-assessments'] });
      qc.invalidateQueries({ queryKey: ['superuser-overview'] });
    },
    onError: (err) => notify(extractApiError(err), 'error'),
  });

  const downloadSample = async () => {
    try {
      const res = await api.get('/tutor/assessments/sample-csv/', { responseType: 'blob' });
      const url = URL.createObjectURL(res.data);
      const a = document.createElement('a');
      a.href = url;
      a.download = 'assessment_marks_sample.csv';
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      notify(extractApiError(err), 'error');
    }
  };

  return (
    <div className="space-y-5">
      <PageHeader
        title="Assessments"
        description="Create batch assessments, import marks via CSV/XLSX, and track immutable score audit history."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Button size="sm" variant="outline" onClick={downloadSample} icon={<Download className="h-3.5 w-3.5" />}>
              Sample Marks CSV
            </Button>
            <Button
              onClick={() => {
                setNewBatchId(batchFilter || batchesQuery.data?.[0]?.id || '');
                setCreateOpen(true);
              }}
              icon={<Plus className="h-4 w-4" />}
            >
              New Assessment
            </Button>
          </div>
        }
      />

      <Card>
        <CardContent className="flex flex-wrap items-end gap-4">
          <div className="w-72">
            <Select
              label="Filter by Batch"
              placeholder="All Assigned Batches"
              value={batchFilter}
              onChange={(e) => {
                setBatchFilter(e.target.value);
                setSelectedAssessmentId('');
              }}
              options={(batchesQuery.data || []).map((b) => ({
                value: b.id,
                label: `${b.name} (${b.code})`,
              }))}
            />
          </div>
        </CardContent>
      </Card>

      <div className="grid gap-5 lg:grid-cols-3">
        {/* Assessments List */}
        <Card className="lg:col-span-1">
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <ClipboardList className="h-4 w-4 text-[#114b9a]" />
              Assessments ({assessmentsQuery.data?.length || 0})
            </CardTitle>
          </CardHeader>
          <CardContent className="divide-y divide-slate-100 p-0">
            {assessmentsQuery.isLoading ? (
              <LoadingState />
            ) : assessmentsQuery.isError ? (
              <ErrorState message={extractApiError(assessmentsQuery.error)} onRetry={assessmentsQuery.refetch} />
            ) : (assessmentsQuery.data || []).length === 0 ? (
              <p className="p-6 text-center text-xs text-slate-500">No assessments created yet.</p>
            ) : (
              (assessmentsQuery.data || []).map((a) => {
                const selected = selectedAssessmentId === a.id;
                return (
                  <button
                    key={a.id}
                    type="button"
                    onClick={() => {
                      setSelectedAssessmentId(a.id);
                      setImportPreview(null);
                      setFile(null);
                    }}
                    className={`w-full px-4 py-3 text-left transition hover:bg-slate-50 ${
                      selected ? 'bg-sky-50/80' : ''
                    }`}
                  >
                    <p className="text-sm font-semibold text-slate-900">{a.title}</p>
                    <p className="mt-0.5 text-xs text-slate-500">
                      {a.batch_name} · {a.assessment_date}
                    </p>
                    <p className="mt-1 text-xs font-medium text-slate-700">
                      Max: {a.maximum_marks} · {a.results_count ?? 0} result(s)
                    </p>
                  </button>
                );
              })
            )}
          </CardContent>
        </Card>

        {/* Assessment Detail + Import + Audit History */}
        <div className="space-y-5 lg:col-span-2">
          {!selectedAssessmentId ? (
            <Card>
              <CardContent className="py-12 text-center text-sm text-slate-500">
                Select an assessment on the left to view marks, import CSV/XLSX scores, or inspect audit history.
              </CardContent>
            </Card>
          ) : detailQuery.isLoading ? (
            <LoadingState />
          ) : detailQuery.isError ? (
            <ErrorState message={extractApiError(detailQuery.error)} onRetry={detailQuery.refetch} />
          ) : detailQuery.data ? (
            <>
              <Card>
                <CardHeader>
                  <CardTitle>
                    {detailQuery.data.assessment.title} — Import Marks (CSV / XLSX)
                  </CardTitle>
                </CardHeader>
                <CardContent className="space-y-4">
                  <div className="space-y-3">
                    <DragDropFileUpload
                      label="Marks File (CSV / XLSX)"
                      hint="Accepted: .csv, .xlsx, .xlsm (max 10 MB)"
                      accept=".csv,.xlsx,.xlsm"
                      allowedExtensions={['csv', 'xlsx', 'xlsm']}
                      maxSizeMb={10}
                      files={file ? [file] : []}
                      onFilesChange={(next) => {
                        setFile(next[0] || null);
                        setImportPreview(null);
                      }}
                      status={parseMarksMutation.isPending ? 'uploading' : parseMarksMutation.isError ? 'error' : 'idle'}
                      statusMessage={parseMarksMutation.isError ? extractApiError(parseMarksMutation.error) : undefined}
                      onRetry={() => parseMarksMutation.mutate()}
                    />
                    <Button
                      size="sm"
                      disabled={!file}
                      loading={parseMarksMutation.isPending}
                      onClick={() => parseMarksMutation.mutate()}
                      icon={<Upload className="h-3.5 w-3.5" />}
                    >
                      Validate Marks File
                    </Button>
                  </div>

                  {importPreview && (
                    <div className="space-y-3 rounded-xl border border-slate-200 bg-slate-50 p-3.5">
                      <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                        <span>
                          Valid: <strong className="text-emerald-700">{importPreview.summary.valid_rows}</strong> ·
                          Duplicates: <strong className="text-amber-700">{importPreview.summary.duplicate_rows}</strong>{' '}
                          · Invalid: <strong className="text-rose-700">{importPreview.summary.invalid_rows}</strong>
                        </span>
                        <Button
                          size="sm"
                          disabled={importPreview.summary.valid_rows === 0}
                          loading={confirmMarksMutation.isPending}
                          onClick={() => confirmMarksMutation.mutate()}
                          icon={<CheckCircle2 className="h-3.5 w-3.5" />}
                        >
                          Save Valid Marks
                        </Button>
                      </div>
                      <div className="max-h-48 overflow-auto rounded-lg border border-slate-200 bg-white">
                        <table className="w-full text-left text-xs">
                          <thead className="border-b border-slate-100 bg-slate-50 text-slate-600">
                            <tr>
                              <th className="px-3 py-1.5">Reg No</th>
                              <th className="px-3 py-1.5">Student</th>
                              <th className="px-3 py-1.5">Marks</th>
                              <th className="px-3 py-1.5">Status</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-slate-100">
                            {importPreview.rows.map((r) => (
                              <tr key={r.row_number}>
                                <td className="px-3 py-1.5 font-mono">{r.registration_number}</td>
                                <td className="px-3 py-1.5">{r.student_name || '—'}</td>
                                <td className="px-3 py-1.5">{r.marks_obtained}</td>
                                <td className="px-3 py-1.5">
                                  <StatusBadge status={r.status} />
                                  {r.error_message && <span className="ml-2 text-rose-700">{r.error_message}</span>}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </div>
                  )}
                </CardContent>
              </Card>

              <Card>
                <CardHeader>
                  <CardTitle>Recorded Student Marks ({detailQuery.data.results.length})</CardTitle>
                </CardHeader>
                <CardContent className="p-0">
                  {detailQuery.data.results.length === 0 ? (
                    <p className="p-6 text-center text-xs text-slate-500">No marks recorded for this assessment yet.</p>
                  ) : (
                    <div className="overflow-auto">
                      <table className="w-full text-left text-xs">
                        <thead className="border-b border-slate-100 bg-slate-50 text-slate-600">
                          <tr>
                            <th className="px-4 py-2.5">Reg No</th>
                            <th className="px-4 py-2.5">Student</th>
                            <th className="px-4 py-2.5">Marks</th>
                            <th className="px-4 py-2.5">%</th>
                            <th className="px-4 py-2.5 text-right">Action</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100">
                          {detailQuery.data.results.map((r) => (
                            <tr key={r.id} className="hover:bg-slate-50">
                              <td className="px-4 py-2 font-mono">{r.registration_number}</td>
                              <td className="px-4 py-2 font-medium text-slate-900">{r.student_name}</td>
                              <td className="px-4 py-2 tabular-nums">
                                {r.marks_obtained} / {detailQuery.data.assessment.maximum_marks}
                              </td>
                              <td className="px-4 py-2 tabular-nums">{r.percentage}%</td>
                              <td className="px-4 py-2 text-right">
                                <Button
                                  size="sm"
                                  variant="outline"
                                  onClick={() => {
                                    setEditingResult(r);
                                    setEditMarks(String(r.marks_obtained));
                                    setEditReason('');
                                  }}
                                  icon={<Pencil className="h-3 w-3" />}
                                >
                                  Edit
                                </Button>
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </CardContent>
              </Card>

              <Card>
                <CardHeader>
                  <CardTitle className="flex items-center gap-2">
                    <History className="h-4 w-4 text-[#114b9a]" />
                    Immutable Score Change History ({detailQuery.data.history.length})
                  </CardTitle>
                </CardHeader>
                <CardContent className="divide-y divide-slate-100 p-0">
                  {detailQuery.data.history.length === 0 ? (
                    <p className="p-4 text-center text-xs text-slate-500">No changes recorded yet.</p>
                  ) : (
                    detailQuery.data.history.map((h) => (
                      <div key={h.id} className="flex flex-wrap items-center justify-between gap-2 px-4 py-2.5 text-xs">
                        <div>
                          <span className="font-mono font-semibold">{h.registration_number}</span> · {h.student_name}:{' '}
                          <strong>{h.previous_marks ?? 'Initial'}</strong> →{' '}
                          <strong className="text-[#114b9a]">{h.new_marks}</strong>
                          <p className="text-slate-500">
                            By {h.changed_by_name} · {h.reason}
                          </p>
                        </div>
                        <span className="text-[11px] text-slate-400">
                          {new Date(h.created_at).toLocaleString()}
                        </span>
                      </div>
                    ))
                  )}
                </CardContent>
              </Card>
            </>
          ) : null}
        </div>
      </div>

      {/* Create Assessment Modal */}
      <Modal open={createOpen} onClose={() => setCreateOpen(false)} title="Create Assessment">
        <div className="space-y-4">
          <Select
            label="Batch"
            value={newBatchId}
            onChange={(e) => setNewBatchId(e.target.value)}
            options={(batchesQuery.data || []).map((b) => ({
              value: b.id,
              label: `${b.name} (${b.code})`,
            }))}
          />
          <Input
            label="Assessment Title"
            placeholder="e.g. DSA Mid-Term Evaluation"
            value={newTitle}
            onChange={(e) => setNewTitle(e.target.value)}
          />
          <div className="grid gap-3 sm:grid-cols-2">
            <Input
              label="Assessment Date"
              type="date"
              value={newDate}
              onChange={(e) => setNewDate(e.target.value)}
            />
            <Input
              label="Maximum Marks"
              type="number"
              min="1"
              value={newMaxMarks}
              onChange={(e) => setNewMaxMarks(e.target.value)}
            />
          </div>
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={() => setCreateOpen(false)}>
              Cancel
            </Button>
            <Button
              disabled={!newBatchId || !newTitle.trim() || !newDate || Number(newMaxMarks) <= 0}
              loading={createMutation.isPending}
              onClick={() => createMutation.mutate()}
            >
              Create Assessment
            </Button>
          </div>
        </div>
      </Modal>

      {/* Edit Score Modal */}
      <Modal
        open={Boolean(editingResult)}
        onClose={() => setEditingResult(null)}
        title={`Edit Marks — ${editingResult?.student_name || ''}`}
        description={`Reg No: ${editingResult?.registration_number || ''}`}
      >
        <div className="space-y-4">
          <Input
            label="Updated Marks Obtained"
            type="number"
            min="0"
            value={editMarks}
            onChange={(e) => setEditMarks(e.target.value)}
          />
          <Input
            label="Audit Reason"
            placeholder="e.g. Re-evaluation correction"
            value={editReason}
            onChange={(e) => setEditReason(e.target.value)}
          />
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={() => setEditingResult(null)}>
              Cancel
            </Button>
            <Button loading={editScoreMutation.isPending} onClick={() => editScoreMutation.mutate()}>
              Save Updated Marks
            </Button>
          </div>
        </div>
      </Modal>
    </div>
  );
}
