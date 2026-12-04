import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Lock, Pencil, Plus, UserPlus } from 'lucide-react';
import { api, extractApiError } from '../../api/client';
import { useAuth } from '../../context/AuthContext';
import { useToast } from '../../context/ToastContext';
import type { PaginatedResponse } from '../../types';
import { Button } from '../../components/ui/Button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '../../components/ui/Card';
import { Input, Select, Textarea } from '../../components/ui/Input';
import { Modal } from '../../components/ui/Modal';
import { PageHeader } from '../../components/ui/PageHeader';
import { StatusBadge } from '../../components/ui/Badge';
import { EmptyState, ErrorState, LoadingState } from '../../components/ui/States';

interface ProjectDefinition {
  id: string;
  title: string;
  description: string;
  instructions: string;
  reference_url: string;
  due_date: string | null;
  created_by_name: string;
  assignments_count: number;
}

interface ProjectAssignmentRow {
  id: string;
  project: string;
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
    locked_by: string | null;
    locked_by_name: string | null;
  }>;
}

export function TutorProjectsPage() {
  const { user } = useAuth();
  const { notify } = useToast();
  const qc = useQueryClient();

  const [formOpen, setFormOpen] = useState(false);
  const [editingProject, setEditingProject] = useState<ProjectDefinition | null>(null);
  const [title, setTitle] = useState('');
  const [description, setDescription] = useState('');
  const [instructions, setInstructions] = useState('');
  const [referenceUrl, setReferenceUrl] = useState('');
  const [dueDate, setDueDate] = useState('');
  const [studentId, setStudentId] = useState('');

  const [assignModalProject, setAssignModalProject] = useState<ProjectDefinition | null>(null);
  const [assignStudentId, setAssignStudentId] = useState('');

  const [lockingId, setLockingId] = useState<string | null>(null);
  const [reviewSub, setReviewSub] = useState<{ id: string; title: string; decision: 'APPROVED' | 'CHANGES_REQUESTED' } | null>(null);
  const [feedback, setFeedback] = useState('');

  const projectsQuery = useQuery({
    queryKey: ['tutor-projects-list'],
    queryFn: async () => (await api.get<PaginatedResponse<ProjectDefinition>>('/tutor/projects/')).data,
  });

  const assignmentsQuery = useQuery({
    queryKey: ['tutor-project-assignments'],
    queryFn: async () => (await api.get<PaginatedResponse<ProjectAssignmentRow>>('/tutor/projects/assignments/')).data,
  });

  const studentsQuery = useQuery({
    queryKey: ['tutor-students-all'],
    queryFn: async () =>
      (await api.get<PaginatedResponse<{ id: string; full_name: string; registration_number: string; batch_name: string }>>('/tutor/students/', { params: { page_size: 100 } })).data.results,
  });

  const openCreate = () => {
    setEditingProject(null);
    setTitle('');
    setDescription('');
    setInstructions('');
    setReferenceUrl('');
    setDueDate('');
    setStudentId('');
    setFormOpen(true);
  };

  const openEdit = (p: ProjectDefinition) => {
    setEditingProject(p);
    setTitle(p.title);
    setDescription(p.description);
    setInstructions(p.instructions);
    setReferenceUrl(p.reference_url || '');
    setDueDate(p.due_date ? p.due_date.slice(0, 10) : '');
    setFormOpen(true);
  };

  const saveMutation = useMutation({
    mutationFn: async () => {
      const payload = {
        title,
        description,
        instructions,
        reference_url: referenceUrl,
        due_date: dueDate ? `${dueDate}T23:59:00Z` : null,
      };
      if (editingProject) {
        return (await api.patch(`/tutor/projects/${editingProject.id}/`, payload)).data;
      }
      return (await api.post('/tutor/projects/', { ...payload, student_id: studentId })).data;
    },
    onSuccess: () => {
      notify(editingProject ? 'Project updated.' : 'Project created and assigned to student.', 'success');
      setFormOpen(false);
      qc.invalidateQueries({ queryKey: ['tutor-projects-list'] });
      qc.invalidateQueries({ queryKey: ['tutor-project-assignments'] });
      qc.invalidateQueries({ queryKey: ['tutor-dashboard'] });
    },
    onError: (err) => notify(extractApiError(err), 'error'),
  });

  const assignExistingMutation = useMutation({
    mutationFn: async () => {
      if (!assignModalProject) return;
      return (await api.post(`/tutor/projects/${assignModalProject.id}/assign-student/`, { student_id: assignStudentId })).data;
    },
    onSuccess: () => {
      notify('Project assigned to student.', 'success');
      setAssignModalProject(null);
      setAssignStudentId('');
      qc.invalidateQueries({ queryKey: ['tutor-projects-list'] });
      qc.invalidateQueries({ queryKey: ['tutor-project-assignments'] });
    },
    onError: (err) => notify(extractApiError(err), 'error'),
  });

  const startReview = async (submissionId: string, reviewTitle: string, decision: 'APPROVED' | 'CHANGES_REQUESTED') => {
    setLockingId(submissionId);
    try {
      await api.post(`/tutor/projects/submissions/${submissionId}/acquire-lock/`);
      setFeedback('');
      setReviewSub({ id: submissionId, title: reviewTitle, decision });
      qc.invalidateQueries({ queryKey: ['tutor-project-assignments'] });
    } catch (err) {
      notify(extractApiError(err), 'error');
    } finally {
      setLockingId(null);
    }
  };

  const cancelReview = async () => {
    const id = reviewSub?.id;
    setReviewSub(null);
    if (id) {
      try {
        await api.post(`/tutor/projects/submissions/${id}/release-lock/`);
        qc.invalidateQueries({ queryKey: ['tutor-project-assignments'] });
      } catch {
        // Ignore release error on close
      }
    }
  };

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
      qc.invalidateQueries({ queryKey: ['tutor-reviews-hub'] });
    },
    onError: (err) => notify(extractApiError(err), 'error'),
  });

  if (assignmentsQuery.isLoading || projectsQuery.isLoading) return <LoadingState message="Loading projects..." />;
  if (assignmentsQuery.isError) return <ErrorState message={extractApiError(assignmentsQuery.error)} onRetry={assignmentsQuery.refetch} />;

  const projects = projectsQuery.data?.results || [];
  const items = assignmentsQuery.data?.results || [];

  return (
    <div className="space-y-6">
      <PageHeader
        title="Individual Projects"
        description="Create, edit, and assign individual projects to students in your assigned batches and review submission attempts."
        actions={
          <Button onClick={openCreate} icon={<Plus className="h-4 w-4" />}>
            Create &amp; Assign Project
          </Button>
        }
      />

      {projects.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle>Project Definitions ({projects.length})</CardTitle>
            <CardDescription>Shared across co-tutors of assigned batches with creator attribution preserved.</CardDescription>
          </CardHeader>
          <CardContent className="divide-y divide-slate-100 p-0">
            {projects.map((p) => (
              <div key={p.id} className="px-5 py-3.5 flex flex-wrap items-center justify-between gap-3">
                <div>
                  <p className="text-sm font-semibold text-slate-900">{p.title}</p>
                  <p className="text-xs text-slate-500">
                    Created by {p.created_by_name} · {p.assignments_count} student assignment(s)
                    {p.due_date ? ` · Due ${new Date(p.due_date).toLocaleDateString()}` : ''}
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  <Button size="sm" variant="outline" icon={<Pencil className="h-3.5 w-3.5" />} onClick={() => openEdit(p)}>
                    Edit
                  </Button>
                  <Button
                    size="sm"
                    variant="secondary"
                    icon={<UserPlus className="h-3.5 w-3.5" />}
                    onClick={() => {
                      setAssignModalProject(p);
                      setAssignStudentId('');
                    }}
                  >
                    Assign Student
                  </Button>
                </div>
              </div>
            ))}
          </CardContent>
        </Card>
      )}

      {items.length === 0 ? (
        <EmptyState
          title="No project assignments yet"
          description="Create an individual project and assign it to a student in one of your batches."
          action={<Button onClick={openCreate}>Create Project</Button>}
        />
      ) : (
        <div className="space-y-4">
          {items.map((a) => {
            const latest = a.submissions[0];
            const canReview = latest && (latest.status === 'SUBMITTED' || latest.status === 'UNDER_REVIEW');
            const lockedByOther = Boolean(latest?.locked_by && latest.locked_by !== user?.id);
            const busyRow = latest ? lockingId === latest.id : false;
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
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex items-center gap-2">
                          <span className="font-semibold text-slate-900">Latest Attempt #{latest.attempt_number}</span>
                          {latest.locked_by_name && (
                            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-white border border-slate-200 text-slate-700">
                              <Lock className="h-3 w-3" /> {latest.locked_by_name}
                            </span>
                          )}
                        </div>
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
                            disabled={lockedByOther}
                            loading={busyRow}
                            onClick={() => startReview(latest.id, `${a.project_title} (${a.student_name})`, 'APPROVED')}
                          >
                            Approve
                          </Button>
                          <Button
                            size="sm"
                            variant="outline"
                            disabled={lockedByOther}
                            loading={busyRow}
                            onClick={() => startReview(latest.id, `${a.project_title} (${a.student_name})`, 'CHANGES_REQUESTED')}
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

      <Modal
        open={formOpen}
        onClose={() => setFormOpen(false)}
        title={editingProject ? 'Edit Project Details' : 'Create & Assign Individual Project'}
      >
        <form
          onSubmit={(e) => {
            e.preventDefault();
            saveMutation.mutate();
          }}
          className="space-y-4"
        >
          {!editingProject && (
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
          )}
          <Input label="Project Title" required value={title} onChange={(e) => setTitle(e.target.value)} />
          <Textarea label="Description" required rows={2} value={description} onChange={(e) => setDescription(e.target.value)} />
          <Textarea label="Instructions" required rows={3} value={instructions} onChange={(e) => setInstructions(e.target.value)} />
          <Input label="Reference Material URL (optional)" type="url" value={referenceUrl} onChange={(e) => setReferenceUrl(e.target.value)} />
          <Input label="Due Date (optional)" type="date" value={dueDate} onChange={(e) => setDueDate(e.target.value)} />
          <div className="flex justify-end gap-2">
            <Button variant="outline" type="button" onClick={() => setFormOpen(false)}>Cancel</Button>
            <Button type="submit" disabled={!editingProject && !studentId} loading={saveMutation.isPending}>
              {editingProject ? 'Save Changes' : 'Create & Assign'}
            </Button>
          </div>
        </form>
      </Modal>

      <Modal
        open={Boolean(assignModalProject)}
        onClose={() => setAssignModalProject(null)}
        title={`Assign "${assignModalProject?.title || ''}" to Student`}
      >
        <form
          onSubmit={(e) => {
            e.preventDefault();
            assignExistingMutation.mutate();
          }}
          className="space-y-4"
        >
          <Select
            label="Select Student"
            placeholder="Choose student..."
            required
            value={assignStudentId}
            onChange={(e) => setAssignStudentId(e.target.value)}
            options={(studentsQuery.data || []).map((s) => ({
              value: s.id,
              label: `${s.full_name} (${s.registration_number}) · ${s.batch_name}`,
            }))}
          />
          <div className="flex justify-end gap-2">
            <Button variant="outline" type="button" onClick={() => setAssignModalProject(null)}>Cancel</Button>
            <Button type="submit" disabled={!assignStudentId} loading={assignExistingMutation.isPending}>Assign</Button>
          </div>
        </form>
      </Modal>

      <Modal
        open={Boolean(reviewSub)}
        onClose={cancelReview}
        title={reviewSub?.decision === 'APPROVED' ? 'Approve Project' : 'Request Project Changes'}
        description={reviewSub ? `${reviewSub.title} (Review lock held)` : undefined}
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
            <Button variant="outline" type="button" onClick={cancelReview}>Cancel</Button>
            <Button type="submit" loading={reviewMutation.isPending}>Submit Decision</Button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
