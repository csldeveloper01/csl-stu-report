import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Layers, Lock, Pencil, Plus, UserPlus, Users } from 'lucide-react';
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
  batch_assignments_count?: number;
}

interface TutorBatchSummary {
  id: string;
  name: string;
  code: string;
  department_name?: string;
  students_count: number;
}

interface AssignmentHistoryRow {
  id: string;
  project_id: string;
  project_title: string;
  assignment_scope: 'INDIVIDUAL' | 'BATCH';
  batch_id: string;
  batch_name: string;
  batch_code: string;
  student_id: string | null;
  target_name: string;
  assigned_by_name: string;
  assigned_at: string;
  deadline: string | null;
  assigned_students_count: number;
  submissions_received_count: number;
  pending_submissions_count: number;
  reviewed_submissions_count: number;
  approved_submissions_count: number;
}

interface ProjectAssignmentRow {
  id: string;
  project: string;
  project_title: string;
  project_description: string;
  assignment_scope?: 'INDIVIDUAL' | 'BATCH';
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
  const [createScope, setCreateScope] = useState<'INDIVIDUAL' | 'BATCH'>('INDIVIDUAL');
  const [studentId, setStudentId] = useState('');
  const [batchId, setBatchId] = useState('');

  const [assignModalProject, setAssignModalProject] = useState<ProjectDefinition | null>(null);
  const [assignScope, setAssignScope] = useState<'INDIVIDUAL' | 'BATCH'>('INDIVIDUAL');
  const [assignStudentId, setAssignStudentId] = useState('');
  const [assignBatchId, setAssignBatchId] = useState('');
  const [assignDueDate, setAssignDueDate] = useState('');

  const [batchFilter, setBatchFilter] = useState('');

  const [lockingId, setLockingId] = useState<string | null>(null);
  const [reviewSub, setReviewSub] = useState<{ id: string; title: string; decision: 'APPROVED' | 'CHANGES_REQUESTED' } | null>(null);
  const [feedback, setFeedback] = useState('');

  const projectsQuery = useQuery({
    queryKey: ['tutor-projects-list'],
    queryFn: async () => (await api.get<PaginatedResponse<ProjectDefinition>>('/tutor/projects/')).data,
  });

  const assignmentsQuery = useQuery({
    queryKey: ['tutor-project-assignments', batchFilter],
    queryFn: async () => {
      const params: Record<string, string> = {};
      if (batchFilter) params.batch = batchFilter;
      return (await api.get<PaginatedResponse<ProjectAssignmentRow>>('/tutor/projects/assignments/', { params })).data;
    },
  });

  const historyQuery = useQuery({
    queryKey: ['tutor-project-assignment-history'],
    queryFn: async () => (await api.get<AssignmentHistoryRow[]>('/tutor/projects/assignment-history/')).data,
  });

