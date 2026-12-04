import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Download } from 'lucide-react';
import { api, extractApiError } from '../../api/client';
import { useToast } from '../../context/ToastContext';
import { Button } from '../../components/ui/Button';
import { Card, CardHeader, CardTitle, StatCard } from '../../components/ui/Card';
import { Input, Select } from '../../components/ui/Input';
import { PageHeader } from '../../components/ui/PageHeader';
import { DataTable, SearchFilterBar } from '../../components/ui/Table';
import { ErrorState, LoadingState } from '../../components/ui/States';

function useCollegeFilters() {
  const [department, setDepartment] = useState('');
  const [batch, setBatch] = useState('');
  const [dateFrom, setDateFrom] = useState('');
  const [dateTo, setDateTo] = useState('');

  const deptsQuery = useQuery({
    queryKey: ['ca-departments'],
    queryFn: async () => (await api.get<Array<{ id: string; name: string }>>('/college-admin/departments/')).data,
  });
  const batchesQuery = useQuery({
    queryKey: ['ca-batches-all'],
    queryFn: async () => (await api.get<{ results: Array<{ id: string; name: string; department_id: string }> }>('/college-admin/batches/', { params: { page_size: 100 } })).data.results,
  });

  return {
    department,
    setDepartment,
    batch,
    setBatch,
    dateFrom,
    setDateFrom,
    dateTo,
    setDateTo,
    deptOptions: (deptsQuery.data || []).map((d) => ({ value: d.id, label: d.name })),
    batchOptions: (batchesQuery.data || [])
      .filter((b) => !department || b.department_id === department)
      .map((b) => ({ value: b.id, label: b.name })),
  };
}

export function CollegeAdminCodingAnalyticsPage() {
  const f = useCollegeFilters();
  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['ca-coding-analytics', f.department, f.batch, f.dateFrom, f.dateTo],
    queryFn: async () => {
      const params: Record<string, string> = {};
      if (f.department) params.department = f.department;
      if (f.batch) params.batch = f.batch;
      if (f.dateFrom) params.date_from = f.dateFrom;
      if (f.dateTo) params.date_to = f.dateTo;
      return (
        await api.get<{
          summary: { total: number; verified: number; active_verified: number; decayed: number; pending: number; changes_requested: number; verification_rate: number };
          platform_breakdown: Array<{ platform: string; total: number; verified: number; pending: number }>;
          department_comparison: Array<{ id: string; name: string; code: string; total: number; verified: number }>;
          batch_comparison: Array<{ id: string; name: string; code: string; department__name: string; total: number; verified: number }>;
        }>('/college-admin/analytics/coding/', { params })
      ).data;
    },
  });

  return (
    <div className="space-y-6">
      <PageHeader title="Coding Progress Analytics" description="Real-time server-aggregated LeetCode & HackerRank verification analytics." />

      <Card className="p-4 flex flex-wrap gap-3 items-end">
        <Select label="Department" placeholder="All Departments" value={f.department} onChange={(e) => { f.setDepartment(e.target.value); f.setBatch(''); }} options={f.deptOptions} />
        <Select label="Batch" placeholder="All Batches" value={f.batch} onChange={(e) => f.setBatch(e.target.value)} options={f.batchOptions} />
        <Input label="From Date" type="date" value={f.dateFrom} onChange={(e) => f.setDateFrom(e.target.value)} />
        <Input label="To Date" type="date" value={f.dateTo} onChange={(e) => f.setDateTo(e.target.value)} />
      </Card>

      {isLoading ? (
        <LoadingState />
      ) : isError ? (
        <ErrorState message={extractApiError(error)} onRetry={refetch} />
      ) : data ? (
        <>
          <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
            <StatCard label="Total Submitted" value={data.summary.total} />
            <StatCard label="Verified (Active 45d)" value={data.summary.active_verified} subtext={`Lifetime: ${data.summary.verified} · Decayed: ${data.summary.decayed}`} />
            <StatCard label="Pending Review" value={data.summary.pending} />
            <StatCard label="Verification Rate" value={`${data.summary.verification_rate}%`} />
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
            <Card>
              <CardHeader><CardTitle>Department Comparison</CardTitle></CardHeader>
              <DataTable
                rowKey={(r) => r.id}
                data={data.department_comparison}
                columns={[
                  { key: 'name', header: 'Department', render: (r) => `${r.name} (${r.code})` },
                  { key: 'total', header: 'Submitted', render: (r) => <span className="tabular-nums">{r.total}</span> },
                  { key: 'verified', header: 'Verified', render: (r) => <span className="tabular-nums font-semibold">{r.verified}</span> },
                ]}
              />
            </Card>
            <Card>
              <CardHeader><CardTitle>Batch Comparison</CardTitle></CardHeader>
              <DataTable
                rowKey={(r) => r.id}
                data={data.batch_comparison}
                columns={[
                  { key: 'name', header: 'Batch', render: (r) => `${r.name} (${r.code})` },
                  { key: 'dept', header: 'Department', render: (r) => r.department__name },
                  { key: 'verified', header: 'Verified / Total', render: (r) => <span className="tabular-nums">{r.verified} / {r.total}</span> },
                ]}
              />
            </Card>
          </div>
        </>
      ) : null}
    </div>
  );
}

