import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Link, useParams } from 'react-router-dom';
import { ArrowLeft, Download, Eye } from 'lucide-react';
import { api, extractApiError } from '../../api/client';
import type { PaginatedResponse, StudentProfileDetailsPayload } from '../../types';
import { Button } from '../../components/ui/Button';
import { Card } from '../../components/ui/Card';
import { Select } from '../../components/ui/Input';
import { PageHeader } from '../../components/ui/PageHeader';
import { AccountLifecycleBadge, StatusBadge } from '../../components/ui/Badge';
import { BatchLifecycleBadge } from '../../components/shared/BatchLifecycleBadge';
import { StudentDetailsView } from '../../components/shared/StudentDetailsView';
import { DataTable, Pagination, SearchFilterBar } from '../../components/ui/Table';
import { ErrorState, LoadingState } from '../../components/ui/States';

interface DeptMetricRow {
  id: string;
  name: string;
  code: string;
  is_active: boolean;
  batches_count: number;
  students_count: number;
  verified_coding: number;
  pending_coding: number;
  approved_projects: number;
}

export function CollegeAdminDepartmentsPage() {
  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['ca-departments'],
    queryFn: async () => (await api.get<DeptMetricRow[]>('/college-admin/departments/')).data,
  });

  if (isLoading) return <LoadingState />;
  if (isError) return <ErrorState message={extractApiError(error)} onRetry={refetch} />;

  return (
    <div className="space-y-5">
      <PageHeader title="College Departments" description="Department-level metrics within your college." />
      <Card>
        <DataTable
          rowKey={(r) => r.id}
          data={data || []}
          emptyTitle="No departments found"
          columns={[
            {
              key: 'name',
              header: 'Department',
              render: (r) => (
                <div>
                  <p className="font-semibold text-slate-900">{r.name}</p>
                  <p className="text-xs font-mono text-slate-500">{r.code}</p>
                </div>
              ),
            },
            { key: 'batches', header: 'Batches', render: (r) => <span className="tabular-nums">{r.batches_count}</span> },
            { key: 'students', header: 'Students', render: (r) => <span className="tabular-nums">{r.students_count}</span> },
            { key: 'coding', header: 'Verified Coding', render: (r) => <span className="tabular-nums">{r.verified_coding} ({r.pending_coding} pend)</span> },
            { key: 'projects', header: 'Approved Projects', render: (r) => <span className="tabular-nums">{r.approved_projects}</span> },
            { key: 'status', header: 'Status', render: (r) => <StatusBadge status={r.is_active ? 'ACTIVE' : 'INACTIVE'} /> },
          ]}
        />
      </Card>
    </div>
  );
}

interface BatchMetricRow {
  id: string;
  name: string;
  code: string;
  is_active: boolean;
  departments?: Array<{ id: string; name: string; code: string }>;
  department_name: string;
  students_count: number;
  verified_coding: number;
  pending_coding: number;
  approved_projects: number;
  total_projects: number;
}

