import { CodingVerificationSection } from '../../components/tutor/CodingVerificationSection';
import { PageHeader } from '../../components/ui/PageHeader';

export function TutorDailyCodingPage() {
  return (
    <div className="space-y-6">
      <PageHeader
        title="Daily Coding Verification Queue"
        description="Inspect and verify LeetCode & HackerRank problem links across your assigned batches."
      />
      <CodingVerificationSection
        defaultStatus=""
        title="All Coding Submissions"
        description="Filter by batch, student, platform, or verification status and verify or reject submissions."
      />
    </div>
  );
}
