import React, { useState } from 'react';
import { Link, NavLink, useLocation, useNavigate } from 'react-router-dom';
import {
  BarChart3,
  BookOpen,
  Building2,
  CalendarCheck,
  CalendarDays,
  CheckSquare,
  ChevronDown,
  ClipboardList,
  Code2,
  FileSpreadsheet,
  FolderGit2,
  GraduationCap,
  Layers,
  LayoutDashboard,
  LogOut,
  Menu,
  Shield,
  ShieldCheck,
  UserCheck,
  UserCircle2,
  Users,
  X,
} from 'lucide-react';
import { useAuth } from '../../context/AuthContext';
import type { UserRole } from '../../types';
import { NotificationsPopover } from '../shared/NotificationsPopover';

interface NavItem {
  to: string;
  label: string;
  icon: React.ReactNode;
  children?: Array<{ to: string; label: string }>;
}

const ROLE_NAV: Record<UserRole, NavItem[]> = {
  STUDENT: [
    { to: '/student/dashboard', label: 'Dashboard', icon: <LayoutDashboard className="h-4 w-4" /> },
    { to: '/student/coding', label: 'Daily Coding', icon: <Code2 className="h-4 w-4" /> },
    { to: '/student/calendar', label: 'Calendar', icon: <CalendarDays className="h-4 w-4" /> },
    { to: '/student/projects', label: 'Projects', icon: <FolderGit2 className="h-4 w-4" /> },
    { to: '/student/courses', label: 'My Courses', icon: <BookOpen className="h-4 w-4" /> },
    { to: '/student/profile', label: 'Profile', icon: <UserCircle2 className="h-4 w-4" /> },
  ],
  TUTOR: [
    { to: '/tutor/dashboard', label: 'Dashboard', icon: <LayoutDashboard className="h-4 w-4" /> },
    { to: '/tutor/batches', label: 'My Batches', icon: <Layers className="h-4 w-4" /> },
    { to: '/tutor/students', label: 'Students', icon: <GraduationCap className="h-4 w-4" /> },
    { to: '/tutor/courses', label: 'Courses', icon: <BookOpen className="h-4 w-4" /> },
    { to: '/tutor/projects', label: 'Projects', icon: <FolderGit2 className="h-4 w-4" /> },
    { to: '/tutor/coding', label: 'Daily Coding', icon: <Code2 className="h-4 w-4" /> },
    { to: '/tutor/problems', label: 'Problem Pool', icon: <FileSpreadsheet className="h-4 w-4" /> },
    {
      to: '/tutor/attendance',
      label: 'Attendance',
      icon: <CalendarCheck className="h-4 w-4" />,
      children: [
        { to: '/tutor/attendance', label: 'Student Attendance' },
        { to: '/tutor/tutor-attendance', label: 'Tutor Attendance' },
      ],
    },
    { to: '/tutor/assessments', label: 'Assessments', icon: <ClipboardList className="h-4 w-4" /> },
    { to: '/tutor/reviews', label: 'Reviews', icon: <CheckSquare className="h-4 w-4" /> },
    { to: '/tutor/profile', label: 'Profile', icon: <UserCircle2 className="h-4 w-4" /> },
  ],
  COLLEGE_ADMIN: [
    { to: '/college-admin/overview', label: 'Overview', icon: <LayoutDashboard className="h-4 w-4" /> },
    { to: '/college-admin/departments', label: 'Departments', icon: <Building2 className="h-4 w-4" /> },
    { to: '/college-admin/batches', label: 'Batches', icon: <Layers className="h-4 w-4" /> },
    { to: '/college-admin/students', label: 'Students', icon: <GraduationCap className="h-4 w-4" /> },
    { to: '/college-admin/analytics/coding', label: 'Coding Analytics', icon: <Code2 className="h-4 w-4" /> },
    { to: '/college-admin/analytics/projects', label: 'Project Analytics', icon: <FolderGit2 className="h-4 w-4" /> },
    { to: '/college-admin/analytics/courses', label: 'Course Analytics', icon: <BookOpen className="h-4 w-4" /> },
    { to: '/college-admin/assessments', label: 'Assessments', icon: <ClipboardList className="h-4 w-4" /> },
    { to: '/college-admin/reports', label: 'Reports', icon: <BarChart3 className="h-4 w-4" /> },
    { to: '/college-admin/profile', label: 'Profile', icon: <UserCircle2 className="h-4 w-4" /> },
  ],
  SUPERUSER: [
    { to: '/admin/dashboard', label: 'Dashboard', icon: <LayoutDashboard className="h-4 w-4" /> },
    { to: '/admin/colleges', label: 'Colleges', icon: <Building2 className="h-4 w-4" /> },
    { to: '/admin/departments', label: 'Departments', icon: <Layers className="h-4 w-4" /> },
    { to: '/admin/batches', label: 'Batches', icon: <BookOpen className="h-4 w-4" /> },
    { to: '/admin/students', label: 'Students', icon: <GraduationCap className="h-4 w-4" /> },
    { to: '/admin/tutors', label: 'Tutors', icon: <Users className="h-4 w-4" /> },
    { to: '/admin/tutor-attendance', label: 'Tutor Attendance', icon: <CalendarCheck className="h-4 w-4" /> },
    { to: '/admin/college-admins', label: 'College Admins', icon: <UserCheck className="h-4 w-4" /> },
    { to: '/admin/super-admins', label: 'Super Admins', icon: <Shield className="h-4 w-4" /> },
    { to: '/admin/imports', label: 'Import History', icon: <FileSpreadsheet className="h-4 w-4" /> },
    { to: '/admin/audit', label: 'Audit Logs', icon: <ShieldCheck className="h-4 w-4" /> },
    { to: '/admin/profile', label: 'Profile', icon: <UserCircle2 className="h-4 w-4" /> },
  ],
};

