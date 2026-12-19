const STATUS_STYLES: Record<string, string> = {
  ACTIVE: 'bg-emerald-50 text-emerald-800 border-emerald-200',
  VERIFIED: 'bg-emerald-50 text-emerald-800 border-emerald-200',
  APPROVED: 'bg-emerald-50 text-emerald-800 border-emerald-200',
  COMPLETED: 'bg-emerald-50 text-emerald-800 border-emerald-200',
  CREATED: 'bg-emerald-50 text-emerald-800 border-emerald-200',
  VALID: 'bg-emerald-50 text-emerald-800 border-emerald-200',

  SENT: 'bg-emerald-50 text-emerald-800 border-emerald-200',
  SENT_TO_SMTP: 'bg-emerald-50 text-emerald-800 border-emerald-200',
  PENDING: 'bg-amber-50 text-amber-800 border-amber-200',
  QUEUED: 'bg-amber-50 text-amber-800 border-amber-200',
  PROCESSING: 'bg-sky-50 text-sky-800 border-sky-200',
  RETRY_SCHEDULED: 'bg-orange-50 text-orange-800 border-orange-200',
  PENDING_REGISTRATION: 'bg-amber-50 text-amber-800 border-amber-200',
  INVITATION_SENT: 'bg-sky-50 text-sky-800 border-sky-200',
  SUSPENDED: 'bg-rose-50 text-rose-800 border-rose-200',

  PENDING_REVIEW: 'bg-amber-50 text-amber-800 border-amber-200',
  PENDING_APPROVAL: 'bg-amber-50 text-amber-800 border-amber-200',
  PENDING_TUTOR_APPROVAL: 'bg-amber-50 text-amber-800 border-amber-200',
  AWAITING_THRESHOLD: 'bg-amber-50 text-amber-800 border-amber-200',
  ELIGIBLE_FOR_APPROVAL: 'bg-indigo-50 text-indigo-800 border-indigo-200',
  BATCH: 'bg-indigo-50 text-indigo-800 border-indigo-200',
  INDIVIDUAL: 'bg-slate-100 text-slate-700 border-slate-200',
  UNDER_REVIEW: 'bg-sky-50 text-sky-800 border-sky-200',
  SUBMITTED: 'bg-sky-50 text-sky-800 border-sky-200',
  RESUBMITTED: 'bg-sky-50 text-sky-800 border-sky-200',
  PARTIAL: 'bg-amber-50 text-amber-800 border-amber-200',
  IN_PROGRESS: 'bg-sky-50 text-sky-800 border-sky-200',

  CHANGES_REQUESTED: 'bg-orange-50 text-orange-800 border-orange-200',
  REJECTED: 'bg-rose-50 text-rose-800 border-rose-200',
  MISSED: 'bg-rose-50 text-rose-800 border-rose-200',
  PARTIAL_MISSED: 'bg-rose-50 text-rose-800 border-rose-200',
  FAILED: 'bg-rose-50 text-rose-800 border-rose-200',
  INVALID: 'bg-rose-50 text-rose-800 border-rose-200',
  INACTIVE: 'bg-slate-100 text-slate-600 border-slate-200',
  DECAYED: 'bg-slate-100 text-slate-700 border-slate-300',
  LOCKED: 'bg-slate-900 text-white border-slate-900',
  EDITABLE: 'bg-slate-50 text-slate-700 border-slate-200',
  DUPLICATE: 'bg-amber-50 text-amber-800 border-amber-200',
  SKIPPED: 'bg-slate-100 text-slate-600 border-slate-200',
  NOT_SUBMITTED: 'bg-slate-50 text-slate-600 border-slate-200',
  PENDING_VERIFICATION: 'bg-amber-50 text-amber-800 border-amber-200',
  EXPIRED_EVIDENCE: 'bg-slate-100 text-slate-600 border-slate-200',
  NOT_ASSIGNED: 'bg-slate-50 text-slate-500 border-slate-200',
  NOT_STARTED: 'bg-slate-50 text-slate-600 border-slate-200',
  NON_WORKING: 'bg-slate-100 text-slate-500 border-slate-200',
  ASSIGNED: 'bg-slate-100 text-slate-700 border-slate-200',
};

