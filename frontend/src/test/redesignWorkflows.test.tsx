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
import { StudentImportPage } from '../features/superuser/StudentImportPage';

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

    // Open Wizard, fill Step 1 (College + multi-department checkbox), verify Step 2 calculates 2026-01-10 + 45 days = 2026-02-23
    await user.click(screen.getByRole('button', { name: /create batch \(wizard\)/i }));
    await user.selectOptions(screen.getByLabelText(/college \*/i), 'col1');
    await user.click(await screen.findByLabelText(/CSE/i));
    await user.type(screen.getByLabelText(/batch name/i), 'New Duration Cohort');
    await user.click(screen.getByRole('button', { name: /^next$/i }));

    // Step 2 now allows Next with duration only (opening date optional) and computes end date when entered
    const nextBtn = screen.getByRole('button', { name: /^next$/i });
    expect(nextBtn).not.toBeDisabled();
    await user.type(screen.getByLabelText(/planned opening date \(optional\)/i), '2026-01-10');
    expect(screen.getByText('2026-02-23')).toBeInTheDocument();
  });

  it('supports bulk row selection, filter-change reset, and bulk delete confirmation on BatchesPage', async () => {
    const user = userEvent.setup();
    vi.spyOn(api, 'get').mockImplementation(async (url) => {
      if (url === '/organisations/batches/') {
        return {
          data: {
            count: 2,
            results: [
              {
                id: 'b1',
                department: 'dep1',
                department_name: 'CSE',
                department_code: 'CSE',
                college_id: 'col1',
                college_name: 'Alpha College',
                name: 'Batch One',
                code: 'B1',
                timezone: 'Asia/Kolkata',
                lifecycle_status: 'INACTIVE',
                duration_days: 45,
                is_active: false,
                students_count: 0,
                tutors_count: 0,
                created_at: '2026-01-01T00:00:00Z',
                updated_at: '2026-01-01T00:00:00Z',
              },
              {
                id: 'b2',
                department: 'dep1',
                department_name: 'CSE',
                department_code: 'CSE',
                college_id: 'col1',
                college_name: 'Alpha College',
                name: 'Batch Two',
                code: 'B2',
                timezone: 'Asia/Kolkata',
                lifecycle_status: 'INACTIVE',
                duration_days: 30,
                is_active: false,
                students_count: 0,
                tutors_count: 0,
                created_at: '2026-01-01T00:00:00Z',
                updated_at: '2026-01-01T00:00:00Z',
              },
            ],
          },
        };
      }
      return { data: { results: [] } };
    });

    renderWithProviders(<BatchesPage />);
    expect(await screen.findByText('Batch One')).toBeInTheDocument();

    // Select all on page
    await user.click(screen.getByLabelText('Select all on page'));
    expect(screen.getByText(/2 records selected/i)).toBeInTheDocument();

    // Changing search filter clears stale selection automatically
    await user.type(screen.getByPlaceholderText(/search batch name/i), 'Batch');
    expect(screen.queryByText(/records selected/i)).not.toBeInTheDocument();

    // Select single row and open Bulk Delete confirmation
    await user.click(screen.getByLabelText('Select row b1'));
    expect(screen.getByText(/1 record selected/i)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /delete selected \(1\)/i }));
    expect(await screen.findByRole('button', { name: /permanently delete/i })).toBeInTheDocument();
  });

  it('shows DRAFT, INACTIVE (Preparing), and ACTIVE batches in Student Import while excluding COMPLETED/CANCELLED', async () => {
    const user = userEvent.setup();
    vi.spyOn(api, 'get').mockImplementation(async (url) => {
      if (url === '/organisations/colleges/') {
        return { data: { results: [{ id: 'col1', name: 'Alpha College', code: 'ALPHA', is_active: true }] } };
      }
      if (url === '/organisations/departments/') {
        return { data: { results: [{ id: 'dep1', college: 'col1', name: 'CSE', code: 'CSE', is_active: true }] } };
      }
      if (url === '/organisations/batches/') {
        return {
          data: {
            results: [
              { id: 'b-prep', name: 'Prep Batch', code: 'CSL-PREP', lifecycle_status: 'INACTIVE', is_active: false },
              { id: 'b-draft', name: 'Draft Batch', code: 'CSL-DRAFT', lifecycle_status: 'DRAFT', is_active: false },
              { id: 'b-act', name: 'Active Batch', code: 'CSL-ACT', lifecycle_status: 'ACTIVE', is_active: true },
              { id: 'b-done', name: 'Done Batch', code: 'CSL-DONE', lifecycle_status: 'COMPLETED', is_active: false },
              { id: 'b-canc', name: 'Cancelled Batch', code: 'CSL-CANC', lifecycle_status: 'CANCELLED', is_active: false },
            ],
          },
        };
      }
      if (url === '/admin/imports/') {
        return { data: { count: 0, results: [] } };
      }
      return { data: { results: [] } };
    });

    const postSpy = vi.spyOn(api, 'post').mockImplementation(async (url) => {
      if (url === '/admin/imports/parse/') {
        return {
          data: {
            job: {
              id: 'job1',
              original_filename: 'students.csv',
              file_type: 'CSV',
              detected_encoding: 'utf-8',
              detected_delimiter: ',',
              available_sheets: [],
              selected_sheet: '',
              headers: ['Full Name', 'Registration Number'],
              total_rows: 1,
            },
            suggested_mapping: {
              full_name: 'Full Name',
              registration_number: 'Registration Number',
              email: '',
              mobile_number: '',
            },
            sample_rows: [{ 'Full Name': 'Ananya Rao', 'Registration Number': 'ALPHA26001' }],
          },
        };
      }
      return {
        data: {
          job: { id: 'job1', status: 'VALIDATED', total_rows: 1, valid_rows: 1 },
          rows: [],
        },
      };
    });

    renderWithProviders(<StudentImportPage />);
    const input = document.querySelector('input[type="file"]') as HTMLInputElement;
    const csvFile = new File(['Full Name,Registration Number\nAnanya Rao,ALPHA26001\n'], 'students.csv', {
      type: 'text/csv',
    });
    await user.upload(input, csvFile);
    await user.click(screen.getByRole('button', { name: /upload & parse/i }));

    await user.selectOptions(await screen.findByLabelText(/target college/i), 'col1');
    await user.selectOptions(await screen.findByLabelText(/target department/i), 'dep1');

    expect(await screen.findByRole('option', { name: 'Prep Batch (CSL-PREP) — Preparing' })).toBeInTheDocument();
    expect(screen.getByRole('option', { name: 'Draft Batch (CSL-DRAFT) — Draft' })).toBeInTheDocument();
    expect(screen.getByRole('option', { name: 'Active Batch (CSL-ACT) — Active' })).toBeInTheDocument();
    expect(screen.queryByRole('option', { name: /Done Batch/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('option', { name: /Cancelled Batch/i })).not.toBeInTheDocument();

    await user.selectOptions(screen.getByLabelText(/select existing batch/i), 'b-prep');
    await user.click(screen.getByRole('button', { name: /validate & preview records/i }));
    await waitFor(() =>
      expect(postSpy).toHaveBeenCalledWith(
        '/admin/imports/job1/validate/',
        expect.objectContaining({ batch_id: 'b-prep' }),
        expect.anything()
      )
    );
  });

  it('requires typed confirmation with dependency preview in DeleteConfirmationModal', async () => {
    const user = userEvent.setup();
    const { DeleteConfirmationModal } = await import('../components/shared/DeleteConfirmationModal');
    const onSuccess = vi.fn();
    const onClose = vi.fn();

    const postSpy = vi.spyOn(api, 'post').mockImplementation(async (url) => {
      if (url === '/organisations/colleges/delete-preview/') {
        return {
          data: {
            entity_type: 'College',
            count: 1,
            targets: [{ id: 'col1', name: 'Alpha College' }],
            impact: { departments: 2, batches: 3, students: 45 },
          },
        };
      }
      return { data: { summary: { colleges: 1 } } };
    });

    renderWithProviders(
      <DeleteConfirmationModal
        open
        onClose={onClose}
        title="Delete College"
        entityLabel="College"
        ids={['col1']}
        previewEndpoint="/organisations/colleges/delete-preview/"
        confirmEndpoint="/organisations/colleges/bulk-delete/"
        requirePhrase
        onSuccess={onSuccess}
      />
    );

    expect((await screen.findAllByText('Alpha College')).length).toBeGreaterThan(0);
    expect(screen.getByText('45')).toBeInTheDocument();

    const confirmBtn = screen.getByRole('button', { name: /permanently delete/i });
    expect(confirmBtn).toBeDisabled();

    await user.type(screen.getByPlaceholderText('Alpha College'), 'Alpha College');
    expect(confirmBtn).toBeEnabled();

    await user.click(confirmBtn);
    await waitFor(() =>
      expect(postSpy).toHaveBeenCalledWith('/organisations/colleges/bulk-delete/', {
        ids: ['col1'],
        confirm: true,
        confirmation_text: 'Alpha College',
      })
    );
    expect(onSuccess).toHaveBeenCalled();
  });

  it('supports multi-department selection, select-all, chip removal, and batch creation in Wizard', async () => {
    const user = userEvent.setup();
    vi.spyOn(api, 'get').mockImplementation(async (url) => {
      if (url === '/organisations/colleges/') {
        return { data: { results: [{ id: 'col1', name: 'Alpha College', code: 'ALPHA' }] } };
      }
      if (url === '/organisations/departments/') {
        return {
          data: {
            results: [
              { id: 'dep1', college: 'col1', college_name: 'Alpha College', college_code: 'ALPHA', name: 'CSE', code: 'CSE' },
              { id: 'dep2', college: 'col1', college_name: 'Alpha College', college_code: 'ALPHA', name: 'IT', code: 'IT' },
              { id: 'dep3', college: 'col1', college_name: 'Alpha College', college_code: 'ALPHA', name: 'ECE', code: 'ECE' },
            ],
          },
        };
      }
      if (url === '/admin/tutors/') {
        return { data: { results: [] } };
      }
      return { data: { count: 0, results: [] } };
    });

    const postSpy = vi.spyOn(api, 'post').mockResolvedValue({ data: { batch: { id: 'b-new' } } });

    renderWithProviders(<BatchesPage />);
    await user.click(await screen.findByRole('button', { name: /create batch \(wizard\)/i }));
    await user.selectOptions(screen.getByLabelText(/college \*/i), 'col1');

    await user.click(await screen.findByRole('button', { name: /select all/i }));
    expect(screen.getByText(/Departments \* \(3 selected\)/i)).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /remove ECE/i }));
    expect(screen.getByText(/Departments \* \(2 selected\)/i)).toBeInTheDocument();

    await user.type(screen.getByLabelText(/batch name/i), 'Shared Placement Batch');
    await user.click(screen.getByRole('button', { name: /^next$/i }));
    await user.click(screen.getByRole('button', { name: /^next$/i }));
    await user.click(screen.getByRole('button', { name: /^next$/i }));
    await user.click(screen.getByRole('button', { name: /create inactive batch/i }));

    await waitFor(() =>
      expect(postSpy).toHaveBeenCalledWith(
        '/organisations/batches/wizard/',
        expect.objectContaining({
          college_id: 'col1',
          department_ids: ['dep1', 'dep2'],
          name: 'Shared Placement Batch',
        })
      )
    );
  });
});