  const batchesQuery = useQuery({
    queryKey: ['tutor-batches'],
    queryFn: async () => (await api.get<TutorBatchSummary[]>('/tutor/batches/')).data,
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
    setCreateScope('INDIVIDUAL');
    setStudentId('');
    setBatchId('');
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
      return (
        await api.post('/tutor/projects/', {
          ...payload,
          assignment_scope: createScope,
          student_id: createScope === 'INDIVIDUAL' ? studentId : null,
          batch_id: createScope === 'BATCH' ? batchId : null,
        })
      ).data;
    },
    onSuccess: () => {
      notify(
        editingProject
          ? 'Project updated.'
          : createScope === 'BATCH'
            ? 'Project created and assigned to all active students in the batch.'
            : 'Project created and assigned to student.',
        'success'
      );
      setFormOpen(false);
      qc.invalidateQueries({ queryKey: ['tutor-projects-list'] });
      qc.invalidateQueries({ queryKey: ['tutor-project-assignments'] });
      qc.invalidateQueries({ queryKey: ['tutor-project-assignment-history'] });
      qc.invalidateQueries({ queryKey: ['tutor-dashboard'] });
    },
    onError: (err) => notify(extractApiError(err), 'error'),
  });

  const assignExistingMutation = useMutation({
    mutationFn: async () => {
      if (!assignModalProject) return;
      if (assignScope === 'BATCH') {
        return (
          await api.post(`/tutor/projects/${assignModalProject.id}/assign-batch/`, {
            batch_id: assignBatchId,
            ...(assignDueDate ? { due_date: `${assignDueDate}T23:59:00Z` } : {}),
          })
        ).data;
      }
      return (await api.post(`/tutor/projects/${assignModalProject.id}/assign-student/`, { student_id: assignStudentId })).data;
    },
    onSuccess: (res) => {
      notify(
        assignScope === 'BATCH'
          ? `Project assigned to batch (${res?.created_count ?? 0} new student assignment(s) created).`
          : 'Project assigned to student.',
        'success'
      );
      setAssignModalProject(null);
      setAssignStudentId('');
      setAssignBatchId('');
      setAssignDueDate('');
      qc.invalidateQueries({ queryKey: ['tutor-projects-list'] });
      qc.invalidateQueries({ queryKey: ['tutor-project-assignments'] });
      qc.invalidateQueries({ queryKey: ['tutor-project-assignment-history'] });
      qc.invalidateQueries({ queryKey: ['tutor-dashboard'] });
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
  const batches = batchesQuery.data || [];
  const historyRows = historyQuery.data || [];
  const selectedCreateBatch = batches.find((b) => b.id === batchId);
  const selectedAssignBatch = batches.find((b) => b.id === assignBatchId);

  return (
    <div className="space-y-6">
      <PageHeader
        title="Projects & Batch Assignments"
        description="Create projects, assign them to individual students or entire batches, monitor progress, and review submissions."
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
                      setAssignScope('INDIVIDUAL');
                      setAssignStudentId('');
                      setAssignBatchId('');
                      setAssignDueDate(p.due_date ? p.due_date.slice(0, 10) : '');
                    }}
                  >
                    Assign Student / Batch
                  </Button>
                </div>
              </div>
            ))}
          </CardContent>
        </Card>
      )}

      <Card>
        <CardHeader className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
          <div>
            <CardTitle>Assignment History &amp; Batch Progress</CardTitle>
            <CardDescription>
              Track batch-wide and individual project assignments, deadlines, submission counts, and review totals.
            </CardDescription>
          </div>
          <span className="text-xs font-semibold text-slate-600 tabular-nums">
            {historyRows.length} assignment{historyRows.length === 1 ? '' : 's'}
          </span>
        </CardHeader>
        <CardContent>
          {historyRows.length === 0 ? (
            <p className="text-sm text-slate-500 py-4 text-center">No project assignments recorded yet.</p>
          ) : (
            <div className="overflow-x-auto rounded-xl border border-slate-200">
              <table className="min-w-full divide-y divide-slate-200 text-sm">
                <thead className="bg-slate-50 text-left text-xs font-semibold uppercase tracking-wide text-slate-600">
                  <tr>
                    <th className="px-4 py-3">Project</th>
                    <th className="px-4 py-3">Scope</th>
                    <th className="px-4 py-3">Batch / Student</th>
                    <th className="px-4 py-3">Assigned</th>
                    <th className="px-4 py-3">Deadline</th>
                    <th className="px-4 py-3 text-right">Assigned</th>
                    <th className="px-4 py-3 text-right">Submitted</th>
                    <th className="px-4 py-3 text-right">Pending</th>
                    <th className="px-4 py-3 text-right">Reviewed</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 bg-white">
                  {historyRows.map((h) => (
                    <tr key={`${h.assignment_scope}-${h.id}`} className="hover:bg-slate-50/70">
                      <td className="px-4 py-3 font-medium text-slate-900">{h.project_title}</td>
                      <td className="px-4 py-3">
                        <StatusBadge status={h.assignment_scope} />
                      </td>
                      <td className="px-4 py-3 text-xs text-slate-700">{h.target_name}</td>
                      <td className="px-4 py-3 text-xs text-slate-500">
                        {new Date(h.assigned_at).toLocaleDateString()}
                      </td>
                      <td className="px-4 py-3 text-xs text-slate-500">
                        {h.deadline ? new Date(h.deadline).toLocaleDateString() : '—'}
                      </td>
                      <td className="px-4 py-3 text-right text-xs font-semibold tabular-nums text-slate-900">
                        {h.assigned_students_count}
                      </td>
                      <td className="px-4 py-3 text-right text-xs font-semibold tabular-nums text-sky-700">
                        {h.submissions_received_count}
                      </td>
                      <td className="px-4 py-3 text-right text-xs font-semibold tabular-nums text-amber-700">
                        {h.pending_submissions_count}
                      </td>
                      <td className="px-4 py-3 text-right text-xs font-semibold tabular-nums text-emerald-700">
                        {h.reviewed_submissions_count}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </CardContent>
      </Card>

      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-base font-semibold text-slate-900">Student Project Submissions ({items.length})</h2>
        <div className="w-full sm:w-64">
          <Select
            value={batchFilter}
            onChange={(e) => setBatchFilter(e.target.value)}
            options={[
              { value: '', label: 'All Assigned Batches' },
              ...batches.map((b) => ({ value: b.id, label: `${b.name} (${b.code})` })),
            ]}
          />
        </div>
      </div>

      {items.length === 0 ? (
        <EmptyState
          title="No project assignments yet"
          description="Create a project and assign it to an individual student or an entire batch."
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
                    <div className="flex flex-wrap items-center gap-2">
                      <CardTitle>{a.project_title}</CardTitle>
                      {a.assignment_scope && <StatusBadge status={a.assignment_scope} />}
                    </div>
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
        title={editingProject ? 'Edit Project Details' : 'Create & Assign Project'}
      >
        <form
          onSubmit={(e) => {
            e.preventDefault();
            saveMutation.mutate();
          }}
          className="space-y-4"
        >
          {!editingProject && (
            <>
              <div className="space-y-1.5">
                <label className="block text-xs font-medium text-slate-700">Assignment Scope</label>
                <div className="grid grid-cols-2 gap-2">
                  <Button
                    type="button"
                    size="sm"
                    variant={createScope === 'INDIVIDUAL' ? 'primary' : 'outline'}
                    icon={<Users className="h-3.5 w-3.5" />}
                    onClick={() => setCreateScope('INDIVIDUAL')}
                  >
                    Individual Student
                  </Button>
                  <Button
                    type="button"
                    size="sm"
                    variant={createScope === 'BATCH' ? 'primary' : 'outline'}
                    icon={<Layers className="h-3.5 w-3.5" />}
                    onClick={() => setCreateScope('BATCH')}
                  >
                    Entire Batch
                  </Button>
                </div>
              </div>

              {createScope === 'INDIVIDUAL' ? (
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
              ) : (
                <div className="space-y-2">
                  <Select
                    label="Assign to Entire Batch"
                    placeholder="Select assigned batch..."
                    required
                    value={batchId}
                    onChange={(e) => setBatchId(e.target.value)}
                    options={batches.map((b) => ({
                      value: b.id,
                      label: `${b.name} (${b.code}) · ${b.students_count} students`,
                    }))}
                  />
                  {selectedCreateBatch && (
                    <div className="p-2.5 rounded-xl bg-indigo-50 border border-indigo-200 text-xs text-indigo-950">
                      Batch: <strong>{selectedCreateBatch.name}</strong> · <strong>{selectedCreateBatch.students_count}</strong> eligible active student(s) will each receive an independent assignment.
                    </div>
                  )}
                </div>
              )}
            </>
          )}
          <Input label="Project Title" required value={title} onChange={(e) => setTitle(e.target.value)} />
          <Textarea label="Description" required rows={2} value={description} onChange={(e) => setDescription(e.target.value)} />
          <Textarea label="Instructions" required rows={3} value={instructions} onChange={(e) => setInstructions(e.target.value)} />
          <Input label="Reference Material URL (optional)" type="url" value={referenceUrl} onChange={(e) => setReferenceUrl(e.target.value)} />
          <Input label="Due Date (optional)" type="date" value={dueDate} onChange={(e) => setDueDate(e.target.value)} />
          <div className="flex justify-end gap-2">
            <Button variant="outline" type="button" onClick={() => setFormOpen(false)}>Cancel</Button>
            <Button
              type="submit"
              disabled={!editingProject && (createScope === 'INDIVIDUAL' ? !studentId : !batchId)}
              loading={saveMutation.isPending}
            >
              {editingProject ? 'Save Changes' : 'Create & Assign'}
            </Button>
          </div>
        </form>
      </Modal>

      <Modal
        open={Boolean(assignModalProject)}
        onClose={() => setAssignModalProject(null)}
        title={`Assign "${assignModalProject?.title || ''}"`}
        description="Assign this project to an individual student or every eligible student in a batch."
      >
        <form
          onSubmit={(e) => {
            e.preventDefault();
            assignExistingMutation.mutate();
          }}
          className="space-y-4"
        >
          <div className="space-y-1.5">
            <label className="block text-xs font-medium text-slate-700">Assignment Scope</label>
            <div className="grid grid-cols-2 gap-2">
              <Button
                type="button"
                size="sm"
                variant={assignScope === 'INDIVIDUAL' ? 'primary' : 'outline'}
                icon={<Users className="h-3.5 w-3.5" />}
                onClick={() => setAssignScope('INDIVIDUAL')}
              >
                Individual Student
              </Button>
              <Button
                type="button"
                size="sm"
                variant={assignScope === 'BATCH' ? 'primary' : 'outline'}
                icon={<Layers className="h-3.5 w-3.5" />}
                onClick={() => setAssignScope('BATCH')}
              >
                Entire Batch
              </Button>
            </div>
          </div>

          {assignScope === 'INDIVIDUAL' ? (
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
          ) : (
            <div className="space-y-3">
              <Select
                label="Select Batch"
                placeholder="Choose assigned batch..."
                required
                value={assignBatchId}
                onChange={(e) => setAssignBatchId(e.target.value)}
                options={batches.map((b) => ({
                  value: b.id,
                  label: `${b.name} (${b.code}) · ${b.students_count} students`,
                }))}
              />
              {selectedAssignBatch && (
                <div className="p-2.5 rounded-xl bg-indigo-50 border border-indigo-200 text-xs text-indigo-950">
                  <strong>{selectedAssignBatch.name}</strong> has <strong>{selectedAssignBatch.students_count}</strong> active eligible student(s). Existing assignments for this project remain untouched.
                </div>
              )}
              <Input
                label="Assignment Deadline (optional)"
                type="date"
                value={assignDueDate}
                onChange={(e) => setAssignDueDate(e.target.value)}
              />
            </div>
          )}

          <div className="flex justify-end gap-2">
            <Button variant="outline" type="button" onClick={() => setAssignModalProject(null)}>Cancel</Button>
            <Button
              type="submit"
              disabled={assignScope === 'INDIVIDUAL' ? !assignStudentId : !assignBatchId}
              loading={assignExistingMutation.isPending}
            >
              {assignScope === 'BATCH' ? 'Assign to Entire Batch' : 'Assign to Student'}
            </Button>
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
