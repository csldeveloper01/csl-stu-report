import { useState } from 'react';
import { useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { z } from 'zod';
import { Link, useNavigate } from 'react-router-dom';
import { api, extractApiError } from '../../api/client';
import { useAuth } from '../../context/AuthContext';
import { useToast } from '../../context/ToastContext';
import { Button } from '../../components/ui/Button';
import { Input } from '../../components/ui/Input';
import { Card, CardContent } from '../../components/ui/Card';
import type { UserRole } from '../../types';

const loginSchema = z.object({
  email: z.string().email('Enter a valid email address.'),
  password: z.string().min(1, 'Password is required.'),
});

type LoginForm = z.infer<typeof loginSchema>;

export function getHomePathForRole(role: UserRole): string {
  switch (role) {
    case 'SUPERUSER':
      return '/admin/dashboard';
    case 'TUTOR':
      return '/tutor/dashboard';
    case 'COLLEGE_ADMIN':
      return '/college-admin/overview';
    case 'STUDENT':
      return '/student/dashboard';
  }
}

export function LoginPage() {
  const { login } = useAuth();
  const { notify } = useToast();
  const navigate = useNavigate();

  const {
    register,
    handleSubmit,
    setError,
    formState: { errors, isSubmitting },
  } = useForm<LoginForm>({ resolver: zodResolver(loginSchema) });

  const onSubmit = async (values: LoginForm) => {
    try {
      const loggedInUser = await login(values.email, values.password);
      if (loggedInUser.must_change_password) {
        navigate('/change-password-required', { replace: true });
      } else {
        navigate(getHomePathForRole(loggedInUser.role), { replace: true });
      }
    } catch (err) {
      const msg = extractApiError(err, 'Invalid credentials.');
      setError('root', { message: msg });
      notify(msg, 'error');
    }
  };

  return (
    <div className="min-h-screen bg-slate-50 flex flex-col items-center justify-center p-4">
      <div className="w-full max-w-md space-y-6">
        <div className="text-center space-y-3">
          <img
            src="/assets/csl-typography.png"
            alt="Creator Space Lab"
            className="h-11 w-auto mx-auto object-contain"
          />
          <div>
            <h1 className="text-xl font-bold text-slate-900 tracking-tight">Academic Progress &amp; Tutor Portal</h1>
            <p className="text-sm text-slate-500 mt-1">Sign in with your institutional CSL account</p>
          </div>
        </div>

        <Card className="shadow-sm">
          <CardContent className="p-6">
            <form onSubmit={handleSubmit(onSubmit)} className="space-y-4" noValidate>
              {errors.root?.message && (
                <div role="alert" className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-xs font-medium text-rose-800">
                  {errors.root.message}
                </div>
              )}

              <Input
                label="Email Address"
                type="email"
                autoComplete="email"
                placeholder="name@college.edu"
                error={errors.email?.message}
                {...register('email')}
              />

              <Input
                label="Password"
                type="password"
                autoComplete="current-password"
                placeholder="Enter your password"
                error={errors.password?.message}
                {...register('password')}
              />

              <div className="flex items-center justify-end">
                <Link to="/forgot-password" className="text-xs font-medium text-[#114b9a] hover:underline">
                  Forgot password?
                </Link>
              </div>

              <Button type="submit" className="w-full" loading={isSubmitting}>
                Sign In
              </Button>
            </form>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}

const resetRequestSchema = z.object({
  email: z.string().email('Enter a valid email address.'),
});

export function ForgotPasswordPage() {
  const { notify } = useToast();
  const [submitted, setSubmitted] = useState(false);
  const {
    register,
    handleSubmit,
    setError,
    formState: { errors, isSubmitting },
  } = useForm<{ email: string }>({ resolver: zodResolver(resetRequestSchema) });

  const onSubmit = async (values: { email: string }) => {
    try {
      await api.post('/auth/password-reset/request/', values);
      setSubmitted(true);
      notify('If an active registered account matches that email, password reset instructions have been queued for delivery.', 'success');
    } catch (err) {
      const msg = extractApiError(err);
      setError('root', { message: msg });
      notify(msg, 'error');
    }
  };

  return (
    <div className="min-h-screen bg-slate-50 flex items-center justify-center p-4">
      <div className="w-full max-w-md space-y-5">
        <div className="text-center">
          <img src="/assets/csl-typography.png" alt="CSL" className="h-10 mx-auto object-contain" />
          <h1 className="mt-3 text-lg font-bold text-slate-900">Reset Password</h1>
        </div>
        <Card>
          <CardContent className="p-6">
            {submitted ? (
              <div className="space-y-4 text-center">
                <p className="text-sm text-slate-700">
                  If an active registered account matches your email address, password reset instructions have been queued for delivery.
                </p>
                <Link to="/login" className="inline-block text-sm font-medium text-[#114b9a] hover:underline">
                  Return to sign in
                </Link>
              </div>
            ) : (
              <form onSubmit={handleSubmit(onSubmit)} className="space-y-4">
                {errors.root?.message && (
                  <div role="alert" className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-xs font-medium text-rose-800">
                    {errors.root.message}
                  </div>
                )}
                <Input label="Account Email" type="email" error={errors.email?.message} {...register('email')} />
                <Button type="submit" className="w-full" loading={isSubmitting}>
                  Send Reset Link
                </Button>
                <div className="text-center">
                  <Link to="/login" className="text-xs text-slate-500 hover:text-slate-900">
                    Back to login
                  </Link>
                </div>
              </form>
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}

const setupSchema = z
  .object({
    new_password: z.string().min(8, 'Password must be at least 8 characters.'),
    confirm_password: z.string().min(8, 'Please confirm your password.'),
  })
  .refine((d) => d.new_password === d.confirm_password, {
    message: 'Passwords do not match.',
    path: ['confirm_password'],
  });

export function SetupPasswordPage() {
  const navigate = useNavigate();
  const { notify } = useToast();
  const [serverError, setServerError] = useState<string | null>(null);
  const params = new URLSearchParams(window.location.search);
  const uid = params.get('uid') || '';
  const token = params.get('token') || '';

  const {
    register,
    handleSubmit,
    formState: { errors, isSubmitting },
  } = useForm<z.infer<typeof setupSchema>>({ resolver: zodResolver(setupSchema) });

  const onSubmit = async (values: z.infer<typeof setupSchema>) => {
    setServerError(null);
    try {
      await api.post('/auth/setup-password/', { uid, token, ...values });
      notify('Registration complete and account activated. Please sign in.', 'success');
      navigate('/login', { replace: true });
    } catch (err) {
      const msg = extractApiError(err, 'Invalid or expired setup link.');
      setServerError(msg);
      notify(msg, 'error');
    }
  };

  return (
    <div className="min-h-screen bg-slate-50 flex items-center justify-center p-4">
      <div className="w-full max-w-md space-y-5">
        <div className="text-center">
          <img src="/assets/csl-typography.png" alt="CSL" className="h-10 mx-auto object-contain" />
          <h1 className="mt-3 text-lg font-bold text-slate-900">Set Your CSL Password</h1>
        </div>
        <Card>
          <CardContent className="p-6">
            {!uid || !token ? (
              <p className="text-sm text-rose-600 text-center">Invalid password setup link. Request a new invitation from your administrator.</p>
            ) : (
              <form onSubmit={handleSubmit(onSubmit)} className="space-y-4">
                {serverError && (
                  <div role="alert" className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-xs font-medium text-rose-800">
                    {serverError}
                  </div>
                )}
                <Input label="New Password" type="password" error={errors.new_password?.message} {...register('new_password')} />
                <Input label="Confirm Password" type="password" error={errors.confirm_password?.message} {...register('confirm_password')} />
                <Button type="submit" className="w-full" loading={isSubmitting}>
                  Activate Account &amp; Save Password
                </Button>
              </form>
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
