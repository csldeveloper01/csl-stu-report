import React, { useState } from 'react';
import { Eye, EyeOff, RefreshCw } from 'lucide-react';
import { api, extractApiError } from '../../api/client';
import { useToast } from '../../context/ToastContext';
import { generateSecurePassword } from '../../utils/password';
import { Button } from './Button';
import { Modal } from './Modal';

interface PasswordInputProps extends Omit<React.InputHTMLAttributes<HTMLInputElement>, 'type'> {
  label: string;
  error?: string;
  helperText?: string;
  visible?: boolean;
  onToggleVisibility?: () => void;
}

export const PasswordInput = React.forwardRef<HTMLInputElement, PasswordInputProps>(
  ({ label, error, helperText, visible: controlledVisible, onToggleVisibility, id, className = '', ...props }, ref) => {
    const [internalVisible, setInternalVisible] = useState(false);
    const isVisible = controlledVisible ?? internalVisible;
    const toggle = onToggleVisibility ?? (() => setInternalVisible((v) => !v));
    const inputId = id || props.name;

    return (
      <div className="space-y-1.5">
        <label htmlFor={inputId} className="block text-xs font-medium text-slate-700">
          {label}
        </label>
        <div className="relative">
          <input
            ref={ref}
            id={inputId}
            type={isVisible ? 'text' : 'password'}
            className={`w-full h-10 pl-3 pr-10 rounded-xl border bg-white text-sm text-slate-900 placeholder:text-slate-400 focus:outline-none focus:ring-2 focus:ring-slate-900/15 focus:border-slate-900 transition ${
              error ? 'border-rose-400 focus:border-rose-500 focus:ring-rose-500/15' : 'border-slate-300'
            } ${className}`}
            {...props}
          />
          <button
            type="button"
            onClick={toggle}
            aria-label={isVisible ? `Hide ${label}` : `Show ${label}`}
            className="absolute right-2.5 top-1/2 -translate-y-1/2 p-1 rounded-md text-slate-500 hover:text-slate-800 cursor-pointer"
          >
            {isVisible ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
          </button>
        </div>
        {error ? (
          <p className="text-xs text-rose-600 font-medium">{error}</p>
        ) : helperText ? (
          <p className="text-xs text-slate-500">{helperText}</p>
        ) : null}
      </div>
    );
  }
);
PasswordInput.displayName = 'PasswordInput';

interface PasswordCreationFieldsProps {
  visible: boolean;
  onToggleVisibility: () => void;
  onGenerate: (generated: string) => void;
  passwordError?: string;
  confirmPasswordError?: string;
  passwordFieldProps: React.InputHTMLAttributes<HTMLInputElement>;
  confirmPasswordFieldProps: React.InputHTMLAttributes<HTMLInputElement>;
}

export function PasswordCreationFields({
  visible,
  onToggleVisibility,
  onGenerate,
  passwordError,
  confirmPasswordError,
  passwordFieldProps,
  confirmPasswordFieldProps,
}: PasswordCreationFieldsProps) {
  return (
    <>
      <div className="flex items-center justify-between pt-1">
        <span className="text-xs text-slate-500">Assign an initial password (min 8 characters)</span>
        <Button
          type="button"
          size="sm"
          variant="outline"
          icon={<RefreshCw className="h-3.5 w-3.5" />}
          onClick={() => onGenerate(generateSecurePassword(12))}
        >
          Generate Password
        </Button>
      </div>
      <PasswordInput
        label="Initial Password"
        visible={visible}
        onToggleVisibility={onToggleVisibility}
        error={passwordError}
        {...passwordFieldProps}
      />
      <PasswordInput
        label="Confirm Password"
        visible={visible}
        onToggleVisibility={onToggleVisibility}
        error={confirmPasswordError}
        {...confirmPasswordFieldProps}
      />
    </>
  );
}

interface SetPasswordModalProps {
  open: boolean;
  onClose: () => void;
  accountName: string;
  accountEmail: string;
  roleLabel: string;
  endpoint: string;
  onSuccess: () => void;
}

function SetPasswordForm({
  onClose,
  roleLabel,
  endpoint,
  onSuccess,
}: Pick<SetPasswordModalProps, 'onClose' | 'roleLabel' | 'endpoint' | 'onSuccess'>) {
  const { notify } = useToast();
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [showPasswords, setShowPasswords] = useState(false);
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const handleGenerate = () => {
    const generated = generateSecurePassword(12);
    setNewPassword(generated);
    setConfirmPassword(generated);
    setShowPasswords(true);
    setErrorMsg(null);
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMsg(null);

    if (newPassword.length < 8) {
      setErrorMsg('Password must be at least 8 characters long.');
      return;
    }
    if (newPassword !== confirmPassword) {
      setErrorMsg('Passwords do not match.');
      return;
    }
    if (!confirmed) {
      setErrorMsg('Confirm the password reset before saving.');
      return;
    }

    setBusy(true);
    try {
      const res = await api.post<{ detail?: string }>(endpoint, {
        new_password: newPassword,
        confirm_password: confirmPassword,
      });
      notify(res.data.detail || `${roleLabel} password updated successfully.`, 'success');
      onSuccess();
      onClose();
    } catch (err) {
      const msg = extractApiError(err, 'Failed to update password.');
      setErrorMsg(msg);
      notify(msg, 'error');
    } finally {
      setBusy(false);
    }
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-4">
      {errorMsg && (
        <div role="alert" className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-xs font-medium text-rose-800">
          {errorMsg}
        </div>
      )}

      <div className="flex items-center justify-between">
        <span className="text-xs text-slate-500">Minimum 8 characters; hashed immediately on save.</span>
        <Button type="button" size="sm" variant="outline" onClick={handleGenerate} icon={<RefreshCw className="h-3.5 w-3.5" />}>
          Generate Password
        </Button>
      </div>

      <PasswordInput
        name="reset_new_password"
        label="New Password"
        value={newPassword}
        onChange={(e) => setNewPassword(e.target.value)}
        visible={showPasswords}
        onToggleVisibility={() => setShowPasswords((v) => !v)}
        placeholder="Enter new password"
        autoComplete="new-password"
      />

      <PasswordInput
        name="reset_confirm_password"
        label="Confirm Password"
        value={confirmPassword}
        onChange={(e) => setConfirmPassword(e.target.value)}
        visible={showPasswords}
        onToggleVisibility={() => setShowPasswords((v) => !v)}
        placeholder="Confirm new password"
        autoComplete="new-password"
      />

      <label className="flex items-start gap-2.5 p-3 rounded-xl bg-amber-50 border border-amber-200 text-xs text-amber-900 cursor-pointer">
        <input
          type="checkbox"
          className="mt-0.5"
          checked={confirmed}
          onChange={(e) => setConfirmed(e.target.checked)}
        />
        <span>
          I confirm resetting this user&apos;s password. Their existing sessions will be signed out and the new password takes effect immediately.
        </span>
      </label>

      <div className="flex justify-end gap-2 pt-2">
        <Button variant="outline" type="button" onClick={onClose}>
          Cancel
        </Button>
        <Button type="submit" loading={busy}>
          Save &amp; Reset Password
        </Button>
      </div>
    </form>
  );
}

export function SetPasswordModal({
  open,
  onClose,
  accountName,
  accountEmail,
  roleLabel,
  endpoint,
  onSuccess,
}: SetPasswordModalProps) {
  return (
    <Modal
      open={open}
      onClose={onClose}
      title={`Reset Password — ${roleLabel}`}
      description={`Set a new password for ${accountName} (${accountEmail}).`}
    >
      {open && (
        <SetPasswordForm
          key={endpoint}
          onClose={onClose}
          roleLabel={roleLabel}
          endpoint={endpoint}
          onSuccess={onSuccess}
        />
      )}
    </Modal>
  );
}
