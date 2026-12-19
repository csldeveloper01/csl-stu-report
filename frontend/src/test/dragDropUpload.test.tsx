import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { DragDropFileUpload } from '../components/ui/DragDropFileUpload';
import { TutorSelfAttendancePage } from '../features/tutor/TutorSelfAttendancePage';
import { ToastProvider } from '../context/ToastContext';
import { api } from '../api/client';

describe('DragDropFileUpload Component', () => {
  it('supports drag-and-drop selection, click-to-browse, validation, and retry', async () => {
    const user = userEvent.setup();
    const onFilesChange = vi.fn();
    const onRetry = vi.fn();

    const { rerender } = render(
      <DragDropFileUpload
        label="Upload Evidence"
        accept=".jpg,.png"
        allowedExtensions={['jpg', 'png']}
        maxSizeMb={1}
        files={[]}
        onFilesChange={onFilesChange}
      />
    );

    const dropzone = screen.getByRole('button', { name: /upload evidence/i });

    // Reject invalid extension on drop
    const badFile = new File(['hello'], 'notes.txt', { type: 'text/plain' });
    fireEvent.drop(dropzone, { dataTransfer: { files: [badFile] } });
    expect(await screen.findByText(/unsupported file/i)).toBeInTheDocument();
    expect(onFilesChange).not.toHaveBeenCalled();

    // Reject oversized file
    const bigFile = new File([new Uint8Array(2 * 1024 * 1024)], 'big.png', { type: 'image/png' });
    fireEvent.drop(dropzone, { dataTransfer: { files: [bigFile] } });
    expect(await screen.findByText(/exceeds the 1 mb limit/i)).toBeInTheDocument();

    // Accept valid dropped file
    const okFile = new File(['imgdata'], 'photo.jpg', { type: 'image/jpeg' });
    fireEvent.drop(dropzone, { dataTransfer: { files: [okFile] } });
    expect(onFilesChange).toHaveBeenCalledWith([okFile]);

    // Render error state with retry
    rerender(
      <DragDropFileUpload
        label="Upload Evidence"
        accept=".jpg,.png"
        allowedExtensions={['jpg', 'png']}
        maxSizeMb={1}
        files={[okFile]}
        onFilesChange={onFilesChange}
        status="error"
        statusMessage="Upload failed."
        onRetry={onRetry}
      />
    );
    expect(screen.getByText('photo.jpg')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /retry/i }));
    expect(onRetry).toHaveBeenCalled();
  });

  it('renders TutorSelfAttendancePage without crashing when /tutor/courses/ returns paginated object', async () => {
    vi.spyOn(api, 'get').mockImplementation(async (url: string) => {
      if (url === '/tutor/batches/') {
        return { data: [{ id: 'b1', name: 'Batch A', code: 'BA01' }] } as never;
      }
      if (url === '/tutor/courses/') {
        return {
          data: {
            count: 1,
            results: [{ id: 'c1', title: 'DSA Course', topics: [{ id: 't1', title: 'Arrays' }] }],
          },
        } as never;
      }
      if (url === '/tutor/attendance/submissions/') {
        return { data: [] } as never;
      }
      return { data: {} } as never;
    });

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <ToastProvider>
          <MemoryRouter>
            <TutorSelfAttendancePage />
          </MemoryRouter>
        </ToastProvider>
      </QueryClientProvider>
    );

    expect(await screen.findByText('DSA Course')).toBeInTheDocument();
    expect(screen.getByText(/daily attendance & activity plan/i)).toBeInTheDocument();
  });

  it('allows selecting multiple subtopics across parent topics, deselecting, and selecting No Batch', async () => {
    vi.spyOn(api, 'get').mockImplementation(async (url: string) => {
      if (url === '/tutor/batches/') {
        return {
          data: {
            count: 1,
            results: [{ id: 'b1', name: 'Batch A', code: 'BA-1', timezone: 'Asia/Kolkata' }],
          },
        } as never;
      }
      if (url === '/tutor/courses/') {
        return {
          data: {
            count: 1,
            results: [{ id: 'c1', title: 'DSA Course' }],
          },
        } as never;
      }
      if (url === '/tutor/courses/c1/') {
        return {
          data: {
            id: 'c1',
            title: 'DSA Course',
            topics: [
              { id: 't1', title: 'Arrays', subtopics: [{ id: 'st1', title: 'Two Pointers' }] },
              { id: 't2', title: 'Trees', subtopics: [{ id: 'st2', title: 'BFS' }] },
            ],
          },
        } as never;
      }
      if (url === '/tutor/attendance/submissions/') {
        return { data: [] } as never;
      }
      return { data: {} } as never;
    });

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <ToastProvider>
          <MemoryRouter>
            <TutorSelfAttendancePage />
          </MemoryRouter>
        </ToastProvider>
      </QueryClientProvider>
    );

    const courseSelect = await screen.findByLabelText(/assigned course/i);
    fireEvent.change(courseSelect, { target: { value: 'c1' } });

    const st1 = (await screen.findByLabelText('Two Pointers')) as HTMLInputElement;
    const st2 = (await screen.findByLabelText('BFS')) as HTMLInputElement;
    expect(st1.checked).toBe(false);
    expect(st2.checked).toBe(false);

    fireEvent.click(st1);
    fireEvent.click(st2);
    expect(st1.checked).toBe(true);
    expect(st2.checked).toBe(true);
    expect(screen.getByText(/Select Subtopics \(2 selected\)/i)).toBeInTheDocument();

    fireEvent.click(st1);
    expect(st1.checked).toBe(false);
    expect(st2.checked).toBe(true);
    expect(screen.getByText(/Select Subtopics \(1 selected\)/i)).toBeInTheDocument();

    const batchSelect = screen.getByLabelText(/assigned batch/i);
    fireEvent.change(batchSelect, { target: { value: '__NO_BATCH__' } });
    expect(screen.queryByLabelText(/assigned course/i)).not.toBeInTheDocument();
  });
});
