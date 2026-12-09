import { useEffect, useMemo, useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { AlertTriangle, Trash2 } from 'lucide-react';
import { api, extractApiError } from '../../api/client';
import { Button } from '../ui/Button';
import { Input } from '../ui/Input';
import { Modal } from '../ui/Modal';

export interface DeletePreviewResponse {
  entity_type: string;
  selected_count?: number;
  count?: number;
  entities?: Array<{ id: string; name: string }>;
  targets?: Array<{ id: string; name: string }>;
  dependencies?: Record<string, number>;
  impact?: Record<string, number>;
  notes?: string[];
}

interface DeleteConfirmationModalProps {
  open: boolean;
  onClose: () => void;
  title: string;
  entityLabel: string;
  ids: string[];
  previewEndpoint: string;
  confirmEndpoint: string;
  requirePhrase?: boolean;
  onSuccess: (data: unknown) => void;
}

const IMPACT_LABELS: Record<string, string> = {
  colleges: 'Colleges',
  departments: 'Departments',
  batches: 'Batches',
  students: 'Students',
  tutors: 'Tutors',
  tutor_assignments: 'Tutor Assignments',
  coding_submissions: 'Coding Submissions',
  problem_assignments: 'Problem Assignments',
  batch_problems: 'Batch Problems',
  attendance_sessions: 'Attendance Sessions',
  attendance_records: 'Attendance Records',
  assessments: 'Assessments',
  assessment_results: 'Assessment Results',
  course_assignments: 'Course Assignments',
  project_assignments: 'Project Assignments',
  import_jobs: 'Import Jobs',
  notifications: 'Notifications',
};

export function DeleteConfirmationModal({
  open,
  onClose,
  title,
  entityLabel,
  ids,
  previewEndpoint,
  confirmEndpoint,
  requirePhrase = false,
  onSuccess,
}: DeleteConfirmationModalProps) {
  const [confirmationText, setConfirmationText] = useState('');
  const [submitError, setSubmitError] = useState<string | null>(null);

  useEffect(() => {
    if (open) {
      setConfirmationText('');
      setSubmitError(null);
    }
  }, [open, ids]);

  const previewQuery = useQuery({
    queryKey: ['delete-preview', previewEndpoint, ids],
    queryFn: async () => {
      const res = await api.post<DeletePreviewResponse>(previewEndpoint, { ids });
      return res.data;
    },
    enabled: open && ids.length > 0,
  });

  const previewTargets = previewQuery.data?.entities ?? previewQuery.data?.targets ?? [];
  const previewCount = previewQuery.data?.selected_count ?? previewQuery.data?.count ?? previewTargets.length;
  const previewImpact = previewQuery.data?.dependencies ?? previewQuery.data?.impact ?? {};

  const needsPhrase = requirePhrase || ids.length > 1;
  const singleTargetName = previewTargets.length === 1 ? previewTargets[0].name : null;

  const isPhraseValid = useMemo(() => {
    if (!needsPhrase) return true;
    const trimmed = confirmationText.trim().toLowerCase();
    if (!trimmed) return false;
    if (trimmed === 'delete') return true;
    if (singleTargetName && trimmed === singleTargetName.trim().toLowerCase()) return true;
    return false;
  }, [needsPhrase, confirmationText, singleTargetName]);

  const deleteMutation = useMutation({
    mutationFn: async () => {
      const res = await api.post(confirmEndpoint, {
        ids,
        confirm: true,
        confirmation_text: confirmationText.trim(),
      });
      return res.data;
    },
    onSuccess: (data) => {
      onSuccess(data);
      onClose();
    },
    onError: (err) => {
      setSubmitError(extractApiError(err, `Failed to delete ${entityLabel.toLowerCase()}.`));
    },
  });

  const impactEntries = Object.entries(previewImpact).filter(([, count]) => count > 0);

  return (
    <Modal open={open} onClose={onClose} title={title}>
      <div className="space-y-4">
        <div className="flex items-start gap-3 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-900">
          <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-red-600" />
          <div>
            <p className="font-semibold">Permanent, irreversible deletion</p>
            <p className="mt-0.5 text-red-800">
              This will permanently delete the selected {entityLabel.toLowerCase()}
              {ids.length > 1 ? 's' : ''} and all exclusively dependent academic records listed below. Security audit logs will be preserved.
            </p>
          </div>
        </div>

        {previewQuery.isLoading ? (
          <p className="text-sm text-slate-600">Calculating dependent records...</p>
        ) : previewQuery.isError ? (
          <div className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700">
            {extractApiError(previewQuery.error, 'Could not load deletion impact preview.')}
          </div>
        ) : previewQuery.data ? (
          <div className="space-y-3">
            <div>
              <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                Selected {entityLabel}
                {previewTargets.length > 1 ? 's' : ''} ({previewCount})
              </p>
              <div className="mt-1.5 flex max-h-28 flex-wrap gap-1.5 overflow-y-auto rounded-lg border border-slate-200 bg-slate-50 p-2">
                {previewTargets.map((t) => (
                  <span
                    key={t.id}
                    className="inline-flex items-center rounded-md bg-white px-2 py-0.5 text-xs font-medium text-slate-800 ring-1 ring-slate-200"
                  >
                    {t.name}
                  </span>
                ))}
              </div>
            </div>

            {impactEntries.length > 0 && (
              <div>
                <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                  Dependent Records to be Deleted
                </p>
                <div className="mt-1.5 grid grid-cols-2 gap-2 rounded-lg border border-slate-200 bg-slate-50 p-2.5 text-xs">
                  {impactEntries.map(([key, count]) => (
                    <div key={key} className="flex items-center justify-between rounded bg-white px-2.5 py-1.5 ring-1 ring-slate-200">
                      <span className="text-slate-600">{IMPACT_LABELS[key] ?? key}</span>
                      <span className="font-semibold text-red-700">{count}</span>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {previewQuery.data.notes && previewQuery.data.notes.length > 0 && (
              <ul className="list-disc space-y-1 pl-4 text-xs text-slate-600">
                {previewQuery.data.notes.map((note, idx) => (
                  <li key={idx}>{note}</li>
                ))}
              </ul>
            )}
          </div>
        ) : null}

        {needsPhrase && (
          <div>
            <label className="mb-1 block text-xs font-medium text-slate-700">
              {singleTargetName ? (
                <>
                  Type <span className="font-semibold text-slate-900">{singleTargetName}</span> or{' '}
                  <span className="font-semibold text-slate-900">DELETE</span> to confirm
                </>
              ) : (
                <>
                  Type <span className="font-semibold text-slate-900">DELETE</span> to confirm
                </>
              )}
            </label>
            <Input
              value={confirmationText}
              onChange={(e) => setConfirmationText(e.target.value)}
              placeholder={singleTargetName ?? 'DELETE'}
              autoFocus
            />
          </div>
        )}

        {submitError && (
          <div className="rounded-lg border border-red-200 bg-red-50 p-2.5 text-sm text-red-700">
            {submitError}
          </div>
        )}

        <div className="flex justify-end gap-2 pt-2">
          <Button type="button" variant="outline" onClick={onClose} disabled={deleteMutation.isPending}>
            Cancel
          </Button>
          <Button
            type="button"
            variant="danger"
            disabled={
              previewQuery.isLoading ||
              previewQuery.isError ||
              deleteMutation.isPending ||
              !isPhraseValid ||
              ids.length === 0
            }
            onClick={() => deleteMutation.mutate()}
          >
            <Trash2 className="mr-1.5 h-4 w-4" />
            {deleteMutation.isPending ? 'Deleting...' : 'Permanently Delete'}
          </Button>
        </div>
      </div>
    </Modal>
  );
}
