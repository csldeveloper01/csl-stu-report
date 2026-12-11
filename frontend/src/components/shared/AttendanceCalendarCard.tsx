import { useMemo, useState } from 'react';
import { CalendarDays, CheckCircle2, Clock, XCircle } from 'lucide-react';
import { Card, CardContent, CardHeader, CardTitle } from '../ui/Card';
import { StatusBadge } from '../ui/Badge';
import type { AttendanceCalendarDay, AttendanceSummary } from '../../types';

const DAY_STYLE: Record<AttendanceCalendarDay['day_status'], string> = {
  PRESENT: 'border-emerald-200 bg-emerald-50 text-emerald-900 hover:bg-emerald-100',
  PARTIAL: 'border-amber-200 bg-amber-50 text-amber-900 hover:bg-amber-100',
  ABSENT: 'border-rose-200 bg-rose-50 text-rose-900 hover:bg-rose-100',
  NOT_RECORDED: 'border-slate-200 bg-slate-50 text-slate-600 hover:bg-slate-100',
  NON_WORKING: 'border-slate-100 bg-white text-slate-400',
};

const SESSION_BADGE: Record<
  'PRESENT' | 'ABSENT' | 'NOT_RECORDED',
  { label: string; status: string }
> = {
  PRESENT: { label: 'Present', status: 'VERIFIED' },
  ABSENT: { label: 'Absent', status: 'REJECTED' },
  NOT_RECORDED: { label: 'Not Recorded', status: 'NOT_SUBMITTED' },
};

