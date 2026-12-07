export type UserRole = 'SUPERUSER' | 'TUTOR' | 'COLLEGE_ADMIN' | 'STUDENT';
export type OnboardingStatus = 'PENDING_REGISTRATION' | 'INVITATION_SENT' | 'ACTIVE' | 'SUSPENDED';
export type InvitationDeliveryStage = 'QUEUED' | 'PROCESSING' | 'SENT_TO_SMTP' | 'RETRY_SCHEDULED' | 'FAILED' | null;

export interface StudentOrgContext {
  student_profile_id: string;
  registration_number: string;
  batch_id: string;
  batch_name: string;
  batch_code: string;
  batch_timezone: string;
  department_id: string;
  department_name: string;
  college_id: string;
  college_name: string;
}

export interface CollegeAdminOrgContext {
  college_id: string;
  college_name: string;
  college_code: string;
}

export interface TutorOrgContext {
  assigned_batches_count: number;
  assigned_batches: Array<{
    batch_id: string;
    batch_name: string;
    batch_code: string;
    department_name: string;
    college_name: string;
  }>;
}

export interface AuthUser {
  id: string;
  email: string | null;
  full_name: string;
  role: UserRole;
  onboarding_status?: OnboardingStatus;
  is_active: boolean;
  must_change_password: boolean;
  created_at: string;
  organisational_context: StudentOrgContext | CollegeAdminOrgContext | TutorOrgContext | Record<string, never> | null;
}

export interface PaginatedResponse<T> {
  count: number;
  next: string | null;
  previous: string | null;
  results: T[];
}

export interface College {
  id: string;
  name: string;
  code: string;
  is_active: boolean;
  departments_count: number;
  batches_count: number;
  students_count: number;
  created_at: string;
  updated_at: string;
}

export interface Department {
  id: string;
  college: string;
  college_name: string;
  college_code: string;
  name: string;
  code: string;
  is_active: boolean;
  batches_count: number;
  students_count: number;
  created_at: string;
  updated_at: string;
}

export interface Batch {
  id: string;
  department: string;
  department_name: string;
  department_code: string;
  college_id: string;
  college_name: string;
  name: string;
  code: string;
  timezone: string;
  is_active: boolean;
  students_count: number;
  tutors_count: number;
  created_at: string;
  updated_at: string;
}

export type InvitationDeliveryStatus = 'PENDING' | 'PROCESSING' | 'SENT' | 'FAILED' | null;

export interface StudentRecord {
  id: string;
  user_id: string;
  email: string | null;
  full_name: string;
  registration_number: string;
  mobile_number?: string;
  batch: string;
  batch_name: string;
  batch_code: string;
  department_id: string;
  department_name: string;
  college_id: string;
  college_name: string;
  assigned_courses?: Array<{ assignment_id: string; course_id: string; title: string }>;
  is_active: boolean;
  onboarding_status: OnboardingStatus;
  must_change_password: boolean;
  generated_initial_password?: string;
  invitation_email_sent?: boolean | null;
  invitation_delivery_status?: InvitationDeliveryStatus;
  invitation_delivery_stage?: InvitationDeliveryStage;
  invitation_next_retry_at?: string | null;
  invitation_attempt_count?: number;
  invitation_last_error?: string | null;
  invitation_sent_at?: string | null;
  created_at: string;
}

export interface StudentProfileDetailsPayload {
  student: {
    id: string;
    user_id?: string;
    full_name: string;
    email: string | null;
    registration_number: string;
    mobile_number?: string;
    is_active: boolean;
    onboarding_status?: OnboardingStatus;
    created_at?: string;
    batch_id?: string;
    batch_name: string;
    batch_code: string;
    department_name: string;
    college_name: string;
  };
  coding_stats: {
    lifetime_verified: number;
    active_verified: number;
    decayed_verified: number;
    pending_review: number;
    missed_days: number;
  };
  coding_platform_breakdown?: {
    LEETCODE: { total: number; verified: number; pending: number; rejected: number };
    HACKERRANK: { total: number; verified: number; pending: number; rejected: number };
  };
  recent_coding_submissions?: Array<{
    id: string;
    date: string;
    platform: string;
    slot_number: number;
    problem_title?: string;
    status: string;
    effective_status?: string;
    submission_url: string;
    tutor_feedback?: string;
  }>;
  courses: Array<{
    assignment_id: string;
    course_id?: string;
    title: string;
    approved_topics: number;
    total_topics: number;
    pending_approvals?: number;
    official_completion_percentage: number;
    completion_status?: string;
  }>;
  projects: Array<{
    id: string;
    project_title: string;
    status: string;
    attempts?: number;
    submissions?: Array<{ attempt_number: number }>;
  }>;
}

export interface TutorRecord {
  id: string;
  email: string;
  full_name: string;
  is_active: boolean;
  onboarding_status: OnboardingStatus;
  must_change_password: boolean;
  assigned_batches: Array<{
    batch_id: string;
    batch_name: string;
    batch_code: string;
    department_name: string;
    college_name: string;
    assigned_at: string;
  }>;
  invitation_email_sent?: boolean | null;
  invitation_delivery_status?: InvitationDeliveryStatus;
  invitation_delivery_stage?: InvitationDeliveryStage;
  invitation_next_retry_at?: string | null;
  invitation_attempt_count?: number;
  invitation_last_error?: string | null;
  invitation_sent_at?: string | null;
  created_at: string;
}

export interface CollegeAdminRecord {
  id: string;
  user_id: string;
  email: string;
  full_name: string;
  is_active: boolean;
  onboarding_status: OnboardingStatus;
  must_change_password: boolean;
  college: string;
  college_name: string;
  college_code: string;
  invitation_email_sent?: boolean | null;
  invitation_delivery_status?: InvitationDeliveryStatus;
  invitation_delivery_stage?: InvitationDeliveryStage;
  invitation_next_retry_at?: string | null;
  invitation_attempt_count?: number;
  invitation_last_error?: string | null;
  invitation_sent_at?: string | null;
  created_at: string;
}

export interface SuperAdminRecord {
  id: string;
  email: string;
  full_name: string;
  is_active: boolean;
  onboarding_status: OnboardingStatus;
  must_change_password: boolean;
  created_at: string;
  updated_at: string;
}
