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
      if (url === '/organisations/batches/') {
        return {
          data: {
            results: [{ id: 'b1', name: 'CSE A', code: 'CSL-CSE-A', college_name: 'Alpha College', is_active: true }],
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
      email: null,
      mobile_number: '',
    });
    expect(await screen.findByText(/student credentials created/i)).toBeInTheDocument();
    expect(screen.getByTestId('generated-initial-password')).toHaveTextContent('1048-Aru');
  });
});
