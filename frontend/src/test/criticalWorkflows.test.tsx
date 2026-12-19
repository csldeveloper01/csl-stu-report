import { describe, expect, it, vi, beforeEach } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import type { AxiosRequestConfig } from 'axios';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { BatchesPage } from '../features/superuser/BatchesPage';
import { SuperuserDashboardPage } from '../features/superuser/SuperuserDashboardPage';
import { ToastProvider } from '../context/ToastContext';
import { api } from '../api/client';

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({
    user: { id: 'su1', full_name: 'Super User', role: 'SUPERUSER', email: 'su@csl.test' },
    loading: false,
  }),
}));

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

describe('Critical Batch Preparation, Activation & Attendance Schedule Workflows', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('allows selecting Batch Opening Date, displays 1 working day & 3/3 pools, and confirms activation', async () => {
    const user = userEvent.setup();
    const getSpy = vi.spyOn(api, 'get').mockImplementation(async (url: string, config?: AxiosRequestConfig) => {
      if (url === '/organisations/batches/') {
        return {
          data: {
            count: 1,
            results: [
              {
                id: 'b1',
                name: 'One Day Batch',
                code: 'OD01',
                college: 'c1',
                college_name: 'Test College',
                department_name: 'CSE',
                timezone: 'Asia/Kolkata',
                timeline_mode: 'TIMELINE_BASED',
                duration_days: 1,
                planned_start_date: null,
                actual_start_date: null,
                end_date: null,
                lifecycle_status: 'INACTIVE',
                is_active: false,
                students_count: 12,
                tutors_count: 1,
              },
            ],
          },
        } as never;
      }
      if (url === '/organisations/colleges/') return { data: { results: [] } } as never;
      if (url === '/organisations/departments/') return { data: { results: [] } } as never;
      if (url === '/organisations/tutors/' || url === '/admin/tutors/') return { data: { results: [] } } as never;
      if (url === '/organisations/batches/b1/preparation/') {
        const startDate = (config?.params as Record<string, string> | undefined)?.start_date || '2026-12-14';
        return {
          data: {
            batch: {
              id: 'b1',
              name: 'One Day Batch',
              code: 'OD01',
              timeline_mode: 'TIMELINE_BASED',
              duration_days: 1,
              planned_start_date: null,
              actual_start_date: null,
              end_date: null,
              lifecycle_status: 'INACTIVE',
              is_active: false,
              students_count: 12,
            },
            assigned_tutors: [],
            requirements: {
              effective_start_date: startDate,
              effective_end_date: startDate,
              working_days: 1,
              daily_leetcode_target: 3,
              daily_hackerrank_target: 3,
              required_leetcode: 3,
              required_hackerrank: 3,
              total_required: 6,
              imported_leetcode: 3,
              imported_hackerrank: 3,
              total_imported: 6,
              is_ready: true,
              shortages: [],
            },
            import_jobs: [],
          },
        } as never;
      }
      if (url === '/tutor/coding/batches/b1/pool/') {
        return {
          data: {
            batch: { id: 'b1', name: 'One Day Batch', code: 'OD01', lifecycle_status: 'INACTIVE' },
            requirements: {
              working_days: 1,
              daily_leetcode_target: 3,
              daily_hackerrank_target: 3,
              required_leetcode: 3,
              required_hackerrank: 3,
              total_required: 6,
              imported_leetcode: 3,
              imported_hackerrank: 3,
              total_imported: 6,
              is_ready: true,
              shortages: [],
            },
            problems: [],
            import_jobs: [],
          },
        } as never;
      }
      if (url === '/admin/attendance/tutor-submissions/') {
        return { data: [] } as never;
      }
      return { data: {} } as never;
    });

    const postSpy = vi.spyOn(api, 'post').mockResolvedValue({ data: { batch: { id: 'b1', lifecycle_status: 'ACTIVE' } } } as never);

    renderWithProviders(<BatchesPage />);

    const prepBtn = await screen.findByRole('button', { name: /prepare \/ activate/i });
    await user.click(prepBtn);

    const openDateInput = await screen.findByLabelText(/batch opening date/i);
    expect(openDateInput).toBeInTheDocument();

    // Change opening date
    fireEvent.change(openDateInput, { target: { value: '2026-12-15' } });

    await waitFor(() => {
      expect(getSpy).toHaveBeenCalledWith('/organisations/batches/b1/preparation/', {
        params: { start_date: '2026-12-15' },
      });
    });

    expect((await screen.findAllByText('3 / 3')).length).toBeGreaterThanOrEqual(2);

    // Click Activate Batch -> opens Confirmation Dialog
    await user.click(screen.getByRole('button', { name: /activate batch/i }));
    expect(await screen.findByText(/confirm batch activation/i)).toBeInTheDocument();
    expect(screen.getByText('12')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /confirm & activate/i }));
    await waitFor(() => {
      expect(postSpy).toHaveBeenCalledWith('/organisations/batches/b1/activate/', {
        actual_start_date: '2026-12-15',
      });
    });
  });

  it('renders Global Attendance Schedule on Superuser Dashboard and saves updated times', async () => {
    const user = userEvent.setup();
    vi.spyOn(api, 'get').mockImplementation(async (url: string) => {
      if (url === '/admin/overview/') {
        return {
          data: {
            metrics: {
              colleges_total: 1,
              colleges_active: 1,
              departments_total: 1,
              batches_total: 1,
              batches_active: 1,
              students_total: 10,
              students_active: 10,
              tutors_total: 1,
              tutors_active: 1,
              college_admins_total: 0,
            },
            recent_imports: [],
            recent_audit_logs: [],
          },
        } as never;
      }
      if (url === '/attendance/schedule/') {
        return {
          data: {
            morning_open_time: '08:30',
            morning_close_time: '12:00',
            afternoon_open_time: '13:00',
            afternoon_close_time: '18:00',
          },
        } as never;
      }
      if (url === '/admin/attendance/tutor-submissions/') {
        return { data: [] } as never;
      }
      return { data: {} } as never;
    });
    const putSpy = vi.spyOn(api, 'put').mockResolvedValue({
      data: {
        morning_open_time: '09:00',
        morning_close_time: '12:00',
        afternoon_open_time: '13:30',
        afternoon_close_time: '18:00',
      },
    } as never);

    renderWithProviders(<SuperuserDashboardPage />);

    expect(await screen.findByText(/global attendance schedule/i)).toBeInTheDocument();
    const mOpen = await screen.findByLabelText(/morning opens at/i);
    const aOpen = await screen.findByLabelText(/afternoon opens at/i);
    expect(mOpen).toHaveValue('08:30');
    expect(aOpen).toHaveValue('13:00');

    await user.clear(mOpen);
    await user.type(mOpen, '09:00');
    await user.click(screen.getByRole('button', { name: /save schedule/i }));

    await waitFor(() => {
      expect(putSpy).toHaveBeenCalledWith('/attendance/schedule/', {
        morning_open_time: '09:00',
        morning_close_time: '12:00',
        afternoon_open_time: '13:00',
        afternoon_close_time: '18:00',
      });
    });
  });
});
