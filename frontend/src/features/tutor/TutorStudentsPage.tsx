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

interface TutorStudentRow {
  id: string;
  full_name: string;
  email: string;
  registration_number: string;
  is_active: boolean;
  batch_id: string;
  batch_name: string;
  batch_code: string;
  verified_coding: number;
  pending_coding: number;
  approved_topics: number;
  approved_projects: number;
}

export function TutorStudentsPage() {
  const [search, setSearch] = useState('');
  const [batchFilter, setBatchFilter] = useState('');
  const [page, setPage] = useState(1);

  const batchesQuery = useQuery({
    queryKey: ['tutor-batches'],
    queryFn: async () => (await api.get<Array<{ id: string; name: string; code: string }>>('/tutor/batches/')).data,
  });

  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['tutor-students', search, batchFilter, page],
    queryFn: async () => {
      const params: Record<string, string | number> = { page };
      if (search) params.search = search;
      if (batchFilter) params.batch = batchFilter;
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
                { key: 'batch', header: 'Batch', render: (r) => <span className="text-xs font-medium">{r.batch_name}</span> },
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
                { key: 'projects', header: 'Approved Projects', render: (r) => <span className="text-xs tabular-nums">{r.approved_projects}</span> },
                {
                  key: 'actions',
                  header: 'Profile',
                  className: 'text-right',
                  render: (r) => (
                    <Link to={`/tutor/students/${r.id}`}>
                      <Button size="sm" variant="outline" icon={<Eye className="h-3.5 w-3.5" />}>
                        View Progress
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

interface TutorStudentDetailResponse {
  student: {
    id: string;
    full_name: string;
    email: string;
    registration_number: string;
    batch_name: string;
    batch_code: string;
    department_name: string;
    college_name: string;
  };
  coding_stats: {
    lifetime_verified: number;
    active_verified: number;
    decayed_verified: number;
    pending_review: number;
    missed_days: number;
  };
  courses: Array<{ assignment_id: string; title: string; approved_topics: number; total_topics: number; official_completion_percentage: number }>;
  projects: Array<{ id: string; project_title: string; status: string; submissions: Array<{ attempt_number: number }> }>;
  recent_coding_submissions: Array<{ id: string; date: string; platform: string; slot_number: number; status: string; submission_url: string }>;
}

export function TutorStudentDetailPage() {
  const { studentId } = useParams();
  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['tutor-student-detail', studentId],
    queryFn: async () => (await api.get<TutorStudentDetailResponse>(`/tutor/students/${studentId}/`)).data,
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
          description={`${data.student.registration_number} · ${data.student.email} · ${data.student.batch_name} (${data.student.batch_code})`}
        />
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <StatCard label="Active Verified (45d)" value={data.coding_stats.active_verified} subtext={`Lifetime: ${data.coding_stats.lifetime_verified}`} />
        <StatCard label="Decayed (>45d)" value={data.coding_stats.decayed_verified} />
        <StatCard label="Pending Coding" value={data.coding_stats.pending_review} />
        <StatCard label="Missed Working Days" value={data.coding_stats.missed_days} />
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <Card>
          <CardHeader><CardTitle>Course Progress</CardTitle></CardHeader>
          <CardContent className="space-y-3">
            {data.courses.length === 0 ? (
              <p className="text-sm text-slate-500">No courses assigned to batch.</p>
            ) : (
              data.courses.map((c) => (
                <div key={c.assignment_id} className="p-3 rounded-xl border border-slate-200 flex items-center justify-between text-sm">
                  <div>
                    <p className="font-semibold text-slate-900">{c.title}</p>
                    <p className="text-xs text-slate-500">{c.approved_topics} / {c.total_topics} topics approved</p>
                  </div>
                  <span className="font-bold tabular-nums">{c.official_completion_percentage}%</span>
                </div>
              ))
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader><CardTitle>Assigned Projects</CardTitle></CardHeader>
          <CardContent className="space-y-3">
            {data.projects.length === 0 ? (
              <p className="text-sm text-slate-500">No individual projects assigned.</p>
            ) : (
              data.projects.map((p) => (
                <div key={p.id} className="p-3 rounded-xl border border-slate-200 flex items-center justify-between text-sm">
                  <div>
                    <p className="font-semibold text-slate-900">{p.project_title}</p>
                    <p className="text-xs text-slate-500">{p.submissions.length} submission attempt(s)</p>
                  </div>
                  <StatusBadge status={p.status} />
                </div>
              ))
            )}
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader><CardTitle>Recent Coding Submissions</CardTitle></CardHeader>
        <DataTable
          rowKey={(r) => r.id}
          data={data.recent_coding_submissions}
          emptyTitle="No coding submissions yet"
          columns={[
            { key: 'date', header: 'Date', render: (r) => <span className="font-mono text-xs">{r.date}</span> },
            { key: 'slot', header: 'Platform & Slot', render: (r) => `${r.platform} #${r.slot_number}` },
            {
              key: 'url',
              header: 'Link',
              render: (r) => (
                <a href={r.submission_url} target="_blank" rel="noreferrer" className="text-xs text-[#114b9a] hover:underline block max-w-xs truncate">
                  {r.submission_url}
                </a>
              ),
            },
            { key: 'status', header: 'Status', render: (r) => <StatusBadge status={r.status} /> },
          ]}
        />
      </Card>
    </div>
  );
}
