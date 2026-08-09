// ---------------------------------------------------------------------------
// DataTable + Pagination (spec §66): loading / error / empty states, server
// pagination via page/pageSize/total.
// ---------------------------------------------------------------------------

import {ReactNode} from 'react';
import {EmptyState, ErrorState, Skeleton} from './ui';

export interface Column<T> {
  key: string;
  label: string;
  render: (row: T) => ReactNode;
  headerClass?: string;
}

interface DataTableProps<T> {
  columns: Column<T>[];
  rows: T[];
  rowKey: (row: T) => string | number;
  onRowClick?: (row: T) => void;
  emptyTitle: string;
  emptyHint?: string;
  emptyAction?: ReactNode;
  loading?: boolean;
  error?: string | null;
  onRetry?: () => void;
  /** Show up to this many skeleton rows while loading. */
  skeletonRows?: number;
}

export function DataTable<T>({
  columns, rows, rowKey, onRowClick, emptyTitle, emptyHint, emptyAction,
  loading, error, onRetry, skeletonRows = 5,
}: DataTableProps<T>) {
  if (error) return <ErrorState message={error} onRetry={onRetry} />;
  if (loading) {
    return (
      <div className="table-wrap" aria-busy="true">
        <table className="skeleton-table">
          <thead>
            <tr>{columns.map((c) => <th key={c.key}>{c.label}</th>)}</tr>
          </thead>
          <tbody>
            {Array.from({length: skeletonRows}).map((_, i) => (
              <tr key={i}>
                {columns.map((c) => (
                  <td key={c.key}><div className="skeleton" style={{height: 12}} /></td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    );
  }
  if (rows.length === 0) {
    return <EmptyState title={emptyTitle} hint={emptyHint} action={emptyAction} />;
  }
  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
            {columns.map((c) => (
              <th key={c.key} className={c.headerClass}>{c.label}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr
              key={rowKey(row)}
              className={onRowClick ? 'clickable' : undefined}
              onClick={onRowClick ? () => onRowClick(row) : undefined}
            >
              {columns.map((c) => <td key={c.key}>{c.render(row)}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

interface PaginationProps {
  page: number;
  pageSize: number;
  total: number;
  onPageChange: (page: number) => void;
  onPageSizeChange?: (size: number) => void;
}

export function Pagination({page, pageSize, total, onPageChange, onPageSizeChange}: PaginationProps) {
  const pages = Math.max(1, Math.ceil(total / pageSize));
  const from = total === 0 ? 0 : (page - 1) * pageSize + 1;
  const to = Math.min(total, page * pageSize);
  return (
    <div className="pagination">
      <span className="small muted">
        {total === 0 ? 'No records' : `${from}–${to} of ${total}`}
      </span>
      <div className="row-flex" style={{gap: 6}}>
        {onPageSizeChange && (
          <select
            className="page-size"
            value={pageSize}
            aria-label="Page size"
            onChange={(e) => onPageSizeChange(Number(e.target.value))}
          >
            {[25, 50, 100].map((s) => <option key={s} value={s}>{s}/page</option>)}
          </select>
        )}
        <button className="btn-ghost small-btn" disabled={page <= 1} onClick={() => onPageChange(page - 1)} aria-label="Previous page">
          ← Prev
        </button>
        <span className="small muted">Page {page} / {pages}</span>
        <button className="btn-ghost small-btn" disabled={page >= pages} onClick={() => onPageChange(page + 1)} aria-label="Next page">
          Next →
        </button>
      </div>
    </div>
  );
}
