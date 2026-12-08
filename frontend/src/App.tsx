import React from 'react';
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

import { SuperuserDashboardPage } from './features/superuser/SuperuserDashboardPage';
import { CollegesPage } from './features/superuser/CollegesPage';
import { DepartmentsPage } from './features/superuser/DepartmentsPage';
import { BatchesPage } from './features/superuser/BatchesPage';
import { StudentsPage } from './features/superuser/StudentsPage';
import { TutorsPage } from './features/superuser/TutorsPage';
import { CollegeAdminsPage } from './features/superuser/CollegeAdminsPage';
import { SuperAdminsPage } from './features/superuser/SuperAdminsPage';
import { StudentImportPage } from './features/superuser/StudentImportPage';
import { AuditLogsPage } from './features/superuser/AuditLogsPage';

import { StudentDashboardPage } from './features/student/StudentDashboardPage';
import { StudentDailyCodingPage } from './features/student/StudentDailyCodingPage';
import { StudentCalendarPage } from './features/student/StudentCalendarPage';
import { StudentProjectsPage } from './features/student/StudentProjectsPage';
import { StudentCourseDetailPage, StudentCoursesPage } from './features/student/StudentCoursesPage';

import { TutorDashboardPage } from './features/tutor/TutorDashboardPage';
import { TutorBatchesPage } from './features/tutor/TutorBatchesPage';
import { TutorStudentDetailPage, TutorStudentsPage } from './features/tutor/TutorStudentsPage';
import { TutorCourseBuilderPage, TutorCoursesPage } from './features/tutor/TutorCoursesPage';
import { TutorProjectsPage } from './features/tutor/TutorProjectsPage';
import { TutorDailyCodingPage } from './features/tutor/TutorDailyCodingPage';
import { TutorProblemPoolPage } from './features/tutor/TutorProblemPoolPage';
import { TutorAttendancePage } from './features/tutor/TutorAttendancePage';
import { TutorAssessmentsPage } from './features/tutor/TutorAssessmentsPage';
import { TutorReviewsPage } from './features/tutor/TutorReviewsPage';
import { CollegeAdminAssessmentsPage } from './features/collegeAdmin/CollegeAdminAssessmentsPage';

import { CollegeAdminOverviewPage } from './features/collegeAdmin/CollegeAdminOverviewPage';
import {
  CollegeAdminBatchesPage,
  CollegeAdminDepartmentsPage,
  CollegeAdminStudentDetailPage,
  CollegeAdminStudentsPage,
} from './features/collegeAdmin/CollegeAdminDirectoryPages';
import {
  CollegeAdminCodingAnalyticsPage,
  CollegeAdminCourseAnalyticsPage,
  CollegeAdminProjectAnalyticsPage,
  CollegeAdminReportsPage,
} from './features/collegeAdmin/CollegeAdminAnalyticsPages';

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
  return <AppShell>{children}</AppShell>;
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
