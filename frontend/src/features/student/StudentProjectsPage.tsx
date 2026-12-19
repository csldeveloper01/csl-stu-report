import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ExternalLink, Send } from 'lucide-react';
import { api, extractApiError } from '../../api/client';
import { useToast } from '../../context/ToastContext';
import type { PaginatedResponse } from '../../types';
import { Button } from '../../components/ui/Button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '../../components/ui/Card';
import { DragDropFileUpload } from '../../components/ui/DragDropFileUpload';
import { Input, Textarea } from '../../components/ui/Input';
import { Modal } from '../../components/ui/Modal';
import { PageHeader } from '../../components/ui/PageHeader';
import { StatusBadge } from '../../components/ui/Badge';
import { EmptyState, ErrorState, LoadingState } from '../../components/ui/States';

interface ProjectSubmission {
  id: string;
  attempt_number: number;
  github_url: string;
  live_url: string;
  description: string;
  attachment: string | null;
  attachment_name: string | null;
  submitted_at: string;
  status: string;
  tutor_feedback: string;
  reviewed_by_name: string | null;
}

interface ProjectAssignment {
  id: string;
  project_title: string;
  project_description: string;
  project_instructions: string;
  reference_url: string;
  due_date: string | null;
  assigned_by_name: string;
  assigned_at: string;
  status: string;
  submissions: ProjectSubmission[];
}

