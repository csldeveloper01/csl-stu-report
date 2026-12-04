import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useParams } from 'react-router-dom';
import { ArrowDown, ArrowLeft, ArrowUp, Copy, Eye, Lock, Pencil, Plus, Send, Trash2 } from 'lucide-react';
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

interface CourseSummary {
  id: string;
  title: string;
  description: string;
  learning_objectives: string;
  is_locked: boolean;
  topics_count: number;
  assignments_count: number;
  created_at: string;
}

interface CourseDetail extends CourseSummary {
  topics: Array<{
    id: string;
    title: string;
    description: string;
    learning_content: string;
    order_index: number;
    subtopics: Array<{ id: string; title: string; content: string; order_index: number }>;
  }>;
  batch_assignments: Array<{ id: string; batch: string; batch_name: string; batch_code: string; assigned_at: string }>;
}

export function TutorCoursesPage() {
  const { notify } = useToast();
  const qc = useQueryClient();
  const [createOpen, setCreateOpen] = useState(false);
  const [title, setTitle] = useState('');
  const [description, setDescription] = useState('');
  const [objectives, setObjectives] = useState('');
  const [assignCourse, setAssignCourse] = useState<CourseSummary | null>(null);
  const [selectedBatchId, setSelectedBatchId] = useState('');

  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['tutor-courses'],
    queryFn: async () => (await api.get<PaginatedResponse<CourseSummary>>('/tutor/courses/')).data,
  });

  const batchesQuery = useQuery({
    queryKey: ['tutor-batches'],
    queryFn: async () => (await api.get<Array<{ id: string; name: string; code: string }>>('/tutor/batches/')).data,
  });

  const createMutation = useMutation({
    mutationFn: async () =>
      (await api.post('/tutor/courses/', { title, description, learning_objectives: objectives })).data,
    onSuccess: () => {
      notify('Course created. Add topics and subtopics before assigning.', 'success');
      setCreateOpen(false);
      setTitle('');
      setDescription('');
      setObjectives('');
      qc.invalidateQueries({ queryKey: ['tutor-courses'] });
    },
    onError: (err) => notify(extractApiError(err), 'error'),
  });

  const duplicateMutation = useMutation({
    mutationFn: async (courseId: string) => (await api.post(`/tutor/courses/${courseId}/duplicate/`)).data,
    onSuccess: () => {
      notify('Course duplicated into a new editable copy.', 'success');
      qc.invalidateQueries({ queryKey: ['tutor-courses'] });
    },
    onError: (err) => notify(extractApiError(err), 'error'),
  });

  const assignMutation = useMutation({
    mutationFn: async () => {
      if (!assignCourse) return;
      return (await api.post(`/tutor/courses/${assignCourse.id}/assign-batch/`, { batch_id: selectedBatchId })).data;
    },
    onSuccess: () => {
      notify('Course assigned to batch. Curriculum is now locked.', 'success');
      setAssignCourse(null);
      setSelectedBatchId('');
      qc.invalidateQueries({ queryKey: ['tutor-courses'] });
    },
    onError: (err) => notify(extractApiError(err), 'error'),
  });

  if (isLoading) return <LoadingState message="Loading courses..." />;
  if (isError) return <ErrorState message={extractApiError(error)} onRetry={refetch} />;

  const courses = data?.results || [];

  return (
    <div className="space-y-6">
      <PageHeader
        title="Courses & Curriculum"
        description="Build topic-based courses. Once assigned to a batch, courses become immutable; duplicate a locked course to create a new editable version."
        actions={
          <Button onClick={() => setCreateOpen(true)} icon={<Plus className="h-4 w-4" />}>
            Create Course
          </Button>
        }
      />

      {courses.length === 0 ? (
        <EmptyState
          title="No courses created yet"
          description="Create your first topic-based course and add topics before assigning it to a batch."
          action={<Button onClick={() => setCreateOpen(true)}>Create Course</Button>}
        />
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {courses.map((c) => (
            <Card key={c.id} className="flex flex-col justify-between">
              <CardHeader className="flex flex-row items-start justify-between gap-3">
                <div>
                  <CardTitle>{c.title}</CardTitle>
                  <CardDescription>{c.topics_count} topics · {c.assignments_count} batch assignment(s)</CardDescription>
                </div>
                <StatusBadge status={c.is_locked ? 'LOCKED' : 'EDITABLE'} label={c.is_locked ? 'Locked (Assigned)' : 'Editable'} />
              </CardHeader>
              <CardContent className="space-y-4">
                <p className="text-sm text-slate-600 line-clamp-2">{c.description}</p>
                <div className="flex flex-wrap gap-2">
                  <Link to={`/tutor/courses/${c.id}`}>
                    <Button size="sm" variant="outline" icon={c.is_locked ? <Eye className="h-3.5 w-3.5" /> : <Pencil className="h-3.5 w-3.5" />}>
                      {c.is_locked ? 'View Curriculum' : 'Edit & Topics'}
                    </Button>
                  </Link>
                  <Button
                    size="sm"
                    variant="secondary"
                    icon={<Send className="h-3.5 w-3.5" />}
                    onClick={() => {
                      setAssignCourse(c);
                      setSelectedBatchId('');
                    }}
                  >
                    Assign Batch
                  </Button>
                  <Button
                    size="sm"
                    variant="ghost"
                    icon={<Copy className="h-3.5 w-3.5" />}
                    loading={duplicateMutation.isPending}
                    onClick={() => duplicateMutation.mutate(c.id)}
                  >
                    Duplicate
                  </Button>
                </div>
              </CardContent>
            </Card>
          ))}
        </div>
      )}

      <Modal open={createOpen} onClose={() => setCreateOpen(false)} title="Create Course">
        <form
          onSubmit={(e) => {
            e.preventDefault();
            createMutation.mutate();
          }}
          className="space-y-4"
        >
          <Input label="Course Title" required value={title} onChange={(e) => setTitle(e.target.value)} />
          <Textarea label="Description" required rows={3} value={description} onChange={(e) => setDescription(e.target.value)} />
          <Textarea label="Learning Objectives" rows={2} value={objectives} onChange={(e) => setObjectives(e.target.value)} />
          <div className="flex justify-end gap-2">
            <Button variant="outline" type="button" onClick={() => setCreateOpen(false)}>Cancel</Button>
            <Button type="submit" loading={createMutation.isPending}>Create Course</Button>
          </div>
        </form>
      </Modal>

      <Modal
        open={Boolean(assignCourse)}
        onClose={() => setAssignCourse(null)}
        title={`Assign Course — ${assignCourse?.title || ''}`}
        description="Assigning locks the course structure, title, topics, and subtopics permanently."
      >
        <form
          onSubmit={(e) => {
            e.preventDefault();
            assignMutation.mutate();
          }}
          className="space-y-4"
        >
          <Select
            label="Target Assigned Batch"
            placeholder="Select batch..."
            value={selectedBatchId}
            onChange={(e) => setSelectedBatchId(e.target.value)}
            options={(batchesQuery.data || []).map((b) => ({ value: b.id, label: `${b.name} (${b.code})` }))}
          />
          <div className="flex justify-end gap-2">
            <Button variant="outline" type="button" onClick={() => setAssignCourse(null)}>Cancel</Button>
            <Button type="submit" disabled={!selectedBatchId} loading={assignMutation.isPending}>Assign to Batch</Button>
          </div>
        </form>
      </Modal>
    </div>
  );
}

