const STATUS_STYLES: Record<string, string> = {
  ACTIVE: 'bg-emerald-50 text-emerald-800 border-emerald-200',
  VERIFIED: 'bg-emerald-50 text-emerald-800 border-emerald-200',
  APPROVED: 'bg-emerald-50 text-emerald-800 border-emerald-200',
  COMPLETED: 'bg-emerald-50 text-emerald-800 border-emerald-200',
  CREATED: 'bg-emerald-50 text-emerald-800 border-emerald-200',
  VALID: 'bg-emerald-50 text-emerald-800 border-emerald-200',

  SENT: 'bg-emerald-50 text-emerald-800 border-emerald-200',
  PENDING: 'bg-amber-50 text-amber-800 border-amber-200',
  PROCESSING: 'bg-sky-50 text-sky-800 border-sky-200',

  PENDING_REVIEW: 'bg-amber-50 text-amber-800 border-amber-200',
  PENDING_APPROVAL: 'bg-amber-50 text-amber-800 border-amber-200',
  UNDER_REVIEW: 'bg-sky-50 text-sky-800 border-sky-200',
  SUBMITTED: 'bg-sky-50 text-sky-800 border-sky-200',
  RESUBMITTED: 'bg-sky-50 text-sky-800 border-sky-200',
  PARTIAL: 'bg-amber-50 text-amber-800 border-amber-200',
  IN_PROGRESS: 'bg-sky-50 text-sky-800 border-sky-200',

  CHANGES_REQUESTED: 'bg-orange-50 text-orange-800 border-orange-200',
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
  NOT_STARTED: 'bg-slate-50 text-slate-600 border-slate-200',
  NON_WORKING: 'bg-slate-100 text-slate-500 border-slate-200',
  ASSIGNED: 'bg-slate-100 text-slate-700 border-slate-200',
};

export function StatusBadge({ status, label }: { status: string; label?: string }) {
  const normalized = status.toUpperCase();
  const cls = STATUS_STYLES[normalized] || 'bg-slate-100 text-slate-700 border-slate-200';
  const display = label || normalized.replace(/_/g, ' ');
  return (
    <span className={`inline-flex items-center px-2.5 py-0.5 rounded-full text-[11px] font-semibold border whitespace-nowrap ${cls}`}>
      {display}
    </span>
  );
}

export function InvitationStatusBadge({
  status,
  mustChangePassword,
  error,
}: {
  status?: 'PENDING' | 'PROCESSING' | 'SENT' | 'FAILED' | null;
  mustChangePassword: boolean;
  error?: string | null;
}) {
  if (!mustChangePassword) {
    return <StatusBadge status="ACTIVE" label="Password Set" />;
  }
  if (!status) {
    return <StatusBadge status="PENDING" label="Setup Pending" />;
  }
  const labelMap: Record<string, string> = {
    PENDING: 'Invite Pending',
    PROCESSING: 'Sending Invite',
    SENT: 'Invite Sent',
    FAILED: 'Invite Failed',
  };
  return (
    <span title={error || undefined}>
      <StatusBadge status={status} label={labelMap[status] || status} />
    </span>
  );
}