export function CollegeAdminBatchesPage() {
  const [search, setSearch] = useState('');
  const [deptFilter, setDeptFilter] = useState('');
  const [page, setPage] = useState(1);

  const deptsQuery = useQuery({
    queryKey: ['ca-departments'],
    queryFn: async () => (await api.get<DeptMetricRow[]>('/college-admin/departments/')).data,
  });

  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['ca-batches', search, deptFilter, page],
    queryFn: async () => {
      const params: Record<string, string | number> = { page };
      if (search) params.search = search;
      if (deptFilter) params.department = deptFilter;
      return (await api.get<PaginatedResponse<BatchMetricRow>>('/college-admin/batches/', { params })).data;
    },
  });

  return (
    <div className="space-y-5">
      <PageHeader title="College Batches" description="Batch-level student counts and academic progress." />
      <Card>
        <div className="p-4 border-b border-slate-100">
          <SearchFilterBar
            search={search}
            onSearchChange={(v) => {
              setSearch(v);
              setPage(1);
            }}
            placeholder="Search batch name or code..."
          >
            <Select
              value={deptFilter}
              onChange={(e) => {
                setDeptFilter(e.target.value);
                setPage(1);
              }}
              placeholder="All Departments"
              options={(deptsQuery.data || []).map((d) => ({ value: d.id, label: d.name }))}
            />
          </SearchFilterBar>
        </div>
        {isLoading ? (
          <LoadingState />
        ) : isError ? (
          <ErrorState message={extractApiError(error)} onRetry={refetch} />
        ) : (
          <>
            <DataTable
              rowKey={(r) => r.id}
              data={data?.results || []}
              emptyTitle="No batches found"
              columns={[
                {
                  key: 'name',
                  header: 'Batch',
                  render: (r) => (
                    <div>
                      <p className="font-semibold text-slate-900">{r.name}</p>
                      <p className="text-xs font-mono text-slate-500">{r.code}</p>
                    </div>
                  ),
                },
                {
                  key: 'dept',
                  header: 'Departments',
                  render: (r) =>
                    r.departments && r.departments.length > 0 ? (
                      <div className="flex flex-wrap gap-1">
                        {r.departments.map((d) => (
                          <span
                            key={d.id}
                            className="inline-flex items-center rounded-md bg-slate-100 px-2 py-0.5 text-xs font-medium text-slate-800"
                          >
                            {d.name}
                          </span>
                        ))}
                      </div>
                    ) : (
                      r.department_name
                    ),
                },
                { key: 'students', header: 'Students', render: (r) => <span className="tabular-nums">{r.students_count}</span> },
                { key: 'coding', header: 'Coding Verified', render: (r) => <span className="tabular-nums">{r.verified_coding}</span> },
                { key: 'projects', header: 'Projects Approved', render: (r) => <span className="tabular-nums">{r.approved_projects}/{r.total_projects}</span> },
                {
                  key: 'status',
                  header: 'Status',
                  render: (r) => {
                    const rowAny = r as BatchMetricRow & { lifecycle_status?: string };
                    return <BatchLifecycleBadge status={rowAny.lifecycle_status || (r.is_active ? 'ACTIVE' : 'INACTIVE')} />;
                  },
                },
                {
                  key: 'export',
                  header: 'Attendance',
                  render: (r) => (
                    <Button
                      size="sm"
                      variant="outline"
                      icon={<Download className="h-3.5 w-3.5" />}
                      onClick={async () => {
                        const res = await api.get('/college-admin/attendance/export/', {
                          params: { batch_id: r.id },
                          responseType: 'blob',
                        });
                        const url = URL.createObjectURL(res.data);
                        const a = document.createElement('a');
                        a.href = url;
                        a.download = `attendance_${r.code}.xlsx`;
                        a.click();
                        URL.revokeObjectURL(url);
                      }}
                    >
                      Export .xlsx
                    </Button>
                  ),
                },
              ]}
            />
            <Pagination page={page} totalCount={data?.count || 0} onPageChange={setPage} />
          </>
        )}
      </Card>
    </div>
  );
}

interface CaStudentRow {
  id: string;
  full_name: string;
  email: string | null;
  registration_number: string;
  mobile_number?: string;
  is_active: boolean;
  onboarding_status?: 'PENDING_REGISTRATION' | 'INVITATION_SENT' | 'ACTIVE' | 'SUSPENDED';
  batch_name: string;
  department_name: string;
  assigned_courses?: Array<{ assignment_id: string; course_id: string; title: string }>;
  verified_coding: number;
  pending_coding: number;
  approved_topics: number;
  approved_projects: number;
}

