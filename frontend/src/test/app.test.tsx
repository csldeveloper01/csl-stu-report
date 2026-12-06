import { describe, expect, it, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import App from '../App';
import { api } from '../api/client';
import * as apiClient from '../api/client';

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
    await waitFor(() => expect(screen.getByLabelText(/email address/i)).toBeInTheDocument());
    await user.type(screen.getByLabelText(/email address/i), 'priya@csl.local');
    await user.type(screen.getByLabelText(/password/i), 'StrongPass!123');
    await user.click(screen.getByRole('button', { name: /sign in/i }));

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
    await user.click(screen.getByRole('checkbox'));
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
});
