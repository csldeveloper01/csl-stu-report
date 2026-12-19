import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { DragDropFileUpload } from '../components/ui/DragDropFileUpload';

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
});
