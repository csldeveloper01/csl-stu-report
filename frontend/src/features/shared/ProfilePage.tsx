import { useState } from 'react';
import { useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { z } from 'zod';
import { useNavigate } from 'react-router-dom';
import { Pencil } from 'lucide-react';
import { api, extractApiError, setAccessToken } from '../../api/client';
import { useAuth } from '../../context/AuthContext';
import { useToast } from '../../context/ToastContext';
import { Button } from '../../components/ui/Button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '../../components/ui/Card';
import { Input } from '../../components/ui/Input';
import { PageHeader } from '../../components/ui/PageHeader';
import { StatusBadge } from '../../components/ui/Badge';
import { StudentRegNoEditModal } from '../../components/shared/StudentRegNoEditModal';
import { getHomePathForRole } from '../auth/AuthPages';

const changePwdSchema = z
  .object({
    current_password: z.string().min(1, 'Current password is required.'),
    new_password: z.string().min(8, 'New password must be at least 8 characters.'),
    confirm_password: z.string().min(8, 'Please confirm the new password.'),
  })
  .refine((d) => d.new_password === d.confirm_password, {
    message: 'New passwords do not match.',
    path: ['confirm_password'],
  });

export function ChangePasswordForm({ forced = false }: { forced?: boolean }) {
  const { refreshUser, user } = useAuth();
  const { notify } = useToast();
  const navigate = useNavigate();

  const {
    register,
    handleSubmit,
    reset,
    formState: { errors, isSubmitting },
  } = useForm<z.infer<typeof changePwdSchema>>({ resolver: zodResolver(changePwdSchema) });

  const onSubmit = async (values: z.infer<typeof changePwdSchema>) => {
    try {
      const res = await api.post<{ access?: string }>('/auth/change-password/', values);
      if (res.data?.access) {
        setAccessToken(res.data.access);
      }
      const updated = await refreshUser();
      reset();
      notify('Password updated successfully.', 'success');
      if (forced && updated) {
        navigate(getHomePathForRole(updated.role), { replace: true });
      }
    } catch (err) {
      notify(extractApiError(err), 'error');
    }
  };

  return (
    <form onSubmit={handleSubmit(onSubmit)} className="space-y-4 max-w-md">
      <div className="p-3 rounded-xl bg-slate-50 border border-slate-200 text-xs text-slate-600 space-y-1">
        <p className="font-semibold text-slate-800">Password requirements</p>
        <ul className="list-disc pl-4 space-y-0.5">
          <li>Minimum 8 characters</li>
          <li>Cannot be entirely numeric or an easily guessed common password</li>
          <li>New password and confirmation must match</li>
        </ul>
      </div>
      <Input label="Current Password" type="password" error={errors.current_password?.message} {...register('current_password')} />
      <Input label="New Password" type="password" error={errors.new_password?.message} {...register('new_password')} />
      <Input label="Confirm New Password" type="password" error={errors.confirm_password?.message} {...register('confirm_password')} />
      <Button type="submit" loading={isSubmitting}>
        {forced && user ? 'Update Password & Continue' : 'Change Password'}
      </Button>
    </form>
  );
}

export function ForceChangePasswordPage() {
  const { logout } = useAuth();
  return (
    <div className="min-h-screen bg-slate-50 flex items-center justify-center p-4">
      <Card className="w-full max-w-md">
        <CardHeader>
          <CardTitle>Password Update Required</CardTitle>
          <CardDescription>For security, update your password before accessing the platform.</CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          <ChangePasswordForm forced />
          <Button variant="ghost" size="sm" onClick={logout}>
            Sign out
          </Button>
        </CardContent>
      </Card>
    </div>
  );
}

export function ProfilePage() {
  const { user, refreshUser } = useAuth();
  const { notify } = useToast();
  const [regModalOpen, setRegModalOpen] = useState(false);
  const {
    register,
    handleSubmit,
    formState: { errors, isSubmitting },
  } = useForm<{ full_name: string }>({
    defaultValues: { full_name: user?.full_name || '' },
  });

  if (!user) return null;

  const onUpdateProfile = async (values: { full_name: string }) => {
    try {
      await api.patch('/auth/me/', values);
      await refreshUser();
      notify('Profile updated.', 'success');
    } catch (err) {
      notify(extractApiError(err), 'error');
    }
  };

  const ctx = user.organisational_context as Record<string, unknown> | null;

  return (
    <div>
      <PageHeader title="My Profile" description="Manage your personal details and account security." />
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <Card>
          <CardHeader>
            <CardTitle>Account Details</CardTitle>
            <CardDescription>Your identity and organisational scope</CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="flex items-center justify-between text-sm">
              <span className="text-slate-500">Role</span>
              <StatusBadge status={user.role} />
            </div>
            <div className="flex items-center justify-between text-sm">
              <span className="text-slate-500">Email</span>
              <span className="font-medium text-slate-900">{user.email || 'Not provided'}</span>
            </div>
            {ctx && 'registration_number' in ctx && (
              <>
                <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
                  <span className="text-slate-500">Registration No.</span>
                  <div className="flex items-center gap-2">
                    <span className="font-mono font-semibold text-slate-900">{String(ctx.registration_number)}</span>
                    {!ctx.student_reg_no_updated && (
                      <Button
                        size="sm"
                        variant="outline"
                        icon={<Pencil className="h-3.5 w-3.5" />}
                        onClick={() => setRegModalOpen(true)}
                      >
                        Edit Registration Number
                      </Button>
                    )}
                  </div>
                </div>
                {Boolean(ctx.student_reg_no_updated) && (
                  <div className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-600">
                    Your one-time registration number update has been used and is now locked.
                    {ctx.original_registration_number
                      ? ` Original: ${String(ctx.original_registration_number)}.`
                      : ''}
                  </div>
                )}
                <div className="flex items-center justify-between text-sm">
                  <span className="text-slate-500">College</span>
                  <span className="font-medium text-slate-900">{String(ctx.college_name)}</span>
                </div>
                <div className="flex items-center justify-between text-sm">
                  <span className="text-slate-500">Department</span>
                  <span className="font-medium text-slate-900">{String(ctx.department_name)}</span>
                </div>
                <div className="flex items-center justify-between text-sm">
                  <span className="text-slate-500">Permanent Batch</span>
                  <span className="font-medium text-slate-900">
                    {String(ctx.batch_name)} ({String(ctx.batch_code)})
                  </span>
                </div>
              </>
            )}
            {ctx && 'college_code' in ctx && (
              <div className="flex items-center justify-between text-sm">
                <span className="text-slate-500">Assigned College</span>
                <span className="font-medium text-slate-900">
                  {String(ctx.college_name)} ({String(ctx.college_code)})
                </span>
              </div>
            )}
            <form onSubmit={handleSubmit(onUpdateProfile)} className="pt-3 border-t border-slate-100 space-y-3">
              <Input
                label="Full Name"
                error={errors.full_name?.message}
                {...register('full_name', { required: 'Full name is required.' })}
              />
              <Button type="submit" size="sm" loading={isSubmitting}>
                Save Name
              </Button>
            </form>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Change Password</CardTitle>
            <CardDescription>Use a strong password of at least 8 characters</CardDescription>
          </CardHeader>
          <CardContent>
            <ChangePasswordForm />
          </CardContent>
        </Card>
      </div>
      {ctx && 'registration_number' in ctx && (
        <StudentRegNoEditModal
          open={regModalOpen}
          onClose={() => setRegModalOpen(false)}
          currentRegNo={String(ctx.registration_number)}
        />
      )}
    </div>
  );
}