export function AppShell({ children }: { children: React.ReactNode }) {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [mobileOpen, setMobileOpen] = useState(false);
  const [openMenus, setOpenMenus] = useState<Record<string, boolean>>({});

  if (!user) return null;

  const navItems = ROLE_NAV[user.role] || [];

  const handleLogout = async () => {
    await logout();
    navigate('/login');
  };

  const sidebarContent = (
    <div className="flex flex-col h-full bg-white border-r border-slate-200">
      <div className="px-5 py-4 border-b border-slate-100 flex items-center justify-between gap-2">
        <Link to="/" className="flex items-center gap-2.5">
          <img src="/assets/csl-typography.png" alt="CSL Creator Space Lab" className="h-8 w-auto object-contain" />
        </Link>
        <div className="flex items-center gap-1">
          <div className="hidden lg:block">
            <NotificationsPopover />
          </div>
          <button
            type="button"
            className="lg:hidden p-1.5 rounded-lg text-slate-500 hover:bg-slate-100"
            onClick={() => setMobileOpen(false)}
            aria-label="Close menu"
          >
            <X className="h-5 w-5" />
          </button>
        </div>
      </div>

      <div className="px-4 pt-4 pb-2">
        <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-slate-100 text-[11px] font-semibold text-slate-700 uppercase tracking-wider">
          <img src="/assets/csl-book.png" alt="" className="h-3.5 w-3.5 object-contain" />
          {user.role.replace('_', ' ')} Portal
        </span>
      </div>

      <nav className="flex-1 px-3 py-2 space-y-1 overflow-y-auto">
        {navItems.map((item) => {
          if (item.children && item.children.length > 0) {
            const hasActiveChild = item.children.some((c) => location.pathname === c.to);
            const isOpen = openMenus[item.label] ?? hasActiveChild;
            return (
              <div key={item.label} className="space-y-1">
                <button
                  type="button"
                  onClick={() => setOpenMenus((prev) => ({ ...prev, [item.label]: !isOpen }))}
                  className={`w-full flex items-center justify-between gap-3 px-3 py-2.5 rounded-xl text-sm font-medium transition-colors cursor-pointer ${
                    hasActiveChild
                      ? 'bg-slate-100 text-slate-900'
                      : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'
                  }`}
                >
                  <span className="flex items-center gap-3">
                    {item.icon}
                    <span>{item.label}</span>
                  </span>
                  <ChevronDown className={`h-4 w-4 transition-transform ${isOpen ? 'rotate-180' : ''}`} />
                </button>
                {isOpen && (
                  <div className="pl-7 space-y-1">
                    {item.children.map((sub) => (
                      <NavLink
                        key={sub.to}
                        to={sub.to}
                        end
                        onClick={() => setMobileOpen(false)}
                        className={({ isActive }) =>
                          `block px-3 py-2 rounded-lg text-xs font-medium transition-colors ${
                            isActive
                              ? 'bg-slate-900 text-white shadow-xs'
                              : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'
                          }`
                        }
                      >
                        {sub.label}
                      </NavLink>
                    ))}
                  </div>
                )}
              </div>
            );
          }
          return (
            <NavLink
              key={item.to}
              to={item.to}
              onClick={() => setMobileOpen(false)}
              className={({ isActive }) =>
                `flex items-center gap-3 px-3 py-2.5 rounded-xl text-sm font-medium transition-colors ${
                  isActive
                    ? 'bg-slate-900 text-white shadow-xs'
                    : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'
                }`
              }
            >
              {item.icon}
              <span>{item.label}</span>
            </NavLink>
          );
        })}
      </nav>

      <div className="p-3 border-t border-slate-100 bg-slate-50/70">
        <div className="px-2 py-2">
          <p className="text-xs font-semibold text-slate-900 truncate">{user.full_name}</p>
          <p className="text-[11px] text-slate-500 truncate">
            {user.email ||
              (user.organisational_context && 'registration_number' in user.organisational_context
                ? user.organisational_context.registration_number
                : 'CSL Student')}
          </p>
        </div>
        <button
          type="button"
          onClick={handleLogout}
          className="mt-1 w-full flex items-center gap-2.5 px-3 py-2 rounded-xl text-xs font-medium text-slate-700 hover:bg-slate-200/70 hover:text-slate-900 transition-colors cursor-pointer"
        >
          <LogOut className="h-4 w-4" />
          <span>Sign out</span>
        </button>
      </div>
    </div>
  );

  return (
    <div className="min-h-screen flex bg-slate-50">
      {/* Desktop Sidebar */}
      <aside className="hidden lg:block w-64 shrink-0 sticky top-0 h-screen">{sidebarContent}</aside>

      {/* Mobile Drawer */}
      {mobileOpen && (
        <div className="fixed inset-0 z-40 lg:hidden flex">
          <div className="fixed inset-0 bg-slate-900/40" onClick={() => setMobileOpen(false)} />
          <aside className="relative w-68 max-w-[85vw] h-full z-50">{sidebarContent}</aside>
        </div>
      )}

      {/* Main Content */}
      <div className="flex-1 min-w-0 flex flex-col">
        <header className="lg:hidden sticky top-0 z-30 bg-white border-b border-slate-200 px-4 py-3 flex items-center justify-between">
          <button
            type="button"
            onClick={() => setMobileOpen(true)}
            className="p-2 rounded-xl border border-slate-200 text-slate-700 hover:bg-slate-50"
            aria-label="Open navigation"
          >
            <Menu className="h-5 w-5" />
          </button>
          <img src="/assets/csl-typography.png" alt="CSL" className="h-7 w-auto object-contain" />
          <NotificationsPopover />
        </header>

        <main className="flex-1 p-4 sm:p-6 lg:p-8 max-w-7xl w-full mx-auto">{children}</main>
      </div>
    </div>
  );
}