export function TutorCourseBuilderPage() {
  const { courseId } = useParams();
  const { notify } = useToast();
  const qc = useQueryClient();

  const [previewMode, setPreviewMode] = useState(false);
  const [topicModalOpen, setTopicModalOpen] = useState(false);
  const [topicTitle, setTopicTitle] = useState('');
  const [topicDesc, setTopicDesc] = useState('');
  const [topicContent, setTopicContent] = useState('');

  const [subtopicModalTopicId, setSubtopicModalTopicId] = useState<string | null>(null);
  const [subTitle, setSubTitle] = useState('');
  const [subContent, setSubContent] = useState('');

  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['tutor-course-detail', courseId],
    queryFn: async () => (await api.get<CourseDetail>(`/tutor/courses/${courseId}/`)).data,
  });

  const addTopicMutation = useMutation({
    mutationFn: async () =>
      (await api.post(`/tutor/courses/${courseId}/topics/`, { title: topicTitle, description: topicDesc, learning_content: topicContent })).data,
    onSuccess: () => {
      notify('Topic added.', 'success');
      setTopicModalOpen(false);
      setTopicTitle('');
      setTopicDesc('');
      setTopicContent('');
      qc.invalidateQueries({ queryKey: ['tutor-course-detail', courseId] });
    },
    onError: (err) => notify(extractApiError(err), 'error'),
  });

  const deleteTopicMutation = useMutation({
    mutationFn: async (topicId: string) => (await api.delete(`/tutor/courses/${courseId}/topics/${topicId}/`)).data,
    onSuccess: () => {
      notify('Topic deleted.', 'success');
      qc.invalidateQueries({ queryKey: ['tutor-course-detail', courseId] });
    },
    onError: (err) => notify(extractApiError(err), 'error'),
  });

  const reorderTopicsMutation = useMutation({
    mutationFn: async (topicIds: string[]) => (await api.post(`/tutor/courses/${courseId}/reorder-topics/`, { topic_ids: topicIds })).data,
    onSuccess: () => qc.invalidateQueries({ queryKey: ['tutor-course-detail', courseId] }),
    onError: (err) => notify(extractApiError(err), 'error'),
  });

  const addSubtopicMutation = useMutation({
    mutationFn: async () =>
      (await api.post(`/tutor/courses/${courseId}/topics/${subtopicModalTopicId}/subtopics/`, { title: subTitle, content: subContent })).data,
    onSuccess: () => {
      notify('Subtopic added.', 'success');
      setSubtopicModalTopicId(null);
      setSubTitle('');
      setSubContent('');
      qc.invalidateQueries({ queryKey: ['tutor-course-detail', courseId] });
    },
    onError: (err) => notify(extractApiError(err), 'error'),
  });

  const moveTopic = (idx: number, dir: -1 | 1) => {
    if (!data) return;
    const ids = data.topics.map((t) => t.id);
    const swapIdx = idx + dir;
    if (swapIdx < 0 || swapIdx >= ids.length) return;
    [ids[idx], ids[swapIdx]] = [ids[swapIdx], ids[idx]];
    reorderTopicsMutation.mutate(ids);
  };

  if (isLoading) return <LoadingState message="Loading course curriculum..." />;
  if (isError) return <ErrorState message={extractApiError(error)} onRetry={refetch} />;
  if (!data) return null;

  return (
    <div className="space-y-6">
      <div>
        <Link to="/tutor/courses" className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-600 hover:text-slate-900 mb-3">
          <ArrowLeft className="h-3.5 w-3.5" /> Back to Courses
        </Link>
        <PageHeader
          title={data.title}
          description={data.description}
          actions={
            <>
              <Button size="sm" variant="outline" onClick={() => setPreviewMode((p) => !p)} icon={<Eye className="h-4 w-4" />}>
                {previewMode ? 'Builder View' : 'Student Preview'}
              </Button>
              {!data.is_locked && (
                <Button size="sm" onClick={() => setTopicModalOpen(true)} icon={<Plus className="h-4 w-4" />}>
                  Add Topic
                </Button>
              )}
            </>
          }
        />
      </div>

      {data.is_locked && (
        <div className="p-4 rounded-2xl bg-slate-900 text-white flex items-center gap-3 text-sm">
          <Lock className="h-5 w-5 shrink-0" />
          <div>
            <p className="font-semibold">Curriculum Locked</p>
            <p className="text-xs text-slate-300">
              This course has been assigned to {data.batch_assignments.length} batch(es) and cannot be edited. Use Duplicate on the courses page to create an editable version.
            </p>
          </div>
        </div>
      )}

      {data.topics.length === 0 ? (
        <EmptyState
          title="No topics added yet"
          description="Add topics and subtopics before assigning this course to a batch."
          action={!data.is_locked ? <Button onClick={() => setTopicModalOpen(true)}>Add First Topic</Button> : undefined}
        />
      ) : (
        <div className="space-y-4">
          {data.topics.map((t, idx) => (
            <Card key={t.id}>
              <CardHeader className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <CardTitle>
                    {idx + 1}. {t.title}
                  </CardTitle>
                  {t.description && <CardDescription>{t.description}</CardDescription>}
                </div>
                {!data.is_locked && !previewMode && (
                  <div className="flex items-center gap-1.5">
                    <Button size="sm" variant="ghost" disabled={idx === 0} onClick={() => moveTopic(idx, -1)} icon={<ArrowUp className="h-3.5 w-3.5" />} />
                    <Button size="sm" variant="ghost" disabled={idx === data.topics.length - 1} onClick={() => moveTopic(idx, 1)} icon={<ArrowDown className="h-3.5 w-3.5" />} />
                    <Button size="sm" variant="outline" onClick={() => setSubtopicModalTopicId(t.id)} icon={<Plus className="h-3.5 w-3.5" />}>
                      Subtopic
                    </Button>
                    <Button size="sm" variant="ghost" onClick={() => deleteTopicMutation.mutate(t.id)} icon={<Trash2 className="h-3.5 w-3.5 text-rose-600" />} />
                  </div>
                )}
              </CardHeader>
              <CardContent className="space-y-3">
                {t.learning_content && <p className="text-sm text-slate-700 whitespace-pre-wrap">{t.learning_content}</p>}
                {t.subtopics.length > 0 && (
                  <div className="space-y-2 pt-2 border-t border-slate-100">
                    {t.subtopics.map((sub, sIdx) => (
                      <div key={sub.id} className="p-3 rounded-xl bg-slate-50 border border-slate-200 text-xs">
                        <p className="font-semibold text-slate-900">
                          {idx + 1}.{sIdx + 1} {sub.title}
                        </p>
                        {sub.content && <p className="text-slate-600 mt-1 whitespace-pre-wrap">{sub.content}</p>}
                      </div>
                    ))}
                  </div>
                )}
              </CardContent>
            </Card>
          ))}
        </div>
      )}

      <Modal open={topicModalOpen} onClose={() => setTopicModalOpen(false)} title="Add Course Topic">
        <form
          onSubmit={(e) => {
            e.preventDefault();
            addTopicMutation.mutate();
          }}
          className="space-y-4"
        >
          <Input label="Topic Title" required value={topicTitle} onChange={(e) => setTopicTitle(e.target.value)} />
          <Input label="Summary Description" value={topicDesc} onChange={(e) => setTopicDesc(e.target.value)} />
          <Textarea label="Learning Content / Reference Notes" rows={4} value={topicContent} onChange={(e) => setTopicContent(e.target.value)} />
          <div className="flex justify-end gap-2">
            <Button variant="outline" type="button" onClick={() => setTopicModalOpen(false)}>Cancel</Button>
            <Button type="submit" loading={addTopicMutation.isPending}>Add Topic</Button>
          </div>
        </form>
      </Modal>

      <Modal open={Boolean(subtopicModalTopicId)} onClose={() => setSubtopicModalTopicId(null)} title="Add Subtopic">
        <form
          onSubmit={(e) => {
            e.preventDefault();
            addSubtopicMutation.mutate();
          }}
          className="space-y-4"
        >
          <Input label="Subtopic Title" required value={subTitle} onChange={(e) => setSubTitle(e.target.value)} />
          <Textarea label="Subtopic Content" rows={3} value={subContent} onChange={(e) => setSubContent(e.target.value)} />
          <div className="flex justify-end gap-2">
            <Button variant="outline" type="button" onClick={() => setSubtopicModalTopicId(null)}>Cancel</Button>
            <Button type="submit" loading={addSubtopicMutation.isPending}>Add Subtopic</Button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
