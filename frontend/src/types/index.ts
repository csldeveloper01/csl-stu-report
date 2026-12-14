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

export type BatchLifecycleStatus =
  | 'DRAFT'
  | 'INACTIVE'
  | 'ACTIVE'
  | 'COMPLETED'
  | 'CANCELLED';

export type BatchTimelineMode = 'TIMELINE_BASED' | 'MANUAL_CLOSING';

export interface BatchDepartmentSummary {
  id: string;
  name: string;
  code: string;
}

export interface Batch {
  id: string;
  college?: string;
  college_id: string;
  college_name: string;
  departments?: BatchDepartmentSummary[];
  department?: string;
  department_name: string;
  department_code: string;
  name: string;
  code: string;
  timezone: string;
  lifecycle_status: BatchLifecycleStatus;
  timeline_mode?: BatchTimelineMode;
  planned_start_date?: string | null;
  actual_start_date?: string | null;
  duration_days?: number | null;
  end_date?: string | null;
  activated_by?: string | null;
  activated_by_name?: string | null;
  activated_at?: string | null;
  completed_at?: string | null;
  cancelled_at?: string | null;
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
  original_registration_number?: string;
  registration_number_updated?: boolean;
  registration_number_changed_at?: string | null;
  registration_number_changed_by?: string | null;
  registration_number_changed_by_name?: string | null;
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
    original_registration_number?: string;
    registration_number_updated?: boolean;
    registration_number_changed_at?: string | null;
    registration_number_changed_by_name?: string | null;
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
    total_assigned?: number;
    completed_assigned?: number;
    assigned_leetcode?: number;
    completed_leetcode?: number;
    assigned_hackerrank?: number;
    completed_hackerrank?: number;
  };
  batch_timeline?: {
    lifecycle_status: BatchLifecycleStatus;
    planned_start_date: string | null;
    actual_start_date: string | null;
    end_date: string | null;
    activated_at: string | null;
    completed_at: string | null;
  } | null;
  attendance?: AttendanceSummary;
  assessments?: Array<{
    assessment_id: string;
    title: string;
    assessment_date: string;
    maximum_marks: string | number;
    marks_obtained: string | number;
    percentage: number;
    updated_at: string;
  }>;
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

export interface NotificationItem {
  id: string;
  notification_type: string;
  title: string;
  message: string;
  related_batch: string | null;
  related_batch_name?: string | null;
  metadata?: Record<string, unknown>;
  is_read: boolean;
  read_at: string | null;
  created_at: string;
}

export interface BatchProblemRequirements {
  effective_start_date?: string | null;
  effective_end_date?: string | null;
  original_duration_days?: number;
  working_days: number;
  elapsed_working_days?: number;
  remaining_working_days?: number;
  daily_leetcode_target: number;
  daily_hackerrank_target: number;
  required_leetcode: number;
  required_hackerrank: number;
  original_required_leetcode?: number;
  original_required_hackerrank?: number;
  total_required: number;
  imported_leetcode: number;
  imported_hackerrank: number;
  total_imported: number;
  is_pool_complete?: boolean;
  can_activate?: boolean;
  is_ready: boolean;
  shortages: string[];
}

export interface BatchProblemItem {
  id: string;
  platform: 'LEETCODE' | 'HACKERRANK';
  problem_url: string;
  sequence_number: number;
  is_validated: boolean;
  uploaded_by_name?: string | null;
  created_at: string;
}

export interface AttendanceSessionAvailability {
  session_type: 'MORNING' | 'AFTERNOON';
  is_submitted: boolean;
  is_locked: boolean;
  can_submit: boolean;
  reason?: string;
  submitted_by_name?: string;
  submitted_at?: string;
  present_count?: number;
  absent_count?: number;
  without_laptop_count?: number;
  total_students?: number;
}

export interface AttendanceCalendarDay {
  date: string;
  day_status: 'PRESENT' | 'PARTIAL' | 'ABSENT' | 'NOT_RECORDED' | 'NON_WORKING';
  morning: 'PRESENT' | 'ABSENT' | 'NOT_RECORDED';
  afternoon: 'PRESENT' | 'ABSENT' | 'NOT_RECORDED';
  morning_laptop?: boolean | null;
  afternoon_laptop?: boolean | null;
  is_working_day: boolean;
}

export interface AttendanceSummary {
  total_recorded_sessions: number;
  attended_sessions: number;
  absent_sessions: number;
  without_laptop_sessions?: number;
  attendance_percentage: number;
  morning_attended: number;
  morning_recorded: number;
  afternoon_attended: number;
  afternoon_recorded: number;
  calendar?: AttendanceCalendarDay[];
}

export interface AssessmentItem {
  id: string;
  batch: string;
  batch_name?: string;
  college_name?: string;
  title: string;
  description?: string;
  assessment_date: string;
  maximum_marks: string;
  results_count?: number;
  average_marks?: number | null;
  created_by_name?: string;
  created_at: string;
  updated_at?: string;
}

export interface AssessmentResultItem {
  id: string;
  student_id: string;
  registration_number: string;
  student_name: string;
  marks_obtained: string;
  percentage: number;
  updated_by_name?: string;
  updated_at: string;
}

export interface AssessmentResultHistoryItem {
  id: string;
  student_name: string;
  registration_number: string;
  previous_marks: string | null;
  new_marks: string;
  changed_by_name: string;
  reason: string;
  changed_at: string;
}
