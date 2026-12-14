import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { ChevronLeft, ChevronRight } from 'lucide-react';
import { api, extractApiError } from '../../api/client';
import { Button } from '../../components/ui/Button';
import { Card, CardContent, CardHeader, CardTitle } from '../../components/ui/Card';
import { PageHeader } from '../../components/ui/PageHeader';
import { StatusBadge } from '../../components/ui/Badge';
import { ErrorState, LoadingState } from '../../components/ui/States';
import type { CodingDayDetail } from './StudentDailyCodingPage';

interface CalendarDay {
  date: string;
  is_working_day: boolean;
  is_today: boolean;
  is_future: boolean;
  summary_status: string;
  required: number;
  submitted: number;
  verified: number;
  active_verified: number;
  decayed: number;
  pending: number;
  changes_requested: number;
  missed: number;
}

interface CalendarResponse {
  year: number;
  month: number;
  timezone: string;
  today_local: string;
  days: CalendarDay[];
}

const DAY_CARD_STYLE: Record<string, string> = {
  COMPLETED: 'bg-emerald-50 border-emerald-300 text-emerald-950',
  IN_PROGRESS: 'bg-sky-50 border-sky-200 text-sky-950',
  CHANGES_REQUESTED: 'bg-orange-50 border-orange-300 text-orange-950',
  MISSED: 'bg-rose-50 border-rose-300 text-rose-950',
  PARTIAL_MISSED: 'bg-rose-50/70 border-rose-200 text-rose-900',
  OPEN: 'bg-white border-slate-300 text-slate-900',
  NON_WORKING: 'bg-slate-100 border-slate-200 text-slate-500',
  NOT_ASSIGNED: 'bg-slate-50 border-slate-200 text-slate-500',
  FUTURE: 'bg-white border-slate-200 text-slate-400',
  NON_APPLICABLE: 'bg-slate-50 border-slate-100 text-slate-400',
};

