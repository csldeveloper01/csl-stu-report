import { describe, expect, it, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { ToastProvider } from '../context/ToastContext';
import { api } from '../api/client';
import { BatchesPage } from '../features/superuser/BatchesPage';
import { TutorProblemPoolPage } from '../features/tutor/TutorProblemPoolPage';
import { TutorAttendancePage } from '../features/tutor/TutorAttendancePage';
import { TutorAssessmentsPage } from '../features/tutor/TutorAssessmentsPage';

function renderWithProviders(ui: React.ReactElement) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <ToastProvider>
        <MemoryRouter>{ui}</MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>
  );
}

describe('Redesign Workflows UI', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('renders Superuser Batch Wizard and opens Preparation / Activation modal', async () => {
    const user = userEvent.setup();
    vi.spyOn(api, 'get').mockImplementation(async (url) => {
      if (url === '/organisations/colleges/') {
        return { data: { results: [{ id: 'col1', name: 'Alpha College', code: 'ALPHA' }] } };
      }
      if (url === '/organisations/departments/') {
        return { data: { results: [{ id: 'dep1', college: 'col1', college_code: 'ALPHA', name: 'CSE', code: 'CSE' }] } };
      }
      if (url === '/admin/tutors/') {
        return { data: { results: [{ id: 'tut1', full_name: 'Tutor One', email: 't1@csl.local' }] } };
      }
      if (url === '/organisations/batches/') {
        return {
          data: {
            count: 1,
            results: [
              {
                id: 'bat1',
                department: 'dep1',
                department_name: 'CSE',
                department_code: 'CSE',
                college_id: 'col1',
                college_name: 'Alpha College',
                name: '2026 Cohort A',
                code: 'ALPHA-CSE-2026A',
                timezone: 'Asia/Kolkata',
                lifecycle_status: 'INACTIVE',
                planned_start_date: '2026-06-08',
                actual_start_date: null,
                end_date: '2026-06-09',
                is_active: false,
                students_count: 10,
                tutors_count: 1,
                created_at: '2026-06-01T00:00:00Z',
                updated_at: '2026-06-01T00:00:00Z',
              },
            ],
          },
        };
      }
      if (url === '/organisations/batches/bat1/preparation/') {
        return {
          data: {
            batch: {
              id: 'bat1',
              name: '2026 Cohort A',
              code: 'ALPHA-CSE-2026A',
              lifecycle_status: 'INACTIVE',
              planned_start_date: '2026-06-08',
              actual_start_date: null,
              end_date: '2026-06-09',
            },
            assigned_tutors: [],
            requirements: {
              working_days: 2,
              daily_leetcode_target: 3,
              daily_hackerrank_target: 3,
              required_leetcode: 6,
              required_hackerrank: 6,
              total_required: 12,
              imported_leetcode: 4,
              imported_hackerrank: 6,
              total_imported: 10,
              is_ready: false,
              shortages: ['LeetCode shortage: 4/6 imported (need 2 more).'],
            },
            import_jobs: [],
          },
        };
      }
      return { data: { results: [] } };
    });

    renderWithProviders(<BatchesPage />);
    expect(await screen.findByText('2026 Cohort A')).toBeInTheDocument();
    expect(screen.getAllByText('Inactive (Prep)').length).toBeGreaterThanOrEqual(2);

    await user.click(screen.getByRole('button', { name: /prepare \/ activate/i }));
    expect(await screen.findByText(/Activation Blocked — Problem Pool Shortages/i)).toBeInTheDocument();
    expect(screen.getByText(/LeetCode shortage: 4\/6 imported/i)).toBeInTheDocument();
  });

  it('renders Tutor Problem Pool requirements and shortages', async () => {
    vi.spyOn(api, 'get').mockImplementation(async (url) => {
      if (url === '/tutor/batches/') {
        return {
          data: [
            {
              id: 'bat1',
              name: '2026 Cohort A',
              code: 'ALPHA-CSE-2026A',
              lifecycle_status: 'INACTIVE',
            },
          ],
        };
      }
      if (url === '/tutor/coding/batches/bat1/pool/') {
        return {
          data: {
            batch: {
              id: 'bat1',
              name: '2026 Cohort A',
              code: 'ALPHA-CSE-2026A',
              lifecycle_status: 'INACTIVE',
              planned_start_date: '2026-06-08',
              actual_start_date: null,
              end_date: '2026-06-09',
            },
            requirements: {
              working_days: 2,
              daily_leetcode_target: 3,
              daily_hackerrank_target: 3,
              required_leetcode: 6,
              required_hackerrank: 6,
              total_required: 12,
              imported_leetcode: 6,
              imported_hackerrank: 6,
              total_imported: 12,
              is_ready: true,
              shortages: [],
            },
            problems: [
              {
                id: 'p1',
                platform: 'LEETCODE',
                label: 'Problem 1',
                problem_url: 'https://leetcode.com/problems/two-sum/',
                is_validated: true,
                imported_at: '2026-06-01T00:00:00Z',
              },
            ],
            import_jobs: [],
          },
        };
      }
      return { data: [] };
    });

    renderWithProviders(<TutorProblemPoolPage />);
    expect(await screen.findByText(/All required LeetCode and HackerRank problems are imported/i)).toBeInTheDocument();
    expect(screen.getByText('https://leetcode.com/problems/two-sum/')).toBeInTheDocument();
  });

  it('renders Tutor Attendance tiles and requires confirmation before submitting', async () => {
    const user = userEvent.setup();
    const postSpy = vi.spyOn(api, 'post').mockResolvedValue({ data: { id: 'sess1', is_locked: true } });

    vi.spyOn(api, 'get').mockImplementation(async (url) => {
      if (url === '/tutor/batches/') {
        return { data: [{ id: 'bat1', name: '2026 Cohort A', code: 'ALPHA-CSE-2026A' }] };
      }
      if (url === '/tutor/attendance/batches/bat1/availability/') {
        return {
          data: {
            date: '2026-06-08',
            today_local: '2026-06-08',
            timezone: 'Asia/Kolkata',
            is_working_day: true,
            batch_name: '2026 Cohort A',
            batch_code: 'ALPHA-CSE-2026A',
            lifecycle_status: 'ACTIVE',
            planned_start_date: '2026-06-08',
            actual_start_date: '2026-06-08',
            end_date: '2026-06-09',
            morning: { session_type: 'MORNING', is_submitted: false, is_locked: false, can_submit: true },
            afternoon: {
              session_type: 'AFTERNOON',
              is_submitted: false,
              is_locked: false,
              can_submit: false,
              reason: 'Afternoon attendance opens at 12:00.',
            },
            students: [
              {
                student_id: 'stu1',
                full_name: 'Ananya Rao',
                registration_number: 'ALPHA26001',
                morning_present: null,
                afternoon_present: null,
              },
            ],
          },
        };
      }
      return { data: [] };
    });

    renderWithProviders(<TutorAttendancePage />);
    expect(await screen.findByText('Ananya Rao')).toBeInTheDocument();

    // Mark All Present then click Review & Submit
    await user.click(screen.getByRole('button', { name: /mark all present/i }));
    await user.click(screen.getByRole('button', { name: /review & submit/i }));
    expect(await screen.findByText(/Confirm & Lock MORNING Attendance/i)).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /confirm & lock session/i }));
    await waitFor(() => expect(postSpy).toHaveBeenCalled());
  });

  it('renders Tutor Assessments list and detail results', async () => {
    const user = userEvent.setup();
    vi.spyOn(api, 'get').mockImplementation(async (url) => {
      if (url === '/tutor/batches/') {
        return { data: [{ id: 'bat1', name: '2026 Cohort A', code: 'ALPHA-CSE-2026A' }] };
      }
      if (url === '/tutor/assessments/') {
        return {
          data: [
            {
              id: 'as1',
              batch: 'bat1',
              batch_name: '2026 Cohort A',
              title: 'Python Mid-Term',
              assessment_date: '2026-06-10',
              maximum_marks: '100',
              results_count: 1,
              created_at: '2026-06-10T00:00:00Z',
            },
          ],
        };
      }
      if (url === '/tutor/assessments/as1/') {
        return {
          data: {
            assessment: {
              id: 'as1',
              batch: 'bat1',
              title: 'Python Mid-Term',
              assessment_date: '2026-06-10',
              maximum_marks: '100',
              created_at: '2026-06-10T00:00:00Z',
            },
            results: [
              {
                id: 'res1',
                student_id: 'stu1',
                registration_number: 'ALPHA26001',
                student_name: 'Ananya Rao',
                marks_obtained: '92',
                percentage: 92,
                updated_at: '2026-06-10T00:00:00Z',
              },
            ],
            history: [],
          },
        };
      }
      return { data: [] };
    });

    renderWithProviders(<TutorAssessmentsPage />);
    expect(await screen.findByText('Python Mid-Term')).toBeInTheDocument();
    await user.click(screen.getByText('Python Mid-Term'));
    expect(await screen.findByText('Ananya Rao')).toBeInTheDocument();
    expect(screen.getByText('92%')).toBeInTheDocument();
  });

  it('hides Activate button on ACTIVE batches and computes duration end date in Wizard', async () => {
    const user = userEvent.setup();
    vi.spyOn(api, 'get').mockImplementation(async (url) => {
      if (url === '/organisations/colleges/') {
        return { data: { results: [{ id: 'col1', name: 'Alpha College', code: 'ALPHA' }] } };
      }
      if (url === '/organisations/departments/') {
        return { data: { results: [{ id: 'dep1', college: 'col1', college_code: 'ALPHA', name: 'CSE', code: 'CSE' }] } };
      }
      if (url === '/admin/tutors/') {
        return { data: { results: [{ id: 'tut1', full_name: 'Tutor One', email: 't1@csl.local' }] } };
      }
      if (url === '/organisations/batches/') {
        return {
          data: {
            count: 1,
            results: [
              {
                id: 'bat-active',
                department: 'dep1',
                department_name: 'CSE',
                department_code: 'CSE',
                college_id: 'col1',
                college_name: 'Alpha College',
                name: 'Active Cohort',
                code: 'ALPHA-CSE-ACT',
                timezone: 'Asia/Kolkata',
                lifecycle_status: 'ACTIVE',
                planned_start_date: '2026-01-10',
                actual_start_date: '2026-01-10',
                duration_days: 45,
                end_date: '2026-02-23',
                is_active: true,
                students_count: 10,
                tutors_count: 1,
                created_at: '2026-01-01T00:00:00Z',
                updated_at: '2026-01-10T00:00:00Z',
              },
            ],
          },
        };
      }
      return { data: { results: [] } };
    });

    renderWithProviders(<BatchesPage />);
    expect(await screen.findByText('Active Cohort')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /prepare \/ activate/i })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /timeline \/ pool/i })).toBeInTheDocument();

    // Open Wizard, fill Step 1, verify Step 2 calculates 2026-01-10 + 45 days = 2026-02-23
    await user.click(screen.getByRole('button', { name: /create batch \(wizard\)/i }));
    await user.selectOptions(screen.getByLabelText(/department/i), 'dep1');
    await user.type(screen.getByLabelText(/batch name/i), 'New Duration Cohort');
    await user.click(screen.getByRole('button', { name: /^next$/i }));

    await user.type(screen.getByLabelText(/planned opening \/ start date/i), '2026-01-10');
    expect(screen.getByText('2026-02-23')).toBeInTheDocument();
  });
});
