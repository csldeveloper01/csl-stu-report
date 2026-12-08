import { useEffect, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { api, extractApiError } from '../../api/client';
import type { Batch } from '../../types';
import { Card, CardContent } from '../../components/ui/Card';
import { Select } from '../../components/ui/Input';
import { PageHeader } from '../../components/ui/PageHeader';
import { ErrorState, LoadingState } from '../../components/ui/States';
import { BatchTimelineBar } from '../../components/shared/BatchLifecycleBadge';
import { BatchProblemPoolSection } from '../../components/shared/BatchProblemPoolSection';

export function TutorProblemPoolPage() {
  const [selectedBatchId, setSelectedBatchId] = useState('');

  const batchesQuery = useQuery({
    queryKey: ['tutor-batches'],
    queryFn: async () => (await api.get<Batch[]>('/tutor/batches/')).data,
  });

  useEffect(() => {
    if (!selectedBatchId && batchesQuery.data && batchesQuery.data.length > 0) {
      setSelectedBatchId(batchesQuery.data[0].id);
    }
  }, [batchesQuery.data, selectedBatchId]);

  const selectedBatch = (batchesQuery.data || []).find((b) => b.id === selectedBatchId);

  return (
    <div className="space-y-5">
      <PageHeader
        title="Problem Pool Management"
        description="Import validated LeetCode and HackerRank problem links for your assigned batches."
      />

      {batchesQuery.isLoading ? (
        <LoadingState />
      ) : batchesQuery.isError ? (
        <ErrorState message={extractApiError(batchesQuery.error)} onRetry={batchesQuery.refetch} />
      ) : (
        <>
          <Card>
            <CardContent className="flex flex-wrap items-end justify-between gap-4">
              <div className="w-full max-w-sm">
                <Select
                  label="Select Assigned Batch"
                  value={selectedBatchId}
                  onChange={(e) => setSelectedBatchId(e.target.value)}
                  options={(batchesQuery.data || []).map((b) => ({
                    value: b.id,
                    label: `${b.name} (${b.code}) · ${b.lifecycle_status}`,
                  }))}
                />
              </div>
              {selectedBatch && (
                <BatchTimelineBar
                  lifecycleStatus={selectedBatch.lifecycle_status}
                  plannedStart={selectedBatch.planned_start_date}
                  actualStart={selectedBatch.actual_start_date}
                  endDate={selectedBatch.end_date}
                />
              )}
            </CardContent>
          </Card>

          {selectedBatchId && <BatchProblemPoolSection key={selectedBatchId} batchId={selectedBatchId} />}
        </>
      )}
    </div>
  );
}