const STATUS_LABELS: Record<string, string> = {
  PENDING: 'Pending Verification',
  PENDING_REVIEW: 'Pending Verification',
  VERIFIED: 'Verified',
  REJECTED: 'Rejected',
  CHANGES_REQUESTED: 'Rejected',
  PENDING_APPROVAL: 'Pending Approval',
  PENDING_TUTOR_APPROVAL: 'Awaiting Course Approval',
  AWAITING_THRESHOLD: 'Awaiting Threshold',
  ELIGIBLE_FOR_APPROVAL: 'Eligible for Approval',
  BATCH: 'Entire Batch',
  INDIVIDUAL: 'Individual Student',
  COMPLETED: 'Completed',
  IN_PROGRESS: 'In Progress',
};

export function StatusBadge({ status, label }: { status: string; label?: string }) {
  const normalized = status.toUpperCase();
  const cls = STATUS_STYLES[normalized] || 'bg-slate-100 text-slate-700 border-slate-200';
  const display = label || STATUS_LABELS[normalized] || normalized.replace(/_/g, ' ');
  return (
    <span className={`inline-flex items-center px-2.5 py-0.5 rounded-full text-[11px] font-semibold border whitespace-nowrap ${cls}`}>
      {display}
    </span>
  );
}

export function AccountLifecycleBadge({
  onboardingStatus,
  isActive,
}: {
  onboardingStatus?: 'PENDING_REGISTRATION' | 'INVITATION_SENT' | 'ACTIVE' | 'SUSPENDED';
  isActive: boolean;
}) {
  const resolved = onboardingStatus || (isActive ? 'ACTIVE' : 'SUSPENDED');
  const labelMap: Record<string, string> = {
    PENDING_REGISTRATION: 'Pending Registration',
    INVITATION_SENT: 'Invitation Sent',
    ACTIVE: 'Active',
    SUSPENDED: 'Suspended',
  };
  return <StatusBadge status={resolved} label={labelMap[resolved] || resolved} />;
}

export function InvitationStatusBadge({
  stage,
  status,
  mustChangePassword,
  nextRetryAt,
  error,
}: {
  stage?: 'QUEUED' | 'PROCESSING' | 'SENT_TO_SMTP' | 'RETRY_SCHEDULED' | 'FAILED' | null;
  status?: 'PENDING' | 'PROCESSING' | 'SENT' | 'FAILED' | null;
  mustChangePassword: boolean;
  nextRetryAt?: string | null;
  error?: string | null;
}) {
  if (!mustChangePassword && !stage) {
    return null;
  }
  const effective =
    stage ||
    (status === 'PENDING'
      ? 'QUEUED'
      : status === 'PROCESSING'
        ? 'PROCESSING'
        : status === 'SENT'
          ? 'SENT_TO_SMTP'
          : status === 'FAILED'
            ? nextRetryAt
              ? 'RETRY_SCHEDULED'
              : 'FAILED'
            : null);
  if (!effective) {
    return <StatusBadge status="PENDING" label="Invitation Pending" />;
  }
  const labelMap: Record<string, string> = {
    QUEUED: 'Invitation Pending',
    PROCESSING: 'Processing',
    SENT_TO_SMTP: 'Sent to SMTP',
    RETRY_SCHEDULED: 'Retry Scheduled',
    FAILED: 'Invitation Failed',
  };
  const tooltip = [
    error || '',
    nextRetryAt && effective === 'RETRY_SCHEDULED' ? `Next retry: ${new Date(nextRetryAt).toLocaleString()}` : '',
  ]
    .filter(Boolean)
    .join(' · ');

  return (
    <span title={tooltip || undefined}>
      <StatusBadge status={effective} label={labelMap[effective] || effective} />
    </span>
  );
}
