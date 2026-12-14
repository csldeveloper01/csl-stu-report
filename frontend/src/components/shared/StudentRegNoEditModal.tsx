import { useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { AlertTriangle } from 'lucide-react';
import { api, extractApiError } from '../../api/client';
import { useAuth } from '../../context/AuthContext';
import { useToast } from '../../context/ToastContext';
import { Button } from '../ui/Button';
import { Input } from '../ui/Input';
import { Modal } from '../ui/Modal';

export function StudentRegNoEditModal({
  open,
  onClose,
  currentRegNo,
}: {
  open: boolean;
  onClose: () => void;
  currentRegNo: string;
}) {
  const { refreshUser } = useAuth();
  const { notify } = useToast();
  const qc = useQueryClient();
  const [newRegNo, setNewRegNo] = useState('');
  const [confirming, setConfirming] = useState(false);
  const [errorMsg, setErrorMsg] = useState('');

  const normalized = newRegNo.trim().toUpperCase().replace(/\s+/g, '');

  const resetAndClose = () => {
    setNewRegNo('');
    setConfirming(false);
    setErrorMsg('');
    onClose();
  };

  const mutation = useMutation({
    mutationFn: async () =>
      (await api.post('/student/update-registration-number/', { registration_number: normalized })).data,
    onSuccess: async () => {
      await refreshUser();
      qc.invalidateQueries({ queryKey: ['student-dashboard'] });
      notify('Registration number updated. Your one-time edit has been used.', 'success');
      resetAndClose();
    },
    onError: (err) => {
      const msg = extractApiError(err);
      setErrorMsg(msg);
      setConfirming(false);
      notify(msg, 'error');
    },
  });

  const handleContinue = () => {
    setErrorMsg('');
    if (!normalized || normalized.length < 4) {
      setErrorMsg('Registration number must contain at least 4 characters.');
      return;
    }
    if (normalized === currentRegNo.toUpperCase()) {
      setErrorMsg('New registration number must be different from your current registration number.');
      return;
    }
    setConfirming(true);
  };

  return (
    <Modal
      open={open}
      onClose={() => {
        if (!mutation.isPending) resetAndClose();
      }}
      title={confirming ? 'Confirm Registration Number Change' : 'Edit Registration Number'}
      description="You can update your registration number only once. After saving, this option will be permanently disabled."
    >
      {!confirming ? (
        <div className="space-y-4">
          <div className="rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900 flex items-start gap-2">
            <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5" />
            <div>
              <p className="font-semibold">One-Time Self-Service Update</p>
              <p className="mt-0.5">
                Current Registration Number: <strong className="font-mono">{currentRegNo}</strong>. Once updated, only an administrator can make further corrections.
              </p>
            </div>
          </div>

          {errorMsg && (
            <div className="rounded-xl border border-rose-200 bg-rose-50 p-3 text-xs text-rose-800">{errorMsg}</div>
          )}

          <Input
            label="New Registration Number *"
            placeholder="e.g. 26CS1049"
            value={newRegNo}
            onChange={(e) => {
              setNewRegNo(e.target.value);
              setErrorMsg('');
            }}
          />
          {normalized && (
            <p className="text-xs text-slate-500">
              Normalized value: <strong className="font-mono text-slate-800">{normalized}</strong>
            </p>
          )}

          <div className="flex justify-end gap-2 pt-2">
            <Button variant="outline" type="button" onClick={resetAndClose}>
              Cancel
            </Button>
            <Button type="button" onClick={handleContinue} disabled={!normalized}>
              Continue
            </Button>
          </div>
        </div>
      ) : (
        <div className="space-y-4">
          <div className="rounded-xl border border-slate-200 bg-slate-50 p-3.5 space-y-2 text-xs">
            <div className="flex justify-between">
              <span className="text-slate-500">Current Registration Number</span>
              <strong className="font-mono text-slate-900">{currentRegNo}</strong>
            </div>
            <div className="flex justify-between">
              <span className="text-slate-500">Proposed Registration Number</span>
              <strong className="font-mono text-indigo-700">{normalized}</strong>
            </div>
          </div>
          <p className="text-xs text-slate-600">
            Please confirm that <strong className="font-mono">{normalized}</strong> is accurate. You will not be able to edit it again.
          </p>
          <div className="flex justify-end gap-2 pt-2">
            <Button
              variant="outline"
              type="button"
              disabled={mutation.isPending}
              onClick={() => setConfirming(false)}
            >
              Go Back
            </Button>
            <Button
              variant="danger"
              type="button"
              loading={mutation.isPending}
              onClick={() => mutation.mutate()}
            >
              Confirm Update
            </Button>
          </div>
        </div>
      )}
    </Modal>
  );
}
