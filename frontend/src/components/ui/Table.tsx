import React, { useCallback, useEffect, useState } from 'react';
import { ChevronLeft, ChevronRight, Search } from 'lucide-react';
import { Button } from './Button';

export function useBulkSelection(resetDeps: unknown[] = []) {
  const [selectedIds, setSelectedIds] = useState<Set<string>>(() => new Set());
  const depsKey = JSON.stringify(resetDeps);

  useEffect(() => {
    setSelectedIds(new Set());
  }, [depsKey]);

  const toggleRow = useCallback((id: string) => {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }, []);

  const toggleAllPage = useCallback((pageIds: string[], checked: boolean) => {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      for (const id of pageIds) {
        if (checked) next.add(id);
        else next.delete(id);
      }
      return next;
    });
  }, []);

  const clearSelection = useCallback(() => {
    setSelectedIds(new Set());
  }, []);

  return { selectedIds, toggleRow, toggleAllPage, clearSelection };
}

export function BulkActionBar({
  selectedCount,
  onClear,
  children,
}: {
  selectedCount: number;
  onClear: () => void;
  children?: React.ReactNode;
}) {
  if (selectedCount === 0) return null;
  return (
    <div className="flex flex-wrap items-center justify-between gap-3 border-b border-sky-200 bg-sky-50 px-4 py-2.5 text-xs">
      <div className="flex items-center gap-3">
        <span className="font-semibold text-sky-900">
          {selectedCount} {selectedCount === 1 ? 'record' : 'records'} selected
        </span>
        <button
          type="button"
          onClick={onClear}
          className="font-medium text-sky-700 hover:underline cursor-pointer"
        >
          Clear selection
        </button>
      </div>
      <div className="flex flex-wrap items-center gap-2">{children}</div>
    </div>
  );
}

export function SearchFilterBar({
  search,
  onSearchChange,
  placeholder = 'Search...',
  children,
}: {
  search: string;
  onSearchChange: (val: string) => void;
  placeholder?: string;
  children?: React.ReactNode;
}) {
  return (
    <div className="flex flex-col sm:flex-row sm:items-center gap-3 justify-between">
      <div className="relative flex-1 max-w-sm">
        <Search className="h-4 w-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
        <input
          type="text"
          value={search}
          onChange={(e) => onSearchChange(e.target.value)}
          placeholder={placeholder}
          className="w-full h-10 pl-9 pr-3 rounded-xl border border-slate-300 bg-white text-sm text-slate-900 placeholder:text-slate-400 focus:outline-none focus:ring-2 focus:ring-slate-900/15 focus:border-slate-900"
        />
      </div>
      {children && <div className="flex flex-wrap items-center gap-2.5">{children}</div>}
    </div>
  );
}

export function Pagination({
  page,
  totalCount,
  pageSize = 20,
  onPageChange,
}: {
  page: number;
  totalCount: number;
  pageSize?: number;
  onPageChange: (nextPage: number) => void;
}) {
  const totalPages = Math.max(1, Math.ceil(totalCount / pageSize));
  if (totalCount <= pageSize && page === 1) return null;

  return (
    <div className="flex items-center justify-between px-4 py-3 border-t border-slate-100 bg-slate-50/60 text-xs text-slate-600">
      <span>
        Page <strong className="text-slate-900">{page}</strong> of{' '}
        <strong className="text-slate-900">{totalPages}</strong> ({totalCount} total)
      </span>
      <div className="flex items-center gap-2">
        <Button
          size="sm"
          variant="outline"
          disabled={page <= 1}
          onClick={() => onPageChange(page - 1)}
          icon={<ChevronLeft className="h-3.5 w-3.5" />}
        >
          Previous
        </Button>
        <Button
          size="sm"
          variant="outline"
          disabled={page >= totalPages}
          onClick={() => onPageChange(page + 1)}
        >
          Next
          <ChevronRight className="h-3.5 w-3.5" />
        </Button>
      </div>
    </div>
  );
}

export interface TableColumn<T> {
  header: string;
  key: string;
  render: (row: T) => React.ReactNode;
  className?: string;
}

export function DataTable<T>({
  columns,
  data,
  rowKey,
  emptyTitle = 'No records found',
  emptyDescription = 'Try adjusting your search or filters.',
  selectable = false,
  selectedIds,
  onToggleRow,
  onToggleAllPage,
}: {
  columns: TableColumn<T>[];
  data: T[];
  rowKey: (row: T) => string;
  emptyTitle?: string;
  emptyDescription?: string;
  selectable?: boolean;
  selectedIds?: Set<string>;
  onToggleRow?: (id: string) => void;
  onToggleAllPage?: (ids: string[], checked: boolean) => void;
}) {
  if (data.length === 0) {
    return (
      <div className="py-12 px-4 text-center">
        <p className="text-sm font-semibold text-slate-900">{emptyTitle}</p>
        <p className="text-xs text-slate-500 mt-1">{emptyDescription}</p>
      </div>
    );
  }

  const pageIds = data.map(rowKey);
  const allPageSelected =
    selectable && pageIds.length > 0 && pageIds.every((id) => selectedIds?.has(id));

  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left border-collapse">
        <thead>
          <tr className="border-b border-slate-200 bg-slate-50/70">
            {selectable && (
              <th className="w-10 px-4 py-3">
                <input
                  type="checkbox"
                  aria-label="Select all on page"
                  checked={Boolean(allPageSelected)}
                  onChange={(e) => onToggleAllPage?.(pageIds, e.target.checked)}
                  className="h-4 w-4 rounded accent-[#114b9a] cursor-pointer"
                />
              </th>
            )}
            {columns.map((col) => (
              <th
                key={col.key}
                className={`px-4 py-3 text-[11px] font-semibold uppercase tracking-wider text-slate-500 ${col.className || ''}`}
              >
                {col.header}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100 text-sm">
          {data.map((row) => {
            const id = rowKey(row);
            const checked = Boolean(selectedIds?.has(id));
            return (
              <tr key={id} className={`transition-colors ${checked ? 'bg-sky-50/50' : 'hover:bg-slate-50/70'}`}>
                {selectable && (
                  <td className="w-10 px-4 py-3.5 align-middle">
                    <input
                      type="checkbox"
                      aria-label={`Select row ${id}`}
                      checked={checked}
                      onChange={() => onToggleRow?.(id)}
                      className="h-4 w-4 rounded accent-[#114b9a] cursor-pointer"
                    />
                  </td>
                )}
                {columns.map((col) => (
                  <td key={col.key} className={`px-4 py-3.5 text-slate-700 align-middle ${col.className || ''}`}>
                    {col.render(row)}
                  </td>
                ))}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
