import { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  AlertTriangle,
  CheckCircle2,
  Download,
  ExternalLink,
  FileSpreadsheet,
  ShieldCheck,
  Upload,
} from 'lucide-react';
import { api, extractApiError } from '../../api/client';
import { useToast } from '../../context/ToastContext';
import type { Batch, BatchProblemRequirements } from '../../types';
import { Button } from '../../components/ui/Button';
import { Card, CardContent, CardHeader, CardTitle } from '../../components/ui/Card';
import { Select } from '../../components/ui/Input';
import { PageHeader } from '../../components/ui/PageHeader';
import { StatusBadge } from '../../components/ui/Badge';
import { ErrorState, LoadingState } from '../../components/ui/States';
import { BatchTimelineBar } from '../../components/shared/BatchLifecycleBadge';

interface PoolProblemRow {
  id: string;
  platform: 'LEETCODE' | 'HACKERRANK';
  label: string;
  problem_url: string;
  is_validated: boolean;
  imported_at: string;
}

interface PoolResponse {
  batch: Batch;
  requirements: BatchProblemRequirements;
  problems: PoolProblemRow[];
  import_jobs: Array<{
    id: string;
    original_filename: string;
    status: string;
    total_rows: number;
    valid_rows: number;
    created_count: number;
    duplicate_count: number;
    invalid_count: number;
    uploaded_by_name: string;
    created_at: string;
  }>;
}

interface ParsePreviewResponse {
  job_id: string;
  summary: {
    total_rows: number;
    valid_rows: number;
    duplicate_rows: number;
    invalid_rows: number;
  };
  rows: Array<{
    row_number: number;
    platform: string;
    problem_url: string;
    status: string;
    error_message?: string;
  }>;
  requirements: BatchProblemRequirements;
}

