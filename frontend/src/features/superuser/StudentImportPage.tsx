import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Download, FileSpreadsheet, RotateCcw, Upload } from 'lucide-react';
import { api, extractApiError } from '../../api/client';
import { useToast } from '../../context/ToastContext';
import type { Batch, College, Department, PaginatedResponse } from '../../types';
import { Button } from '../../components/ui/Button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '../../components/ui/Card';
import { Input, Select } from '../../components/ui/Input';
import { PageHeader } from '../../components/ui/PageHeader';
import { StatusBadge } from '../../components/ui/Badge';
import { DataTable, Pagination } from '../../components/ui/Table';
import { ErrorState, LoadingState } from '../../components/ui/States';

interface ImportJob {
  id: string;
  uploaded_by_name: string;
  original_filename: string;
  file_type: 'CSV' | 'XLSX';
  detected_encoding: string;
  detected_delimiter: string;
  available_sheets: string[];
  selected_sheet: string;
  headers: string[];
  column_mapping: Record<string, string>;
  college: string | null;
  college_name: string | null;
  department: string | null;
  department_name: string | null;
  batch: string | null;
  batch_name: string | null;
  batch_code: string | null;
  new_batch_name: string;
  status: string;
  total_rows: number;
  valid_rows: number;
  created_count: number;
  failed_count: number;
  skipped_count: number;
  created_at: string;
}

interface ImportRow {
  id: string;
  row_number: number;
  full_name: string;
  registration_number: string;
  email: string;
  status: string;
  error_message: string;
}

