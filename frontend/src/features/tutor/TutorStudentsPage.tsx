import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Link, useParams } from 'react-router-dom';
import { ArrowLeft, Eye } from 'lucide-react';
import { api, extractApiError } from '../../api/client';
import type { PaginatedResponse, StudentProfileDetailsPayload } from '../../types';
import { Button } from '../../components/ui/Button';
import { Card } from '../../components/ui/Card';
import { Select } from '../../components/ui/Input';
import { PageHeader } from '../../components/ui/PageHeader';
import { AccountLifecycleBadge } from '../../components/ui/Badge';
import { StudentDetailsView } from '../../components/shared/StudentDetailsView';
import { DataTable, Pagination, SearchFilterBar } from '../../components/ui/Table';
import { ErrorState, LoadingState } from '../../components/ui/States';

interface TutorStudentRow {
  id: string;
  full_name: string;
  email: string | null;
  registration_number: string;
  mobile_number?: string;
  is_active: boolean;
  onboarding_status?: 'PENDING_REGISTRATION' | 'INVITATION_SENT' | 'ACTIVE' | 'SUSPENDED';
  batch_id: string;
  batch_name: string;
  batch_code: string;
  department_id?: string;
  department_name?: string;
  department_code?: string;
  assigned_courses?: Array<{ assignment_id: string; course_id: string; title: string }>;
  verified_coding: number;
  pending_coding: number;
  approved_topics: number;
  approved_projects: number;
}

export function TutorStudentsPage() {
  const [search, setSearch] = useState('');
  const [batchFilter, setBatchFilter] = useState('');
  const [departmentFilter, setDepartmentFilter] = useState('');
  const [page, setPage] = useState(1);

  const batchesQuery = useQuery({
    queryKey: ['tutor-batches'],
    queryFn: async () =>
      (
        await api.get<
          Array<{
            id: string;
            name: string;
            code: string;
            departments?: Array<{ id: string; name: string; code: string }>;
          }>
        >('/tutor/batches/')
      ).data,
  });

  const tutorDeptOptions = Array.from(
    new Map(
      (batchesQuery.data || [])
        .flatMap((b) => b.departments || [])
        .map((d) => [d.id, { value: d.id, label: `${d.name} (${d.code})` }])
    ).values()
  );

  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['tutor-students', search, batchFilter, departmentFilter, page],
    queryFn: async () => {
      const params: Record<string, string | number> = { page };
      if (search) params.search = search;
      if (batchFilter) params.batch = batchFilter;
      if (departmentFilter) params.department = departmentFilter;
      return (await api.get<PaginatedResponse<TutorStudentRow>>('/tutor/students/', { params })).data;
    },
  });

  return (
    <div className="space-y-5">
      <PageHeader title="Students" description="View academic progress for students in your assigned batches." />

      <Card>
        <div className="p-4 border-b border-slate-100">
          <SearchFilterBar
            search={search}
            onSearchChange={(v) => {
              setSearch(v);
              setPage(1);
            }}
            placeholder="Search student name or reg. number..."
          >
            <Select
              value={batchFilter}
              onChange={(e) => {
                setBatchFilter(e.target.value);
                setPage(1);
              }}
              placeholder="All Assigned Batches"
              options={(batchesQuery.data || []).map((b) => ({ value: b.id, label: `${b.name} (${b.code})` }))}
            />
            {tutorDeptOptions.length > 0 && (
              <Select
                value={departmentFilter}
                onChange={(e) => {
                  setDepartmentFilter(e.target.value);
                  setPage(1);
                }}
                placeholder="All Departments"
                options={tutorDeptOptions}
              />
            )}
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
                  key: 'batch',
                  header: 'Batch & Courses',
                  render: (r) => (
                    <div className="text-xs">
                      <p className="font-medium text-slate-900">{r.batch_name}</p>
                      {r.department_name && <p className="text-slate-600">{r.department_name}</p>}
                      {r.assigned_courses && r.assigned_courses.length > 0 && (
                        <p className="text-slate-500">{r.assigned_courses.map((c) => c.title).join(', ')}</p>
                      )}
                    </div>
                  ),
                },
                {
                  key: 'coding',
                  header: 'Coding',
                  render: (r) => (
                    <span className="text-xs tabular-nums">
                      <strong>{r.verified_coding}</strong> verified · {r.pending_coding} pending
                    </span>
                  ),
                },
                { key: 'topics', header: 'Approved Topics', render: (r) => <span className="text-xs tabular-nums">{r.approved_topics}</span> },
                { key: 'status', header: 'Status', render: (r) => <AccountLifecycleBadge onboardingStatus={r.onboarding_status} isActive={r.is_active} /> },
                {
                  key: 'actions',
                  header: 'Profile',
                  className: 'text-right',
                  render: (r) => (
                    <Link to={`/tutor/students/${r.id}`}>
                      <Button size="sm" variant="outline" icon={<Eye className="h-3.5 w-3.5" />}>
                        View Details
                      </Button>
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

export function TutorStudentDetailPage() {
  const { studentId } = useParams();
  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['tutor-student-detail', studentId],
    queryFn: async () => (await api.get<StudentProfileDetailsPayload>(`/tutor/students/${studentId}/`)).data,
  });

  if (isLoading) return <LoadingState message="Loading student academic profile..." />;
  if (isError) return <ErrorState message={extractApiError(error)} onRetry={refetch} />;
  if (!data) return null;

  return (
    <div className="space-y-6">
      <div>
        <Link to="/tutor/students" className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-600 hover:text-slate-900 mb-3">
          <ArrowLeft className="h-3.5 w-3.5" /> Back to Students
        </Link>
        <PageHeader
          title={data.student.full_name}
          description={`${data.student.registration_number}${data.student.email ? ` · ${data.student.email}` : ''} · ${data.student.batch_name} (${data.student.batch_code})`}
        />
      </div>

      <StudentDetailsView data={data} />
    </div>
  );
}
