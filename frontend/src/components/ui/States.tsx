import React from 'react';
import { AlertCircle, Inbox, Loader2 } from 'lucide-react';
import { Button } from './Button';
import { Card } from './Card';

export function LoadingState({ message = 'Loading data...' }: { message?: string }) {
  return (
    <Card className="p-10 flex flex-col items-center justify-center text-center">
      <Loader2 className="h-6 w-6 animate-spin text-slate-700" />
      <p className="mt-3 text-sm text-slate-600">{message}</p>
    </Card>
  );
}

export function EmptyState({
  title,
  description,
  action,
}: {
  title: string;
  description: string;
  action?: React.ReactNode;
}) {
  return (
    <Card className="p-10 flex flex-col items-center justify-center text-center">
      <div className="h-11 w-11 rounded-2xl bg-slate-100 border border-slate-200 flex items-center justify-center text-slate-500">
        <Inbox className="h-5 w-5" />
      </div>
      <h3 className="mt-3 text-sm font-semibold text-slate-900">{title}</h3>
      <p className="mt-1 text-xs text-slate-500 max-w-md">{description}</p>
      {action && <div className="mt-4">{action}</div>}
    </Card>
  );
}

export function ErrorState({
  message,
  onRetry,
}: {
  message: string;
  onRetry?: () => void;
}) {
  return (
    <Card className="p-8 border-rose-200 bg-rose-50/40 flex flex-col items-center justify-center text-center">
      <AlertCircle className="h-6 w-6 text-rose-600" />
      <h3 className="mt-2.5 text-sm font-semibold text-rose-950">Unable to load section</h3>
      <p className="mt-1 text-xs text-rose-700 max-w-md">{message}</p>
      {onRetry && (
        <Button variant="outline" size="sm" className="mt-4" onClick={onRetry}>
          Retry
        </Button>
      )}
    </Card>
  );
}
