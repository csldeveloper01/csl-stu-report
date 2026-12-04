import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Plus } from 'lucide-react';
import { api, extractApiError } from '../../api/client';
import { useToast } from '../../context/ToastContext';
import type { PaginatedResponse } from '../../types';
import { Button } from '../../components/ui/Button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '../../components/ui/Card';
import { Input, Select, Textarea } from '../../components/ui/Input';
import { Modal } from '../../components/ui/Modal';
import { PageHeader } from '../../components/ui/PageHeader';
import { StatusBadge } from '../../components/ui/Badge';
import { EmptyState, ErrorState, LoadingState } from '../../components/ui/States';

interface ProjectAssignmentRow {
  id: string;
  project_title: string;
  project_description: string;
  student_name: string;
  registration_number: string;
  batch_name: string;
  due_date: string | null;
  status: string;
  submissions: Array<{
    id: string;
    attempt_number: number;
    github_url: string;
    live_url: string;
    description: string;
    status: string;
    tutor_feedback: string;
  }>;
}

export function TutorProjectsPage() {
  const { notify } = useToast();
  const qc = useQueryClient();
  const [createOpen, setCreateOpen] = useState(false);
  const [title, setTitle] = useState('');
  const [description, setDescription] = useState('');
  const [instructions, setInstructions] = useState('');
  const [referenceUrl, setReferenceUrl] = useState('');
  const [dueDate, setDueDate] = useState('');
  const [studentId, setStudentId] = useState('');

  const [reviewSub, setReviewSub] = useState<{ id: string; title: string; decision: 'APPROVED' | 'CHANGES_REQUESTED' } | null>(null);
  const [feedback, setFeedback] = useState('');

  const assignmentsQuery = useQuery({
    queryKey: ['tutor-project-assignments'],
    queryFn: async () => (await api.get<PaginatedResponse<ProjectAssignmentRow>>('/tutor/projects/assignments/')).data,
  });

  const studentsQuery = useQuery({
    queryKey: ['tutor-students-all'],
    queryFn: async () =>
      (await api.get<PaginatedResponse<{ id: string; full_name: string; registration_number: string; batch_name: string }>>('/tutor/students/', { params: { page_size: 100 } })).data.results,
  });

  const createMutation = useMutation({
    mutationFn: async () =>
      (
        await api.post('/tutor/projects/', {
          title,
          description,
          instructions,
          reference_url: referenceUrl,
          due_date: dueDate ? `${dueDate}T23:59:00Z` : null,
          student_id: studentId,
        })
      ).data,
    onSuccess: () => {
      notify('Project created and assigned to student.', 'success');
      setCreateOpen(false);
      setTitle('');
      setDescription('');
      setInstructions('');
      setReferenceUrl('');
      setDueDate('');
      setStudentId('');
      qc.invalidateQueries({ queryKey: ['tutor-project-assignments'] });
      qc.invalidateQueries({ queryKey: ['tutor-dashboard'] });
    },
    onError: (err) => notify(extractApiError(err), 'error'),
  });

  const reviewMutation = useMutation({
    mutationFn: async () => {
      if (!reviewSub) return;
      return (await api.post(`/tutor/projects/submissions/${reviewSub.id}/review/`, { decision: reviewSub.decision, feedback })).data;
    },
    onSuccess: () => {
      notify('Project review recorded.', 'success');
      setReviewSub(null);
      setFeedback('');
      qc.invalidateQueries({ queryKey: ['tutor-project-assignments'] });
      qc.invalidateQueries({ queryKey: ['tutor-dashboard'] });
    },
    onError: (err) => notify(extractApiError(err), 'error'),
  });

  if (assignmentsQuery.isLoading) return <LoadingState message="Loading project assignments..." />;
  if (assignmentsQuery.isError) return <ErrorState message={extractApiError(assignmentsQuery.error)} onRetry={assignmentsQuery.refetch} />;

  const items = assignmentsQuery.data?.results || [];

  return (
    <div className="space-y-6">
      <PageHeader
        title="Individual Projects"
        description="Create and assign individual projects to students in your assigned batches and review submission attempts."
        actions={
          <Button onClick={() => setCreateOpen(true)} icon={<Plus className="h-4 w-4" />}>
            Create &amp; Assign Project
          </Button>
        }
      />

      {items.length === 0 ? (
        <EmptyState
          title="No projects assigned yet"
          description="Create an individual project and assign it to a student in one of your batches."
          action={<Button onClick={() => setCreateOpen(true)}>Create Project</Button>}
        />
      ) : (
        <div className="space-y-4">
          {items.map((a) => {
            const latest = a.submissions[0];
            const canReview = latest && (latest.status === 'SUBMITTED' || latest.status === 'UNDER_REVIEW');
            return (
              <Card key={a.id}>
                <CardHeader className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <CardTitle>{a.project_title}</CardTitle>
                    <CardDescription>
                      {a.student_name} ({a.registration_number}) · {a.batch_name}
                      {a.due_date ? ` · Due ${new Date(a.due_date).toLocaleDateString()}` : ''}
                    </CardDescription>
                  </div>
                  <StatusBadge status={a.status} />
                </CardHeader>
                <CardContent className="space-y-3">
                  <p className="text-sm text-slate-600">{a.project_description}</p>
                  {latest ? (
                    <div className="p-3.5 rounded-xl bg-slate-50 border border-slate-200 space-y-2 text-xs">
                      <div className="flex items-center justify-between">
                        <span className="font-semibold text-slate-900">Latest Attempt #{latest.attempt_number}</span>
                        <StatusBadge status={latest.status} />
                      </div>
                      <p className="text-slate-700">{latest.description}</p>
                      <div className="flex flex-wrap gap-3 text-[#114b9a]">
                        {latest.github_url && <a href={latest.github_url} target="_blank" rel="noreferrer" className="hover:underline">GitHub Repo</a>}
                        {latest.live_url && <a href={latest.live_url} target="_blank" rel="noreferrer" className="hover:underline">Project URL</a>}
                      </div>
                      {canReview && (
                        <div className="flex gap-2 pt-2">
                          <Button
                            size="sm"
                            onClick={() => {
                              setFeedback('');
                              setReviewSub({ id: latest.id, title: `${a.project_title} (${a.student_name})`, decision: 'APPROVED' });
                            }}
                          >
                            Approve
                          </Button>
                          <Button
                            size="sm"
                            variant="outline"
                            onClick={() => {
                              setFeedback('');
                              setReviewSub({ id: latest.id, title: `${a.project_title} (${a.student_name})`, decision: 'CHANGES_REQUESTED' });
                            }}
                          >
                            Request Changes
                          </Button>
                        </div>
                      )}
                    </div>
                  ) : (
                    <p className="text-xs text-slate-500">Awaiting student&apos;s first submission.</p>
                  )}
                </CardContent>
              </Card>
            );
          })}
        </div>
      )}

      <Modal open={createOpen} onClose={() => setCreateOpen(false)} title="Create & Assign Individual Project">
        <form
          onSubmit={(e) => {
            e.preventDefault();
            createMutation.mutate();
          }}
          className="space-y-4"
        >
          <Select
            label="Assign to Student"
            placeholder="Select student in assigned batches..."
            required
            value={studentId}
            onChange={(e) => setStudentId(e.target.value)}
            options={(studentsQuery.data || []).map((s) => ({
              value: s.id,
              label: `${s.full_name} (${s.registration_number}) · ${s.batch_name}`,
            }))}
          />
          <Input label="Project Title" required value={title} onChange={(e) => setTitle(e.target.value)} />
          <Textarea label="Description" required rows={2} value={description} onChange={(e) => setDescription(e.target.value)} />
          <Textarea label="Instructions" required rows={3} value={instructions} onChange={(e) => setInstructions(e.target.value)} />
          <Input label="Reference Material URL (optional)" type="url" value={referenceUrl} onChange={(e) => setReferenceUrl(e.target.value)} />
          <Input label="Due Date (optional)" type="date" value={dueDate} onChange={(e) => setDueDate(e.target.value)} />
          <div className="flex justify-end gap-2">
            <Button variant="outline" type="button" onClick={() => setCreateOpen(false)}>Cancel</Button>
            <Button type="submit" disabled={!studentId} loading={createMutation.isPending}>Create &amp; Assign</Button>
          </div>
        </form>
      </Modal>

      <Modal
        open={Boolean(reviewSub)}
        onClose={() => setReviewSub(null)}
        title={reviewSub?.decision === 'APPROVED' ? 'Approve Project' : 'Request Project Changes'}
        description={reviewSub?.title}
      >
        <form
          onSubmit={(e) => {
            e.preventDefault();
            reviewMutation.mutate();
          }}
          className="space-y-4"
        >
          <Textarea
            label={reviewSub?.decision === 'CHANGES_REQUESTED' ? 'Feedback (Required)' : 'Feedback (Optional)'}
            required={reviewSub?.decision === 'CHANGES_REQUESTED'}
            rows={3}
            value={feedback}
            onChange={(e) => setFeedback(e.target.value)}
          />
          <div className="flex justify-end gap-2">
            <Button variant="outline" type="button" onClick={() => setReviewSub(null)}>Cancel</Button>
            <Button type="submit" loading={reviewMutation.isPending}>Submit Decision</Button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
