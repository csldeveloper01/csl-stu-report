import { useEffect, useRef, useState } from 'react';
import { isAxiosError } from 'axios';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  AlertCircle,
  CheckCircle2,
  Download,
  FileSpreadsheet,
  FileText,
  Info,
  RotateCcw,
  ShieldCheck,
  Upload,
  X,
} from 'lucide-react';
import {
  api,
  extractApiError,
  IMPORT_REQUEST_TIMEOUT_MS,
  isRequestTimeoutError,
} from '../../api/client';
import { useToast } from '../../context/ToastContext';
import type { Batch, College, Department, PaginatedResponse } from '../../types';
import { Button } from '../../components/ui/Button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '../../components/ui/Card';
import { Input, Select } from '../../components/ui/Input';
import { PageHeader } from '../../components/ui/PageHeader';
import { StatusBadge } from '../../components/ui/Badge';
import { DataTable, Pagination } from '../../components/ui/Table';
import { ErrorState, LoadingState } from '../../components/ui/States';
import {
  buildSampleCsvContent,
  formatFileSize,
  MAX_IMPORT_FILE_SIZE_MB,
  validateImportFile,
} from './csvImportTemplate';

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
  processing_started_at?: string | null;
  completed_at?: string | null;
  last_error?: string;
  is_stale_processing?: boolean;
}

interface ImportRow {
  id: string;
  row_number: number;
  full_name: string;
  registration_number: string;
  email: string;
  department_name?: string;
  status: string;
  error_message: string;
}

interface DepartmentResolutionItem {
  csv_name: string;
  normalized_key: string;
  status: 'EXISTING' | 'NEW';
  student_count: number;
  matched_department_id: string | null;
  matched_department_name: string | null;
  matched_department_code: string | null;
}

interface DepartmentResolutionState {
  has_departments: boolean;
  unresolved_count: number;
  departments: DepartmentResolutionItem[];
}

type DepartmentDecision =
  | { action: 'CREATE' }
  | { action: 'MAP_EXISTING'; department_id: string };

const REQUIRED_COLUMNS_DOC = [
  { column: 'full_name', required: true, description: "Student's full name (min 3 letters)", example: 'Arun Kumar' },
  { column: 'registration_number', required: true, description: 'Unique registration number (min 4 chars)', example: '26CS1048' },
  { column: 'email', required: false, description: 'Optional student email address', example: 'arun@example.com' },
  { column: 'mobile_number', required: false, description: 'Optional mobile number (8–15 digits)', example: '9876500001' },
  { column: 'department', required: false, description: 'Optional department name (matched or created on confirm)', example: 'Computer Science' },
];

