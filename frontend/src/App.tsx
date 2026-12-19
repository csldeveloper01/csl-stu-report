import React, { Suspense, lazy } from 'react';
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { AuthProvider, useAuth } from './context/AuthContext';
import { ToastProvider } from './context/ToastContext';
import { AppShell } from './components/layout/AppShell';
import { LoadingState } from './components/ui/States';
import type { UserRole } from './types';

import {
  ForgotPasswordPage,
  getHomePathForRole,
  LoginPage,
  SetupPasswordPage,
} from './features/auth/AuthPages';
import { ForceChangePasswordPage, ProfilePage } from './features/shared/ProfilePage';

const SuperuserDashboardPage = lazy(() => import('./features/superuser/SuperuserDashboardPage').then((m) => ({ default: m.SuperuserDashboardPage })));
const CollegesPage = lazy(() => import('./features/superuser/CollegesPage').then((m) => ({ default: m.CollegesPage })));
const DepartmentsPage = lazy(() => import('./features/superuser/DepartmentsPage').then((m) => ({ default: m.DepartmentsPage })));
const BatchesPage = lazy(() => import('./features/superuser/BatchesPage').then((m) => ({ default: m.BatchesPage })));
const StudentsPage = lazy(() => import('./features/superuser/StudentsPage').then((m) => ({ default: m.StudentsPage })));
const TutorsPage = lazy(() => import('./features/superuser/TutorsPage').then((m) => ({ default: m.TutorsPage })));
const SuperuserTutorAttendancePage = lazy(() => import('./features/superuser/SuperuserTutorAttendancePage').then((m) => ({ default: m.SuperuserTutorAttendancePage })));
const CollegeAdminsPage = lazy(() => import('./features/superuser/CollegeAdminsPage').then((m) => ({ default: m.CollegeAdminsPage })));
const SuperAdminsPage = lazy(() => import('./features/superuser/SuperAdminsPage').then((m) => ({ default: m.SuperAdminsPage })));
const StudentImportPage = lazy(() => import('./features/superuser/StudentImportPage').then((m) => ({ default: m.StudentImportPage })));
const AuditLogsPage = lazy(() => import('./features/superuser/AuditLogsPage').then((m) => ({ default: m.AuditLogsPage })));

const StudentDashboardPage = lazy(() => import('./features/student/StudentDashboardPage').then((m) => ({ default: m.StudentDashboardPage })));
const StudentDailyCodingPage = lazy(() => import('./features/student/StudentDailyCodingPage').then((m) => ({ default: m.StudentDailyCodingPage })));
const StudentCalendarPage = lazy(() => import('./features/student/StudentCalendarPage').then((m) => ({ default: m.StudentCalendarPage })));
const StudentProjectsPage = lazy(() => import('./features/student/StudentProjectsPage').then((m) => ({ default: m.StudentProjectsPage })));
const StudentCoursesPage = lazy(() => import('./features/student/StudentCoursesPage').then((m) => ({ default: m.StudentCoursesPage })));
const StudentCourseDetailPage = lazy(() => import('./features/student/StudentCoursesPage').then((m) => ({ default: m.StudentCourseDetailPage })));

const TutorDashboardPage = lazy(() => import('./features/tutor/TutorDashboardPage').then((m) => ({ default: m.TutorDashboardPage })));
const TutorBatchesPage = lazy(() => import('./features/tutor/TutorBatchesPage').then((m) => ({ default: m.TutorBatchesPage })));
const TutorStudentsPage = lazy(() => import('./features/tutor/TutorStudentsPage').then((m) => ({ default: m.TutorStudentsPage })));
const TutorStudentDetailPage = lazy(() => import('./features/tutor/TutorStudentsPage').then((m) => ({ default: m.TutorStudentDetailPage })));
const TutorCoursesPage = lazy(() => import('./features/tutor/TutorCoursesPage').then((m) => ({ default: m.TutorCoursesPage })));
const TutorCourseBuilderPage = lazy(() => import('./features/tutor/TutorCoursesPage').then((m) => ({ default: m.TutorCourseBuilderPage })));
const TutorProjectsPage = lazy(() => import('./features/tutor/TutorProjectsPage').then((m) => ({ default: m.TutorProjectsPage })));
const TutorDailyCodingPage = lazy(() => import('./features/tutor/TutorDailyCodingPage').then((m) => ({ default: m.TutorDailyCodingPage })));
const TutorProblemPoolPage = lazy(() => import('./features/tutor/TutorProblemPoolPage').then((m) => ({ default: m.TutorProblemPoolPage })));
const TutorAttendancePage = lazy(() => import('./features/tutor/TutorAttendancePage').then((m) => ({ default: m.TutorAttendancePage })));
const TutorSelfAttendancePage = lazy(() => import('./features/tutor/TutorSelfAttendancePage').then((m) => ({ default: m.TutorSelfAttendancePage })));
const TutorAssessmentsPage = lazy(() => import('./features/tutor/TutorAssessmentsPage').then((m) => ({ default: m.TutorAssessmentsPage })));
const TutorReviewsPage = lazy(() => import('./features/tutor/TutorReviewsPage').then((m) => ({ default: m.TutorReviewsPage })));