export function CollegeAdminStudentsPage() {
  const [search, setSearch] = useState('');
  const [deptFilter, setDeptFilter] = useState('');
  const [page, setPage] = useState(1);

  const deptsQuery = useQuery({
    queryKey: ['ca-departments'],
    queryFn: async () => (await api.get<DeptMetricRow[]>('/college-admin/departments/')).data,
  });

  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['ca-students', search, deptFilter, page],
    queryFn: async () => {
      const params: Record<string, string | number> = { page };
      if (search) params.search = search;
      if (deptFilter) params.batch__department = deptFilter;
      return (await api.get<PaginatedResponse<CaStudentRow>>('/college-admin/students/', { params })).data;
    },
  });

  return (
    <div className="space-y-5">
      <PageHeader title="College Students" description="Read-only directory of students enrolled in your college." />
      <Card>
        <div className="p-4 border-b border-slate-100">
          <SearchFilterBar
            search={search}
            onSearchChange={(v) => {
              setSearch(v);
              setPage(1);
            }}
            placeholder="Search registration number or student name..."
          >
            <Select
              value={deptFilter}
              onChange={(e) => {
                setDeptFilter(e.target.value);
                setPage(1);
              }}
              placeholder="All Departments"
              options={(deptsQuery.data || []).map((d) => ({ value: d.id, label: d.name }))}
            />
          </SearchFilterBar>
        </div>
        {isLoading ? (
          <LoadingState />
        ) : isError ? (
          <ErrorState message={extractApiError(error)} onRetry={refetch} />
        ) : (
          <>
            <DataTable
              rowKey={(r) => r.id}
              data={data?.results || []}
              emptyTitle="No students found"
              columns={[
                {
                  key: 'student',
                  header: 'Student',
                  render: (r) => (
                    <div>
                      <p className="font-semibold text-slate-900">{r.full_name}</p>
                      <p className="text-xs text-slate-500">
                        <span className="font-mono">{r.registration_number}</span>
                        {r.email ? ` · ${r.email}` : ''}
                      </p>
                      {r.mobile_number && (
                        <p className="text-xs font-mono text-slate-600 mt-0.5">Mob: {r.mobile_number}</p>
                      )}
                    </div>
                  ),
                },
                {
                  key: 'org',
                  header: 'Batch & Courses',
                  render: (r) => (
                    <div className="text-xs">
                      <p className="font-medium text-slate-800">{r.batch_name}</p>
                      <p className="text-slate-500">{r.department_name}</p>
                      {r.assigned_courses && r.assigned_courses.length > 0 && (
                        <p className="text-slate-600">{r.assigned_courses.map((c) => c.title).join(', ')}</p>
                      )}
                    </div>
                  ),
                },
                { key: 'coding', header: 'Coding Verified', render: (r) => <span className="tabular-nums">{r.verified_coding}</span> },
                { key: 'topics', header: 'Approved Topics', render: (r) => <span className="tabular-nums">{r.approved_topics}</span> },
                { key: 'status', header: 'Status', render: (r) => <AccountLifecycleBadge onboardingStatus={r.onboarding_status} isActive={r.is_active} /> },
                {
                  key: 'view',
                  header: 'Profile',
                  className: 'text-right',
                  render: (r) => (
                    <Link to={`/college-admin/students/${r.id}`}>
                      <Button size="sm" variant="outline" icon={<Eye className="h-3.5 w-3.5" />}>View Details</Button>
                    </Link>
                  ),
                },
              ]}
            />
            <Pagination page={page} totalCount={data?.count || 0} onPageChange={setPage} />
          </>
        )}
      </Card>
    </div>
  );
}

export function CollegeAdminStudentDetailPage() {
  const { studentId } = useParams();
  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['ca-student-detail', studentId],
    queryFn: async () => (await api.get<StudentProfileDetailsPayload>(`/college-admin/students/${studentId}/`)).data,
  });

  if (isLoading) return <LoadingState />;
  if (isError) return <ErrorState message={extractApiError(error)} onRetry={refetch} />;
  if (!data) return null;

  return (
    <div className="space-y-6">
      <div>
        <Link to="/college-admin/students" className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-600 hover:text-slate-900 mb-3">
          <ArrowLeft className="h-3.5 w-3.5" /> Back to College Students
        </Link>
        <PageHeader
          title={data.student.full_name}
          description={`${data.student.registration_number} · ${data.student.department_name} · ${data.student.batch_name} (${data.student.batch_code})`}
        />
      </div>

      <StudentDetailsView data={data} />
    </div>
  );
}