export function StudentImportPage() {
  const { notify } = useToast();
  const qc = useQueryClient();

  const [step, setStep] = useState<'UPLOAD' | 'MAP_AND_ORG' | 'PREVIEW' | 'SUMMARY'>('UPLOAD');
  const [busy, setBusy] = useState(false);
  const [activeJob, setActiveJob] = useState<ImportJob | null>(null);
  const [sampleRows, setSampleRows] = useState<Array<Record<string, string>>>([]);
  const [mapping, setMapping] = useState<{
    full_name: string;
    registration_number: string;
    email: string;
    mobile_number: string;
  }>({
    full_name: '',
    registration_number: '',
    email: '',
    mobile_number: '',
  });
  const [collegeId, setCollegeId] = useState('');
  const [departmentId, setDepartmentId] = useState('');
  const [batchMode, setBatchMode] = useState<'EXISTING' | 'NEW'>('EXISTING');
  const [batchId, setBatchId] = useState('');
  const [newBatchName, setNewBatchName] = useState('');
  const [previewRows, setPreviewRows] = useState<ImportRow[]>([]);
  const [validationSummary, setValidationSummary] = useState<{
    total_rows: number;
    valid_rows: number;
    invalid_rows: number;
    duplicate_rows: number;
  } | null>(null);
  const [historyPage, setHistoryPage] = useState(1);

  const collegesQuery = useQuery({
    queryKey: ['colleges-all'],
    queryFn: async () => (await api.get<PaginatedResponse<College>>('/organisations/colleges/', { params: { page_size: 100 } })).data.results,
  });
  const deptsQuery = useQuery({
    queryKey: ['departments-by-college', collegeId],
    enabled: Boolean(collegeId),
    queryFn: async () => (await api.get<PaginatedResponse<Department>>('/organisations/departments/', { params: { college: collegeId, page_size: 100 } })).data.results,
  });
  const batchesQuery = useQuery({
    queryKey: ['batches-by-dept', departmentId],
    enabled: Boolean(departmentId),
    queryFn: async () => (await api.get<PaginatedResponse<Batch>>('/organisations/batches/', { params: { department: departmentId, page_size: 100 } })).data.results,
  });
  const historyQuery = useQuery({
    queryKey: ['import-history', historyPage],
    queryFn: async () => (await api.get<PaginatedResponse<ImportJob>>('/admin/imports/', { params: { page: historyPage } })).data,
  });

  const handleFileUpload = async (file: File | null) => {
    if (!file) return;
    setBusy(true);
    try {
      const formData = new FormData();
      formData.append('file', file);
      const res = await api.post<{
        job: ImportJob;
        suggested_mapping: { full_name: string; registration_number: string; email: string; mobile_number: string };
        sample_rows: Array<Record<string, string>>;
      }>('/admin/imports/parse/', formData);
      setActiveJob(res.data.job);
      setMapping({
        full_name: res.data.suggested_mapping.full_name || '',
        registration_number: res.data.suggested_mapping.registration_number || '',
        email: res.data.suggested_mapping.email || '',
        mobile_number: res.data.suggested_mapping.mobile_number || '',
      });
      setSampleRows(res.data.sample_rows || []);
      setStep('MAP_AND_ORG');
      notify('File parsed. Map columns and choose target batch.', 'success');
    } catch (err) {
      notify(extractApiError(err), 'error');
    } finally {
      setBusy(false);
    }
  };

  const handleSheetChange = async (sheetName: string) => {
    if (!activeJob) return;
    setBusy(true);
    try {
      const res = await api.post<{
        job: ImportJob;
        suggested_mapping: { full_name: string; registration_number: string; email: string; mobile_number: string };
        sample_rows: Array<Record<string, string>>;
      }>(`/admin/imports/${activeJob.id}/select-sheet/`, { sheet_name: sheetName });
      setActiveJob(res.data.job);
      setMapping({
        full_name: res.data.suggested_mapping.full_name || '',
        registration_number: res.data.suggested_mapping.registration_number || '',
        email: res.data.suggested_mapping.email || '',
        mobile_number: res.data.suggested_mapping.mobile_number || '',
      });
      setSampleRows(res.data.sample_rows || []);
    } catch (err) {
      notify(extractApiError(err), 'error');
    } finally {
      setBusy(false);
    }
  };

  const handleValidate = async () => {
    if (!activeJob) return;
    setBusy(true);
    try {
      const payload = {
        sheet_name: activeJob.selected_sheet,
        column_mapping: mapping,
        college_id: collegeId,
        department_id: departmentId,
        batch_id: batchMode === 'EXISTING' ? batchId : null,
        new_batch_name: batchMode === 'NEW' ? newBatchName : '',
      };
      const res = await api.post<{
        job: ImportJob;
        summary: { total_rows: number; valid_rows: number; invalid_rows: number; duplicate_rows: number };
        rows: ImportRow[];
      }>(`/admin/imports/${activeJob.id}/validate/`, payload);
      setActiveJob(res.data.job);
      setValidationSummary(res.data.summary);
      setPreviewRows(res.data.rows);
      setStep('PREVIEW');
    } catch (err) {
      notify(extractApiError(err), 'error');
    } finally {
      setBusy(false);
    }
  };

  const handleConfirmImport = async () => {
    if (!activeJob) return;
    setBusy(true);
    try {
      const res = await api.post<{
        job: ImportJob;
        rows: ImportRow[];
      }>(`/admin/imports/${activeJob.id}/confirm/`);
      setActiveJob(res.data.job);
      setPreviewRows(res.data.rows);
      setStep('SUMMARY');
      if (res.data.job.failed_count > 0) {
        notify(
          `Import finished: ${res.data.job.created_count} created, ${res.data.job.failed_count} failed. Review the error report for details.`,
          'error'
        );
      } else {
        notify(`Import finished: ${res.data.job.created_count} active student account(s) created.`, 'success');
      }
      qc.invalidateQueries({ queryKey: ['import-history'] });
      qc.invalidateQueries({ queryKey: ['admin-students'] });
      qc.invalidateQueries({ queryKey: ['batches'] });
    } catch (err) {
      notify(extractApiError(err), 'error');
    } finally {
      setBusy(false);
    }
  };

  const handleRetryJob = async (jobId: string) => {
    setBusy(true);
    try {
      const res = await api.post<{
        job: ImportJob;
        email_delivery: { sent: number; failed: number };
        rows: ImportRow[];
      }>(`/admin/imports/${jobId}/retry/`);
      notify(`Retry complete: ${res.data.job.created_count} total created.`, 'success');
      qc.invalidateQueries({ queryKey: ['import-history'] });
      qc.invalidateQueries({ queryKey: ['admin-students'] });
    } catch (err) {
      notify(extractApiError(err), 'error');
    } finally {
      setBusy(false);
    }
  };

  const downloadErrorsCsv = async (jobId: string) => {
    try {
      const res = await api.get<Blob>(`/admin/imports/${jobId}/errors-csv/`, { responseType: 'blob' });
      const url = URL.createObjectURL(res.data);
      const a = document.createElement('a');
      a.href = url;
      a.download = `import_errors_${jobId}.csv`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      notify(extractApiError(err), 'error');
    }
  };

  const resetWizard = () => {
    setStep('UPLOAD');
    setActiveJob(null);
    setSampleRows([]);
    setPreviewRows([]);
    setValidationSummary(null);
  };

  const headerOptions = (activeJob?.headers || []).map((h) => ({ value: h, label: h }));

  return (
    <div className="space-y-6">
      <PageHeader
        title="Student Import & History"
        description="Upload CSV or XLSX rosters, map columns, preview row-level validation, and import valid accounts safely."
        actions={
          step !== 'UPLOAD' ? (
            <Button variant="outline" onClick={resetWizard}>
              Start New Import
            </Button>
          ) : undefined
        }
      />

      <Card>
        <CardHeader>
          <CardTitle>
            {step === 'UPLOAD' && 'Step 1 — Upload CSV or XLSX File'}
            {step === 'MAP_AND_ORG' && 'Step 2 — Map Columns & Organisational Target'}
            {step === 'PREVIEW' && 'Step 3 — Validation Preview'}
            {step === 'SUMMARY' && 'Step 4 — Import Summary'}
          </CardTitle>
          <CardDescription>
            Supports UTF-8, UTF-8 BOM, UTF-16, Windows-1252, ISO-8859-1 CSVs and multi-sheet XLSX workbooks.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-5">
          {step === 'UPLOAD' && (
            <div className="space-y-4">
              <div className="p-3.5 rounded-xl bg-blue-50 border border-blue-200 text-xs text-blue-950 space-y-1">
                <p className="font-semibold">Automatic Initial Password Generation</p>
                <p>
                  Imported student accounts are activated immediately without email verification. Each student&apos;s initial password is generated automatically as{' '}
                  <code className="font-mono font-semibold bg-white/80 px-1.5 py-0.5 rounded border border-blue-200">
                    Last 4 chars of Register No + &quot;-&quot; + Last 4 digits of Mobile No
                  </code>{' '}
                  (for example, <span className="font-mono">23CS1045</span> &amp; <span className="font-mono">9876543210</span> → <span className="font-mono">1045-3210</span>) and securely hashed.
                </p>
              </div>
              <label className="flex flex-col items-center justify-center border-2 border-dashed border-slate-300 rounded-2xl p-10 text-center hover:border-slate-500 transition cursor-pointer bg-slate-50/50">
                <Upload className="h-8 w-8 text-slate-500 mb-3" />
                <p className="text-sm font-semibold text-slate-900">Select a CSV or XLSX file to parse</p>
                <p className="text-xs text-slate-500 mt-1">Include columns for Full Name, Registration Number, Email, and Mobile Number (max 10 MB)</p>
                <input
                  type="file"
                  accept=".csv,.xlsx,.xlsm"
                  className="hidden"
                  disabled={busy}
                  onChange={(e) => handleFileUpload(e.target.files?.[0] || null)}
                />
              </label>
            </div>
          )}

          {step === 'MAP_AND_ORG' && activeJob && (
            <div className="space-y-5">
              <div className="p-3.5 rounded-xl bg-slate-50 border border-slate-200 flex flex-wrap gap-4 text-xs text-slate-700">
                <span>File: <strong>{activeJob.original_filename}</strong></span>
                <span>Type: <strong>{activeJob.file_type}</strong></span>
                <span>Encoding: <strong>{activeJob.detected_encoding}</strong></span>
                {activeJob.detected_delimiter && <span>Delimiter: <strong>{JSON.stringify(activeJob.detected_delimiter)}</strong></span>}
                <span>Rows detected: <strong>{activeJob.total_rows}</strong></span>
              </div>

              {activeJob.file_type === 'XLSX' && activeJob.available_sheets.length > 0 && (
                <Select
                  label="Worksheet"
                  value={activeJob.selected_sheet}
                  onChange={(e) => handleSheetChange(e.target.value)}
                  options={activeJob.available_sheets.map((s) => ({ value: s, label: s }))}
                />
              )}

              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
                <Select
                  label="Full Name Column"
                  placeholder="Select column"
                  value={mapping.full_name}
                  onChange={(e) => setMapping({ ...mapping, full_name: e.target.value })}
                  options={headerOptions}
                />
                <Select
                  label="Registration Number Column"
                  placeholder="Select column"
                  value={mapping.registration_number}
                  onChange={(e) => setMapping({ ...mapping, registration_number: e.target.value })}
                  options={headerOptions}
                />
                <Select
                  label="Email Column"
                  placeholder="Select column"
                  value={mapping.email}
                  onChange={(e) => setMapping({ ...mapping, email: e.target.value })}
                  options={headerOptions}
                />
                <Select
                  label="Mobile Number Column"
                  placeholder="Select column"
                  value={mapping.mobile_number}
                  onChange={(e) => setMapping({ ...mapping, mobile_number: e.target.value })}
                  options={headerOptions}
                />
              </div>

              {sampleRows.length > 0 && (
                <div className="border border-slate-200 rounded-xl overflow-x-auto">
                  <table className="w-full text-left text-xs border-collapse">
                    <thead>
                      <tr className="bg-slate-50 border-b border-slate-200">
                        {activeJob.headers.map((h) => (
                          <th key={h} className="px-3 py-2 font-semibold text-slate-600">{h}</th>
                        ))}
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {sampleRows.slice(0, 5).map((r, i) => (
                        <tr key={i}>
                          {activeJob.headers.map((h) => (
                            <td key={h} className="px-3 py-2 text-slate-700">{r[h] || '—'}</td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 pt-2 border-t border-slate-100">
                <Select
                  label="Target College"
                  placeholder="Select College"
                  value={collegeId}
                  onChange={(e) => {
                    setCollegeId(e.target.value);
                    setDepartmentId('');
                    setBatchId('');
                  }}
                  options={(collegesQuery.data || []).filter((c) => c.is_active).map((c) => ({ value: c.id, label: `${c.name} (${c.code})` }))}
                />
                <Select
                  label="Target Department"
                  placeholder="Select Department"
                  value={departmentId}
                  disabled={!collegeId}
                  onChange={(e) => {
                    setDepartmentId(e.target.value);
                    setBatchId('');
                  }}
                  options={(deptsQuery.data || []).filter((d) => d.is_active).map((d) => ({ value: d.id, label: `${d.name} (${d.code})` }))}
                />
              </div>

              <div className="space-y-3">
                <div className="flex items-center gap-4 text-sm">
                  <label className="flex items-center gap-2 cursor-pointer">
                    <input type="radio" checked={batchMode === 'EXISTING'} onChange={() => setBatchMode('EXISTING')} />
                    <span>Import into existing batch</span>
                  </label>
                  <label className="flex items-center gap-2 cursor-pointer">
                    <input type="radio" checked={batchMode === 'NEW'} onChange={() => setBatchMode('NEW')} />
                    <span>Create new batch</span>
                  </label>
                </div>

                {batchMode === 'EXISTING' ? (
                  <Select
                    label="Select Existing Batch"
                    placeholder="Choose batch"
                    value={batchId}
                    disabled={!departmentId}
                    onChange={(e) => setBatchId(e.target.value)}
                    options={(batchesQuery.data || []).filter((b) => b.is_active).map((b) => ({ value: b.id, label: `${b.name} (${b.code})` }))}
                  />
                ) : (
                  <Input
                    label="New Batch Name"
                    placeholder="e.g. CSE 2026 Cohort B"
                    value={newBatchName}
                    onChange={(e) => setNewBatchName(e.target.value)}
                  />
                )}
              </div>

              <div className="flex justify-end gap-2">
                <Button variant="outline" onClick={resetWizard}>Cancel</Button>
                <Button
                  loading={busy}
                  disabled={!mapping.full_name || !mapping.registration_number || !mapping.email || !mapping.mobile_number || !collegeId || !departmentId || (batchMode === 'EXISTING' ? !batchId : !newBatchName.trim())}
                  onClick={handleValidate}
                >
                  Validate &amp; Preview Records
                </Button>
              </div>
            </div>
          )}

          {step === 'PREVIEW' && validationSummary && (
            <div className="space-y-4">
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                <div className="p-3 rounded-xl bg-slate-50 border border-slate-200 text-center">
                  <p className="text-xs text-slate-500">Total Rows</p>
                  <p className="text-lg font-bold text-slate-900">{validationSummary.total_rows}</p>
                </div>
                <div className="p-3 rounded-xl bg-emerald-50 border border-emerald-200 text-center">
                  <p className="text-xs text-emerald-700">Valid</p>
                  <p className="text-lg font-bold text-emerald-900">{validationSummary.valid_rows}</p>
                </div>
                <div className="p-3 rounded-xl bg-amber-50 border border-amber-200 text-center">
                  <p className="text-xs text-amber-700">Duplicates</p>
                  <p className="text-lg font-bold text-amber-900">{validationSummary.duplicate_rows}</p>
                </div>
                <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-center">
                  <p className="text-xs text-rose-700">Invalid</p>
                  <p className="text-lg font-bold text-rose-900">{validationSummary.invalid_rows}</p>
                </div>
              </div>

              <div className="border border-slate-200 rounded-xl overflow-hidden max-h-96 overflow-y-auto">
                <DataTable
                  rowKey={(r) => r.id}
                  data={previewRows}
                  columns={[
                    { key: 'row', header: 'Row', render: (r) => <span className="font-mono text-xs">{r.row_number}</span> },
                    { key: 'name', header: 'Name', render: (r) => r.full_name || '—' },
                    { key: 'reg', header: 'Reg. No', render: (r) => <span className="font-mono text-xs">{r.registration_number || '—'}</span> },
                    { key: 'email', header: 'Email', render: (r) => r.email || '—' },
                    { key: 'status', header: 'Validation', render: (r) => <StatusBadge status={r.status} /> },
                    { key: 'err', header: 'Notes', render: (r) => <span className="text-xs text-rose-700">{r.error_message || 'Ready'}</span> },
                  ]}
                />
              </div>

              <div className="flex justify-between items-center pt-2">
                <Button variant="outline" onClick={() => setStep('MAP_AND_ORG')}>Back to Mapping</Button>
                <Button loading={busy} disabled={validationSummary.valid_rows === 0} onClick={handleConfirmImport}>
                  Confirm &amp; Import {validationSummary.valid_rows} Valid Students
                </Button>
              </div>
            </div>
          )}

          {step === 'SUMMARY' && activeJob && (
            <div className="space-y-4">
              <div className="p-4 rounded-xl bg-slate-50 border border-slate-200 flex flex-wrap items-center justify-between gap-4">
                <div className="space-y-1 text-sm">
                  <p className="font-semibold text-slate-900">
                    Batch: {activeJob.batch_name} ({activeJob.batch_code})
                  </p>
                  <p className="text-xs text-slate-600">
                    Created: <strong>{activeJob.created_count}</strong> · Skipped: <strong>{activeJob.skipped_count}</strong> · Failed: <strong>{activeJob.failed_count}</strong>
                  </p>
                  <p className="text-xs text-slate-500">
                    Passwords were automatically generated using <span className="font-mono">RegNoLast4-MobileLast4</span> and securely hashed.
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  <StatusBadge status={activeJob.status} />
                  {(activeJob.skipped_count > 0 || activeJob.failed_count > 0) && (
                    <Button size="sm" variant="outline" icon={<Download className="h-3.5 w-3.5" />} onClick={() => downloadErrorsCsv(activeJob.id)}>
                      Download Error Report
                    </Button>
                  )}
                </div>
              </div>

              <Button onClick={resetWizard}>Finish</Button>
            </div>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <FileSpreadsheet className="h-4 w-4 text-slate-600" />
            Import History
          </CardTitle>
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
              emptyTitle="No past imports"
              columns={[
                { key: 'file', header: 'File', render: (r) => <span className="font-medium text-slate-900">{r.original_filename}</span> },
                { key: 'target', header: 'Target Batch', render: (r) => r.batch_name ? `${r.batch_name} (${r.batch_code})` : '—' },
                {
                  key: 'counts',
                  header: 'Outcome',
                  render: (r) => (
                    <span className="text-xs text-slate-600 tabular-nums">
                      {r.created_count} created / {r.skipped_count} skipped / {r.failed_count} failed
                    </span>
                  ),
                },
                { key: 'status', header: 'Status', render: (r) => <StatusBadge status={r.status} /> },
                { key: 'date', header: 'Date', render: (r) => <span className="text-xs text-slate-500">{new Date(r.created_at).toLocaleString()}</span> },
                {
                  key: 'dl',
                  header: 'Actions',
                  className: 'text-right',
                  render: (r) => (
                    <div className="flex items-center justify-end gap-1.5">
                      {(r.failed_count > 0 || r.status === 'FAILED' || r.status === 'PROCESSING') && (
                        <Button size="sm" variant="outline" loading={busy} icon={<RotateCcw className="h-3.5 w-3.5" />} onClick={() => handleRetryJob(r.id)}>
                          Retry
                        </Button>
                      )}
                      {(r.skipped_count > 0 || r.failed_count > 0) && (
                        <Button size="sm" variant="outline" icon={<Download className="h-3.5 w-3.5" />} onClick={() => downloadErrorsCsv(r.id)}>
                          CSV
                        </Button>
                      )}
                    </div>
                  ),
                },
              ]}
            />
            <Pagination page={historyPage} totalCount={historyQuery.data?.count || 0} onPageChange={setHistoryPage} />
          </>
        )}
      </Card>
    </div>
  );
}