export function AttendanceCalendarCard({
  attendance,
  title = 'Attendance Overview',
}: {
  attendance?: AttendanceSummary | null;
  title?: string;
}) {
  const calendar = useMemo(() => attendance?.calendar ?? [], [attendance?.calendar]);
  const [selectedDay, setSelectedDay] = useState<AttendanceCalendarDay | null>(
    () => calendar.find((d) => d.day_status !== 'NON_WORKING') ?? calendar[0] ?? null
  );

  if (!attendance) {
    return (
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <CalendarDays className="h-4 w-4 text-[#114b9a]" />
            {title}
          </CardTitle>
        </CardHeader>
        <CardContent>
          <p className="text-sm text-slate-500">Attendance metrics are not available yet.</p>
        </CardContent>
      </Card>
    );
  }

  return (
    <Card>
      <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-3">
        <div>
          <CardTitle className="flex items-center gap-2">
            <CalendarDays className="h-4 w-4 text-[#114b9a]" />
            {title}
          </CardTitle>
          <p className="mt-1 text-xs text-slate-500">
            Recorded sessions only — unrecorded sessions are excluded from absence calculations.
          </p>
        </div>
        <div className="text-right">
          <p className="text-2xl font-bold text-slate-900">{attendance.attendance_percentage}%</p>
          <p className="text-xs text-slate-500">
            {attendance.attended_sessions} / {attendance.total_recorded_sessions} sessions attended
          </p>
        </div>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="grid gap-3 sm:grid-cols-4">
          <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
            <p className="text-xs text-slate-500">Morning Sessions (08:30)</p>
            <p className="mt-1 text-base font-semibold text-slate-900">
              {attendance.morning_attended} / {attendance.morning_recorded}
            </p>
          </div>
          <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
            <p className="text-xs text-slate-500">Afternoon Sessions (12:00)</p>
            <p className="mt-1 text-base font-semibold text-slate-900">
              {attendance.afternoon_attended} / {attendance.afternoon_recorded}
            </p>
          </div>
          <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
            <p className="text-xs text-slate-500">Absent Sessions</p>
            <p className="mt-1 text-base font-semibold text-rose-700">{attendance.absent_sessions}</p>
          </div>
          <div className="rounded-lg border border-amber-200 bg-amber-50/70 p-3">
            <p className="text-xs text-amber-800">Without Laptop (Present)</p>
            <p className="mt-1 text-base font-semibold text-amber-900">
              {attendance.without_laptop_sessions ?? 0}
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-3 text-xs text-slate-600">
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2.5 w-2.5 rounded-full bg-emerald-500" /> Full Present
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2.5 w-2.5 rounded-full bg-amber-500" /> Partial (1/2)
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2.5 w-2.5 rounded-full bg-rose-500" /> Absent
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2.5 w-2.5 rounded-full bg-slate-400" /> Not Recorded
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2.5 w-2.5 rounded-full border border-slate-300 bg-white" /> Non-Working
          </span>
        </div>

        {calendar.length > 0 ? (
          <>
            <div className="grid grid-cols-5 gap-1.5 sm:grid-cols-7 md:grid-cols-10">
              {calendar.slice(-30).map((day) => {
                const isSelected = selectedDay?.date === day.date;
                return (
                  <button
                    key={day.date}
                    type="button"
                    onClick={() => setSelectedDay(day)}
                    title={`${day.date}: ${day.day_status}`}
                    className={`rounded-md border px-2 py-1.5 text-center text-xs font-medium transition ${
                      DAY_STYLE[day.day_status]
                    } ${isSelected ? 'ring-2 ring-[#114b9a] ring-offset-1' : ''}`}
                  >
                    <div className="text-[11px]">{day.date.slice(5)}</div>
                  </button>
                );
              })}
            </div>

            {selectedDay && (
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2.5 text-xs">
                <div className="font-semibold text-slate-800">
                  Date: {selectedDay.date}{' '}
                  {!selectedDay.is_working_day && (
                    <span className="ml-1 font-normal text-slate-500">(Non-working day)</span>
                  )}
                </div>
                <div className="flex flex-wrap items-center gap-3">
                  <span className="inline-flex items-center gap-1.5">
                    {selectedDay.morning === 'PRESENT' ? (
                      <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" />
                    ) : selectedDay.morning === 'ABSENT' ? (
                      <XCircle className="h-3.5 w-3.5 text-rose-600" />
                    ) : (
                      <Clock className="h-3.5 w-3.5 text-slate-400" />
                    )}
                    Morning:
                    <StatusBadge
                      status={SESSION_BADGE[selectedDay.morning].status}
                      label={SESSION_BADGE[selectedDay.morning].label}
                    />
                    {selectedDay.morning === 'PRESENT' && (
                      <span className="text-[11px] text-slate-600">
                        ({selectedDay.morning_laptop === true
                          ? 'Brought Laptop'
                          : selectedDay.morning_laptop === false
                            ? 'No Laptop'
                            : 'Laptop: Not Recorded'})
                      </span>
                    )}
                  </span>
                  <span className="inline-flex items-center gap-1.5">
                    {selectedDay.afternoon === 'PRESENT' ? (
                      <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" />
                    ) : selectedDay.afternoon === 'ABSENT' ? (
                      <XCircle className="h-3.5 w-3.5 text-rose-600" />
                    ) : (
                      <Clock className="h-3.5 w-3.5 text-slate-400" />
                    )}
                    Afternoon:
                    <StatusBadge
                      status={SESSION_BADGE[selectedDay.afternoon].status}
                      label={SESSION_BADGE[selectedDay.afternoon].label}
                    />
                    {selectedDay.afternoon === 'PRESENT' && (
                      <span className="text-[11px] text-slate-600">
                        ({selectedDay.afternoon_laptop === true
                          ? 'Brought Laptop'
                          : selectedDay.afternoon_laptop === false
                            ? 'No Laptop'
                            : 'Laptop: Not Recorded'})
                      </span>
                    )}
                  </span>
                </div>
              </div>
            )}
          </>
        ) : (
          <p className="text-xs text-slate-500">No calendar days recorded in the current batch timeline yet.</p>
        )}
      </CardContent>
    </Card>
  );
}
