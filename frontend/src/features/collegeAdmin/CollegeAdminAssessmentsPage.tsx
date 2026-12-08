import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { ClipboardList } from 'lucide-react';
import { api, extractApiError } from '../../api/client';
import type { AssessmentItem, AssessmentResultItem } from '../../types';
import { Card, CardContent, CardHeader, CardTitle } from '../../components/ui/Card';
import { PageHeader } from '../../components/ui/PageHeader';
import { ErrorState, LoadingState } from '../../components/ui/States';

interface AssessmentDetailResponse {
  assessment: AssessmentItem;
  results: AssessmentResultItem[];
}

export function CollegeAdminAssessmentsPage() {
  const [selectedId, setSelectedId] = useState('');

  const listQuery = useQuery({
    queryKey: ['ca-assessments'],
    queryFn: async () => (await api.get<AssessmentItem[]>('/college-admin/assessments/')).data,
  });

  const detailQuery = useQuery({
    queryKey: ['ca-assessment-detail', selectedId],
    enabled: Boolean(selectedId),
    queryFn: async () =>
      (await api.get<AssessmentDetailResponse>(`/college-admin/assessments/${selectedId}/`)).data,
  });

  return (
    <div className="space-y-5">
      <PageHeader
        title="College Assessments"
        description="Read-only assessment records and student marks scoped strictly to your college."
      />

      <div className="grid gap-5 lg:grid-cols-3">
        <Card className="lg:col-span-1">
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <ClipboardList className="h-4 w-4 text-[#114b9a]" />
              Assessments ({listQuery.data?.length || 0})
            </CardTitle>
          </CardHeader>
          <CardContent className="divide-y divide-slate-100 p-0">
            {listQuery.isLoading ? (
              <LoadingState />
            ) : listQuery.isError ? (
              <ErrorState message={extractApiError(listQuery.error)} onRetry={listQuery.refetch} />
            ) : (listQuery.data || []).length === 0 ? (
              <p className="p-6 text-center text-xs text-slate-500">No assessments recorded for your college yet.</p>
            ) : (
              (listQuery.data || []).map((a) => (
                <button
                  key={a.id}
                  type="button"
                  onClick={() => setSelectedId(a.id)}
                  className={`w-full px-4 py-3 text-left transition hover:bg-slate-50 ${
                    selectedId === a.id ? 'bg-sky-50/80' : ''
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
              ))
            )}
          </CardContent>
        </Card>

        <Card className="lg:col-span-2">
          <CardHeader>
            <CardTitle>
              {detailQuery.data ? `${detailQuery.data.assessment.title} — Results` : 'Assessment Results'}
            </CardTitle>
          </CardHeader>
          <CardContent className="p-0">
            {!selectedId ? (
              <p className="p-8 text-center text-sm text-slate-500">
                Select an assessment to view student marks.
              </p>
            ) : detailQuery.isLoading ? (
              <LoadingState />
            ) : detailQuery.isError ? (
              <ErrorState message={extractApiError(detailQuery.error)} onRetry={detailQuery.refetch} />
            ) : detailQuery.data ? (
              detailQuery.data.results.length === 0 ? (
                <p className="p-6 text-center text-xs text-slate-500">No marks recorded yet.</p>
              ) : (
                <div className="overflow-auto">
                  <table className="w-full text-left text-xs">
                    <thead className="border-b border-slate-100 bg-slate-50 text-slate-600">
                      <tr>
                        <th className="px-4 py-2.5">Reg No</th>
                        <th className="px-4 py-2.5">Student</th>
                        <th className="px-4 py-2.5">Marks</th>
                        <th className="px-4 py-2.5">%</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {detailQuery.data.results.map((r) => (
                        <tr key={r.id}>
                          <td className="px-4 py-2 font-mono">{r.registration_number}</td>
                          <td className="px-4 py-2 font-medium text-slate-900">{r.student_name}</td>
                          <td className="px-4 py-2 tabular-nums">
                            {r.marks_obtained} / {detailQuery.data.assessment.maximum_marks}
                          </td>
                          <td className="px-4 py-2 tabular-nums">{r.percentage}%</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )
            ) : null}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