export function CollegeAdminProjectAnalyticsPage() {
  const f = useCollegeFilters();
  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['ca-project-analytics', f.department, f.batch],
    queryFn: async () => {
      const params: Record<string, string> = {};
      if (f.department) params.department = f.department;
      if (f.batch) params.batch = f.batch;
      return (
        await api.get<{
          summary: { total: number; assigned: number; submitted: number; under_review: number; resubmitted: number; changes_requested: number; approved: number; approval_rate: number };
          batch_comparison: Array<{ id: string; name: string; code: string; department__name: string; total: number; approved: number; pending: number }>;
        }>('/college-admin/analytics/projects/', { params })
      ).data;
    },
  });

  return (
    <div className="space-y-6">
      <PageHeader title="Project Analytics" description="Individual project assignment, review, and approval distribution across your college." />

      <Card className="p-4 flex flex-wrap gap-3 items-end">
        <Select label="Department" placeholder="All Departments" value={f.department} onChange={(e) => { f.setDepartment(e.target.value); f.setBatch(''); }} options={f.deptOptions} />
        <Select label="Batch" placeholder="All Batches" value={f.batch} onChange={(e) => f.setBatch(e.target.value)} options={f.batchOptions} />
      </Card>

      {isLoading ? (
        <LoadingState />
      ) : isError ? (
        <ErrorState message={extractApiError(error)} onRetry={refetch} />
      ) : data ? (
        <>
          <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
            <StatCard label="Assigned Projects" value={data.summary.total} />
            <StatCard label="Approved" value={data.summary.approved} subtext={`${data.summary.approval_rate}% approval rate`} />
            <StatCard label="Awaiting Review" value={data.summary.submitted + data.summary.under_review + data.summary.resubmitted} />
            <StatCard label="Changes Requested" value={data.summary.changes_requested} />
          </div>
          <Card>
            <CardHeader><CardTitle>Batch Project Breakdown</CardTitle></CardHeader>
            <DataTable
              rowKey={(r) => r.id}
              data={data.batch_comparison}
              columns={[
                { key: 'name', header: 'Batch', render: (r) => `${r.name} (${r.code})` },
                { key: 'dept', header: 'Department', render: (r) => r.department__name },
                { key: 'total', header: 'Total', render: (r) => r.total },
                { key: 'pending', header: 'Pending Review', render: (r) => r.pending },
                { key: 'approved', header: 'Approved', render: (r) => <strong>{r.approved}</strong> },
              ]}
            />
          </Card>
        </>
      ) : null}
    </div>
  );
}

export function CollegeAdminCourseAnalyticsPage() {
  const f = useCollegeFilters();
  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['ca-course-analytics', f.department, f.batch],
    queryFn: async () => {
      const params: Record<string, string> = {};
      if (f.department) params.department = f.department;
      if (f.batch) params.batch = f.batch;
      return (
        await api.get<{
          summary: { assigned_course_batches: number; approved_topics: number; expected_topic_completions: number; pending_approvals: number; completion_rate: number };
          assignments: Array<{
            assignment_id: string;
            course_title: string;
            batch_name: string;
            batch_code: string;
            department_name: string;
            total_topics: number;
            students_count: number;
            approved_topics: number;
            pending_approvals: number;
            completion_rate: number;
          }>;
        }>('/college-admin/analytics/courses/', { params })
      ).data;
    },
  });

  return (
    <div className="space-y-6">
      <PageHeader title="Course Completion Analytics" description="Official tutor-approved topic completion rates across batches." />

      <Card className="p-4 flex flex-wrap gap-3 items-end">
        <Select label="Department" placeholder="All Departments" value={f.department} onChange={(e) => { f.setDepartment(e.target.value); f.setBatch(''); }} options={f.deptOptions} />
        <Select label="Batch" placeholder="All Batches" value={f.batch} onChange={(e) => f.setBatch(e.target.value)} options={f.batchOptions} />
      </Card>

      {isLoading ? (
        <LoadingState />
      ) : isError ? (
        <ErrorState message={extractApiError(error)} onRetry={refetch} />
      ) : data ? (
        <>
          <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
            <StatCard label="Assigned Course-Batches" value={data.summary.assigned_course_batches} />
            <StatCard label="Approved Topic Sign-offs" value={data.summary.approved_topics} subtext={`of ${data.summary.expected_topic_completions} expected`} />
            <StatCard label="Pending Topic Approvals" value={data.summary.pending_approvals} />
            <StatCard label="Official Completion" value={`${data.summary.completion_rate}%`} />
          </div>
          <Card>
            <CardHeader><CardTitle>Course-Batch Assignments</CardTitle></CardHeader>
            <DataTable
              rowKey={(r) => r.assignment_id}
              data={data.assignments}
              emptyTitle="No courses assigned yet"
              columns={[
                { key: 'course', header: 'Course', render: (r) => <span className="font-semibold text-slate-900">{r.course_title}</span> },
                { key: 'batch', header: 'Batch', render: (r) => `${r.batch_name} (${r.department_name})` },
                { key: 'students', header: 'Students', render: (r) => r.students_count },
                { key: 'topics', header: 'Topics', render: (r) => r.total_topics },
                { key: 'approved', header: 'Approved', render: (r) => r.approved_topics },
                { key: 'rate', header: 'Completion', render: (r) => <strong>{r.completion_rate}%</strong> },
              ]}
            />
          </Card>
        </>
      ) : null}
    </div>
  );
}

