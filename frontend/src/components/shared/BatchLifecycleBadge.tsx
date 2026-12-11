import { StatusBadge } from '../ui/Badge';
import type { BatchLifecycleStatus } from '../../types';

const STATUS_LABEL_MAP: Record<BatchLifecycleStatus, string> = {
  DRAFT: 'Draft',
  INACTIVE: 'Inactive (Prep)',
  ACTIVE: 'Active',
  COMPLETED: 'Completed',
  CANCELLED: 'Cancelled',
};

export function BatchLifecycleBadge({ status }: { status?: BatchLifecycleStatus | string | null }) {
  const key = (status || 'INACTIVE') as BatchLifecycleStatus;
  const label = STATUS_LABEL_MAP[key] || String(status || 'Unknown');
  const badgeKey = key === 'CANCELLED' ? 'FAILED' : key;
  return <StatusBadge status={badgeKey} label={label} />;
}

export function BatchTimelineBar({
  plannedStart,
  actualStart,
  endDate,
  lifecycleStatus,
  timelineMode,
  completedAt,
}: {
  plannedStart?: string | null;
  actualStart?: string | null;
  endDate?: string | null;
  lifecycleStatus?: BatchLifecycleStatus | string | null;
  timelineMode?: 'TIMELINE_BASED' | 'MANUAL_CLOSING' | string | null;
  completedAt?: string | null;
}) {
  const isManual = timelineMode === 'MANUAL_CLOSING';
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-slate-600">
      <BatchLifecycleBadge status={lifecycleStatus} />
      {timelineMode && (
        <span>
          Mode:{' '}
          <strong className="text-slate-900">
            {isManual ? 'Manual Closing' : 'Timeline-Based'}
          </strong>
        </span>
      )}
      {!isManual && (
        <span>
          Planned Start: <strong className="text-slate-900">{plannedStart || 'Not set'}</strong>
        </span>
      )}
      <span>
        Activation Date: <strong className="text-slate-900">{actualStart || 'Pending activation'}</strong>
      </span>
      {isManual ? (
        <span>
          Closing:{' '}
          <strong className="text-slate-900">
            {completedAt ? `Closed on ${completedAt.slice(0, 10)}` : 'Manual (no fixed date)'}
          </strong>
        </span>
      ) : (
        <span>
          Completion Date: <strong className="text-slate-900">{endDate || 'Not set'}</strong>
        </span>
      )}
    </div>
  );
}
