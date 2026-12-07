import { describe, expect, it, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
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

describe('Batch Courses Completion Tab & Batch Project Assignment UI', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('displays Courses Completion tab on Tutor Dashboard, enforces 75% threshold visibility, and approves eligible topic', async () => {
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
              { id: 'b1', name: 'CSE Batch A', code: 'CSL-CSE-A', department_name: 'CSE', college_name: 'Alpha', students_count: 30 },
            ],
            metrics: {
              assigned_batches_count: 1,
              total_students: 30,
              pending_coding_reviews: 0,
              pending_project_reviews: 0,
              pending_course_approvals: 0,
              pending_course_completions: 0,
              coding_verification_rate: 100,
              project_approval_rate: 100,
            },
            recent_activity: [],
            students_requiring_attention: [],
          },
        };
      }
      if (url === '/tutor/batches/') {
        return { data: [{ id: 'b1', name: 'CSE Batch A', code: 'CSL-CSE-A', students_count: 30 }] };
      }
      if (url === '/tutor/students/' || url === '/tutor/courses/completions/' || url === '/tutor/coding/submissions/') {
        return { data: { count: 0, results: [] } };
      }
      if (url === '/tutor/courses/batch-completions/') {
        return {
          data: [
            {
              assignment_id: 'assign-1',
              batch_id: 'b1',
              batch_name: 'CSE Batch A',
              batch_code: 'CSL-CSE-A',
              department_name: 'CSE',
              college_name: 'Alpha',
              course_id: 'c1',
              course_title: 'React Architecture',
              course_description: 'Modern React patterns',
              total_students: 30,
              total_topics: 2,
              topics_completed_count: 0,
              topics_eligible_count: 1,
              topics_awaiting_count: 1,
              overall_course_progress: 0,
              is_course_completed: false,
              threshold_percentage: 75,
            },
          ],
        };
      }
      if (url === '/tutor/courses/batch-completions/assign-1/') {
        return {
          data: {
            assignment_id: 'assign-1',
            batch_id: 'b1',
            batch_name: 'CSE Batch A',
            batch_code: 'CSL-CSE-A',
            department_name: 'CSE',
            college_name: 'Alpha',
            course_id: 'c1',
            course_title: 'React Architecture',
            course_description: 'Modern React patterns',
            total_students: 30,
            total_topics: 2,
            topics_completed_count: 0,
            topics_eligible_count: 1,
            topics_awaiting_count: 1,
            overall_course_progress: 0,
            is_course_completed: false,
            threshold_percentage: 75,
            topics: [
              {
                topic_id: 'top-1',
                title: 'Hooks & Context',
                description: 'State primitives',
                learning_content: '',
                order_index: 1,
                subtopics: [{ id: 'sub-1', title: 'useEffect', content: '', order_index: 1 }],
                batch_completion: {
                  id: 'btc-1',
                  status: 'AWAITING_THRESHOLD',
                  submitted_students_count: 18,
                  total_students_count: 30,
                  completion_percentage: 60,
                  can_approve: false,
                  approved_by: null,
                  approved_by_name: null,
                  approved_at: null,
                  notes: '',
                  history: [],
                },
                submitted_students: [],
                pending_students: [],
              },
              {
                topic_id: 'top-2',
                title: 'React Query Patterns',
                description: 'Server caching',
                learning_content: '',
                order_index: 2,
                subtopics: [],
                batch_completion: {
                  id: 'btc-2',
                  status: 'ELIGIBLE_FOR_APPROVAL',
                  submitted_students_count: 23,
                  total_students_count: 30,
                  completion_percentage: 76.67,
                  can_approve: true,
                  approved_by: null,
                  approved_by_name: null,
                  approved_at: null,
                  notes: '',
                  history: [],
                },
                submitted_students: [],
                pending_students: [],
              },
            ],
          },
        };
      }
      return { data: {} };
    });

    window.history.pushState({}, '', '/tutor/dashboard');
    render(<App />);

    const tabBtn = await screen.findByRole('button', { name: /courses completion/i });
    await user.click(tabBtn);

    expect(await screen.findByText('CSE Batch A')).toBeInTheDocument();
    expect(screen.getByText(/react architecture/i)).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /open course topics/i }));

    expect(await screen.findByText(/18\/30 students — 60%/i)).toBeInTheDocument();
    expect(screen.getByText(/23\/30 students — 76\.67%/i)).toBeInTheDocument();

    // Only 1 Mark Topic as Complete button should exist (for top-2 at 76.67%, not top-1 at 60%)
    const approveButtons = screen.getAllByRole('button', { name: /mark topic as complete/i });
    expect(approveButtons).toHaveLength(1);

    await user.click(approveButtons[0]);
    const dialog = await screen.findByRole('dialog');
    await user.click(within(dialog).getByRole('button', { name: /confirm topic completion/i }));

    await waitFor(() =>
      expect(postSpy).toHaveBeenCalledWith(
        '/tutor/courses/batch-completions/assign-1/topics/top-2/approve/',
        { notes: '' }
      )
    );
  });

  it('allows Tutor to toggle Entire Batch scope, view batch student count, create batch project assignment, and view Assignment History', async () => {
    const user = userEvent.setup();
    vi.spyOn(apiClient, 'refreshAccessToken').mockResolvedValue('mock-tutor-token');

    const postSpy = vi.spyOn(api, 'post').mockResolvedValue({ data: { id: 'p-new' } });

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
      if (url === '/tutor/projects/') {
        return { data: { count: 0, results: [] } };
      }
      if (url === '/tutor/projects/assignments/') {
        return { data: { count: 0, results: [] } };
      }
      if (url === '/tutor/projects/assignment-history/') {
        return {
          data: [
            {
              id: 'ba-1',
              project_id: 'p1',
              project_title: 'Legacy Capstone',
              assignment_scope: 'BATCH',
              batch_id: 'b1',
              batch_name: 'CSE Batch A',
              batch_code: 'CSL-CSE-A',
              student_id: null,
              target_name: 'CSE Batch A (CSL-CSE-A)',
              assigned_by_name: 'Tutor One',
              assigned_at: '2026-12-06T10:00:00Z',
              deadline: '2026-12-30T23:59:00Z',
              assigned_students_count: 40,
              submissions_received_count: 15,
              pending_submissions_count: 5,
              reviewed_submissions_count: 10,
              approved_submissions_count: 8,
            },
          ],
        };
      }
      if (url === '/tutor/batches/') {
        return {
          data: [{ id: 'b1', name: 'CSE Batch A', code: 'CSL-CSE-A', students_count: 30 }],
        };
      }
      if (url === '/tutor/students/') {
        return { data: { count: 0, results: [] } };
      }
      return { data: {} };
    });

    window.history.pushState({}, '', '/tutor/projects');
    render(<App />);

    expect(await screen.findByText('Assignment History & Batch Progress')).toBeInTheDocument();
    expect(screen.getByText('Legacy Capstone')).toBeInTheDocument();
    expect(screen.getByText('Entire Batch')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /create & assign project/i }));
    const dialog = await screen.findByRole('dialog');

    await user.click(within(dialog).getByRole('button', { name: /entire batch/i }));
    const batchSelect = within(dialog).getByLabelText(/assign to entire batch/i);
    await user.selectOptions(batchSelect, 'b1');

    expect(await within(dialog).findByText(/eligible active student\(s\)/i)).toBeInTheDocument();
    expect(within(dialog).getByText('30')).toBeInTheDocument();

    await user.type(within(dialog).getByLabelText(/project title/i), 'Distributed Queue');
    await user.type(within(dialog).getByLabelText(/description/i), 'Build worker queue');
    await user.type(within(dialog).getByLabelText(/instructions/i), 'Add retries & tests');

    await user.click(within(dialog).getByRole('button', { name: /create & assign/i }));

    await waitFor(() =>
      expect(postSpy).toHaveBeenCalledWith(
        '/tutor/projects/',
        expect.objectContaining({
          title: 'Distributed Queue',
          assignment_scope: 'BATCH',
          batch_id: 'b1',
          student_id: null,
        })
      )
    );
  });

  it('allows Tutor to assign a batch to a course from Tutor Courses and handles duplicate/validation errors cleanly', async () => {
    const user = userEvent.setup();
    vi.spyOn(apiClient, 'refreshAccessToken').mockResolvedValue('mock-tutor-token');

    const postSpy = vi
      .spyOn(api, 'post')
      .mockRejectedValueOnce({
        isAxiosError: true,
        response: { data: { error: { message: 'This course is already assigned to the selected batch.' } } },
      })
      .mockResolvedValueOnce({ data: { id: 'bca-1', batch: 'b1' } });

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
      if (url === '/tutor/courses/') {
        return {
          data: {
            count: 1,
            results: [
              {
                id: 'course-1',
                title: 'System Design 101',
                description: 'Scalability fundamentals',
                learning_objectives: 'Master distributed systems',
                is_locked: false,
                topics_count: 3,
                assignments_count: 0,
                created_at: '2026-12-01T00:00:00Z',
              },
            ],
          },
        };
      }
      if (url === '/tutor/batches/') {
        return {
          data: [{ id: 'b1', name: 'CSE Batch A', code: 'CSL-CSE-A', students_count: 30 }],
        };
      }
      return { data: {} };
    });

    window.history.pushState({}, '', '/tutor/courses');
    render(<App />);

    expect(await screen.findByText('System Design 101')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /assign batch/i }));
    const dialog = await screen.findByRole('dialog');

    const batchSelect = within(dialog).getByLabelText(/target assigned batch/i);
    await user.selectOptions(batchSelect, 'b1');

    // First submit displays backend validation/duplicate error cleanly inside the modal without closing
    await user.click(within(dialog).getByRole('button', { name: /assign to batch/i }));
    expect(
      await within(dialog).findByText(/this course is already assigned to the selected batch/i)
    ).toBeInTheDocument();

    // Second submit succeeds and calls the exact assign-batch endpoint
    await user.click(within(dialog).getByRole('button', { name: /assign to batch/i }));
    await waitFor(() =>
      expect(postSpy).toHaveBeenLastCalledWith('/tutor/courses/course-1/assign-batch/', {
        batch_id: 'b1',
      })
    );
  });
});