interface ReportRow {
  student_id: string;
  registration_number: string;
  full_name: string;
  department_name: string;
  batch_name: string;
  coding_submitted: number;
  coding_verified: number;
  coding_pending: number;
  topics_approved: number;
  projects_total: number;
  projects_approved: number;
}

export function CollegeAdminReportsPage() {
  const { notify } = useToast();
  const f = useCollegeFilters();
  const [search, setSearch] = useState('');

  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['ca-reports', f.department, f.batch, f.dateFrom, f.dateTo, search],
    queryFn: async () => {
      const params: Record<string, string> = {};
      if (f.department) params.department = f.department;
      if (f.batch) params.batch = f.batch;
      if (f.dateFrom) params.date_from = f.dateFrom;
      if (f.dateTo) params.date_to = f.dateTo;
      if (search) params.search = search;
      return (await api.get<{ college: { name: string; code: string }; count: number; results: ReportRow[] }>('/college-admin/reports/', { params })).data;
    },
  });

  const exportCsv = async () => {
    try {
      const params: Record<string, string> = { export: 'csv' };
      if (f.department) params.department = f.department;
      if (f.batch) params.batch = f.batch;
      if (f.dateFrom) params.date_from = f.dateFrom;
      if (f.dateTo) params.date_to = f.dateTo;
      if (search) params.search = search;
      const res = await api.get<Blob>('/college-admin/reports/', { params, responseType: 'blob' });
      const url = URL.createObjectURL(res.data);
      const a = document.createElement('a');
      a.href = url;
      a.download = `csl_college_report_${data?.college.code || 'export'}.csv`;
      a.click();
      URL.revokeObjectURL(url);
      notify('Academic report exported to CSV.', 'success');
    } catch (err) {
      notify(extractApiError(err), 'error');
    }
  };

  return (
    <div className="space-y-6">
      <PageHeader
        title="Academic Reports & Export"
        description="Filter college-wide student progress and export verified CSV reports."
        actions={
          <Button variant="secondary" icon={<Download className="h-4 w-4" />} onClick={exportCsv}>
            Export CSV Report
          </Button>
        }
      />

      <Card>
        <div className="p-4 border-b border-slate-100 space-y-3">
          <SearchFilterBar search={search} onSearchChange={setSearch} placeholder="Search student name or reg. number...">
            <Select placeholder="All Departments" value={f.department} onChange={(e) => { f.setDepartment(e.target.value); f.setBatch(''); }} options={f.deptOptions} />
            <Select placeholder="All Batches" value={f.batch} onChange={(e) => f.setBatch(e.target.value)} options={f.batchOptions} />
            <Input type="date" value={f.dateFrom} onChange={(e) => f.setDateFrom(e.target.value)} aria-label="From date" />
            <Input type="date" value={f.dateTo} onChange={(e) => f.setDateTo(e.target.value)} aria-label="To date" />
          </SearchFilterBar>
        </div>

        {isLoading ? (
          <LoadingState />
        ) : isError ? (
          <ErrorState message={extractApiError(error)} onRetry={refetch} />
        ) : (
          <DataTable
            rowKey={(r) => r.student_id}
            data={data?.results || []}
            emptyTitle="No report rows match filters"
            columns={[
              {
                key: 'student',
                header: 'Student',
                render: (r) => (
                  <div>
                    <p className="font-semibold text-slate-900">{r.full_name}</p>
                    <p className="text-xs font-mono text-slate-500">{r.registration_number}</p>
                  </div>
                ),
              },
              { key: 'org', header: 'Dept / Batch', render: (r) => <span className="text-xs">{r.department_name} · {r.batch_name}</span> },
              { key: 'coding', header: 'Coding (Ver / Sub)', render: (r) => <span className="tabular-nums">{r.coding_verified} / {r.coding_submitted}</span> },
              { key: 'topics', header: 'Topics Approved', render: (r) => <span className="tabular-nums">{r.topics_approved}</span> },
              { key: 'projects', header: 'Projects (App / Total)', render: (r) => <span className="tabular-nums">{r.projects_approved} / {r.projects_total}</span> },
            ]}
          />
        )}
      </Card>
    </div>
  );
}
