import { useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { z } from 'zod';
import { Link, useNavigate } from 'react-router-dom';
import { extractApiError } from '../../api/client';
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

export function ForgotPasswordPage() {
  return (
    <div className="min-h-screen bg-slate-50 flex items-center justify-center p-4">
      <div className="w-full max-w-md space-y-5">
        <div className="text-center">
          <img src="/assets/csl-typography.png" alt="CSL" className="h-10 mx-auto object-contain" />
          <h1 className="mt-3 text-lg font-bold text-slate-900">Password Assistance</h1>
        </div>
        <Card>
          <CardContent className="p-6 space-y-4 text-center">
            <div className="p-3.5 rounded-xl bg-slate-50 border border-slate-200 text-sm text-slate-700">
              Self-service email password reset is currently disabled. Please contact your institutional{' '}
              <strong className="text-slate-900">Super Admin</strong> to reset your password directly.
            </div>
            <Link to="/login" className="inline-block text-sm font-medium text-[#114b9a] hover:underline">
              Return to sign in
            </Link>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}

export function SetupPasswordPage() {
  return (
    <div className="min-h-screen bg-slate-50 flex items-center justify-center p-4">
      <div className="w-full max-w-md space-y-5">
        <div className="text-center">
          <img src="/assets/csl-typography.png" alt="CSL" className="h-10 mx-auto object-contain" />
          <h1 className="mt-3 text-lg font-bold text-slate-900">Account Password Setup</h1>
        </div>
        <Card>
          <CardContent className="p-6 space-y-4 text-center">
            <div className="p-3.5 rounded-xl bg-slate-50 border border-slate-200 text-sm text-slate-700">
              Email-based password setup links are currently disabled. Sign in with the credentials assigned by your{' '}
              <strong className="text-slate-900">Super Admin</strong> (or your student default password), or contact your Super Admin for assistance.
            </div>
            <Link to="/login" className="inline-block text-sm font-medium text-[#114b9a] hover:underline">
              Go to sign in
            </Link>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
