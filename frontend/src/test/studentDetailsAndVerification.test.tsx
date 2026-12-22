import { describe, expect, it, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import App from '../App';
import { CodingVerificationSection } from '../components/tutor/CodingVerificationSection';
import { ToastProvider } from '../context/ToastContext';
import { AuthProvider } from '../context/AuthContext';
import { api } from '../api/client';
import * as apiClient from '../api/client';

vi.mock('../api/client', async () => {
  const actual = await vi.importActual<typeof import('../api/client')>('../api/client');
  return {
    ...actual,
    refreshAccessToken: vi.fn().mockResolvedValue(null),
  };
});

describe('Student Details, Course Completion Approval, and Coding Verification UI', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('displays student mobile number in list and opens full Student Details modal', async () => {
    const user = userEvent.setup();
    vi.spyOn(apiClient, 'refreshAccessToken').mockResolvedValue('mock-super-token');

    vi.spyOn(api, 'get').mockImplementation(async (url) => {
      if (url === '/auth/me/') {
        return {
          data: {
            id: 'sup1',
            email: 'super@csl.local',
            full_name: 'Root Admin',
            role: 'SUPERUSER',
            is_active: true,
            must_change_password: false,
            created_at: '2026-12-01T00:00:00Z',
            organisational_context: {},
          },
        };
      }
      if (url === '/admin/students/') {
        return {
          data: {
            count: 1,
            next: null,
            previous: null,
            results: [
              {
                id: 'stu1',
                user_id: 'u-stu1',
                email: 'ananya@csl.local',
                full_name: 'Ananya Rao',
                mobile_number: '+91-9876543210',
                registration_number: 'CSL2601',
                batch: 'b1',
                batch_name: 'CSE Batch A',
                batch_code: 'CSL-CSE-A',
                department_name: 'Computer Science',
                college_name: 'Alpha College',
                assigned_courses: [
                  { assignment_id: 'a1', course_id: 'c1', title: 'Python Fundamentals' },
                ],
                is_active: true,
                onboarding_status: 'ACTIVE',
                created_at: '2026-12-01T00:00:00Z',
              },
            ],
          },
        };
      }
      if (url === '/organisations/batches/') {
        return { data: { results: [] } };
      }
      if (url === '/admin/students/stu1/profile-details/') {
        return {
          data: {
            student: {
              id: 'stu1',
              user_id: 'u-stu1',
              full_name: 'Ananya Rao',
              registration_number: 'CSL2601',
              email: 'ananya@csl.local',
              mobile_number: '+91-9876543210',
              batch_name: 'CSE Batch A',
              batch_code: 'CSL-CSE-A',
              department_name: 'Computer Science',
              college_name: 'Alpha College',
              is_active: true,
              onboarding_status: 'ACTIVE',
              created_at: '2026-12-01T00:00:00Z',
            },
            coding_stats: {
              lifetime_verified: 8,
              active_verified: 8,
              decayed_verified: 0,
              pending_review: 1,
              changes_requested: 0,
              missed_days: 0,
            },
            coding_platform_breakdown: {
              LEETCODE: { total: 6, verified: 5, pending: 1, rejected: 0 },
              HACKERRANK: { total: 3, verified: 3, pending: 0, rejected: 0 },
            },
            recent_coding_submissions: [
              {
                id: 'sub-1',
                date: '2026-12-07',
                platform: 'LEETCODE',
                slot_number: 1,
                problem_title: 'Valid Anagram',
                submission_url: 'https://leetcode.com/problems/valid-anagram/',
                status: 'PENDING_REVIEW',
                effective_status: 'PENDING_REVIEW',
                tutor_feedback: '',
              },
            ],
            courses: [
              {
                assignment_id: 'a1',
                course_id: 'c1',
                title: 'Python Fundamentals',
                total_topics: 4,
                approved_topics: 4,
                pending_approvals: 0,
                official_completion_percentage: 100,
                completion_status: 'PENDING_TUTOR_APPROVAL',
              },
            ],
            projects: [],
          },
        };
      }
      return { data: {} };
    });

    window.history.pushState({}, '', '/admin/students');
    render(<App />);

    expect(await screen.findByText('Ananya Rao')).toBeInTheDocument();
    expect(screen.getAllByText(/\+91-9876543210/).length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText(/python fundamentals/i)).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /view details/i }));

    expect(await screen.findByText(/student details — ananya rao/i)).toBeInTheDocument();
    expect(await screen.findByText(/valid anagram/i)).toBeInTheDocument();
    expect(screen.getByText(/awaiting course approval/i)).toBeInTheDocument();
  });

  it('allows Tutor to approve a Course Completion Request and verify/reject Coding Submissions on Dashboard', async () => {
    const user = userEvent.setup();
    vi.spyOn(apiClient, 'refreshAccessToken').mockResolvedValue('mock-tutor-token');

    const postSpy = vi.spyOn(api, 'post').mockResolvedValue({ data: { status: 'COMPLETED' } });

    vi.spyOn(api, 'get').mockImplementation(async (url) => {
      if (url === '/auth/me/') {
        return {
          data: {
            id: 'tut1',
            email: 'tutor1@csl.local',
            full_name: 'Tutor One',
            role: 'TUTOR',
            is_active: true,
            must_change_password: false,
            created_at: '2026-12-01T00:00:00Z',
            organisational_context: { assigned_batches_count: 1, assigned_batches: [] },
          },
        };
      }
      if (url === '/tutor/dashboard/') {
        return {
          data: {
            assigned_batches: [
              { id: 'b1', name: 'CSE Batch A', code: 'CSL-CSE-A', department_name: 'CSE', college_name: 'Alpha', students_count: 1 },
            ],
            metrics: {
              assigned_batches_count: 1,
              total_students: 1,
              pending_coding_reviews: 1,
              pending_project_reviews: 0,
              pending_course_approvals: 0,
              pending_course_completions: 1,
              coding_verification_rate: 80,
              project_approval_rate: 100,
            },
            recent_activity: [],
            students_requiring_attention: [],
          },
        };
      }
      if (url === '/tutor/batches/') {
        return { data: [{ id: 'b1', name: 'CSE Batch A', code: 'CSL-CSE-A' }] };
      }
      if (url === '/tutor/students/') {
        return {
          data: {
            count: 1,
            results: [{ id: 'stu1', full_name: 'Ananya Rao', registration_number: 'CSL2601' }],
          },
        };
      }
      if (url === '/tutor/courses/completions/') {
        return {
          data: {
            count: 1,
            results: [
              {
                id: 'comp-1',
                assignment: 'a1',
                student_id: 'stu1',
                student_name: 'Ananya Rao',
                student_email: 'ananya@csl.local',
                student_mobile_number: '+91-9876543210',
                registration_number: 'CSL2601',
                batch_id: 'b1',
                batch_name: 'CSE Batch A',
                batch_code: 'CSL-CSE-A',
                course_id: 'c1',
                course_title: 'Python Fundamentals',
                status: 'PENDING_TUTOR_APPROVAL',
                student_notes: 'Completed all exercises',
                submitted_at: '2026-12-07T02:00:00Z',
                reviewed_by_name: null,
                reviewed_at: null,
                approved_by_name: null,
                approved_at: null,
                tutor_feedback: '',
                locked_by: null,
                locked_by_name: null,
                lock_expires_at: null,
                course_progress: {
                  total_topics: 2,
                  approved_topics: 2,
                  pending_topics: 0,
                  official_completion_percentage: 100,
                },
                history: [],
              },
            ],
          },
        };
      }
      if (url === '/tutor/courses/completions/comp-1/') {
        return {
          data: {
            id: 'comp-1',
            assignment: 'a1',
            student_id: 'stu1',
            student_name: 'Ananya Rao',
            student_email: 'ananya@csl.local',
            student_mobile_number: '+91-9876543210',
            registration_number: 'CSL2601',
            batch_id: 'b1',
            batch_name: 'CSE Batch A',
            batch_code: 'CSL-CSE-A',
            course_id: 'c1',
            course_title: 'Python Fundamentals',
            status: 'PENDING_TUTOR_APPROVAL',
            student_notes: 'Completed all exercises',
            submitted_at: '2026-12-07T02:00:00Z',
            reviewed_by_name: null,
            reviewed_at: null,
            approved_by_name: null,
            approved_at: null,
            tutor_feedback: '',
            locked_by: 'tut1',
            locked_by_name: 'Tutor One',
            lock_expires_at: null,
            course_progress: {
              total_topics: 2,
              approved_topics: 2,
              pending_topics: 0,
              official_completion_percentage: 100,
            },
            completed_topics: [
              { topic_id: 't1', title: 'Variables & Types', status: 'COMPLETED', submitted_at: null, reviewed_at: null },
              { topic_id: 't2', title: 'Functions & Modules', status: 'COMPLETED', submitted_at: null, reviewed_at: null },
            ],
            pending_topics: [],
            changes_requested_topics: [],
            not_started_topics: [],
            overall_completion_percentage: 100,
            history: [],
          },
        };
      }
      if (url === '/tutor/coding/submissions/') {
        return {
          data: {
            count: 1,
            results: [
              {
                id: 'sub-1',
                student_id: 'stu1',
                student_name: 'Ananya Rao',
                student_email: 'ananya@csl.local',
                student_mobile_number: '+91-9876543210',
                registration_number: 'CSL2601',
                batch: 'b1',
                batch_name: 'CSE Batch A',
                batch_code: 'CSL-CSE-A',
                date: '2026-12-07',
                platform: 'LEETCODE',
                slot_number: 1,
                problem_title: 'Two Sum',
                submission_url: 'https://leetcode.com/problems/two-sum/',
                submitted_at: '2026-12-07T03:00:00Z',
                status: 'PENDING_REVIEW',
                effective_status: 'PENDING_REVIEW',
                is_decayed: false,
                expires_at: null,
                verified_by_name: null,
                verified_at: null,
                reviewed_by_name: null,
                reviewed_at: null,
                tutor_feedback: '',
                locked_by: null,
                locked_by_name: null,
                lock_expires_at: null,
                review_history: [],
              },
            ],
          },
        };
      }
      if (url === '/tutor/coding/submissions/sub-1/') {
        return {
          data: {
            id: 'sub-1',
            student_id: 'stu1',
            student_name: 'Ananya Rao',
            student_email: 'ananya@csl.local',
            student_mobile_number: '+91-9876543210',
            registration_number: 'CSL2601',
            batch: 'b1',
            batch_name: 'CSE Batch A',
            batch_code: 'CSL-CSE-A',
            date: '2026-12-07',
            platform: 'LEETCODE',
            slot_number: 1,
            problem_title: 'Two Sum',
            submission_url: 'https://leetcode.com/problems/two-sum/',
            submitted_at: '2026-12-07T03:00:00Z',
            status: 'PENDING_REVIEW',
            effective_status: 'PENDING_REVIEW',
            is_decayed: false,
            expires_at: null,
            verified_by_name: null,
            verified_at: null,
            reviewed_by_name: null,
            reviewed_at: null,
            tutor_feedback: '',
            locked_by: 'tut1',
            locked_by_name: 'Tutor One',
            lock_expires_at: null,
            review_history: [],
          },
        };
      }
      return { data: {} };
    });

    window.history.pushState({}, '', '/tutor/dashboard');
    render(<App />);

    // Both sections render directly on Tutor Dashboard
    expect(await screen.findByText('Course Completion Requests')).toBeInTheDocument();
    expect(screen.getByText('Coding Verification')).toBeInTheDocument();
    expect(await screen.findByText('Python Fundamentals')).toBeInTheDocument();
    expect(await screen.findByText('Two Sum')).toBeInTheDocument();

    // 1. Approve Course Completion
    await user.click(screen.getByRole('button', { name: /^review$/i }));
    expect(await screen.findByText(/variables & types/i)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /approve completion/i }));
    await user.click(await screen.findByRole('button', { name: /confirm approval/i }));

    await waitFor(() =>
      expect(postSpy).toHaveBeenCalledWith('/tutor/courses/completions/comp-1/review/', {
        decision: 'COMPLETED',
        feedback: '',
      })
    );

    // 2. Inspect Coding Submission and Verify directly (no secondary confirmation modal)
    await user.click(screen.getByRole('button', { name: /inspect/i }));
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText('https://leetcode.com/problems/two-sum/')).toBeInTheDocument();
    await user.click(within(dialog).getByRole('button', { name: /accept \/ verify/i }));

    expect(screen.queryByRole('button', { name: /confirm verification/i })).not.toBeInTheDocument();

    await waitFor(() =>
      expect(postSpy).toHaveBeenCalledWith('/tutor/coding/submissions/sub-1/review/', {
        decision: 'VERIFIED',
        feedback: '',
      })
    );
  });

  it('supports selecting eligible coding submissions and bulk approving with confirmation', async () => {
    const user = userEvent.setup();
    vi.spyOn(apiClient, 'refreshAccessToken').mockResolvedValue('mock-tutor-token');
    vi.spyOn(api, 'get').mockImplementation(async (url: string) => {
      if (url === '/auth/me/') {
        return {
          data: {
            id: 'tut1',
            email: 'tutor1@csl.local',
            full_name: 'Tutor One',
            role: 'TUTOR',
            is_active: true,
            must_change_password: false,
            created_at: '2026-12-01T00:00:00Z',
            organisational_context: { assigned_batches_count: 1, assigned_batches: [] },
          },
        };
      }
      if (url === '/tutor/dashboard/') {
        return {
          data: {
            assigned_batches: [
              { id: 'batch-1', name: 'Batch Alpha', code: 'BA-1', department_name: 'CSE', college_name: 'Alpha', students_count: 2 },
            ],
            metrics: {
              assigned_batches_count: 1,
              total_students: 2,
              pending_coding_reviews: 2,
              pending_project_reviews: 0,
              pending_course_approvals: 0,
              pending_course_completions: 0,
              coding_verification_rate: 50,
              project_approval_rate: 100,
            },
            recent_activity: [],
            students_requiring_attention: [],
          },
        };
      }
      if (url === '/tutor/batches/') {
        return { data: [{ id: 'batch-1', name: 'Batch Alpha', code: 'BA-1' }] };
      }
      if (url === '/tutor/students/') {
        return { data: { count: 0, next: null, previous: null, results: [] } };
      }
      if (url === '/tutor/coding/submissions/') {
        return {
          data: {
            count: 2,
            next: null,
            previous: null,
            results: [
              {
                id: 'sub-1',
                student_id: 'stu-1',
                student_name: 'Student One',
                student_email: null,
                registration_number: 'REG-1',
                batch: 'batch-1',
                batch_name: 'Batch Alpha',
                batch_code: 'BA-1',
                date: '2026-12-22',
                platform: 'LEETCODE',
                slot_number: 1,
                problem_title: 'Two Sum',
                submission_url: 'https://leetcode.com/problems/two-sum/',
                submitted_at: '2026-12-22T09:00:00Z',
                status: 'PENDING_REVIEW',
                effective_status: 'PENDING_REVIEW',
                is_decayed: false,
                expires_at: null,
                verified_by_name: null,
                verified_at: null,
                reviewed_by_name: null,
                reviewed_at: null,
                tutor_feedback: '',
                locked_by: null,
                locked_by_name: null,
                lock_expires_at: null,
                review_history: [],
              },
              {
                id: 'sub-2',
                student_id: 'stu-2',
                student_name: 'Student Two',
                student_email: null,
                registration_number: 'REG-2',
                batch: 'batch-1',
                batch_name: 'Batch Alpha',
                batch_code: 'BA-1',
                date: '2026-12-22',
                platform: 'HACKERRANK',
                slot_number: 1,
                problem_title: 'Solve Me First',
                submission_url: 'https://www.hackerrank.com/challenges/solve-me-first/problem',
                submitted_at: '2026-12-22T09:05:00Z',
                status: 'PENDING_REVIEW',
                effective_status: 'PENDING_REVIEW',
                is_decayed: false,
                expires_at: null,
                verified_by_name: null,
                verified_at: null,
                reviewed_by_name: null,
                reviewed_at: null,
                tutor_feedback: '',
                locked_by: null,
                locked_by_name: null,
                lock_expires_at: null,
                review_history: [],
              },
            ],
          },
        };
      }
      if (url === '/tutor/courses/completions/' || url === '/tutor/dashboard/') {
        return { data: { count: 0, next: null, previous: null, results: [], assigned_batches: 1 } };
      }
      return { data: {} };
    });

    const postSpy = vi.spyOn(api, 'post').mockResolvedValue({
      data: {
        approved_count: 2,
        skipped_count: 0,
        failed_count: 0,
        approved_ids: ['sub-1', 'sub-2'],
        skipped: [],
        failed: [],
      },
    });

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <AuthProvider>
          <ToastProvider>
            <MemoryRouter>
              <CodingVerificationSection />
            </MemoryRouter>
          </ToastProvider>
        </AuthProvider>
      </QueryClientProvider>
    );

    expect(await screen.findByText('Two Sum')).toBeInTheDocument();
    expect(await screen.findByText('Solve Me First')).toBeInTheDocument();

    const selectAll = screen.getByLabelText(/select all eligible submissions on this page/i) as HTMLInputElement;
    await user.click(selectAll);
    expect(selectAll.checked).toBe(true);
    expect(await screen.findByText(/2 submissions selected/i)).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /approve selected/i }));
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText(/are you sure you want to approve 2 coding submissions/i)).toBeInTheDocument();

    await user.click(within(dialog).getByRole('button', { name: /approve selected/i }));
    await waitFor(() =>
      expect(postSpy).toHaveBeenCalledWith('/tutor/coding/submissions/bulk-approve/', {
        submission_ids: ['sub-1', 'sub-2'],
      })
    );
    expect(await screen.findByText(/bulk approval complete: 2 approved/i)).toBeInTheDocument();
  });
});