export function TutorProblemPoolPage() {
  const { notify } = useToast();
  const qc = useQueryClient();
  const [selectedBatchId, setSelectedBatchId] = useState('');
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<ParsePreviewResponse | null>(null);

  const batchesQuery = useQuery({
    queryKey: ['tutor-batches'],
    queryFn: async () => (await api.get<Batch[]>('/tutor/batches/')).data,
  });

  useEffect(() => {
    if (!selectedBatchId && batchesQuery.data && batchesQuery.data.length > 0) {
      setSelectedBatchId(batchesQuery.data[0].id);
    }
  }, [batchesQuery.data, selectedBatchId]);

  const poolQuery = useQuery({
    queryKey: ['tutor-problem-pool', selectedBatchId],
    enabled: Boolean(selectedBatchId),
    queryFn: async () => (await api.get<PoolResponse>(`/tutor/coding/batches/${selectedBatchId}/pool/`)).data,
  });

  const parseMutation = useMutation({
    mutationFn: async () => {
      if (!file || !selectedBatchId) throw new Error('Select a batch and file first.');
      const fd = new FormData();
      fd.append('file', file);
      return (
        await api.post<ParsePreviewResponse>(`/tutor/coding/batches/${selectedBatchId}/pool/parse/`, fd, {
          headers: { 'Content-Type': 'multipart/form-data' },
        })
      ).data;
    },
    onSuccess: (res) => {
      setPreview(res);
      notify(
        `Parsed ${res.summary.total_rows} rows (${res.summary.valid_rows} valid, ${res.summary.duplicate_rows} duplicates, ${res.summary.invalid_rows} invalid).`,
        'success'
      );
    },
    onError: (err) => notify(extractApiError(err), 'error'),
  });

  const confirmMutation = useMutation({
    mutationFn: async (jobId: string) =>
      (await api.post(`/tutor/coding/batches/${selectedBatchId}/pool/confirm/`, { job_id: jobId })).data,
    onSuccess: () => {
      notify('Problem pool imported! Super Admins are notified when batch requirements are met.', 'success');
      setPreview(null);
      setFile(null);
      qc.invalidateQueries({ queryKey: ['tutor-problem-pool', selectedBatchId] });
      qc.invalidateQueries({ queryKey: ['tutor-dashboard'] });
      qc.invalidateQueries({ queryKey: ['tutor-batches'] });
      qc.invalidateQueries({ queryKey: ['batches'] });
      qc.invalidateQueries({ queryKey: ['superuser-overview'] });
      qc.invalidateQueries({ queryKey: ['auth-notifications'] });
    },
    onError: (err) => notify(extractApiError(err), 'error'),
  });

  const downloadSample = async (format: 'csv' | 'xlsx') => {
    try {
      const res = await api.get(`/tutor/coding/problem-pool/sample-${format}/`, { responseType: 'blob' });
      const url = URL.createObjectURL(res.data);
      const a = document.createElement('a');
      a.href = url;
      a.download = `problem_pool_sample.${format}`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      notify(extractApiError(err), 'error');
    }
  };

  return (
    <div className="space-y-5">
      <PageHeader
        title="Problem Pool Management"
        description="Import validated LeetCode and HackerRank problem links for your assigned batches."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Button
              size="sm"
              variant="outline"
              onClick={() => downloadSample('csv')}
              icon={<Download className="h-3.5 w-3.5" />}
            >
              Sample CSV
            </Button>
            <Button
              size="sm"
              variant="outline"
              onClick={() => downloadSample('xlsx')}
              icon={<FileSpreadsheet className="h-3.5 w-3.5" />}
            >
              Sample XLSX
            </Button>
          </div>
        }
      />

      <Card>
        <CardContent className="flex flex-wrap items-end justify-between gap-4">
          <div className="w-full max-w-sm">
            <Select
              label="Select Assigned Batch"
              value={selectedBatchId}
              onChange={(e) => {
                setSelectedBatchId(e.target.value);
                setPreview(null);
                setFile(null);
              }}
              options={(batchesQuery.data || []).map((b) => ({
                value: b.id,
                label: `${b.name} (${b.code}) · ${b.lifecycle_status}`,
              }))}
            />
          </div>
          {poolQuery.data && (
            <BatchTimelineBar
              lifecycleStatus={poolQuery.data.batch.lifecycle_status}
              plannedStart={poolQuery.data.batch.planned_start_date}
              actualStart={poolQuery.data.batch.actual_start_date}
              endDate={poolQuery.data.batch.end_date}
            />
          )}
        </CardContent>
      </Card>

      {poolQuery.isLoading ? (
        <LoadingState />
      ) : poolQuery.isError ? (
        <ErrorState message={extractApiError(poolQuery.error)} onRetry={poolQuery.refetch} />
      ) : poolQuery.data ? (
        <>
          {/* Requirements Summary */}
          <div className="grid gap-4 sm:grid-cols-3">
            <Card>
              <CardContent>
                <p className="text-xs text-slate-500">Working Days in Timeline</p>
                <p className="mt-1 text-2xl font-bold text-slate-900">{poolQuery.data.requirements.working_days}</p>
                <p className="mt-0.5 text-xs text-slate-500">
                  {poolQuery.data.requirements.daily_leetcode_target} LC +{' '}
                  {poolQuery.data.requirements.daily_hackerrank_target} HR per day
                </p>
              </CardContent>
            </Card>
            <Card>
              <CardContent>
                <p className="text-xs text-slate-500">LeetCode Pool</p>
                <p className="mt-1 text-2xl font-bold text-slate-900">
                  {poolQuery.data.requirements.imported_leetcode} / {poolQuery.data.requirements.required_leetcode}
                </p>
                <p className="mt-0.5 text-xs text-slate-500">
                  {poolQuery.data.requirements.imported_leetcode >= poolQuery.data.requirements.required_leetcode
                    ? 'Requirement met'
                    : `Need ${poolQuery.data.requirements.required_leetcode - poolQuery.data.requirements.imported_leetcode} more`}
                </p>
              </CardContent>
            </Card>
            <Card>
              <CardContent>
                <p className="text-xs text-slate-500">HackerRank Pool</p>
                <p className="mt-1 text-2xl font-bold text-slate-900">
                  {poolQuery.data.requirements.imported_hackerrank} / {poolQuery.data.requirements.required_hackerrank}
                </p>
                <p className="mt-0.5 text-xs text-slate-500">
                  {poolQuery.data.requirements.imported_hackerrank >= poolQuery.data.requirements.required_hackerrank
                    ? 'Requirement met'
                    : `Need ${poolQuery.data.requirements.required_hackerrank - poolQuery.data.requirements.imported_hackerrank} more`}
                </p>
              </CardContent>
            </Card>
          </div>

          {!poolQuery.data.requirements.is_ready ? (
            <div className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-xs text-amber-900">
              <div className="flex items-center gap-2 font-semibold">
                <AlertTriangle className="h-4 w-4" />
                Problem Pool Incomplete
              </div>
              <ul className="mt-1.5 list-disc space-y-0.5 pl-5">
                {poolQuery.data.requirements.shortages.map((s) => (
                  <li key={s}>{s}</li>
                ))}
              </ul>
            </div>
          ) : (
            <div className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 p-4 text-xs font-medium text-emerald-900">
              <ShieldCheck className="h-4 w-4 shrink-0" />
              All required LeetCode and HackerRank problems are imported. Batch is ready for Super Admin activation.
            </div>
          )}

          {/* Upload & Preview */}
          <Card>
            <CardHeader>
              <CardTitle>Upload Problem Pool (CSV / XLSX)</CardTitle>
            </CardHeader>
            <CardContent className="space-y-4">
              <div className="flex flex-wrap items-center gap-3">
                <input
                  type="file"
                  accept=".csv,.xlsx,.xlsm"
                  onChange={(e) => {
                    setFile(e.target.files?.[0] || null);
                    setPreview(null);
                  }}
                  className="text-sm text-slate-700 file:mr-3 file:rounded-lg file:border-0 file:bg-slate-100 file:px-3 file:py-1.5 file:text-xs file:font-semibold file:text-slate-800 hover:file:bg-slate-200"
                />
                <Button
                  disabled={!file}
                  loading={parseMutation.isPending}
                  onClick={() => parseMutation.mutate()}
                  icon={<Upload className="h-4 w-4" />}
                >
                  Parse & Validate
                </Button>
              </div>

              {preview && (
                <div className="space-y-3 rounded-xl border border-slate-200 bg-slate-50 p-4">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="text-xs text-slate-700">
                      Total: <strong>{preview.summary.total_rows}</strong> · Valid:{' '}
                      <strong className="text-emerald-700">{preview.summary.valid_rows}</strong> · Duplicates:{' '}
                      <strong className="text-amber-700">{preview.summary.duplicate_rows}</strong> · Invalid:{' '}
                      <strong className="text-rose-700">{preview.summary.invalid_rows}</strong>
                    </div>
                    <Button
                      size="sm"
                      disabled={preview.summary.valid_rows === 0}
                      loading={confirmMutation.isPending}
                      onClick={() => confirmMutation.mutate(preview.job_id)}
                      icon={<CheckCircle2 className="h-4 w-4" />}
                    >
                      Confirm Import ({preview.summary.valid_rows} valid)
                    </Button>
                  </div>

                  <div className="max-h-64 overflow-auto rounded-lg border border-slate-200 bg-white">
                    <table className="w-full text-left text-xs">
                      <thead className="border-b border-slate-100 bg-slate-50 text-slate-600">
                        <tr>
                          <th className="px-3 py-2">Row</th>
                          <th className="px-3 py-2">Platform</th>
                          <th className="px-3 py-2">Problem Link</th>
                          <th className="px-3 py-2">Status</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {preview.rows.map((r) => (
                          <tr key={r.row_number}>
                            <td className="px-3 py-1.5 font-mono">{r.row_number}</td>
                            <td className="px-3 py-1.5">{r.platform || '—'}</td>
                            <td className="max-w-xs truncate px-3 py-1.5 font-mono">{r.problem_url}</td>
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

          {/* Imported Problems List */}
          <Card>
            <CardHeader>
              <CardTitle>Imported Problem Pool ({poolQuery.data.problems.length})</CardTitle>
            </CardHeader>
            <CardContent className="p-0">
              {poolQuery.data.problems.length === 0 ? (
                <p className="p-6 text-center text-sm text-slate-500">No problems imported for this batch yet.</p>
              ) : (
                <div className="max-h-80 overflow-auto">
                  <table className="w-full text-left text-xs">
                    <thead className="border-b border-slate-100 bg-slate-50 text-slate-600">
                      <tr>
                        <th className="px-4 py-2.5">Platform</th>
                        <th className="px-4 py-2.5">Sequence</th>
                        <th className="px-4 py-2.5">Problem Link</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {poolQuery.data.problems.map((p) => (
                        <tr key={p.id} className="hover:bg-slate-50">
                          <td className="px-4 py-2 font-medium text-slate-800">{p.platform}</td>
                          <td className="px-4 py-2 text-slate-600">{p.label}</td>
                          <td className="px-4 py-2">
                            <a
                              href={p.problem_url}
                              target="_blank"
                              rel="noreferrer"
                              className="inline-flex items-center gap-1 font-mono text-[#114b9a] hover:underline"
                            >
                              {p.problem_url}
                              <ExternalLink className="h-3 w-3" />
                            </a>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </CardContent>
          </Card>
        </>
      ) : null}
    </div>
  );
}
