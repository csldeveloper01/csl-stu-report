import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { CalendarCog, CalendarPlus } from 'lucide-react';
import { api, extractApiError } from '../../api/client';
import { useToast } from '../../context/ToastContext';
import { Button } from '../../components/ui/Button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '../../components/ui/Card';
import { Input } from '../../components/ui/Input';
import { Modal } from '../../components/ui/Modal';
import { PageHeader } from '../../components/ui/PageHeader';
import { EmptyState, ErrorState, LoadingState } from '../../components/ui/States';
import { BatchLifecycleBadge, BatchTimelineBar } from '../../components/shared/BatchLifecycleBadge';

interface TutorBatch {
  id: string;
  name: string;
  code: string;
  timezone: string;
  is_active: boolean;
  department_name: string;
  college_name: string;
  students_count: number;
  co_tutors: Array<{ id: string; full_name: string; email: string }>;
  current_schedule: {
    effective_from: string | null;
    saturday_working: boolean;
    sunday_working: boolean;
  };
}

export function TutorBatchesPage() {
  const { notify } = useToast();
  const qc = useQueryClient();
  const [schedBatch, setSchedBatch] = useState<TutorBatch | null>(null);
  const [effectiveFrom, setEffectiveFrom] = useState(() => new Date().toISOString().slice(0, 10));
  const [satWorking, setSatWorking] = useState(false);
  const [sunWorking, setSunWorking] = useState(false);

  const [overrideBatch, setOverrideBatch] = useState<TutorBatch | null>(null);
  const [overrideDate, setOverrideDate] = useState(() => new Date().toISOString().slice(0, 10));
  const [overrideWorking, setOverrideWorking] = useState(false);
  const [overrideReason, setOverrideReason] = useState('');

  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['tutor-batches'],
    queryFn: async () => (await api.get<TutorBatch[]>('/tutor/batches/')).data,
  });

  const saveScheduleMutation = useMutation({
    mutationFn: async () => {
      if (!schedBatch) return;
      return (
        await api.post('/tutor/coding/schedules/', {
          batch: schedBatch.id,
          effective_from: effectiveFrom,
          saturday_working: satWorking,
          sunday_working: sunWorking,
        })
      ).data;
    },
    onSuccess: () => {
      notify('Weekend working-day schedule saved.', 'success');
      setSchedBatch(null);
      qc.invalidateQueries({ queryKey: ['tutor-batches'] });
    },
    onError: (err) => notify(extractApiError(err), 'error'),
  });

  const saveOverrideMutation = useMutation({
    mutationFn: async () => {
      if (!overrideBatch) return;
      return (
        await api.post('/tutor/coding/overrides/', {
          batch: overrideBatch.id,
          date: overrideDate,
          is_working: overrideWorking,
          reason: overrideReason,
        })
      ).data;
    },
    onSuccess: () => {
      notify('Date schedule override saved.', 'success');
      setOverrideBatch(null);
      setOverrideReason('');
      qc.invalidateQueries({ queryKey: ['tutor-batches'] });
    },
    onError: (err) => notify(extractApiError(err), 'error'),
  });

  if (isLoading) return <LoadingState message="Loading your assigned batches..." />;
  if (isError) return <ErrorState message={extractApiError(error)} onRetry={refetch} />;

  const batches = data || [];

  return (
    <div className="space-y-6">
      <PageHeader
        title="My Batches"
        description="View your assigned batches, co-tutors, and configure non-retroactive weekend & holiday coding schedules."
      />

      {batches.length === 0 ? (
        <EmptyState title="No assigned batches" description="You have not been assigned to any batches yet." />
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {batches.map((b) => (
            <Card key={b.id}>
              <CardHeader className="flex flex-row items-start justify-between gap-3">
                <div>
                  <CardTitle>{b.name}</CardTitle>
                  <CardDescription>
                    <span className="font-mono">{b.code}</span> · {b.department_name}, {b.college_name}
                  </CardDescription>
                </div>
                <BatchLifecycleBadge status={(b as TutorBatch & { lifecycle_status?: string }).lifecycle_status} />
              </CardHeader>
              <CardContent className="space-y-3 text-xs text-slate-600">
                <BatchTimelineBar
                  lifecycleStatus={(b as TutorBatch & { lifecycle_status?: string }).lifecycle_status}
                  plannedStart={(b as TutorBatch & { planned_start_date?: string | null }).planned_start_date}
                  actualStart={(b as TutorBatch & { actual_start_date?: string | null }).actual_start_date}
                  endDate={(b as TutorBatch & { end_date?: string | null }).end_date}
                />
                <div className="flex items-center justify-between">
                  <span>Active Students</span>
                  <strong className="text-slate-900 tabular-nums">{b.students_count}</strong>
                </div>
                <div className="flex items-center justify-between">
                  <span>Timezone</span>
                  <strong className="text-slate-900">{b.timezone}</strong>
                </div>
                <div className="flex items-center justify-between">
                  <span>Weekend Schedule</span>
                  <span className="text-slate-800">
                    Sat: <strong>{b.current_schedule.saturday_working ? 'Working' : 'Off'}</strong> · Sun:{' '}
                    <strong>{b.current_schedule.sunday_working ? 'Working' : 'Off'}</strong>
                  </span>
                </div>
                <div>
                  <p className="font-medium text-slate-700 mb-1">Co-Tutors ({b.co_tutors.length}):</p>
                  <div className="flex flex-wrap gap-1.5">
                    {b.co_tutors.map((t) => (
                      <span key={t.id} className="px-2 py-0.5 rounded-md bg-slate-100 text-slate-700">
                        {t.full_name}
                      </span>
                    ))}
                  </div>
                </div>
                <div className="pt-2 flex flex-wrap gap-2">
                  <Button
                    size="sm"
                    variant="outline"
                    icon={<CalendarCog className="h-3.5 w-3.5" />}
                    onClick={() => {
                      setSchedBatch(b);
                      setSatWorking(b.current_schedule.saturday_working);
                      setSunWorking(b.current_schedule.sunday_working);
                    }}
                  >
                    Configure Weekends
                  </Button>
                  <Button
                    size="sm"
                    variant="outline"
                    icon={<CalendarPlus className="h-3.5 w-3.5" />}
                    onClick={() => {
                      setOverrideBatch(b);
                      setOverrideWorking(false);
                      setOverrideReason('');
                    }}
                  >
                    Date Override
                  </Button>
                </div>
              </CardContent>
            </Card>
          ))}
        </div>
      )}

      <Modal
        open={Boolean(schedBatch)}
        onClose={() => setSchedBatch(null)}
        title={`Weekend Schedule — ${schedBatch?.name || ''}`}
        description="Schedule changes apply from the effective date forward and never alter historical records."
      >
        <form
          onSubmit={(e) => {
            e.preventDefault();
            saveScheduleMutation.mutate();
          }}
          className="space-y-4"
        >
          <Input
            label="Effective From Date"
            type="date"
            required
            value={effectiveFrom}
            onChange={(e) => setEffectiveFrom(e.target.value)}
          />
          <label className="flex items-center gap-2.5 text-sm text-slate-800 cursor-pointer">
            <input type="checkbox" checked={satWorking} onChange={(e) => setSatWorking(e.target.checked)} />
            <span>Saturday is a working coding day</span>
          </label>
          <label className="flex items-center gap-2.5 text-sm text-slate-800 cursor-pointer">
            <input type="checkbox" checked={sunWorking} onChange={(e) => setSunWorking(e.target.checked)} />
            <span>Sunday is a working coding day</span>
          </label>
          <div className="flex justify-end gap-2 pt-2">
            <Button variant="outline" type="button" onClick={() => setSchedBatch(null)}>Cancel</Button>
            <Button type="submit" loading={saveScheduleMutation.isPending}>Save Schedule</Button>
          </div>
        </form>
      </Modal>

      <Modal
        open={Boolean(overrideBatch)}
        onClose={() => setOverrideBatch(null)}
        title={`Holiday / Working-Day Override — ${overrideBatch?.name || ''}`}
        description="Override a specific current or upcoming date as a holiday or working day."
      >
        <form
          onSubmit={(e) => {
            e.preventDefault();
            saveOverrideMutation.mutate();
          }}
          className="space-y-4"
        >
          <Input label="Date" type="date" required value={overrideDate} onChange={(e) => setOverrideDate(e.target.value)} />
          <label className="flex items-center gap-2.5 text-sm text-slate-800 cursor-pointer">
            <input type="checkbox" checked={overrideWorking} onChange={(e) => setOverrideWorking(e.target.checked)} />
            <span>Mark this date as a working coding day (unchecked = non-working holiday)</span>
          </label>
          <Input label="Reason" placeholder="e.g. Institutional holiday" value={overrideReason} onChange={(e) => setOverrideReason(e.target.value)} />
          <div className="flex justify-end gap-2 pt-2">
            <Button variant="outline" type="button" onClick={() => setOverrideBatch(null)}>Cancel</Button>
            <Button type="submit" loading={saveOverrideMutation.isPending}>Save Override</Button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