export function StudentCalendarPage() {
  const [year, setYear] = useState(() => new Date().getFullYear());
  const [month, setMonth] = useState(() => new Date().getMonth() + 1);
  const [selectedDay, setSelectedDay] = useState<string | null>(null);

  const calQuery = useQuery({
    queryKey: ['student-calendar', year, month],
    queryFn: async () => (await api.get<CalendarResponse>('/student/coding/calendar/', { params: { year, month } })).data,
  });

  const dayDetailQuery = useQuery({
    queryKey: ['student-coding-day', selectedDay],
    enabled: Boolean(selectedDay),
    queryFn: async () => (await api.get<CodingDayDetail>('/student/coding/today/', { params: { date: selectedDay } })).data,
  });

  const prevMonth = () => {
    if (month === 1) {
      setYear((y) => y - 1);
      setMonth(12);
    } else {
      setMonth((m) => m - 1);
    }
  };

  const nextMonth = () => {
    if (month === 12) {
      setYear((y) => y + 1);
      setMonth(1);
    } else {
      setMonth((m) => m + 1);
    }
  };

  const monthLabel = new Date(year, month - 1, 1).toLocaleString('en-US', { month: 'long', year: 'numeric' });
  const firstWeekday = (new Date(year, month - 1, 1).getDay() + 6) % 7; // Mon=0..Sun=6

  return (
    <div className="space-y-6">
      <PageHeader
        title="Academic Coding Calendar"
        description="Derived from actual daily submission records and batch working-day schedules."
        actions={
          <div className="flex items-center gap-2">
            <Button size="sm" variant="outline" onClick={prevMonth} icon={<ChevronLeft className="h-4 w-4" />}>
              Prev
            </Button>
            <span className="text-sm font-semibold text-slate-900 min-w-36 text-center">{monthLabel}</span>
            <Button size="sm" variant="outline" onClick={nextMonth}>
              Next
              <ChevronRight className="h-4 w-4" />
            </Button>
          </div>
        }
      />

      {calQuery.isLoading ? (
        <LoadingState message="Loading calendar..." />
      ) : calQuery.isError ? (
        <ErrorState message={extractApiError(calQuery.error)} onRetry={calQuery.refetch} />
      ) : calQuery.data ? (
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
          <Card className="lg:col-span-2">
            <CardHeader className="flex flex-wrap items-center justify-between gap-2">
              <CardTitle>{monthLabel}</CardTitle>
              <div className="flex flex-wrap gap-2 text-[11px]">
                <span className="px-2 py-0.5 rounded bg-emerald-50 border border-emerald-200 text-emerald-800">Completed</span>
                <span className="px-2 py-0.5 rounded bg-sky-50 border border-sky-200 text-sky-800">In Progress</span>
                <span className="px-2 py-0.5 rounded bg-orange-50 border border-orange-200 text-orange-800">Changes Req.</span>
                <span className="px-2 py-0.5 rounded bg-rose-50 border border-rose-200 text-rose-800">Missed</span>
                <span className="px-2 py-0.5 rounded bg-slate-100 border border-slate-200 text-slate-600">Non-Working</span>
              </div>
            </CardHeader>
            <CardContent>
              <div className="grid grid-cols-7 gap-2 text-center text-xs font-semibold text-slate-500 mb-2">
                {['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'].map((d) => (
                  <div key={d}>{d}</div>
                ))}
              </div>
              <div className="grid grid-cols-7 gap-2">
                {Array.from({ length: firstWeekday }).map((_, idx) => (
                  <div key={`empty-${idx}`} />
                ))}
                {calQuery.data.days.map((d) => {
                  const dayNum = Number(d.date.split('-')[2]);
                  const isSelected = selectedDay === d.date;
                  return (
                    <button
                      key={d.date}
                      type="button"
                      onClick={() => setSelectedDay(d.date)}
                      className={`p-2 rounded-xl border text-left transition cursor-pointer min-h-20 flex flex-col justify-between ${
                        DAY_CARD_STYLE[d.summary_status] || 'bg-white border-slate-200'
                      } ${isSelected ? 'ring-2 ring-slate-900' : ''}`}
                    >
                      <div className="flex items-center justify-between">
                        <span className="text-xs font-bold tabular-nums">{dayNum}</span>
                        {d.is_today && <span className="h-1.5 w-1.5 rounded-full bg-slate-900" />}
                      </div>
                      {d.is_working_day && !d.is_future && d.summary_status !== 'NON_APPLICABLE' ? (
                        <div className="text-[10px] leading-tight tabular-nums">
                          <div>{d.verified}/{d.required} ver</div>
                          {d.pending > 0 && <div>{d.pending} pend</div>}
                          {d.missed > 0 && <div className="font-semibold">{d.missed} miss</div>}
                        </div>
                      ) : (
                        <span className="text-[10px] opacity-75">
                          {!d.is_working_day ? 'Off' : d.is_future ? 'Upcoming' : '—'}
                        </span>
                      )}
                    </button>
                  );
                })}
              </div>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>{selectedDay ? `Day Detail — ${selectedDay}` : 'Select a Day'}</CardTitle>
            </CardHeader>
            <CardContent>
              {!selectedDay ? (
                <p className="text-sm text-slate-500">Click any date on the calendar to inspect its 6 coding slots and verification status.</p>
              ) : dayDetailQuery.isLoading ? (
                <LoadingState message="Loading day details..." />
              ) : dayDetailQuery.data ? (
                <div className="space-y-3">
                  <div className="flex items-center justify-between text-xs">
                    <span className="text-slate-500">Day Type</span>
                    <StatusBadge status={dayDetailQuery.data.is_working_day ? 'ACTIVE' : 'NON_WORKING'} label={dayDetailQuery.data.is_working_day ? 'Working Day' : 'Non-Working'} />
                  </div>
                  <div className="divide-y divide-slate-100 border border-slate-200 rounded-xl">
                    {dayDetailQuery.data.slots.map((s) => (
                      <div key={`${s.platform}-${s.slot_number}`} className="p-3 flex items-center justify-between gap-2 text-xs">
                        <div>
                          <p className="font-semibold text-slate-900">
                            {s.platform === 'LEETCODE' ? 'LeetCode' : 'HackerRank'} #{s.slot_number}
                          </p>
                          {s.tutor_feedback && <p className="text-slate-500 mt-0.5">{s.tutor_feedback}</p>}
                        </div>
                        <StatusBadge status={s.effective_status} />
                      </div>
                    ))}
                  </div>
                </div>
              ) : null}
            </CardContent>
          </Card>
        </div>
      ) : null}
    </div>
  );
}