const CollegeAdminOverviewPage = lazy(() => import('./features/collegeAdmin/CollegeAdminOverviewPage').then((m) => ({ default: m.CollegeAdminOverviewPage })));
const CollegeAdminBatchesPage = lazy(() => import('./features/collegeAdmin/CollegeAdminDirectoryPages').then((m) => ({ default: m.CollegeAdminBatchesPage })));
const CollegeAdminDepartmentsPage = lazy(() => import('./features/collegeAdmin/CollegeAdminDirectoryPages').then((m) => ({ default: m.CollegeAdminDepartmentsPage })));
const CollegeAdminStudentsPage = lazy(() => import('./features/collegeAdmin/CollegeAdminDirectoryPages').then((m) => ({ default: m.CollegeAdminStudentsPage })));
const CollegeAdminStudentDetailPage = lazy(() => import('./features/collegeAdmin/CollegeAdminDirectoryPages').then((m) => ({ default: m.CollegeAdminStudentDetailPage })));
const CollegeAdminCodingAnalyticsPage = lazy(() => import('./features/collegeAdmin/CollegeAdminAnalyticsPages').then((m) => ({ default: m.CollegeAdminCodingAnalyticsPage })));
const CollegeAdminProjectAnalyticsPage = lazy(() => import('./features/collegeAdmin/CollegeAdminAnalyticsPages').then((m) => ({ default: m.CollegeAdminProjectAnalyticsPage })));
const CollegeAdminCourseAnalyticsPage = lazy(() => import('./features/collegeAdmin/CollegeAdminAnalyticsPages').then((m) => ({ default: m.CollegeAdminCourseAnalyticsPage })));
const CollegeAdminReportsPage = lazy(() => import('./features/collegeAdmin/CollegeAdminAnalyticsPages').then((m) => ({ default: m.CollegeAdminReportsPage })));
const CollegeAdminAssessmentsPage = lazy(() => import('./features/collegeAdmin/CollegeAdminAssessmentsPage').then((m) => ({ default: m.CollegeAdminAssessmentsPage })));

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: 1,
      staleTime: 20_000,
      refetchOnWindowFocus: false,
    },
  },
});

function RoleRedirect() {
  const { user, loading } = useAuth();
  if (loading) return <div className="p-8"><LoadingState message="Restoring session..." /></div>;
  if (!user) return <Navigate to="/login" replace />;
  if (user.must_change_password) return <Navigate to="/change-password-required" replace />;
  return <Navigate to={getHomePathForRole(user.role)} replace />;
}

function ProtectedRoleRoute({ role, children }: { role: UserRole; children: React.ReactNode }) {
  const { user, loading } = useAuth();
  if (loading) return <div className="p-8"><LoadingState message="Verifying access..." /></div>;
  if (!user) return <Navigate to="/login" replace />;
  if (user.must_change_password) return <Navigate to="/change-password-required" replace />;
  if (user.role !== role) return <Navigate to={getHomePathForRole(user.role)} replace />;
  return (
    <AppShell>
      <Suspense fallback={<LoadingState message="Loading page..." />}>
        {children}
      </Suspense>
    </AppShell>
  );
}