export function StudentProjectsPage() {
  const { notify } = useToast();
  const qc = useQueryClient();
  const [activeAssignment, setActiveAssignment] = useState<ProjectAssignment | null>(null);
  const [githubUrl, setGithubUrl] = useState('');
  const [liveUrl, setLiveUrl] = useState('');
  const [description, setDescription] = useState('');
  const [file, setFile] = useState<File | null>(null);

  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['student-projects'],
    queryFn: async () => (await api.get<PaginatedResponse<ProjectAssignment>>('/student/projects/')).data,
  });

  const submitMutation = useMutation({
    mutationFn: async () => {
      if (!activeAssignment) return;
      const fd = new FormData();
      if (githubUrl) fd.append('github_url', githubUrl);
      if (liveUrl) fd.append('live_url', liveUrl);
      fd.append('description', description);
      if (file) fd.append('attachment', file);
      return (await api.post(`/student/projects/${activeAssignment.id}/submit/`, fd)).data;
    },
    onSuccess: () => {
      notify('Project submission recorded.', 'success');
      setActiveAssignment(null);
      setGithubUrl('');
      setLiveUrl('');
      setDescription('');
      setFile(null);
      qc.invalidateQueries({ queryKey: ['student-projects'] });
      qc.invalidateQueries({ queryKey: ['student-dashboard'] });
    },
    onError: (err) => notify(extractApiError(err), 'error'),
  });

  if (isLoading) return <LoadingState message="Loading assigned projects..." />;
  if (isError) return <ErrorState message={extractApiError(error)} onRetry={refetch} />;

  const items = data?.results || [];

  return (
    <div className="space-y-6">
      <PageHeader
        title="My Projects"
        description="Individual project assignments, submission attempts, and tutor feedback history."
      />

      {items.length === 0 ? (
        <EmptyState title="No projects assigned yet" description="Your batch tutors will assign individual projects here." />
      ) : (
        <div className="space-y-4">
          {items.map((p) => {
            const canSubmit = p.status === 'ASSIGNED' || p.status === 'CHANGES_REQUESTED';
            return (
              <Card key={p.id}>
                <CardHeader className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <CardTitle>{p.project_title}</CardTitle>
                    <CardDescription>
                      Assigned by {p.assigned_by_name}
                      {p.due_date ? ` · Due ${new Date(p.due_date).toLocaleDateString()}` : ''}
                    </CardDescription>
                  </div>
                  <div className="flex items-center gap-2">
                    <StatusBadge status={p.status} />
                    {canSubmit && (
                      <Button size="sm" onClick={() => setActiveAssignment(p)} icon={<Send className="h-3.5 w-3.5" />}>
                        {p.status === 'CHANGES_REQUESTED' ? 'Resubmit Work' : 'Submit Work'}
                      </Button>
                    )}
                  </div>
                </CardHeader>
                <CardContent className="space-y-4">
                  <div className="text-sm text-slate-700 space-y-2">
                    <p>{p.project_description}</p>
                    <div className="p-3 rounded-xl bg-slate-50 border border-slate-200 text-xs text-slate-700 whitespace-pre-wrap">
                      <strong className="block text-slate-900 mb-1">Instructions:</strong>
                      {p.project_instructions}
                    </div>
                    {p.reference_url && (
                      <a href={p.reference_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-xs text-[#114b9a] hover:underline">
                        Reference Material <ExternalLink className="h-3 w-3" />
                      </a>
                    )}
                  </div>

                  {p.submissions.length > 0 && (
                    <div className="space-y-2 pt-2 border-t border-slate-100">
                      <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                        Submission Attempts ({p.submissions.length})
                      </h4>
                      <div className="space-y-2">
                        {p.submissions.map((sub) => (
                          <div key={sub.id} className="p-3 rounded-xl border border-slate-200 text-xs space-y-1.5">
                            <div className="flex items-center justify-between">
                              <span className="font-semibold text-slate-900">Attempt #{sub.attempt_number}</span>
                              <StatusBadge status={sub.status} />
                            </div>
                            <p className="text-slate-700">{sub.description}</p>
                            <div className="flex flex-wrap gap-3 text-[#114b9a]">
                              {sub.github_url && (
                                <a href={sub.github_url} target="_blank" rel="noreferrer" className="hover:underline">
                                  GitHub Repo
                                </a>
                              )}
                              {sub.live_url && (
                                <a href={sub.live_url} target="_blank" rel="noreferrer" className="hover:underline">
                                  Project Link
                                </a>
                              )}
                              {sub.attachment_name && <span className="text-slate-600">Attachment: {sub.attachment_name}</span>}
                            </div>
                            {sub.tutor_feedback && (
                              <div className="p-2 rounded-lg bg-slate-50 border border-slate-200 text-slate-700">
                                <strong>Tutor Feedback ({sub.reviewed_by_name}):</strong> {sub.tutor_feedback}
                              </div>
                            )}
                          </div>
                        ))}
                      </div>
                    </div>
                  )}
                </CardContent>
              </Card>
            );
          })}
        </div>
      )}

      <Modal
        open={Boolean(activeAssignment)}
        onClose={() => setActiveAssignment(null)}
        title={`Submit Project — ${activeAssignment?.project_title || ''}`}
      >
        <form
          onSubmit={(e) => {
            e.preventDefault();
            submitMutation.mutate();
          }}
          className="space-y-4"
        >
          <Input
            label="GitHub Repository URL"
            type="url"
            placeholder="https://github.com/username/repo"
            value={githubUrl}
            onChange={(e) => setGithubUrl(e.target.value)}
          />
          <Input
            label="Project / Demo URL (optional)"
            type="url"
            placeholder="https://..."
            value={liveUrl}
            onChange={(e) => setLiveUrl(e.target.value)}
          />
          <Textarea
            label="Submission Summary"
            required
            rows={3}
            placeholder="Describe what you built or updated..."
            value={description}
            onChange={(e) => setDescription(e.target.value)}
          />
          <DragDropFileUpload
            label="Attachment (optional)"
            hint="PDF, ZIP, PNG, JPG, MD, TXT · max 10 MB"
            accept=".pdf,.zip,.png,.jpg,.jpeg,.md,.txt"
            allowedExtensions={['pdf', 'zip', 'png', 'jpg', 'jpeg', 'md', 'txt']}
            maxSizeMb={10}
            files={file ? [file] : []}
            onFilesChange={(next) => setFile(next[0] || null)}
            status={submitMutation.isPending ? 'uploading' : 'idle'}
          />
          <div className="flex justify-end gap-2">
            <Button variant="outline" type="button" onClick={() => setActiveAssignment(null)}>Cancel</Button>
            <Button type="submit" loading={submitMutation.isPending}>Submit Project</Button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