export function StudentImportPage() {
  const { notify } = useToast();
  const qc = useQueryClient();
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const inFlightRef = useRef(false);

  const [step, setStep] = useState<'UPLOAD' | 'MAP_AND_ORG' | 'PREVIEW' | 'SUMMARY'>('UPLOAD');
  const [busy, setBusy] = useState(false);
  const [processingLabel, setProcessingLabel] = useState<string | null>(null);
  const [slowOperation, setSlowOperation] = useState(false);

  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [fileError, setFileError] = useState<string | null>(null);
  const [isDragging, setIsDragging] = useState(false);

  const [activeJob, setActiveJob] = useState<ImportJob | null>(null);
  const [sampleRows, setSampleRows] = useState<Array<Record<string, string>>>([]);
  const [mapping, setMapping] = useState<{
    full_name: string;
    registration_number: string;
    email: string;
    mobile_number: string;
    department: string;
  }>({
    full_name: '',
    registration_number: '',
    email: '',
    mobile_number: '',
    department: '',
  });
  const [collegeId, setCollegeId] = useState('');
  const [departmentId, setDepartmentId] = useState('');
  const [batchMode, setBatchMode] = useState<'EXISTING' | 'NEW'>('EXISTING');
  const [batchId, setBatchId] = useState('');
  const [newBatchName, setNewBatchName] = useState('');
  const [previewRows, setPreviewRows] = useState<ImportRow[]>([]);
  const [departmentResolution, setDepartmentResolution] = useState<DepartmentResolutionState | null>(null);
  const [departmentDecisions, setDepartmentDecisions] = useState<Record<string, DepartmentDecision>>({});
  const [validationSummary, setValidationSummary] = useState<{
    total_rows: number;
    valid_rows: number;
    invalid_rows: number;
    duplicate_rows: number;
  } | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [historyPage, setHistoryPage] = useState(1);
  const [pollingJobId, setPollingJobId] = useState<string | null>(null);

  useEffect(() => {
    if (!busy) return;
    const timer = window.setTimeout(() => setSlowOperation(true), 4000);
    return () => {
      window.clearTimeout(timer);
      setSlowOperation(false);
    };
  }, [busy]);

  useEffect(() => {
    if (!pollingJobId) return;
    let cancelled = false;
    let attempts = 0;
    const maxAttempts = 20;

    const timer = window.setInterval(async () => {
      attempts += 1;
      try {
        const detail = await api.get<{ job: ImportJob; rows: ImportRow[] }>(`/admin/imports/${pollingJobId}/`, {
          timeout: IMPORT_REQUEST_TIMEOUT_MS,
        });
        if (cancelled) return;
        const job = detail.data.job;
        if (job.status !== 'PROCESSING' || job.is_stale_processing || attempts >= maxAttempts) {
          setPollingJobId(null);
          setActiveJob(job);
          setPreviewRows(detail.data.rows);
          qc.invalidateQueries({ queryKey: ['import-history'] });
          qc.invalidateQueries({ queryKey: ['admin-students'] });
          qc.invalidateQueries({ queryKey: ['batches'] });
          qc.invalidateQueries({ queryKey: ['batches-by-dept'] });
          qc.invalidateQueries({ queryKey: ['tutor-dashboard'] });
          if (job.status !== 'PROCESSING') {
            setActionError(job.last_error || null);
            setStep('SUMMARY');
          }
        }
      } catch {
        if (attempts >= maxAttempts && !cancelled) {
          setPollingJobId(null);
        }
      }
    }, 3000);

    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [pollingJobId, qc]);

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
    queryKey: ['batches-by-dept', collegeId, departmentId, Boolean(mapping.department)],
    enabled: Boolean(departmentId || (collegeId && mapping.department)),
    queryFn: async () => {
      const params: Record<string, string | number> = { page_size: 100 };
      if (departmentId) {
        params.department = departmentId;
      } else if (collegeId) {
        params.college = collegeId;
      }
      return (await api.get<PaginatedResponse<Batch>>('/organisations/batches/', { params })).data.results;
    },
  });
  const historyQuery = useQuery({
    queryKey: ['import-history', historyPage],
    queryFn: async () => (await api.get<PaginatedResponse<ImportJob>>('/admin/imports/', { params: { page: historyPage } })).data,
  });

  const handleDownloadSampleCsv = () => {
    const csvContent = buildSampleCsvContent();
    const blob = new Blob([csvContent], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = 'csl_student_import_template.csv';
    link.click();
    URL.revokeObjectURL(url);
  };

  const handleDownloadSampleXlsx = async () => {
    try {
      const res = await api.get<Blob>('/admin/imports/sample-xlsx/', {
        responseType: 'blob',
        timeout: IMPORT_REQUEST_TIMEOUT_MS,
      });
      const url = URL.createObjectURL(res.data);
      const link = document.createElement('a');
      link.href = url;
      link.download = 'csl_student_import_template.xlsx';
      link.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      notify(extractApiError(err, 'Failed to download Excel sample template.'), 'error');
    }
  };

  const handleSelectCandidateFile = async (file: File | null) => {
    setActionError(null);
    setFileError(null);
    if (!file) {
      setSelectedFile(null);
      return;
    }
    const validationErr = await validateImportFile(file);
    if (validationErr) {
      setSelectedFile(null);
      setFileError(validationErr);
      if (fileInputRef.current) fileInputRef.current.value = '';
      return;
    }
    setSelectedFile(file);
  };

  const clearSelectedFile = () => {
    setSelectedFile(null);
    setFileError(null);
    setActionError(null);
    if (fileInputRef.current) fileInputRef.current.value = '';
  };

  const handleFileUpload = async () => {
    if (!selectedFile || inFlightRef.current) return;
    inFlightRef.current = true;
    setBusy(true);
    setActionError(null);
    setProcessingLabel('Uploading and parsing file headers...');
    try {
      const formData = new FormData();
      formData.append('file', selectedFile);
      const res = await api.post<{
        job: ImportJob;
        suggested_mapping: { full_name: string; registration_number: string; email: string; mobile_number: string; department?: string };
        sample_rows: Array<Record<string, string>>;
      }>('/admin/imports/parse/', formData, { timeout: IMPORT_REQUEST_TIMEOUT_MS });
      setActiveJob(res.data.job);
      setMapping({
        full_name: res.data.suggested_mapping.full_name || '',
        registration_number: res.data.suggested_mapping.registration_number || '',
        email: res.data.suggested_mapping.email || '',
        mobile_number: res.data.suggested_mapping.mobile_number || '',
        department: res.data.suggested_mapping.department || '',
      });
      setSampleRows(res.data.sample_rows || []);
      setStep('MAP_AND_ORG');
      notify('File parsed. Review column mapping and target batch.', 'success');
    } catch (err) {
      const msg = extractApiError(err, 'Unable to parse uploaded file.');
      setActionError(msg);
      notify(msg, 'error');
    } finally {
      inFlightRef.current = false;
      setBusy(false);
      setProcessingLabel(null);
    }
  };

  const handleSheetChange = async (sheetName: string) => {
    if (!activeJob || inFlightRef.current) return;
    inFlightRef.current = true;
    setBusy(true);
    setActionError(null);
    setProcessingLabel('Loading selected worksheet...');
    try {
      const res = await api.post<{
        job: ImportJob;
        suggested_mapping: { full_name: string; registration_number: string; email: string; mobile_number: string; department?: string };
        sample_rows: Array<Record<string, string>>;
      }>(`/admin/imports/${activeJob.id}/select-sheet/`, { sheet_name: sheetName }, { timeout: IMPORT_REQUEST_TIMEOUT_MS });
      setActiveJob(res.data.job);
      setMapping({
        full_name: res.data.suggested_mapping.full_name || '',
        registration_number: res.data.suggested_mapping.registration_number || '',
        email: res.data.suggested_mapping.email || '',
        mobile_number: res.data.suggested_mapping.mobile_number || '',
        department: res.data.suggested_mapping.department || '',
      });
      setSampleRows(res.data.sample_rows || []);
    } catch (err) {
      const msg = extractApiError(err);
      setActionError(msg);
      notify(msg, 'error');
    } finally {
      inFlightRef.current = false;
      setBusy(false);
      setProcessingLabel(null);
    }
  };

  const handleValidate = async () => {
    if (!activeJob || inFlightRef.current) return;
    inFlightRef.current = true;
    setBusy(true);
    setActionError(null);
    setProcessingLabel('Validating rows, checking duplicates, and verifying registration & mobile numbers...');
    try {
      const payload = {
        sheet_name: activeJob.selected_sheet,
        column_mapping: mapping,
        college_id: collegeId,
        department_id: departmentId || null,
        batch_id: batchMode === 'EXISTING' ? batchId : null,
        new_batch_name: batchMode === 'NEW' ? newBatchName : '',
      };
      const res = await api.post<{
        job: ImportJob;
        summary: { total_rows: number; valid_rows: number; invalid_rows: number; duplicate_rows: number };
        department_resolution?: DepartmentResolutionState;
        rows: ImportRow[];
      }>(`/admin/imports/${activeJob.id}/validate/`, payload, { timeout: IMPORT_REQUEST_TIMEOUT_MS });
      setActiveJob(res.data.job);
      setValidationSummary(res.data.summary);
      setDepartmentResolution(res.data.department_resolution ?? null);
      setDepartmentDecisions({});
      setPreviewRows(res.data.rows);
      setStep('PREVIEW');
    } catch (err) {
      const msg = extractApiError(err);
      setActionError(msg);
      notify(msg, 'error');
    } finally {
      inFlightRef.current = false;
      setBusy(false);
      setProcessingLabel(null);
    }
  };

  const reconcileTimedOutJob = async (jobId: string): Promise<boolean> => {
    try {
      const detail = await api.get<{ job: ImportJob; rows: ImportRow[] }>(`/admin/imports/${jobId}/`, {
        timeout: IMPORT_REQUEST_TIMEOUT_MS,
      });
      const job = detail.data.job;
      setActiveJob(job);
      setPreviewRows(detail.data.rows);
      qc.invalidateQueries({ queryKey: ['import-history'] });
      qc.invalidateQueries({ queryKey: ['admin-students'] });
      qc.invalidateQueries({ queryKey: ['batches'] });

      if (job.status === 'COMPLETED' || job.status === 'PARTIAL' || job.status === 'FAILED') {
        setPollingJobId(null);
        setStep('SUMMARY');
        if (job.status === 'FAILED') {
          const errText = job.last_error || `Import failed (${job.failed_count} failed, ${job.skipped_count} skipped).`;
          setActionError(errText);
          notify(errText, 'error');
        } else {
          notify(
            `Import finished on the server: ${job.created_count} created, ${job.skipped_count} skipped, ${job.failed_count} failed.`,
            'success'
          );
        }
        return true;
      }
      if (job.status === 'PROCESSING') {
        if (job.is_stale_processing) {
          setPollingJobId(null);
          setActionError(
            'A previous import execution stalled. Safe partial progress was preserved; you can Retry remaining rows.'
          );
          setStep('SUMMARY');
        } else {
          setPollingJobId(job.id);
          setActionError(
            'Import is actively running on the server. Status will update automatically once complete.'
          );
        }
        return true;
      }
    } catch {
      // Fall through to generic timeout error message
    }
    return false;
  };

  const handleConfirmImport = async () => {
    if (!activeJob || inFlightRef.current) return;
    inFlightRef.current = true;
    setBusy(true);
    setActionError(null);
    setProcessingLabel('Creating active student accounts and securely hashing initial passwords...');
    try {
      const res = await api.post<{
        job: ImportJob;
        rows: ImportRow[];
      }>(
        `/admin/imports/${activeJob.id}/confirm/`,
        Object.keys(departmentDecisions).length > 0 ? { department_resolutions: departmentDecisions } : undefined,
        { timeout: IMPORT_REQUEST_TIMEOUT_MS }
      );
      setPollingJobId(null);
      setActiveJob(res.data.job);
      setPreviewRows(res.data.rows);
      setStep('SUMMARY');
      if (res.data.job.failed_count > 0 || res.data.job.status === 'FAILED') {
        notify(
          `Import finished: ${res.data.job.created_count} created, ${res.data.job.failed_count} failed. Review the error report for details.`,
          'error'
        );
      } else {
        notify(`Import finished: ${res.data.job.created_count} active student account(s) created.`, 'success');
      }
      ['import-history', 'admin-students', 'batches', 'batches-all', 'batches-by-dept', 'departments', 'departments-by-college', 'departments-all', 'colleges'].forEach((k) =>
        qc.invalidateQueries({ queryKey: [k] })
      );
    } catch (err) {
      const isConflict = isAxiosError(err) && err.response?.status === 409;
      if ((isRequestTimeoutError(err) || isConflict) && (await reconcileTimedOutJob(activeJob.id))) {
        return;
      }
      const msg = extractApiError(err);
      setActionError(msg);
      notify(msg, 'error');
      qc.invalidateQueries({ queryKey: ['import-history'] });
    } finally {
      inFlightRef.current = false;
      setBusy(false);
      setProcessingLabel(null);
    }
  };

  const handleRetryJob = async (jobId: string) => {
    if (inFlightRef.current) return;
    inFlightRef.current = true;
    setBusy(true);
    setActionError(null);
    setProcessingLabel('Retrying eligible rows safely without duplicating existing student accounts...');
    try {
      const res = await api.post<{
        job: ImportJob;
        rows: ImportRow[];
      }>(`/admin/imports/${jobId}/retry/`, undefined, { timeout: IMPORT_REQUEST_TIMEOUT_MS });
      setPollingJobId(null);
      setActiveJob(res.data.job);
      setPreviewRows(res.data.rows);
      setStep('SUMMARY');
      if (res.data.job.failed_count > 0 || res.data.job.status === 'FAILED') {
        notify(`Retry finished: ${res.data.job.created_count} created, ${res.data.job.failed_count} failed.`, 'error');
      } else {
        notify(`Retry complete: ${res.data.job.created_count} total created.`, 'success');
      }
      qc.invalidateQueries({ queryKey: ['import-history'] });
      qc.invalidateQueries({ queryKey: ['admin-students'] });
      qc.invalidateQueries({ queryKey: ['batches'] });
    } catch (err) {
      const isConflict = isAxiosError(err) && err.response?.status === 409;
      if ((isRequestTimeoutError(err) || isConflict) && (await reconcileTimedOutJob(jobId))) {
        return;
      }
      const msg = extractApiError(err);
      setActionError(msg);
      notify(msg, 'error');
      qc.invalidateQueries({ queryKey: ['import-history'] });
      qc.invalidateQueries({ queryKey: ['admin-students'] });
    } finally {
      inFlightRef.current = false;
      setBusy(false);
      setProcessingLabel(null);
    }
  };

  const downloadErrorsCsv = async (jobId: string) => {
    try {
      const res = await api.get<Blob>(`/admin/imports/${jobId}/errors-csv/`, {
        responseType: 'blob',
        timeout: IMPORT_REQUEST_TIMEOUT_MS,
      });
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
    setSelectedFile(null);
    setFileError(null);
    setActionError(null);
    setActiveJob(null);
    setSampleRows([]);
    setPreviewRows([]);
    setValidationSummary(null);
    if (fileInputRef.current) fileInputRef.current.value = '';
  };

  const headerOptions = (activeJob?.headers || []).map((h) => ({ value: h, label: h }));

  return (
    <div className="space-y-6">
      <PageHeader
        title="Student Import & History"
        description="Import student rosters via CSV or XLSX with automatic initial password generation and row-level validation."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Button variant="outline" icon={<Download className="h-4 w-4" />} onClick={handleDownloadSampleCsv}>
              Download Sample CSV
            </Button>
            <Button variant="outline" icon={<FileSpreadsheet className="h-4 w-4" />} onClick={handleDownloadSampleXlsx}>
              Download Sample Excel
            </Button>
            {step !== 'UPLOAD' && (
              <Button variant="outline" disabled={busy} onClick={resetWizard}>
                Start New Import
              </Button>
            )}
          </div>
        }
      />

      {step === 'UPLOAD' && (
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
          <Card className="lg:col-span-2">
            <CardHeader className="pb-3">
              <CardTitle className="flex items-center gap-2 text-base">
                <Info className="h-4 w-4 text-[#114b9a]" />
                CSV Column Requirements
              </CardTitle>
              <CardDescription>
                Include the required columns below (email and mobile number are optional; aliases are auto-mapped in Step 2).
              </CardDescription>
            </CardHeader>
            <CardContent className="pt-0">
              <div className="border border-slate-200 rounded-xl overflow-x-auto">
                <table className="w-full text-left text-xs border-collapse">
                  <thead>
                    <tr className="bg-slate-50 border-b border-slate-200">
                      <th className="px-3.5 py-2 font-semibold text-slate-700">Column</th>
                      <th className="px-3.5 py-2 font-semibold text-slate-700">Required</th>
                      <th className="px-3.5 py-2 font-semibold text-slate-700">Description</th>
                      <th className="px-3.5 py-2 font-semibold text-slate-700">Example</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {REQUIRED_COLUMNS_DOC.map((col) => (
                      <tr key={col.column}>
                        <td className="px-3.5 py-2 font-mono font-semibold text-slate-900">{col.column}</td>
                        <td className="px-3.5 py-2">
                          {col.required ? (
                            <span className="inline-flex px-2 py-0.5 rounded-full text-[11px] font-semibold bg-emerald-50 text-emerald-700 border border-emerald-200">
                              Required
                            </span>
                          ) : (
                            <span className="inline-flex px-2 py-0.5 rounded-full text-[11px] font-medium bg-slate-100 text-slate-600">
                              Optional
                            </span>
                          )}
                        </td>
                        <td className="px-3.5 py-2 text-slate-600">{col.description}</td>
                        <td className="px-3.5 py-2 font-mono text-slate-700">{col.example}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <div className="mt-3 flex flex-wrap items-center gap-2 text-[11px] text-slate-600">
                <span className="font-semibold text-slate-800">Supported formats &amp; encodings:</span>
                <span className="px-2 py-0.5 rounded-md bg-slate-100 font-mono">.csv</span>
                <span className="px-2 py-0.5 rounded-md bg-slate-100">UTF-8</span>
                <span className="px-2 py-0.5 rounded-md bg-slate-100">UTF-8 with BOM</span>
                <span className="px-2 py-0.5 rounded-md bg-slate-100">UTF-16</span>
                <span className="px-2 py-0.5 rounded-md bg-slate-100">Windows-1252</span>
                <span className="px-2 py-0.5 rounded-md bg-slate-100 font-mono">.xlsx / .xlsm</span>
              </div>
            </CardContent>
          </Card>

          <Card className="border-blue-200 bg-blue-50/40">
            <CardHeader className="pb-3">
              <CardTitle className="flex items-center gap-2 text-base text-blue-950">
                <ShieldCheck className="h-4 w-4 text-[#114b9a]" />
                Initial Password Formula
              </CardTitle>
              <CardDescription className="text-blue-900/80">
                Generated and securely hashed automatically on the backend.
              </CardDescription>
            </CardHeader>
            <CardContent className="pt-0 space-y-3 text-xs text-blue-950">
              <div className="p-2.5 rounded-lg bg-white border border-blue-200 font-mono text-[11px] font-semibold text-slate-900">
                Last 4 chars of RegNo + &quot;-&quot; + First 3 letters of Full Name
              </div>
              <div className="text-[11px] space-y-0.5 text-blue-900">
                <p>
                  Example: <span className="font-mono font-semibold">26CS1048</span> &amp;{' '}
                  <span className="font-mono font-semibold">Arun Kumar</span> →{' '}
                  <span className="font-mono font-semibold text-slate-900">1048-Aru</span>
                </p>
                <p>
                  Example: <span className="font-mono font-semibold">23CSEABX</span> &amp;{' '}
                  <span className="font-mono font-semibold">Maria Joseph</span> →{' '}
                  <span className="font-mono font-semibold text-slate-900">EABX-Mar</span>
                </p>
              </div>
              <ul className="space-y-1 text-[11px] text-blue-900/90 list-disc pl-4">
                <li>Registration number (4+ chars) &amp; full name (3+ letters) are required; email &amp; mobile are optional.</li>
                <li>Students sign in using their Registration Number + Initial Password.</li>
                <li>Passwords are Argon2-hashed and never exposed in bulk import API responses or logs.</li>
                <li>Every imported student must change their initial password immediately on first login.</li>
              </ul>
            </CardContent>
          </Card>
        </div>
      )}

      <Card>
        <CardHeader>
          <CardTitle>
            {step === 'UPLOAD' && 'Step 1 — Select or Drop CSV File'}
            {step === 'MAP_AND_ORG' && 'Step 2 — Map Columns & Organisational Target'}
            {step === 'PREVIEW' && 'Step 3 — Validation Preview & Confirmation'}
            {step === 'SUMMARY' && 'Step 4 — Import Results'}
          </CardTitle>
          <CardDescription>
            {step === 'UPLOAD'
              ? `Maximum file size ${MAX_IMPORT_FILE_SIZE_MB} MB. Files are validated before upload and imported only after your review.`
              : 'Review detected records carefully before confirming student account creation.'}
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-5">
          {busy && processingLabel && (
            <div role="status" className="p-3.5 rounded-xl bg-slate-900 text-white text-xs space-y-1">
              <div className="flex items-center gap-2 font-medium">
                <span className="inline-block h-3.5 w-3.5 rounded-full border-2 border-white border-t-transparent animate-spin" />
                <span>{processingLabel}</span>
              </div>
              {slowOperation && (
                <p className="text-slate-300 pl-5">
                  This batch is taking a few moments to process on the server. Please wait and do not refresh or re-submit.
                </p>
              )}
            </div>
          )}

          {actionError && (
            <div role="alert" className="p-3.5 rounded-xl bg-rose-50 border border-rose-200 text-xs text-rose-800 flex items-start gap-2">
              <AlertCircle className="h-4 w-4 shrink-0 mt-0.5" />
              <span>{actionError}</span>
            </div>
          )}

          {step === 'UPLOAD' && (
            <div className="space-y-4">
              <div
                role="button"
                tabIndex={0}
                aria-label="CSV file upload dropzone"
                onClick={() => !busy && fileInputRef.current?.click()}
                onKeyDown={(e) => {
                  if ((e.key === 'Enter' || e.key === ' ') && !busy) {
                    e.preventDefault();
                    fileInputRef.current?.click();
                  }
                }}
                onDragEnter={(e) => {
                  e.preventDefault();
                  e.stopPropagation();
                  setIsDragging(true);
                }}
                onDragOver={(e) => {
                  e.preventDefault();
                  e.stopPropagation();
                  if (!isDragging) setIsDragging(true);
                }}
                onDragLeave={(e) => {
                  e.preventDefault();
                  e.stopPropagation();
                  if (e.currentTarget === e.target) setIsDragging(false);
                }}
                onDrop={(e) => {
                  e.preventDefault();
                  e.stopPropagation();
                  setIsDragging(false);
                  if (busy) return;
                  const dropped = e.dataTransfer?.files?.[0] || null;
                  void handleSelectCandidateFile(dropped);
                }}
                className={`flex flex-col items-center justify-center border-2 border-dashed rounded-2xl p-9 text-center transition cursor-pointer outline-none focus-visible:ring-2 focus-visible:ring-slate-900 ${
                  isDragging
                    ? 'border-[#114b9a] bg-blue-50/70'
                    : fileError
                      ? 'border-rose-300 bg-rose-50/30 hover:border-rose-400'
                      : 'border-slate-300 bg-slate-50/50 hover:border-slate-500'
                }`}
              >
                <Upload className={`h-8 w-8 mb-3 ${isDragging ? 'text-[#114b9a]' : 'text-slate-500'}`} />
                <p className="text-sm font-semibold text-slate-900">Drag and drop your CSV file here.</p>
                <p className="text-xs text-slate-600 mt-1">
                  or <span className="font-semibold text-[#114b9a] underline">browse files</span>
                </p>
                <p className="text-[11px] text-slate-500 mt-2">
                  Accepts .csv files (UTF-8, UTF-8 BOM, UTF-16, Windows-1252) and .xlsx workbooks up to {MAX_IMPORT_FILE_SIZE_MB} MB.
                </p>
                <input
                  ref={fileInputRef}
                  type="file"
                  accept=".csv,.xlsx,.xlsm,text/csv"
                  aria-label="Browse CSV file"
                  className="hidden"
                  disabled={busy}
                  onChange={(e) => void handleSelectCandidateFile(e.target.files?.[0] || null)}
                />
              </div>

              {fileError && (
                <div role="alert" className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-xs font-medium text-rose-800 flex items-start gap-2">
                  <AlertCircle className="h-4 w-4 shrink-0 mt-0.5" />
                  <span>{fileError}</span>
                </div>
              )}

              {selectedFile && (
                <div className="p-3.5 rounded-xl bg-slate-50 border border-slate-200 flex flex-wrap items-center justify-between gap-3">
                  <div className="flex items-center gap-3 min-w-0">
                    <div className="h-9 w-9 rounded-lg bg-white border border-slate-200 flex items-center justify-center shrink-0">
                      <FileText className="h-4 w-4 text-slate-700" />
                    </div>
                    <div className="min-w-0">
                      <p className="text-sm font-semibold text-slate-900 truncate">{selectedFile.name}</p>
                      <p className="text-xs text-slate-500">{formatFileSize(selectedFile.size)} · Ready to upload</p>
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    <Button type="button" size="sm" variant="outline" disabled={busy} onClick={clearSelectedFile} icon={<X className="h-3.5 w-3.5" />}>
                      Remove File
                    </Button>
                    <Button type="button" loading={busy} onClick={handleFileUpload}>
                      Upload &amp; Parse File
                    </Button>
                  </div>
                </div>
              )}
            </div>
          )}

          {step === 'MAP_AND_ORG' && activeJob && (
            <div className="space-y-5">
              <div className="p-3.5 rounded-xl bg-slate-50 border border-slate-200 flex flex-wrap gap-4 text-xs text-slate-700">
                <span>File: <strong>{activeJob.original_filename}</strong></span>
                <span>Type: <strong>{activeJob.file_type}</strong></span>
                <span>Encoding: <strong>{activeJob.detected_encoding}</strong></span>
                {activeJob.detected_delimiter && <span>Delimiter: <strong>{JSON.stringify(activeJob.detected_delimiter)}</strong></span>}
                <span>Headers: <strong>{activeJob.headers.length}</strong></span>
                <span>Records detected: <strong>{activeJob.total_rows}</strong></span>
              </div>

              {activeJob.file_type === 'XLSX' && activeJob.available_sheets.length > 0 && (
                <Select
                  label="Worksheet"
                  value={activeJob.selected_sheet}
                  onChange={(e) => handleSheetChange(e.target.value)}
                  options={activeJob.available_sheets.map((s) => ({ value: s, label: s }))}
                />
              )}

              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-4">
                <Select
                  label="Full Name Column (full_name) *"
                  placeholder="Select column"
                  value={mapping.full_name}
                  onChange={(e) => setMapping({ ...mapping, full_name: e.target.value })}
                  options={headerOptions}
                />
                <Select
                  label="Register No Column (registration_number) *"
                  placeholder="Select column"
                  value={mapping.registration_number}
                  onChange={(e) => setMapping({ ...mapping, registration_number: e.target.value })}
                  options={headerOptions}
                />
                <Select
                  label="Email Column (email, optional)"
                  placeholder="Not mapped (optional)"
                  value={mapping.email}
                  onChange={(e) => setMapping({ ...mapping, email: e.target.value })}
                  options={[{ value: '', label: 'Not Mapped (Optional)' }, ...headerOptions]}
                />
                <Select
                  label="Mobile Number Column (mobile_number, optional)"
                  placeholder="Not mapped (optional)"
                  value={mapping.mobile_number}
                  onChange={(e) => setMapping({ ...mapping, mobile_number: e.target.value })}
                  options={[{ value: '', label: 'Not Mapped (Optional)' }, ...headerOptions]}
                />
                <Select
                  label="Department Column (department, optional)"
                  placeholder="Not mapped (optional)"
                  value={mapping.department}
                  onChange={(e) => setMapping({ ...mapping, department: e.target.value })}
                  options={[{ value: '', label: 'Not Mapped (Optional)' }, ...headerOptions]}
                />
              </div>

              {sampleRows.length > 0 && (
                <div className="space-y-1.5">
                  <p className="text-xs font-medium text-slate-700">Detected Sample Rows (first {Math.min(5, sampleRows.length)})</p>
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
                              <td key={h} className="px-3 py-2 text-slate-700 font-mono">{r[h] || '—'}</td>
                            ))}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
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
                  label={mapping.department ? 'Fallback Department (Optional)' : 'Target Department'}
                  placeholder={mapping.department ? 'Optional fallback for blank cells' : 'Select Department'}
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
                  <div className="space-y-1.5">
                    {(() => {
                      const LIFECYCLE_LABELS: Record<string, string> = {
                        INACTIVE: 'Preparing',
                        DRAFT: 'Draft',
                        ACTIVE: 'Active',
                      };
                      const eligibleBatches = (batchesQuery.data || []).filter((b) => {
                        const status = b.lifecycle_status || (b.is_active ? 'ACTIVE' : 'INACTIVE');
                        return status === 'DRAFT' || status === 'INACTIVE' || status === 'ACTIVE';
                      });
                      return (
                        <>
                          <Select
                            label="Select Existing Batch"
                            placeholder={
                              !departmentId && !(collegeId && mapping.department)
                                ? 'Select a department first'
                                : batchesQuery.isLoading
                                  ? 'Loading batches...'
                                  : 'Choose batch'
                            }
                            value={batchId}
                            disabled={(!departmentId && !(collegeId && mapping.department)) || batchesQuery.isLoading}
                            onChange={(e) => setBatchId(e.target.value)}
                            options={eligibleBatches.map((b) => {
                              const status = b.lifecycle_status || (b.is_active ? 'ACTIVE' : 'INACTIVE');
                              const labelSuffix = LIFECYCLE_LABELS[status] || status;
                              return {
                                value: b.id,
                                label: `${b.name} (${b.code}) — ${labelSuffix}`,
                              };
                            })}
                          />
                          {departmentId && batchesQuery.isError && (
                            <p className="text-xs text-rose-700">
                              Unable to load batches for this department. Please retry.
                            </p>
                          )}
                          {departmentId && !batchesQuery.isLoading && !batchesQuery.isError && eligibleBatches.length === 0 && (
                            <p className="text-xs text-amber-700">
                              No eligible Draft, Preparing, or Active batches found in this department.
                            </p>
                          )}
                        </>
                      );
                    })()}
                  </div>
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
                <Button variant="outline" disabled={busy} onClick={resetWizard}>Cancel</Button>
                <Button
                  loading={busy}
                  disabled={
                    busy ||
                    !mapping.full_name ||
                    !mapping.registration_number ||
                    !collegeId ||
                    (!departmentId && !mapping.department) ||
                    (batchMode === 'EXISTING' ? !batchId : !newBatchName.trim())
                  }
                  onClick={handleValidate}
                >
                  Validate &amp; Preview Records
                </Button>
              </div>
            </div>
          )}

          {step === 'PREVIEW' && validationSummary && (() => {
            const newDepts = (departmentResolution?.departments || []).filter((d) => d.status === 'NEW');
            const unresolvedNewDepts = newDepts.filter((d) => {
              const dec = departmentDecisions[d.normalized_key];
              if (!dec) return true;
              if (dec.action === 'MAP_EXISTING' && !dec.department_id) return true;
              return false;
            });
            const existingCollegeDepts = (deptsQuery.data || []).filter((d) => d.is_active);
            const deptResByKey = new Map(
              (departmentResolution?.departments || []).map((d) => [d.normalized_key, d])
            );

            const resolveRowDeptDisplay = (rawCsvDept?: string) => {
              const clean = (rawCsvDept || '').trim().replace(/\s+/g, ' ');
              if (!clean) {
                const fb = existingCollegeDepts.find((d) => d.id === departmentId);
                return fb ? { label: fb.name, badge: 'Fallback' } : { label: 'Unassigned', badge: 'Unresolved' };
              }
              const key = clean.toLowerCase();
              const info = deptResByKey.get(key);
              if (info?.status === 'EXISTING') {
                return { label: info.matched_department_name || clean, badge: 'Existing' };
              }
              const dec = departmentDecisions[key];
              if (!dec) return { label: clean, badge: 'Needs Decision' };
              if (dec.action === 'CREATE') return { label: clean, badge: 'Will Create' };
              const mapped = existingCollegeDepts.find((d) => d.id === dec.department_id);
              return mapped ? { label: mapped.name, badge: 'Mapped' } : { label: clean, badge: 'Needs Decision' };
            };

            return (
              <div className="space-y-4">
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                  <div className="p-3 rounded-xl bg-slate-50 border border-slate-200 text-center">
                    <p className="text-xs text-slate-500">Total Detected</p>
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

                {departmentResolution?.has_departments && (
                  <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-4 space-y-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div>
                        <h4 className="text-sm font-semibold text-slate-900">Department Resolution</h4>
                        <p className="text-xs text-slate-600">
                          Departments matched against the selected college. Choose how to handle any new department names before confirming.
                        </p>
                      </div>
                      {unresolvedNewDepts.length > 0 ? (
                        <span className="inline-flex items-center rounded-full bg-amber-100 px-2.5 py-0.5 text-xs font-semibold text-amber-800">
                          {unresolvedNewDepts.length} decision{unresolvedNewDepts.length === 1 ? '' : 's'} required
                        </span>
                      ) : (
                        <span className="inline-flex items-center rounded-full bg-emerald-100 px-2.5 py-0.5 text-xs font-semibold text-emerald-800">
                          All departments resolved
                        </span>
                      )}
                    </div>

                    <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white">
                      <table className="w-full text-left text-xs border-collapse">
                        <thead>
                          <tr className="border-b border-slate-200 bg-slate-50 text-slate-600">
                            <th className="px-3 py-2 font-semibold">CSV Department</th>
                            <th className="px-3 py-2 font-semibold">Students</th>
                            <th className="px-3 py-2 font-semibold">Status</th>
                            <th className="px-3 py-2 font-semibold">Admin Action</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100">
                          {departmentResolution.departments.map((d) => {
                            const dec = departmentDecisions[d.normalized_key];
                            return (
                              <tr key={d.normalized_key}>
                                <td className="px-3 py-2.5 font-medium text-slate-900">{d.csv_name}</td>
                                <td className="px-3 py-2.5 tabular-nums text-slate-600">{d.student_count}</td>
                                <td className="px-3 py-2.5">
                                  {d.status === 'EXISTING' ? (
                                    <span className="inline-flex items-center rounded-full bg-emerald-50 px-2 py-0.5 text-[11px] font-semibold text-emerald-700 ring-1 ring-emerald-200">
                                      Existing
                                    </span>
                                  ) : (
                                    <span className="inline-flex items-center rounded-full bg-amber-50 px-2 py-0.5 text-[11px] font-semibold text-amber-700 ring-1 ring-amber-200">
                                      New
                                    </span>
                                  )}
                                </td>
                                <td className="px-3 py-2.5">
                                  {d.status === 'EXISTING' ? (
                                    <span className="text-slate-600">
                                      Automatically mapped to <strong className="text-slate-900">{d.matched_department_name}</strong> ({d.matched_department_code})
                                    </span>
                                  ) : (
                                    <div className="flex flex-wrap items-center gap-3">
                                      <label className="inline-flex items-center gap-1.5 cursor-pointer">
                                        <input
                                          type="radio"
                                          name={`dept-res-${d.normalized_key}`}
                                          checked={dec?.action === 'CREATE'}
                                          onChange={() =>
                                            setDepartmentDecisions((prev) => ({
                                              ...prev,
                                              [d.normalized_key]: { action: 'CREATE' },
                                            }))
                                          }
                                        />
                                        <span>Create new department</span>
                                      </label>
                                      <label className="inline-flex items-center gap-1.5 cursor-pointer">
                                        <input
                                          type="radio"
                                          name={`dept-res-${d.normalized_key}`}
                                          checked={dec?.action === 'MAP_EXISTING'}
                                          onChange={() =>
                                            setDepartmentDecisions((prev) => ({
                                              ...prev,
                                              [d.normalized_key]: {
                                                action: 'MAP_EXISTING',
                                                department_id: existingCollegeDepts[0]?.id || '',
                                              },
                                            }))
                                          }
                                        />
                                        <span>Map to existing</span>
                                      </label>
                                      {dec?.action === 'MAP_EXISTING' && (
                                        <select
                                          aria-label={`Map ${d.csv_name} to existing department`}
                                          className="h-8 rounded-lg border border-slate-300 bg-white px-2 text-xs text-slate-900"
                                          value={dec.department_id}
                                          onChange={(e) =>
                                            setDepartmentDecisions((prev) => ({
                                              ...prev,
                                              [d.normalized_key]: { action: 'MAP_EXISTING', department_id: e.target.value },
                                            }))
                                          }
                                        >
                                          <option value="">Select existing department</option>
                                          {existingCollegeDepts.map((ed) => (
                                            <option key={ed.id} value={ed.id}>
                                              {ed.name} ({ed.code})
                                            </option>
                                          ))}
                                        </select>
                                      )}
                                    </div>
                                  )}
                                </td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    </div>
                  </div>
                )}

                <div className="border border-slate-200 rounded-xl overflow-hidden max-h-96 overflow-y-auto">
                  <DataTable
                    rowKey={(r) => r.id}
                    data={previewRows}
                    columns={[
                      { key: 'row', header: 'Row', render: (r) => <span className="font-mono text-xs">{r.row_number}</span> },
                      { key: 'reg', header: 'Reg. No', render: (r) => <span className="font-mono text-xs font-semibold">{r.registration_number || '—'}</span> },
                      { key: 'name', header: 'Full Name', render: (r) => r.full_name || '—' },
                      { key: 'email', header: 'Email (Optional)', render: (r) => r.email || '—' },
                      ...(departmentResolution?.has_departments
                        ? [
                            {
                              key: 'dept',
                              header: 'Resolved Department',
                              render: (r: ImportRow) => {
                                const resolved = resolveRowDeptDisplay(r.department_name);
                                const isWarn = resolved.badge === 'Needs Decision' || resolved.badge === 'Unresolved';
                                return (
                                  <span className={`text-xs ${isWarn ? 'font-semibold text-amber-700' : 'text-slate-700'}`}>
                                    {resolved.label}{' '}
                                    <span className="text-[10px] text-slate-400">({resolved.badge})</span>
                                  </span>
                                );
                              },
                            },
                          ]
                        : []),
                      { key: 'status', header: 'Validation', render: (r) => <StatusBadge status={r.status} /> },
                      { key: 'err', header: 'Notes', render: (r) => <span className="text-xs text-rose-700">{r.error_message || 'Ready'}</span> },
                    ]}
                  />
                </div>

                <div className="flex justify-between items-center pt-2">
                  <Button variant="outline" disabled={busy} onClick={() => setStep('MAP_AND_ORG')}>
                    Back to Mapping
                  </Button>
                  <Button
                    loading={busy}
                    disabled={busy || validationSummary.valid_rows === 0 || unresolvedNewDepts.length > 0}
                    onClick={handleConfirmImport}
                  >
                    Confirm &amp; Import {validationSummary.valid_rows} Valid Students
                  </Button>
                </div>
              </div>
            );
          })()}

          {step === 'SUMMARY' && activeJob && (
            <div className="space-y-4">
              <div className="p-4 rounded-xl bg-slate-50 border border-slate-200 space-y-4">
                <div className="flex flex-wrap items-center justify-between gap-4">
                  <div className="flex items-start gap-2.5">
                    <CheckCircle2 className="h-5 w-5 text-emerald-600 shrink-0 mt-0.5" />
                    <div className="space-y-1 text-sm">
                      <p className="font-semibold text-slate-900">
                        Batch: {activeJob.batch_name} ({activeJob.batch_code})
                      </p>
                      <p className="text-xs text-slate-500">
                        Initial passwords were generated as{' '}
                        <span className="font-mono">Last 4 of RegNo + &quot;-&quot; + First 3 letters of Full Name</span>{' '}
                        (e.g. <span className="font-mono">1048-Aru</span>) and Argon2-hashed. Plaintext passwords are never exposed in bulk import results; imported students sign in with Registration Number and must change their password on first login.
                      </p>
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    <StatusBadge status={activeJob.status} />
                    {(activeJob.status === 'FAILED' ||
                      (activeJob.status === 'PARTIAL' && activeJob.failed_count > 0) ||
                      (activeJob.status === 'PROCESSING' && activeJob.is_stale_processing)) && (
                      <Button size="sm" variant="outline" loading={busy} disabled={busy} icon={<RotateCcw className="h-3.5 w-3.5" />} onClick={() => handleRetryJob(activeJob.id)}>
                        Retry Failed Rows
                      </Button>
                    )}
                    {(activeJob.skipped_count > 0 || activeJob.failed_count > 0) && (
                      <Button size="sm" variant="outline" icon={<Download className="h-3.5 w-3.5" />} onClick={() => downloadErrorsCsv(activeJob.id)}>
                        Download Error Report
                      </Button>
                    )}
                  </div>
                </div>
                {activeJob.last_error && (
                  <div className="p-2.5 rounded-lg bg-rose-50 border border-rose-200 text-xs text-rose-800">
                    {activeJob.last_error}
                  </div>
                )}

                <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                  <div className="p-3 rounded-lg bg-white border border-slate-200 text-center">
                    <p className="text-xs text-slate-500">Total Processed</p>
                    <p className="text-lg font-bold text-slate-900">{activeJob.total_rows}</p>
                  </div>
                  <div className="p-3 rounded-lg bg-emerald-50 border border-emerald-200 text-center">
                    <p className="text-xs text-emerald-700">Successfully Imported</p>
                    <p className="text-lg font-bold text-emerald-900">{activeJob.created_count}</p>
                  </div>
                  <div className="p-3 rounded-lg bg-amber-50 border border-amber-200 text-center">
                    <p className="text-xs text-amber-700">Skipped / Duplicates</p>
                    <p className="text-lg font-bold text-amber-900">{activeJob.skipped_count}</p>
                  </div>
                  <div className="p-3 rounded-lg bg-rose-50 border border-rose-200 text-center">
                    <p className="text-xs text-rose-700">Failed</p>
                    <p className="text-lg font-bold text-rose-900">{activeJob.failed_count}</p>
                  </div>
                </div>
              </div>

              {previewRows.some((r) => r.status !== 'CREATED') && (
                <div className="border border-slate-200 rounded-xl overflow-hidden max-h-72 overflow-y-auto">
                  <DataTable
                    rowKey={(r) => r.id}
                    data={previewRows.filter((r) => r.status !== 'CREATED')}
                    columns={[
                      { key: 'row', header: 'Row', render: (r) => <span className="font-mono text-xs">{r.row_number}</span> },
                      { key: 'name', header: 'Name', render: (r) => r.full_name || '—' },
                      { key: 'reg', header: 'Reg. No', render: (r) => <span className="font-mono text-xs">{r.registration_number || '—'}</span> },
                      { key: 'status', header: 'Outcome', render: (r) => <StatusBadge status={r.status} /> },
                      { key: 'err', header: 'Reason', render: (r) => <span className="text-xs text-rose-700">{r.error_message || 'Skipped during validation'}</span> },
                    ]}
                  />
                </div>
              )}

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
                { key: 'target', header: 'Target Batch', render: (r) => (r.batch_name ? `${r.batch_name} (${r.batch_code})` : '—') },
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
                      {(r.status === 'FAILED' ||
                        (r.status === 'PARTIAL' && r.failed_count > 0) ||
                        (r.status === 'PROCESSING' && r.is_stale_processing)) && (
                        <Button size="sm" variant="outline" loading={busy} disabled={busy} icon={<RotateCcw className="h-3.5 w-3.5" />} onClick={() => handleRetryJob(r.id)}>
                          Retry
                        </Button>
                      )}
                      {r.status === 'PROCESSING' && !r.is_stale_processing && (
                        <span className="text-xs text-slate-500">Running...</span>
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