export function AppRoutes() {
  const { user, loading } = useAuth();

  return (
    <Routes>
      <Route path="/" element={<RoleRedirect />} />
      <Route
        path="/login"
        element={loading ? <div className="p-8"><LoadingState /></div> : user ? <RoleRedirect /> : <LoginPage />}
      />
      <Route path="/forgot-password" element={<ForgotPasswordPage />} />
      <Route path="/setup-password" element={<SetupPasswordPage />} />
      <Route
        path="/change-password-required"
        element={
          loading ? (
            <div className="p-8"><LoadingState /></div>
          ) : !user ? (
            <Navigate to="/login" replace />
          ) : (
            <ForceChangePasswordPage />
          )
        }
      />

      {/* Superuser */}
      <Route path="/admin/dashboard" element={<ProtectedRoleRoute role="SUPERUSER"><SuperuserDashboardPage /></ProtectedRoleRoute>} />
      <Route path="/admin/colleges" element={<ProtectedRoleRoute role="SUPERUSER"><CollegesPage /></ProtectedRoleRoute>} />
      <Route path="/admin/departments" element={<ProtectedRoleRoute role="SUPERUSER"><DepartmentsPage /></ProtectedRoleRoute>} />
      <Route path="/admin/batches" element={<ProtectedRoleRoute role="SUPERUSER"><BatchesPage /></ProtectedRoleRoute>} />
      <Route path="/admin/students" element={<ProtectedRoleRoute role="SUPERUSER"><StudentsPage /></ProtectedRoleRoute>} />
      <Route path="/admin/tutors" element={<ProtectedRoleRoute role="SUPERUSER"><TutorsPage /></ProtectedRoleRoute>} />
      <Route path="/admin/tutor-attendance" element={<ProtectedRoleRoute role="SUPERUSER"><SuperuserTutorAttendancePage /></ProtectedRoleRoute>} />
      <Route path="/admin/college-admins" element={<ProtectedRoleRoute role="SUPERUSER"><CollegeAdminsPage /></ProtectedRoleRoute>} />
      <Route path="/admin/super-admins" element={<ProtectedRoleRoute role="SUPERUSER"><SuperAdminsPage /></ProtectedRoleRoute>} />
      <Route path="/admin/imports" element={<ProtectedRoleRoute role="SUPERUSER"><StudentImportPage /></ProtectedRoleRoute>} />
      <Route path="/admin/audit" element={<ProtectedRoleRoute role="SUPERUSER"><AuditLogsPage /></ProtectedRoleRoute>} />
      <Route path="/admin/profile" element={<ProtectedRoleRoute role="SUPERUSER"><ProfilePage /></ProtectedRoleRoute>} />

      {/* Tutor */}
      <Route path="/tutor/dashboard" element={<ProtectedRoleRoute role="TUTOR"><TutorDashboardPage /></ProtectedRoleRoute>} />
      <Route path="/tutor/batches" element={<ProtectedRoleRoute role="TUTOR"><TutorBatchesPage /></ProtectedRoleRoute>} />
      <Route path="/tutor/students" element={<ProtectedRoleRoute role="TUTOR"><TutorStudentsPage /></ProtectedRoleRoute>} />
      <Route path="/tutor/students/:studentId" element={<ProtectedRoleRoute role="TUTOR"><TutorStudentDetailPage /></ProtectedRoleRoute>} />
      <Route path="/tutor/courses" element={<ProtectedRoleRoute role="TUTOR"><TutorCoursesPage /></ProtectedRoleRoute>} />
      <Route path="/tutor/courses/:courseId" element={<ProtectedRoleRoute role="TUTOR"><TutorCourseBuilderPage /></ProtectedRoleRoute>} />
      <Route path="/tutor/projects" element={<ProtectedRoleRoute role="TUTOR"><TutorProjectsPage /></ProtectedRoleRoute>} />
      <Route path="/tutor/coding" element={<ProtectedRoleRoute role="TUTOR"><TutorDailyCodingPage /></ProtectedRoleRoute>} />
      <Route path="/tutor/problems" element={<ProtectedRoleRoute role="TUTOR"><TutorProblemPoolPage /></ProtectedRoleRoute>} />
      <Route path="/tutor/attendance" element={<ProtectedRoleRoute role="TUTOR"><TutorAttendancePage /></ProtectedRoleRoute>} />
      <Route path="/tutor/tutor-attendance" element={<ProtectedRoleRoute role="TUTOR"><TutorSelfAttendancePage /></ProtectedRoleRoute>} />
      <Route path="/tutor/assessments" element={<ProtectedRoleRoute role="TUTOR"><TutorAssessmentsPage /></ProtectedRoleRoute>} />
      <Route path="/tutor/reviews" element={<ProtectedRoleRoute role="TUTOR"><TutorReviewsPage /></ProtectedRoleRoute>} />
      <Route path="/tutor/profile" element={<ProtectedRoleRoute role="TUTOR"><ProfilePage /></ProtectedRoleRoute>} />

      {/* College Admin */}
      <Route path="/college-admin/overview" element={<ProtectedRoleRoute role="COLLEGE_ADMIN"><CollegeAdminOverviewPage /></ProtectedRoleRoute>} />
      <Route path="/college-admin/departments" element={<ProtectedRoleRoute role="COLLEGE_ADMIN"><CollegeAdminDepartmentsPage /></ProtectedRoleRoute>} />
      <Route path="/college-admin/batches" element={<ProtectedRoleRoute role="COLLEGE_ADMIN"><CollegeAdminBatchesPage /></ProtectedRoleRoute>} />
      <Route path="/college-admin/students" element={<ProtectedRoleRoute role="COLLEGE_ADMIN"><CollegeAdminStudentsPage /></ProtectedRoleRoute>} />
      <Route path="/college-admin/students/:studentId" element={<ProtectedRoleRoute role="COLLEGE_ADMIN"><CollegeAdminStudentDetailPage /></ProtectedRoleRoute>} />
      <Route path="/college-admin/analytics/coding" element={<ProtectedRoleRoute role="COLLEGE_ADMIN"><CollegeAdminCodingAnalyticsPage /></ProtectedRoleRoute>} />
      <Route path="/college-admin/analytics/projects" element={<ProtectedRoleRoute role="COLLEGE_ADMIN"><CollegeAdminProjectAnalyticsPage /></ProtectedRoleRoute>} />
      <Route path="/college-admin/analytics/courses" element={<ProtectedRoleRoute role="COLLEGE_ADMIN"><CollegeAdminCourseAnalyticsPage /></ProtectedRoleRoute>} />
      <Route path="/college-admin/assessments" element={<ProtectedRoleRoute role="COLLEGE_ADMIN"><CollegeAdminAssessmentsPage /></ProtectedRoleRoute>} />
      <Route path="/college-admin/reports" element={<ProtectedRoleRoute role="COLLEGE_ADMIN"><CollegeAdminReportsPage /></ProtectedRoleRoute>} />
      <Route path="/college-admin/profile" element={<ProtectedRoleRoute role="COLLEGE_ADMIN"><ProfilePage /></ProtectedRoleRoute>} />

      {/* Student */}
      <Route path="/student/dashboard" element={<ProtectedRoleRoute role="STUDENT"><StudentDashboardPage /></ProtectedRoleRoute>} />
      <Route path="/student/coding" element={<ProtectedRoleRoute role="STUDENT"><StudentDailyCodingPage /></ProtectedRoleRoute>} />
      <Route path="/student/calendar" element={<ProtectedRoleRoute role="STUDENT"><StudentCalendarPage /></ProtectedRoleRoute>} />
      <Route path="/student/projects" element={<ProtectedRoleRoute role="STUDENT"><StudentProjectsPage /></ProtectedRoleRoute>} />
      <Route path="/student/courses" element={<ProtectedRoleRoute role="STUDENT"><StudentCoursesPage /></ProtectedRoleRoute>} />
      <Route path="/student/courses/:assignmentId" element={<ProtectedRoleRoute role="STUDENT"><StudentCourseDetailPage /></ProtectedRoleRoute>} />
      <Route path="/student/profile" element={<ProtectedRoleRoute role="STUDENT"><ProfilePage /></ProtectedRoleRoute>} />

      <Route path="*" element={<RoleRedirect />} />
    </Routes>
  );
}

export default function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <ToastProvider>
        <AuthProvider>
          <BrowserRouter>
            <AppRoutes />
          </BrowserRouter>
        </AuthProvider>
      </ToastProvider>
    </QueryClientProvider>
  );
}
