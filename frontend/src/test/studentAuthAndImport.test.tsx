import { AxiosError } from 'axios';
import { describe, expect, it, vi, beforeEach } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import App from '../App';
import { api, IMPORT_REQUEST_TIMEOUT_MS } from '../api/client';
import * as apiClient from '../api/client';

vi.mock('../api/client', async () => {
  const actual = await vi.importActual<typeof import('../api/client')>('../api/client');
  return {
    ...actual,
    refreshAccessToken: vi.fn().mockResolvedValue(null),
  };
});

describe('Student Auth, Optional Email/Phone Creation & Forced Password Change', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(apiClient, 'refreshAccessToken').mockResolvedValue(null);
    window.history.pushState({}, '', '/login');
  });

  it('signs in Student with RegNo + initial password, forces password change, and enters dashboard', async () => {
    const user = userEvent.setup();
    const postSpy = vi.spyOn(api, 'post').mockImplementation(async (url) => {
      if (url === '/auth/login/') {
        return {
          data: {
            access: 'initial-access-token',
            user: {
              id: 'stu-1',
              email: null,
              full_name: 'Arun Kumar',
              role: 'STUDENT',
              is_active: true,
              must_change_password: true,
              created_at: '2026-12-07T00:00:00Z',
              organisational_context: { registration_number: '26CS1048' },
            },
          },
        };
      }
      if (url === '/auth/change-password/') {
        return {
          data: {
            detail: 'Password changed successfully.',
            access: 'rotated-access-token',
            user: {
              id: 'stu-1',
              email: null,
              full_name: 'Arun Kumar',
              role: 'STUDENT',
              is_active: true,
              must_change_password: false,
              created_at: '2026-12-07T00:00:00Z',
              organisational_context: { registration_number: '26CS1048' },
            },
          },
        };
      }
      return { data: {} };
    });

    vi.spyOn(api, 'get').mockImplementation(async (url) => {
      if (url === '/auth/me/') {
        return {
          data: {
            id: 'stu-1',
            email: null,
            full_name: 'Arun Kumar',
            role: 'STUDENT',
            is_active: true,
            must_change_password: false,
            created_at: '2026-12-07T00:00:00Z',
            organisational_context: { registration_number: '26CS1048' },
          },
        };
      }
      if (url === '/student/dashboard/') {
        return {
          data: {
            student: {
              full_name: 'Arun Kumar',
              organisational_context: {
                registration_number: '26CS1048',
                batch_name: 'CSE A',
                batch_code: 'CSL-CSE-A',
                department_name: 'CSE',
                college_name: 'Alpha College',
              },
            },
            today_coding: {
              date: '2026-12-07',
              is_working_day: true,
              leetcode: { required: 3, submitted: 0, verified: 0, remaining: 3 },
              hackerrank: { required: 3, submitted: 0, verified: 0, remaining: 3 },
              totals: { required: 6, submitted: 0, verified: 0, remaining: 6 },
            },
            coding_stats: {
              lifetime_verified: 0,
              active_verified: 0,
              decayed_verified: 0,
              pending_review: 0,
              changes_requested: 0,
              missed_slots: 0,
              missed_days: 0,
              decay_window_days: 45,
            },
            course_summary: { assigned_courses: 0, total_topics: 0, approved_topics: 0, pending_approvals: 0, changes_requested: 0, overall_completion_percentage: 0, courses: [] },
            project_summary: { total: 0, assigned: 0, pending_review: 0, changes_requested: 0, approved: 0 },
            recent_coding_submissions: [],
          },
        };
      }
      return { data: {} };
    });

    render(<App />);
    await waitFor(() => expect(screen.getByLabelText(/registration number/i)).toBeInTheDocument());
    await user.type(screen.getByLabelText(/registration number/i), '26cs1048');
    await user.type(screen.getByLabelText(/password/i), '1048-Aru');
    await user.click(screen.getByRole('button', { name: /sign in/i }));

    expect(await screen.findByText(/password update required/i)).toBeInTheDocument();
    await user.type(screen.getByLabelText(/^current password$/i), '1048-Aru');
    await user.type(screen.getByLabelText(/^new password$/i), 'ArunStrong!2026');
    await user.type(screen.getByLabelText(/^confirm new password$/i), 'ArunStrong!2026');
    await user.click(screen.getByRole('button', { name: /update password & continue/i }));

    expect(await screen.findByText(/welcome, arun kumar/i)).toBeInTheDocument();
    expect(postSpy).toHaveBeenCalledWith('/auth/change-password/', {
      current_password: '1048-Aru',
      new_password: 'ArunStrong!2026',
      confirm_password: 'ArunStrong!2026',
    });
  });

  it('creates a Student without email or mobile and displays one-time generated initial password modal', async () => {
    const user = userEvent.setup();
    vi.spyOn(apiClient, 'refreshAccessToken').mockResolvedValue('su-token');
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
            created_at: '2026-12-07T00:00:00Z',
          },
        };
      }
      if (url === '/organisations/colleges/') {
        return {
          data: {
            results: [{ id: 'c1', name: 'Alpha College', code: 'ALPHA', is_active: true }],
          },
        };
      }
      if (url === '/organisations/batches/') {
        return {
          data: {
            results: [{ id: 'b1', name: 'CSE A', code: 'CSL-CSE-A', college_id: 'c1', college_name: 'Alpha College', is_active: true }],
          },
        };
      }
      if (url === '/admin/students/') {
        return { data: { count: 0, results: [] } };
      }
      return { data: {} };
    });

    const postSpy = vi.spyOn(api, 'post').mockResolvedValueOnce({
      data: {
        id: 'sp-new',
        user_id: 'u-new',
        email: null,
        full_name: 'Arun Kumar',
        registration_number: '26CS1048',
        mobile_number: '',
        batch: 'b1',
        batch_name: 'CSE A',
        batch_code: 'CSL-CSE-A',
        department_id: 'd1',
        department_name: 'CSE',
        college_id: 'c1',
        college_name: 'Alpha College',
        is_active: true,
        onboarding_status: 'ACTIVE',
        must_change_password: true,
        generated_initial_password: '1048-Aru',
        created_at: '2026-12-07T00:00:00Z',
      },
    });

    window.history.pushState({}, '', '/admin/students');
    render(<App />);

    await user.click(await screen.findByRole('button', { name: /add student/i }));
    await user.type(screen.getByLabelText(/^full name$/i), 'Arun Kumar');
    await user.type(screen.getByLabelText(/^registration number$/i), '26CS1048');
    await user.selectOptions(screen.getByLabelText(/permanent batch/i), 'b1');
    await user.click(screen.getByRole('button', { name: /^create student$/i }));

    expect(postSpy).toHaveBeenCalledWith('/admin/students/', {
      full_name: 'Arun Kumar',
      registration_number: '26CS1048',
      batch: 'b1',
    });
    expect(await screen.findByText(/student credentials created/i)).toBeInTheDocument();
    expect(screen.getByTestId('generated-initial-password')).toHaveTextContent('1048-Aru');
  });

  it('signs in Staff via Staff & Admin tab using institutional email', async () => {
    const user = userEvent.setup();
    const postSpy = vi.spyOn(api, 'post').mockResolvedValueOnce({
      data: {
        access: 'tutor-access-token',
        user: {
          id: 'tut-1',
          email: 'tutor@csl.local',
          full_name: 'Tutor One',
          role: 'TUTOR',
          is_active: true,
          must_change_password: false,
          created_at: '2026-12-07T00:00:00Z',
          organisational_context: { assigned_batches_count: 0, assigned_batches: [] },
        },
      },
    });
    vi.spyOn(api, 'get').mockImplementation(async (url) => {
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

    render(<App />);
    await user.click(await screen.findByRole('tab', { name: /staff & admin/i }));
    await user.type(screen.getByLabelText(/email address/i), 'tutor@csl.local');
    await user.type(screen.getByLabelText(/password/i), 'TutorStrong!123');
    await user.click(screen.getByRole('button', { name: /sign in/i }));

    expect(postSpy).toHaveBeenCalledWith('/auth/login/', {
      login_type: 'STAFF',
      email: 'tutor@csl.local',
      password: 'TutorStrong!123',
    });
    expect(await screen.findByText(/no batches assigned yet/i)).toBeInTheDocument();
  });

  it('supports Student Import with only Full Name and Registration Number and downloads Sample Excel', async () => {
    const user = userEvent.setup();
    vi.spyOn(apiClient, 'refreshAccessToken').mockResolvedValue('su-token');
    const createObjSpy = vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:xlsx');
    const revokeObjSpy = vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {});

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
            created_at: '2026-12-07T00:00:00Z',
          },
        };
      }
      if (url === '/admin/imports/sample-xlsx/') {
        return { data: new Blob(['xlsx']) };
      }
      if (url === '/organisations/colleges/') {
        return { data: { results: [{ id: 'c1', name: 'Alpha College', code: 'ALPHA', is_active: true }] } };
      }
      if (url === '/organisations/departments/') {
        return { data: { results: [{ id: 'd1', name: 'CSE', code: 'CSE', is_active: true }] } };
      }
      if (url === '/organisations/batches/') {
        return { data: { results: [{ id: 'b1', name: 'CSE A', code: 'CSL-CSE-A', is_active: true }] } };
      }
      if (url === '/admin/imports/') {
        return { data: { count: 0, results: [] } };
      }
      return { data: {} };
    });

    vi.spyOn(api, 'post').mockImplementation(async (url) => {
      if (url === '/admin/imports/parse/') {
        return {
          data: {
            job: {
              id: 'job-min',
              original_filename: 'minimal.csv',
              file_type: 'CSV',
              detected_encoding: 'utf-8',
              detected_delimiter: ',',
              available_sheets: [],
              selected_sheet: '',
              headers: ['full_name', 'registration_number'],
              column_mapping: {},
              total_rows: 2,
              valid_rows: 0,
              created_count: 0,
              failed_count: 0,
              skipped_count: 0,
              status: 'PARSED',
              created_at: '2026-12-07T00:00:00Z',
            },
            suggested_mapping: { full_name: 'full_name', registration_number: 'registration_number', email: '', mobile_number: '' },
            sample_rows: [{ full_name: 'Arun Kumar', registration_number: '26CS1048' }],
          },
        };
      }
      if (url === '/admin/imports/job-min/validate/') {
        return {
          data: {
            job: { id: 'job-min', status: 'VALIDATED', total_rows: 2, valid_rows: 1, created_count: 0, failed_count: 0, skipped_count: 0 },
            summary: { total_rows: 2, valid_rows: 1, invalid_rows: 0, duplicate_rows: 1 },
            rows: [
              { id: 'r1', row_number: 2, full_name: 'Arun Kumar', registration_number: '26CS1048', email: '', status: 'VALID', error_message: '' },
              { id: 'r2', row_number: 3, full_name: 'Duplicate Arun', registration_number: '26CS1048', email: '', status: 'DUPLICATE', error_message: 'Duplicate registration number in file.' },
            ],
          },
        };
      }
      if (url === '/admin/imports/job-min/confirm/') {
        return {
          data: {
            job: {
              id: 'job-min',
              batch_name: 'CSE A',
              batch_code: 'CSL-CSE-A',
              status: 'COMPLETED',
              total_rows: 2,
              valid_rows: 1,
              created_count: 1,
              failed_count: 0,
              skipped_count: 1,
            },
            rows: [
              { id: 'r1', row_number: 2, full_name: 'Arun Kumar', registration_number: '26CS1048', email: '', status: 'CREATED', error_message: '' },
              { id: 'r2', row_number: 3, full_name: 'Duplicate Arun', registration_number: '26CS1048', email: '', status: 'DUPLICATE', error_message: 'Duplicate registration number in file.' },
            ],
          },
        };
      }
      return { data: {} };
    });

    window.history.pushState({}, '', '/admin/imports');
    render(<App />);

    await user.click(await screen.findByRole('button', { name: /download sample excel/i }));
    expect(getSpy).toHaveBeenCalledWith('/admin/imports/sample-xlsx/', {
      responseType: 'blob',
      timeout: IMPORT_REQUEST_TIMEOUT_MS,
    });
    createObjSpy.mockRestore();
    revokeObjSpy.mockRestore();

    const dropzone = screen.getByRole('button', { name: /csv file upload dropzone/i });
    const minimalCsv = new File(['full_name,registration_number\nArun Kumar,26CS1048\nDuplicate Arun,26CS1048\n'], 'minimal.csv', { type: 'text/csv' });
    fireEvent.drop(dropzone, { dataTransfer: { files: [minimalCsv] } });

    await user.click(await screen.findByRole('button', { name: /upload & parse file/i }));
    await user.selectOptions(await screen.findByLabelText(/target college/i), 'c1');
    await user.selectOptions(await screen.findByLabelText(/target department/i), 'd1');
    await user.selectOptions(await screen.findByLabelText(/select existing batch/i), 'b1');

    const validateBtn = screen.getByRole('button', { name: /validate & preview records/i });
    expect(validateBtn).not.toBeDisabled();
    await user.click(validateBtn);

    expect(await screen.findByText(/duplicate registration number in file/i)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /confirm & import 1 valid students/i }));

    expect(await screen.findByText(/step 4 — import results/i)).toBeInTheDocument();
    expect(screen.getByText(/plaintext passwords are never exposed in bulk import results/i)).toBeInTheDocument();
  });

  it('reconciles 409 confirm conflict via job detail and hides Retry on active PROCESSING jobs', async () => {
    const user = userEvent.setup();

    vi.spyOn(api, 'get').mockImplementation(async (url) => {
      if (url === '/admin/overview/') {
        return {
          data: {
            metrics: {
              colleges_total: 1,
              colleges_active: 1,
              departments_total: 1,
              batches_total: 1,
              tutors_total: 1,
              college_admins_total: 1,
              students_total: 0,
              students_active: 0,
            },
            coding_overview: { verified: 0, active_verified: 0, decayed: 0, pending: 0 },
            recent_imports: [],
            recent_audit_logs: [],
          },
        };
      }
      if (url === '/organisations/colleges/') {
        return { data: { results: [{ id: 'c1', name: 'Alpha College', code: 'ALPHA', is_active: true }] } };
      }
      if (url === '/organisations/departments/') {
        return { data: { results: [{ id: 'd1', name: 'CSE', code: 'CSE', is_active: true }] } };
      }
      if (url === '/organisations/batches/') {
        return { data: { results: [{ id: 'b1', name: 'CSE A', code: 'CSL-CSE-A', is_active: true }] } };
      }
      if (url === '/admin/imports/') {
        return {
          data: {
            count: 1,
            results: [
              {
                id: 'job-active',
                original_filename: 'active.csv',
                batch_name: 'CSE A',
                batch_code: 'CSL-CSE-A',
                created_count: 0,
                skipped_count: 0,
                failed_count: 0,
                status: 'PROCESSING',
                is_stale_processing: false,
                created_at: '2026-12-07T00:00:00Z',
              },
            ],
          },
        };
      }
      if (url === '/admin/imports/job-409/') {
        return {
          data: {
            job: {
              id: 'job-409',
              batch_name: 'CSE A',
              batch_code: 'CSL-CSE-A',
              status: 'COMPLETED',
              total_rows: 1,
              valid_rows: 1,
              created_count: 1,
              failed_count: 0,
              skipped_count: 0,
            },
            rows: [{ id: 'r1', row_number: 2, full_name: 'Arun Kumar', registration_number: '26CS1048', email: '', status: 'CREATED', error_message: '' }],
          },
        };
      }
      return { data: {} };
    });

    vi.spyOn(api, 'post').mockImplementation(async (url) => {
      if (url === '/auth/login/') {
        return {
          data: {
            access: 'su-token',
            user: {
              id: 'su1',
              email: 'root@csl.local',
              full_name: 'Root Admin',
              role: 'SUPERUSER',
              is_active: true,
              must_change_password: false,
              created_at: '2026-12-07T00:00:00Z',
            },
          },
        };
      }
      if (url === '/admin/imports/parse/') {
        return {
          data: {
            job: {
              id: 'job-409',
              original_filename: 'c.csv',
              file_type: 'CSV',
              detected_encoding: 'utf-8',
              detected_delimiter: ',',
              available_sheets: [],
              selected_sheet: '',
              headers: ['full_name', 'registration_number'],
              column_mapping: {},
              total_rows: 1,
              valid_rows: 0,
              created_count: 0,
              failed_count: 0,
              skipped_count: 0,
              status: 'PARSED',
              created_at: '2026-12-07T00:00:00Z',
            },
            suggested_mapping: { full_name: 'full_name', registration_number: 'registration_number', email: '', mobile_number: '' },
            sample_rows: [{ full_name: 'Arun Kumar', registration_number: '26CS1048' }],
          },
        };
      }
      if (url === '/admin/imports/job-409/validate/') {
        return {
          data: {
            job: { id: 'job-409', status: 'VALIDATED', total_rows: 1, valid_rows: 1, created_count: 0, failed_count: 0, skipped_count: 0 },
            summary: { total_rows: 1, valid_rows: 1, invalid_rows: 0, duplicate_rows: 0 },
            rows: [{ id: 'r1', row_number: 2, full_name: 'Arun Kumar', registration_number: '26CS1048', email: '', status: 'VALID', error_message: '' }],
          },
        };
      }
      if (url === '/admin/imports/job-409/confirm/') {
        throw new AxiosError('Request failed with status code 409', 'ERR_BAD_REQUEST', undefined, undefined, {
          status: 409,
          statusText: 'Conflict',
          headers: {},
          config: {} as never,
          data: { error: { code: 'already_completed', message: 'Import job has already completed.' } },
        });
      }
      return { data: {} };
    });

    render(<App />);
    await user.click(await screen.findByRole('tab', { name: /staff & admin/i }));
    await user.type(screen.getByLabelText(/email address/i), 'root@csl.local');
    await user.type(screen.getByLabelText(/password/i), 'SuperStrong!123');
    await user.click(screen.getByRole('button', { name: /sign in/i }));
    await user.click(await screen.findByRole('link', { name: /import history/i }));

    // Active non-stale PROCESSING job shows "Running..." instead of Retry button
    expect(await screen.findByText('active.csv', {}, { timeout: 4000 })).toBeInTheDocument();
    expect(screen.getByText('Running...')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /^retry$/i })).not.toBeInTheDocument();

    const dropzone = screen.getByRole('button', { name: /csv file upload dropzone/i });
    const csv = new File(['full_name,registration_number\nArun Kumar,26CS1048\n'], 'c.csv', { type: 'text/csv' });
    fireEvent.drop(dropzone, { dataTransfer: { files: [csv] } });

    await user.click(await screen.findByRole('button', { name: /upload & parse file/i }));
    await user.selectOptions(await screen.findByLabelText(/target college/i), 'c1');
    await user.selectOptions(await screen.findByLabelText(/target department/i), 'd1');
    await user.selectOptions(await screen.findByLabelText(/select existing batch/i), 'b1');
    await user.click(screen.getByRole('button', { name: /validate & preview records/i }));
    await user.click(await screen.findByRole('button', { name: /confirm & import 1 valid students/i }));

    expect(await screen.findByText(/step 4 — import results/i)).toBeInTheDocument();
    expect(screen.getByText(/import finished on the server: 1 created/i)).toBeInTheDocument();
  });
});
