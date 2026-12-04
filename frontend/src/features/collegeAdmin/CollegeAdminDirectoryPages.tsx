import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Link, useParams } from 'react-router-dom';
import { ArrowLeft, Eye } from 'lucide-react';
import { api, extractApiError } from '../../api/client';
import type { PaginatedResponse } from '../../types';
import { Button } from '../../components/ui/Button';
import { Card, CardContent, CardHeader, CardTitle, StatCard } from '../../components/ui/Card';
import { Select } from '../../components/ui/Input';
import { PageHeader } from '../../components/ui/PageHeader';
import { StatusBadge } from '../../components/ui/Badge';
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
                { key: 'dept', header: 'Department', render: (r) => r.department_name },
                { key: 'students', header: 'Students', render: (r) => <span className="tabular-nums">{r.students_count}</span> },
                { key: 'coding', header: 'Coding Verified', render: (r) => <span className="tabular-nums">{r.verified_coding}</span> },
                { key: 'projects', header: 'Projects Approved', render: (r) => <span className="tabular-nums">{r.approved_projects}/{r.total_projects}</span> },
                { key: 'status', header: 'Status', render: (r) => <StatusBadge status={r.is_active ? 'ACTIVE' : 'INACTIVE'} /> },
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
  email: string;
  registration_number: string;
  is_active: boolean;
  batch_name: string;
  department_name: string;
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
            placeholder="Search name, reg. number, or email..."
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
                        <span className="font-mono">{r.registration_number}</span> · {r.email}
                      </p>
                    </div>
                  ),
                },
                {
                  key: 'org',
                  header: 'Department & Batch',
                  render: (r) => (
                    <div className="text-xs">
                      <p className="font-medium text-slate-800">{r.batch_name}</p>
                      <p className="text-slate-500">{r.department_name}</p>
                    </div>
                  ),
                },
                { key: 'coding', header: 'Coding Verified', render: (r) => <span className="tabular-nums">{r.verified_coding}</span> },
                { key: 'topics', header: 'Approved Topics', render: (r) => <span className="tabular-nums">{r.approved_topics}</span> },
                { key: 'projects', header: 'Approved Projects', render: (r) => <span className="tabular-nums">{r.approved_projects}</span> },
                {
                  key: 'view',
                  header: 'Profile',
                  className: 'text-right',
                  render: (r) => (
                    <Link to={`/college-admin/students/${r.id}`}>
                      <Button size="sm" variant="outline" icon={<Eye className="h-3.5 w-3.5" />}>View</Button>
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
    queryFn: async () =>
      (
        await api.get<{
          student: { full_name: string; registration_number: string; email: string; department_name: string; batch_name: string; batch_code: string };
          coding_stats: { lifetime_verified: number; active_verified: number; decayed_verified: number; missed_days: number };
          courses: Array<{ assignment_id: string; title: string; approved_topics: number; total_topics: number; official_completion_percentage: number }>;
          projects: Array<{ id: string; project_title: string; status: string; attempts: number }>;
        }>(`/college-admin/students/${studentId}/`)
      ).data,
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

      <div className="grid grid-cols-1 sm:grid-cols-4 gap-4">
        <StatCard label="Active Verified (45d)" value={data.coding_stats.active_verified} />
        <StatCard label="Lifetime Verified" value={data.coding_stats.lifetime_verified} />
        <StatCard label="Decayed (>45d)" value={data.coding_stats.decayed_verified} />
        <StatCard label="Missed Working Days" value={data.coding_stats.missed_days} />
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <Card>
          <CardHeader><CardTitle>Course Progress</CardTitle></CardHeader>
          <CardContent className="space-y-3">
            {data.courses.length === 0 ? (
              <p className="text-sm text-slate-500">No assigned courses.</p>
            ) : (
              data.courses.map((c) => (
                <div key={c.assignment_id} className="p-3 rounded-xl border border-slate-200 flex items-center justify-between text-sm">
                  <span>{c.title} ({c.approved_topics}/{c.total_topics})</span>
                  <strong className="tabular-nums">{c.official_completion_percentage}%</strong>
                </div>
              ))
            )}
          </CardContent>
        </Card>
        <Card>
          <CardHeader><CardTitle>Projects</CardTitle></CardHeader>
          <CardContent className="space-y-3">
            {data.projects.length === 0 ? (
              <p className="text-sm text-slate-500">No assigned projects.</p>
            ) : (
              data.projects.map((p) => (
                <div key={p.id} className="p-3 rounded-xl border border-slate-200 flex items-center justify-between text-sm">
                  <span>{p.project_title} ({p.attempts} attempts)</span>
                  <StatusBadge status={p.status} />
                </div>
              ))
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
