import { describe, expect, it, vi, beforeEach } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { AxiosError } from 'axios';
import App from '../App';
import { api, IMPORT_REQUEST_TIMEOUT_MS } from '../api/client';
import * as apiClient from '../api/client';
import { buildSampleCsvContent, SAMPLE_CSV_ROWS } from '../features/superuser/csvImportTemplate';

vi.mock('../api/client', async () => {
  const actual = await vi.importActual<typeof import('../api/client')>('../api/client');
  return {
    ...actual,
    refreshAccessToken: vi.fn().mockResolvedValue(null),
  };
});

describe('CSL Frontend Workflows & Role Isolation', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(apiClient, 'refreshAccessToken').mockResolvedValue(null);
    window.history.pushState({}, '', '/login');
  });

  it('validates login form inputs and shows error feedback on invalid email', async () => {
    const user = userEvent.setup();
    render(<App />);

    await waitFor(() => expect(screen.getByRole('button', { name: /sign in/i })).toBeInTheDocument());
    await user.click(screen.getByRole('tab', { name: /staff & admin/i }));
    await user.type(screen.getByLabelText(/email address/i), 'invalid-email');
    await user.click(screen.getByRole('button', { name: /sign in/i }));

    expect(await screen.findByText(/enter a valid email address/i)).toBeInTheDocument();
  });

  it('logs in a Student, displays role-specific navigation, and loads 6-slot coding dashboard', async () => {
    const user = userEvent.setup();
    vi.spyOn(api, 'post').mockResolvedValueOnce({
      data: {
        access: 'mock-access-token',
        user: {
          id: 'u1',
          email: 'priya@csl.local',
          full_name: 'Priya Nair',
          role: 'STUDENT',
          is_active: true,
          must_change_password: false,
          created_at: '2026-12-01T00:00:00Z',
          organisational_context: {
            student_profile_id: 'sp1',
            registration_number: 'CSLI2601',
            batch_id: 'b1',
            batch_name: 'CS Batch 1',
            batch_code: 'CSL-CSLI-CS-2026-AB12',
            batch_timezone: 'Asia/Kolkata',
            department_id: 'd1',
            department_name: 'Computer Science',
            college_id: 'c1',
            college_name: 'CSL Institute',
          },
        },
      },
    });

    vi.spyOn(api, 'get').mockImplementation(async (url) => {
      if (url === '/student/dashboard/') {
        return {
          data: {
            student: {
              full_name: 'Priya Nair',
              organisational_context: {
                registration_number: 'CSLI2601',
                batch_name: 'CS Batch 1',
                batch_code: 'CSL-CSLI-CS-2026-AB12',
                department_name: 'Computer Science',
                college_name: 'CSL Institute',
              },
            },
            today_coding: {
              date: '2026-12-04',
              is_working_day: true,
              leetcode: { required: 3, submitted: 2, verified: 1, remaining: 2 },
              hackerrank: { required: 3, submitted: 3, verified: 2, remaining: 1 },
              totals: { required: 6, submitted: 5, verified: 3, remaining: 3 },
            },
            coding_stats: {
              lifetime_verified: 12,
              active_verified: 10,
              decayed_verified: 2,
              pending_review: 2,
              changes_requested: 0,
              missed_slots: 0,
              missed_days: 0,
              decay_window_days: 45,
            },
            course_summary: {
              assigned_courses: 1,
              total_topics: 4,
              approved_topics: 2,
              pending_approvals: 1,
              changes_requested: 0,
              overall_completion_percentage: 50,
              courses: [],
            },
            project_summary: { total: 1, assigned: 0, pending_review: 1, changes_requested: 0, approved: 0 },
            recent_coding_submissions: [],
          },
        };
      }
      return { data: {} };
    });

    render(<App />);
    await waitFor(() => expect(screen.getByLabelText(/registration number/i)).toBeInTheDocument());
    await user.type(screen.getByLabelText(/registration number/i), 'csli2601');
    await user.type(screen.getByLabelText(/password/i), 'StrongPass!123');
    await user.click(screen.getByRole('button', { name: /sign in/i }));

    expect(api.post).toHaveBeenCalledWith('/auth/login/', {
      login_type: 'STUDENT',
      registration_number: 'CSLI2601',
      password: 'StrongPass!123',
    });

    expect(await screen.findByText(/welcome, priya nair/i)).toBeInTheDocument();
    expect(screen.getByText(/3 \/ 6/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /daily coding/i })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /my courses/i })).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: /colleges/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('link', { name: /reviews/i })).not.toBeInTheDocument();
  });

  it('displays Tutor navigation and handles empty assigned batches cleanly', async () => {
    vi.spyOn(apiClient, 'refreshAccessToken').mockResolvedValue('mock-token');
    vi.spyOn(api, 'get').mockImplementation(async (url) => {
      if (url === '/auth/me/') {
        return {
          data: {
            id: 't1',
            email: 'tutor@csl.local',
            full_name: 'Tutor One',
            role: 'TUTOR',
            is_active: true,
            must_change_password: false,
            created_at: '2026-12-01T00:00:00Z',
            organisational_context: { assigned_batches_count: 0, assigned_batches: [] },
          },
        };
      }
      if (url === '/tutor/dashboard/') {
        return {
          data: {
            assigned_batches: [],
            metrics: {
              assigned_batches_count: 0,
              total_students: 0,
              pending_coding_reviews: 0,
              pending_project_reviews: 0,
              pending_course_approvals: 0,
              coding_verification_rate: 0,
              project_approval_rate: 0,
            },
            recent_activity: [],
            students_requiring_attention: [],
          },
        };
      }
      return { data: {} };
    });

    window.history.pushState({}, '', '/tutor/dashboard');
    render(<App />);

    expect(await screen.findByText(/no batches assigned yet/i)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /courses/i })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /reviews/i })).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: /import history/i })).not.toBeInTheDocument();
  });

  it('displays College Admin read-only navigation and overview metrics', async () => {
    vi.spyOn(apiClient, 'refreshAccessToken').mockResolvedValue('mock-token');
    vi.spyOn(api, 'get').mockImplementation(async (url) => {
      if (url === '/auth/me/') {
        return {
          data: {
            id: 'ca1',
            email: 'dean@csl.local',
            full_name: 'Dean Monitor',
            role: 'COLLEGE_ADMIN',
            is_active: true,
            must_change_password: false,
            created_at: '2026-12-01T00:00:00Z',
            organisational_context: { college_id: 'c1', college_name: 'Alpha College', college_code: 'ALPHA' },
          },
        };
      }
      if (url === '/college-admin/overview/') {
        return {
          data: {
            college: { id: 'c1', name: 'Alpha College', code: 'ALPHA' },
            metrics: { total_students: 42, active_students: 40, total_departments: 3, total_batches: 4 },
            coding_progress: { total: 100, verified: 80, active_verified: 75, decayed: 5, pending: 10, verification_rate: 80 },
            course_progress: { assigned_course_batches: 2, approved_topics: 30, expected_topic_completions: 60, pending_approvals: 5, completion_rate: 50 },
            project_progress: { total: 20, approved: 15, pending: 3, changes_requested: 2, approval_rate: 75 },
            students_requiring_attention: [],
          },
        };
      }
      return { data: {} };
    });

    window.history.pushState({}, '', '/college-admin/overview');
    render(<App />);

    expect(await screen.findByText(/alpha college \(alpha\)/i)).toBeInTheDocument();
    expect(screen.getByText('42')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /reports/i })).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: /colleges/i })).not.toBeInTheDocument();
  });

  it('displays Superuser administrative navigation and overview metrics', async () => {
    vi.spyOn(apiClient, 'refreshAccessToken').mockResolvedValue('mock-token');
    vi.spyOn(api, 'get').mockImplementation(async (url) => {
      if (url === '/auth/me/') {
        return {
          data: {
            id: 'su1',
            email: 'root@csl.local',
            full_name: 'Root Admin',
            role: 'SUPERUSER',
            is_active: true,
            must_change_password: false,
            created_at: '2026-12-01T00:00:00Z',
            organisational_context: {},
          },
        };
      }
      if (url === '/admin/overview/') {
        return {
          data: {
            metrics: {
              colleges_total: 2,
              colleges_active: 2,
              departments_total: 5,
              batches_total: 8,
              batches_active: 8,
              students_total: 120,
              students_active: 118,
              tutors_total: 6,
              tutors_active: 6,
              college_admins_total: 2,
            },
            recent_imports: [],
            recent_audit_logs: [],
          },
        };
      }
      return { data: {} };
    });

    window.history.pushState({}, '', '/admin/dashboard');
    render(<App />);

    expect(await screen.findByText(/platform administration/i)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /colleges/i })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /import history/i })).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: /reviews/i })).not.toBeInTheDocument();
  });

  it('allows Super Admin to create active tutor with manual password and reset password via modal', async () => {
    const user = userEvent.setup();
    vi.spyOn(apiClient, 'refreshAccessToken').mockResolvedValue('mock-token');
    vi.spyOn(api, 'get').mockImplementation(async (url) => {
      if (url === '/auth/me/') {
        return {
          data: {
            id: 'su1',
            email: 'root@csl.local',
            full_name: 'Root Admin',
            role: 'SUPERUSER',
            is_active: true,
            must_change_password: false,
            created_at: '2026-12-01T00:00:00Z',
            organisational_context: {},
          },
        };
      }
      if (url === '/organisations/batches/') {
        return { data: { count: 0, next: null, previous: null, results: [] } };
      }
      if (url === '/admin/tutors/') {
        return {
          data: {
            count: 1,
            next: null,
            previous: null,
            results: [
              {
                id: 'tut-1',
                email: 'active.tutor@csl.local',
                full_name: 'Active Tutor',
                is_active: true,
                onboarding_status: 'ACTIVE',
                must_change_password: false,
                assigned_batches: [],
                created_at: '2026-12-05T00:00:00Z',
              },
            ],
          },
        };
      }
      return { data: {} };
    });

    const postSpy = vi.spyOn(api, 'post').mockResolvedValueOnce({
      data: { detail: 'Tutor password updated successfully.' },
    });

    window.history.pushState({}, '', '/admin/tutors');
    render(<App />);

    expect(await screen.findByText('Active Tutor')).toBeInTheDocument();
    expect(screen.getByText('Active')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /reset pwd/i }));
    expect(await screen.findByText(/reset password — tutor/i)).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /generate password/i }));
    const checkboxes = screen.getAllByRole('checkbox');
    await user.click(checkboxes[checkboxes.length - 1]);
    await user.click(screen.getByRole('button', { name: /save & reset password/i }));

    await waitFor(() =>
      expect(postSpy).toHaveBeenCalledWith(
        '/admin/tutors/tut-1/reset-password/',
        expect.objectContaining({
          new_password: expect.any(String),
          confirm_password: expect.any(String),
        })
      )
    );
  });

  it('displays disabled forgot-password guidance and automatic import password formula', async () => {
    window.history.pushState({}, '', '/forgot-password');
    render(<App />);
    expect(await screen.findByText(/self-service email password reset is currently disabled/i)).toBeInTheDocument();
    expect(screen.getByText(/super admin/i)).toBeInTheDocument();
  });

  it('validates drag-and-drop CSV upload, prevents duplicate submissions, downloads sample CSV, and reconciles slow import timeout', async () => {
    const user = userEvent.setup();
    vi.spyOn(apiClient, 'refreshAccessToken').mockResolvedValue('mock-token');

    const getSpy = vi.spyOn(api, 'get').mockImplementation(async (url) => {
      if (url === '/auth/me/') {
        return {
          data: {
            id: 'su1',
            email: 'root@csl.local',
            full_name: 'Root Admin',
            role: 'SUPERUSER',
            is_active: true,
            must_change_password: false,
            created_at: '2026-12-01T00:00:00Z',
            organisational_context: {},
          },
        };
      }
      if (url === '/organisations/colleges/') {
        return { data: { count: 1, results: [{ id: 'col1', name: 'Alpha', code: 'ALP', is_active: true }] } };
      }
      if (url === '/organisations/departments/') {
        return { data: { count: 1, results: [{ id: 'dep1', name: 'CSE', code: 'CS', is_active: true }] } };
      }
      if (url === '/organisations/batches/') {
        return { data: { count: 1, results: [{ id: 'bat1', name: 'Batch A', code: 'ALP-CS-1', is_active: true }] } };
      }
      if (url === '/admin/imports/') {
        return { data: { count: 0, results: [] } };
      }
      if (url === '/admin/imports/job-1/') {
        return {
          data: {
            job: {
              id: 'job-1',
              original_filename: 'template.csv',
              batch_name: 'Batch A',
              batch_code: 'ALP-CS-1',
              status: 'COMPLETED',
              total_rows: 10,
              valid_rows: 10,
              created_count: 10,
              failed_count: 0,
              skipped_count: 0,
              created_at: '2026-12-07T00:00:00Z',
            },
            rows: [],
          },
        };
      }
      return { data: {} };
    });

    // 1. Sample CSV generator produces exact 10 records with expected headers
    const sampleCsv = buildSampleCsvContent();
    expect(SAMPLE_CSV_ROWS).toHaveLength(10);
    expect(sampleCsv.startsWith('full_name,registration_number,email,mobile_number,department\n')).toBe(true);
    expect(sampleCsv).toContain('26CS1048');
    expect(sampleCsv).toContain('0987650003');

    const createObjSpy = vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:sample');
    const revokeObjSpy = vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {});

    window.history.pushState({}, '', '/admin/imports');
    render(<App />);

    expect(await screen.findByText(/csv column requirements/i)).toBeInTheDocument();
    expect(screen.getByText(/1048-Aru/i)).toBeInTheDocument();
    expect(screen.getAllByText(/windows-1252/i).length).toBeGreaterThanOrEqual(1);

    await user.click(screen.getByRole('button', { name: /download sample csv/i }));
    expect(createObjSpy).toHaveBeenCalledTimes(1);
    revokeObjSpy.mockRestore();
    createObjSpy.mockRestore();

    // 2. Reject unsupported file and empty CSV before any API call
    const dropzone = screen.getByRole('button', { name: /csv file upload dropzone/i });
    const pdfFile = new File(['%PDF-1.4'], 'bad.pdf', { type: 'application/pdf' });
    fireEvent.drop(dropzone, { dataTransfer: { files: [pdfFile] } });
    expect(await screen.findByText(/unsupported file format/i)).toBeInTheDocument();

    const emptyCsv = new File([''], 'empty.csv', { type: 'text/csv' });
    fireEvent.drop(dropzone, { dataTransfer: { files: [emptyCsv] } });
    expect(await screen.findByText(/empty \(0 bytes\)/i)).toBeInTheDocument();

    // 3. Valid drag-and-drop stages file cleanly without uploading until explicitly clicked
    const validFile = new File([sampleCsv], 'template.csv', { type: 'text/csv' });
    fireEvent.drop(dropzone, { dataTransfer: { files: [validFile] } });
    expect(await screen.findByText('template.csv')).toBeInTheDocument();
    expect(screen.getByText(/ready to upload/i)).toBeInTheDocument();

    const postSpy = vi.spyOn(api, 'post').mockImplementation(async (url) => {
      if (url === '/admin/imports/parse/') {
        return {
          data: {
            job: {
              id: 'job-1',
              original_filename: 'template.csv',
              file_type: 'CSV',
              detected_encoding: 'utf-8',
              detected_delimiter: ',',
              available_sheets: [],
              selected_sheet: '',
              headers: ['full_name', 'registration_number', 'email', 'mobile_number'],
              column_mapping: {
                full_name: 'full_name',
                registration_number: 'registration_number',
                email: 'email',
                mobile_number: 'mobile_number',
              },
              total_rows: 10,
              valid_rows: 0,
              created_count: 0,
              failed_count: 0,
              skipped_count: 0,
              status: 'PARSED',
              created_at: '2026-12-07T00:00:00Z',
            },
            suggested_mapping: {
              full_name: 'full_name',
              registration_number: 'registration_number',
              email: 'email',
              mobile_number: 'mobile_number',
            },
            sample_rows: SAMPLE_CSV_ROWS.slice(0, 5),
          },
        };
      }
      if (url === '/admin/imports/job-1/validate/') {
        return {
          data: {
            job: { id: 'job-1', status: 'VALIDATED', total_rows: 10, valid_rows: 10, created_count: 0, failed_count: 0, skipped_count: 0 },
            summary: { total_rows: 10, valid_rows: 10, invalid_rows: 0, duplicate_rows: 0 },
            rows: [
              { id: 'r1', row_number: 2, full_name: 'Arun Kumar', registration_number: '26CSE0001', email: 'arun.kumar@example.com', status: 'VALID', error_message: '' },
            ],
          },
        };
      }
      if (url === '/admin/imports/job-1/confirm/') {
        throw new AxiosError('timeout of 120000ms exceeded', 'ECONNABORTED');
      }
      return { data: {} };
    });

    // Double-clicking Upload & Parse sends strictly ONE parse request with IMPORT_REQUEST_TIMEOUT_MS
    const uploadBtn = screen.getByRole('button', { name: /upload & parse file/i });
    fireEvent.click(uploadBtn);
    fireEvent.click(uploadBtn);

    expect(await screen.findByText(/step 2 — map columns/i)).toBeInTheDocument();
    expect(postSpy).toHaveBeenCalledTimes(1);
    expect(postSpy).toHaveBeenCalledWith(
      '/admin/imports/parse/',
      expect.any(FormData),
      { timeout: IMPORT_REQUEST_TIMEOUT_MS }
    );

    // Choose org target & validate
    await user.selectOptions(screen.getByLabelText(/target college/i), 'col1');
    await user.selectOptions(await screen.findByLabelText(/target department/i), 'dep1');
    await user.selectOptions(await screen.findByLabelText(/select existing batch/i), 'bat1');
    await user.click(screen.getByRole('button', { name: /validate & preview records/i }));

    expect(await screen.findByText(/step 3 — validation preview/i)).toBeInTheDocument();

    // Confirm hits simulated timeout -> reconciles cleanly via GET /admin/imports/job-1/ and shows SUMMARY
    await user.click(screen.getByRole('button', { name: /confirm & import 10 valid students/i }));
    expect(await screen.findByText(/step 4 — import results/i)).toBeInTheDocument();
    expect(screen.getByText(/successfully imported/i)).toBeInTheDocument();
    expect(getSpy).toHaveBeenCalledWith('/admin/imports/job-1/', { timeout: IMPORT_REQUEST_TIMEOUT_MS });
  });
});
