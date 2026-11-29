import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import ResultsTable from '../components/ResultsTable';
import type { ExecuteResponse } from '../api/types';

const result: ExecuteResponse = {
  columns: [
    { name: 'id', type: 'int' },
    { name: 'name', type: 'text' },
  ],
  rows: [
    [1, 'Ada'],
    [2, null],
  ],
  row_count: 2,
  truncated: false,
  elapsed_ms: 12,
};

describe('ResultsTable', () => {
  it('renders headers, row count, and cell values (null as em dash)', () => {
    render(<ResultsTable result={result} />);

    expect(screen.getByText('id')).toBeInTheDocument();
    expect(screen.getByText('name')).toBeInTheDocument();
    expect(screen.getByText('2 rows')).toBeInTheDocument();
    expect(screen.getByText('Ada')).toBeInTheDocument();
    // null is rendered as an em dash.
    expect(screen.getAllByText('—').length).toBeGreaterThan(0);
  });
});

it('pages through the full result beyond row 1,000', () => {
  const rows = Array.from({ length: 1001 }, (_, i) => [i + 1, 'entry-' + (i + 1)]);
  render(<ResultsTable result={{ ...result, rows, row_count: rows.length }} />);
  const next = screen.getByRole('button', { name: 'Next' });
  for (let i = 0; i < 10; i++) fireEvent.click(next);
  expect(screen.getByText('entry-1001')).toBeInTheDocument();
  expect(next).toBeDisabled();
  fireEvent.click(screen.getByRole('button', { name: 'Previous' }));
  expect(screen.getByText('entry-1000')).toBeInTheDocument();
});
