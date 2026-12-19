import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  AlertTriangle,
  CheckCircle2,
  Download,
  ExternalLink,
  FileSpreadsheet,
  Lock,
  ShieldCheck,
  Upload,
} from 'lucide-react';
import { api, extractApiError } from '../../api/client';
import { useToast } from '../../context/ToastContext';
import type { Batch, BatchProblemRequirements } from '../../types';
import { Button } from '../ui/Button';
import { Card, CardContent, CardHeader, CardTitle } from '../ui/Card';
import { DragDropFileUpload } from '../ui/DragDropFileUpload';
import { StatusBadge } from '../ui/Badge';
import { ErrorState, LoadingState } from '../ui/States';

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

export function BatchProblemPoolSection({
  batchId,
  compact = false,
  startDate,
  onImported,
}: {
  batchId: string;
  compact?: boolean;
  startDate?: string;
  onImported?: () => void;
}) {
  const { notify } = useToast();
  const qc = useQueryClient();
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<ParsePreviewResponse | null>(null);
  const [platformCol, setPlatformCol] = useState('');
  const [linkCol, setLinkCol] = useState('');
  const [missingCols, setMissingCols] = useState<string[] | null>(null);

  const poolQuery = useQuery({
    queryKey: ['tutor-problem-pool', batchId, startDate],
    enabled: Boolean(batchId),
    queryFn: async () =>
      (
        await api.get<PoolResponse>(`/tutor/coding/batches/${batchId}/pool/`, {
          params: startDate ? { start_date: startDate } : undefined,
        })
      ).data,
  });

  const parseMutation = useMutation({
    mutationFn: async () => {
      if (!file || !batchId) throw new Error('Select a file first.');
      const fd = new FormData();
      fd.append('file', file);
      if (platformCol) fd.append('platform_column', platformCol);
      if (linkCol) fd.append('problem_link_column', linkCol);
      return (
        await api.post<ParsePreviewResponse>(`/tutor/coding/batches/${batchId}/pool/parse/`, fd, {
          headers: { 'Content-Type': 'multipart/form-data' },
        })
      ).data;
    },
    onSuccess: (res) => {
      setMissingCols(null);
      setPreview(res);
      notify(
        `Parsed ${res.summary.total_rows} rows (${res.summary.valid_rows} valid, ${res.summary.duplicate_rows} duplicates, ${res.summary.invalid_rows} invalid).`,
        'success'
      );
    },
    onError: (err: unknown) => {
      const details = (err as { response?: { data?: { error?: { code?: string; details?: { headers?: string[] } } } } })
        ?.response?.data?.error;
      if (details?.code === 'mapping_required' && details.details?.headers) {
        setMissingCols(details.details.headers);
      }
      notify(extractApiError(err), 'error');
    },
  });

  const confirmMutation = useMutation({
    mutationFn: async (jobId: string) =>
      (await api.post(`/tutor/coding/batches/${batchId}/pool/confirm/`, { job_id: jobId })).data,
    onSuccess: () => {
      notify('Problem pool imported successfully.', 'success');
      setPreview(null);
      setFile(null);
      setPlatformCol('');
      setLinkCol('');
      setMissingCols(null);
      qc.invalidateQueries({ queryKey: ['tutor-problem-pool', batchId] });
      qc.invalidateQueries({ queryKey: ['batch-preparation'] });
      qc.invalidateQueries({ queryKey: ['tutor-dashboard'] });
      qc.invalidateQueries({ queryKey: ['tutor-batches'] });
      qc.invalidateQueries({ queryKey: ['batches'] });
      qc.invalidateQueries({ queryKey: ['superuser-overview'] });
      qc.invalidateQueries({ queryKey: ['auth-notifications'] });
      qc.invalidateQueries({ queryKey: ['student-dashboard'] });
      qc.invalidateQueries({ queryKey: ['student-coding-day'] });
      qc.invalidateQueries({ queryKey: ['student-calendar'] });
      onImported?.();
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

  if (poolQuery.isLoading) return <LoadingState message="Loading batch problem pool..." />;
  if (poolQuery.isError) return <ErrorState message={extractApiError(poolQuery.error)} onRetry={poolQuery.refetch} />;
  if (!poolQuery.data?.batch || !poolQuery.data?.requirements) return null;

  const { batch, requirements, problems, import_jobs } = poolQuery.data;
  const canModify =
    batch.lifecycle_status === 'INACTIVE' ||
    batch.lifecycle_status === 'DRAFT' ||
    batch.lifecycle_status === 'ACTIVE';

  return (
    <div className="space-y-4">
      {!compact && (
        <div className="grid gap-4 sm:grid-cols-3">
          <Card>
            <CardContent>
              <p className="text-xs text-slate-500">Remaining Working Days</p>
              <p className="mt-1 text-2xl font-bold text-slate-900">
                {requirements.remaining_working_days ?? requirements.working_days}
              </p>
              <p className="mt-0.5 text-xs text-slate-500">
                Total: {requirements.original_duration_days ?? requirements.working_days}d · Elapsed:{' '}
                {requirements.elapsed_working_days ?? 0}d · {requirements.daily_leetcode_target} LC +{' '}
                {requirements.daily_hackerrank_target} HR/day
              </p>
            </CardContent>
          </Card>
          <Card>
            <CardContent>
              <p className="text-xs text-slate-500">LeetCode Pool</p>
              <p className="mt-1 text-2xl font-bold text-slate-900">
                {requirements.imported_leetcode} / {requirements.required_leetcode}
              </p>
              <p className="mt-0.5 text-xs text-slate-500">
                {requirements.imported_leetcode >= requirements.required_leetcode
                  ? 'Requirement met'
                  : `Need ${requirements.required_leetcode - requirements.imported_leetcode} more`}
              </p>
            </CardContent>
          </Card>
          <Card>
            <CardContent>
              <p className="text-xs text-slate-500">HackerRank Pool</p>
              <p className="mt-1 text-2xl font-bold text-slate-900">
                {requirements.imported_hackerrank} / {requirements.required_hackerrank}
              </p>
              <p className="mt-0.5 text-xs text-slate-500">
                {requirements.imported_hackerrank >= requirements.required_hackerrank
                  ? 'Requirement met'
                  : `Need ${requirements.required_hackerrank - requirements.imported_hackerrank} more`}
              </p>
            </CardContent>
          </Card>
        </div>
      )}

      {!compact &&
        (!requirements.is_ready ? (
          <div className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-xs text-amber-900">
            <div className="flex items-center gap-2 font-semibold">
              <AlertTriangle className="h-4 w-4" />
              Problem Pool Incomplete
            </div>
            <ul className="mt-1.5 list-disc space-y-0.5 pl-5">
              {requirements.shortages.map((s) => (
                <li key={s}>{s}</li>
              ))}
            </ul>
          </div>
        ) : (
          <div className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 p-4 text-xs font-medium text-emerald-900">
            <ShieldCheck className="h-4 w-4 shrink-0" />
            All required LeetCode and HackerRank problems are imported. Batch is ready for Super Admin activation.
          </div>
        ))}

      <Card>
        <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-2">
          <CardTitle className="text-sm">Import Problem Pool (CSV / XLSX)</CardTitle>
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
        </CardHeader>
        <CardContent className="space-y-4">
          {!canModify ? (
            <div className="flex items-center gap-2 rounded-xl border border-slate-200 bg-slate-50 p-3 text-xs text-slate-700">
              <Lock className="h-4 w-4 shrink-0 text-slate-500" />
              Problem pool imports are locked because this batch is already <strong>{batch.lifecycle_status}</strong>.
            </div>
          ) : (
            <>
              <div className="space-y-3">
                <DragDropFileUpload
                  label="Problem Pool File (CSV / XLSX)"
                  hint="Accepted: .csv, .xlsx, .xlsm (max 10 MB)"
                  accept=".csv,.xlsx,.xlsm"
                  allowedExtensions={['csv', 'xlsx', 'xlsm']}
                  maxSizeMb={10}
                  files={file ? [file] : []}
                  onFilesChange={(next) => {
                    setFile(next[0] || null);
                    setPreview(null);
                    setMissingCols(null);
                  }}
                  status={parseMutation.isPending ? 'uploading' : parseMutation.isError ? 'error' : 'idle'}
                  statusMessage={parseMutation.isError ? extractApiError(parseMutation.error) : undefined}
                  onRetry={() => parseMutation.mutate()}
                />
                <Button
                  size="sm"
                  disabled={!file}
                  loading={parseMutation.isPending}
                  onClick={() => parseMutation.mutate()}
                  icon={<Upload className="h-3.5 w-3.5" />}
                >
                  Parse &amp; Validate
                </Button>
              </div>

              {missingCols && (
                <div className="grid gap-3 rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs sm:grid-cols-2">
                  <div>
                    <label className="mb-1 block font-semibold text-amber-900">Platform Column</label>
                    <select
                      value={platformCol}
                      onChange={(e) => setPlatformCol(e.target.value)}
                      className="w-full rounded-lg border border-amber-300 bg-white px-2.5 py-1.5"
                    >
                      <option value="">Select column</option>
                      {missingCols.map((h) => (
                        <option key={h} value={h}>
                          {h}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div>
                    <label className="mb-1 block font-semibold text-amber-900">Problem Link Column</label>
                    <select
                      value={linkCol}
                      onChange={(e) => setLinkCol(e.target.value)}
                      className="w-full rounded-lg border border-amber-300 bg-white px-2.5 py-1.5"
                    >
                      <option value="">Select column</option>
                      {missingCols.map((h) => (
                        <option key={h} value={h}>
                          {h}
                        </option>
                      ))}
                    </select>
                  </div>
                </div>
              )}

              {preview && (
                <div className="space-y-3 rounded-xl border border-slate-200 bg-slate-50 p-3.5">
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

                  <div className="max-h-56 overflow-auto rounded-lg border border-slate-200 bg-white">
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
            </>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="text-sm">Imported Problem Pool ({problems.length})</CardTitle>
        </CardHeader>
        <CardContent className="p-0">
          {problems.length === 0 ? (
            <p className="p-4 text-center text-xs text-slate-500">No problems imported for this batch yet.</p>
          ) : (
            <div className="max-h-60 overflow-auto">
              <table className="w-full text-left text-xs">
                <thead className="border-b border-slate-100 bg-slate-50 text-slate-600">
                  <tr>
                    <th className="px-4 py-2">Platform</th>
                    <th className="px-4 py-2">Sequence</th>
                    <th className="px-4 py-2">Problem Link</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {problems.map((p) => (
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

      {import_jobs.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle className="text-sm">Problem Pool Import History ({import_jobs.length})</CardTitle>
          </CardHeader>
          <CardContent className="divide-y divide-slate-100 p-0">
            {import_jobs.map((j) => (
              <div key={j.id} className="flex flex-wrap items-center justify-between gap-2 px-4 py-2.5 text-xs">
                <div>
                  <p className="font-semibold text-slate-800">{j.original_filename}</p>
                  <p className="text-slate-500">
                    By {j.uploaded_by_name} · {j.created_count} imported, {j.duplicate_count} dup, {j.invalid_count} invalid
                  </p>
                </div>
                <StatusBadge status={j.status} />
              </div>
            ))}
          </CardContent>
        </Card>
      )}
    </div>
  );
}
