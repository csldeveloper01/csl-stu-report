import { useRef, useState } from 'react';
import { AlertCircle, CheckCircle2, FileUp, RotateCcw, Trash2, UploadCloud } from 'lucide-react';
import { Button } from './Button';

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export interface DragDropFileUploadProps {
  label?: string;
  hint?: string;
  accept?: string;
  allowedExtensions?: string[];
  maxSizeMb?: number;
  multiple?: boolean;
  capture?: 'user' | 'environment';
  files: File[];
  onFilesChange: (files: File[]) => void;
  progress?: number | null;
  status?: 'idle' | 'uploading' | 'success' | 'error';
  statusMessage?: string;
  onRetry?: () => void;
  disabled?: boolean;
}

export function DragDropFileUpload({
  label,
  hint,
  accept,
  allowedExtensions,
  maxSizeMb = 10,
  multiple = false,
  capture,
  files,
  onFilesChange,
  progress = null,
  status = 'idle',
  statusMessage,
  onRetry,
  disabled = false,
}: DragDropFileUploadProps) {
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [dragging, setDragging] = useState(false);
  const [validationError, setValidationError] = useState('');

  const validateAndSelect = (incoming: FileList | File[]) => {
    setValidationError('');
    const list = Array.from(incoming);
    if (list.length === 0) return;

    const chosen = multiple ? list : [list[0]];
    const maxBytes = maxSizeMb * 1024 * 1024;
    const valid: File[] = [];

    for (const f of chosen) {
      if (f.size === 0) {
        setValidationError(`File "${f.name}" is empty.`);
        return;
      }
      if (f.size > maxBytes) {
        setValidationError(`File "${f.name}" exceeds the ${maxSizeMb} MB limit.`);
        return;
      }
      if (allowedExtensions && allowedExtensions.length > 0) {
        const ext = f.name.split('.').pop()?.toLowerCase() || '';
        if (!allowedExtensions.includes(ext)) {
          setValidationError(
            `Unsupported file "${f.name}". Allowed: ${allowedExtensions.map((e) => `.${e}`).join(', ')}.`
          );
          return;
        }
      }
      valid.push(f);
    }

    onFilesChange(valid);
  };

  const openPicker = () => {
    if (!disabled) inputRef.current?.click();
  };

  return (
    <div className="space-y-2">
      {label && <label className="block text-xs font-medium text-slate-700">{label}</label>}
      <div
        role="button"
        tabIndex={disabled ? -1 : 0}
        aria-label={label || 'File upload dropzone'}
        aria-disabled={disabled}
        onClick={openPicker}
        onKeyDown={(e) => {
          if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault();
            openPicker();
          }
        }}
        onDragEnter={(e) => {
          e.preventDefault();
          e.stopPropagation();
          if (!disabled) setDragging(true);
        }}
        onDragOver={(e) => {
          e.preventDefault();
          e.stopPropagation();
          if (!disabled) setDragging(true);
        }}
        onDragLeave={(e) => {
          e.preventDefault();
          e.stopPropagation();
          setDragging(false);
        }}
        onDrop={(e) => {
          e.preventDefault();
          e.stopPropagation();
          setDragging(false);
          if (!disabled && e.dataTransfer?.files) {
            validateAndSelect(e.dataTransfer.files);
          }
        }}
        className={`rounded-xl border-2 border-dashed p-4 text-center transition cursor-pointer focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-slate-900 ${
          disabled
            ? 'border-slate-200 bg-slate-100 opacity-60 cursor-not-allowed'
            : dragging
              ? 'border-indigo-500 bg-indigo-50/70'
              : 'border-slate-300 bg-slate-50/60 hover:border-slate-400 hover:bg-slate-50'
        }`}
      >
        <input
          ref={inputRef}
          type="file"
          accept={accept}
          multiple={multiple}
          capture={capture}
          disabled={disabled}
          className="sr-only"
          onChange={(e) => {
            if (e.target.files) validateAndSelect(e.target.files);
            e.target.value = '';
          }}
        />
        <UploadCloud className={`mx-auto h-7 w-7 ${dragging ? 'text-indigo-600' : 'text-slate-400'}`} />
        <p className="mt-1.5 text-xs font-medium text-slate-800">
          Drag &amp; drop {multiple ? 'files' : 'a file'} here, or{' '}
          <span className="text-[#114b9a] underline">browse</span>
        </p>
        {hint && <p className="mt-0.5 text-[11px] text-slate-500">{hint}</p>}
      </div>

      {validationError && (
        <div className="flex items-center gap-1.5 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">
          <AlertCircle className="h-3.5 w-3.5 shrink-0" />
          <span>{validationError}</span>
        </div>
      )}

      {files.length > 0 && (
        <div className="space-y-1.5">
          {files.map((f) => (
            <div
              key={`${f.name}-${f.size}`}
              className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs"
            >
              <div className="flex items-center gap-2 min-w-0">
                <FileUp className="h-4 w-4 shrink-0 text-slate-500" />
                <span className="truncate font-medium text-slate-800">{f.name}</span>
                <span className="shrink-0 text-slate-400">({formatBytes(f.size)})</span>
              </div>
              <div className="flex items-center gap-1.5">
                {status === 'error' && onRetry && (
                  <Button type="button" size="sm" variant="outline" onClick={onRetry} icon={<RotateCcw className="h-3 w-3" />}>
                    Retry
                  </Button>
                )}
                <Button
                  type="button"
                  size="sm"
                  variant="ghost"
                  disabled={status === 'uploading'}
                  onClick={() => {
                    setValidationError('');
                    onFilesChange([]);
                  }}
                  icon={<Trash2 className="h-3.5 w-3.5 text-slate-500" />}
                >
                  Remove
                </Button>
              </div>
            </div>
          ))}
        </div>
      )}

      {typeof progress === 'number' && status === 'uploading' && (
        <div className="space-y-1">
          <div className="h-1.5 w-full overflow-hidden rounded-full bg-slate-200">
            <div className="h-full bg-[#114b9a] transition-all" style={{ width: `${Math.min(100, Math.max(0, progress))}%` }} />
          </div>
          <p className="text-[11px] text-slate-500">Uploading... {progress}%</p>
        </div>
      )}

      {status === 'success' && statusMessage && (
        <div className="flex items-center gap-1.5 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800">
          <CheckCircle2 className="h-3.5 w-3.5 shrink-0" />
          <span>{statusMessage}</span>
        </div>
      )}

      {status === 'error' && statusMessage && (
        <div className="flex items-center gap-1.5 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">
          <AlertCircle className="h-3.5 w-3.5 shrink-0" />
          <span>{statusMessage}</span>
        </div>
      )}
    </div>
  );
}
