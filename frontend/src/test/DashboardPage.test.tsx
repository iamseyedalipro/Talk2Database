import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, expect, it, vi } from 'vitest';
import { triggerBlobDownload } from '../api/client';
import { getDashboard, runWidget } from '../api/endpoints';
import DashboardPage from '../pages/DashboardPage';
import { defaultViz } from '../utils/viz';

vi.mock('../api/endpoints', () => ({ getDashboard: vi.fn(), runWidget: vi.fn() }));
vi.mock('../api/client', () => ({ triggerBlobDownload: vi.fn() }));

afterEach(() => vi.unstubAllGlobals());

it('downloads the loaded widget results in layout order and invalidates a failed refresh', async () => {
  vi.stubGlobal('matchMedia', () => ({
    matches: true,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  }));
  vi.stubGlobal(
    'ResizeObserver',
    class {
      observe() {}
      disconnect() {}
    },
  );
  const widget = { connection_id: 2, sql: 'SELECT 1', viz: defaultViz(), x: 0, w: 4, h: 4 };
  vi.mocked(getDashboard).mockResolvedValue({
    id: 7,
    name: 'Sales',
    description: null,
    shared: true,
    owner_email: null,
    is_owner: false,
    my_access: 'view',
    widget_count: 2,
    created_at: '',
    updated_at: '',
    widgets: [
      { ...widget, id: 1, title: 'Empty', y: 1 },
      { ...widget, id: 2, title: 'Sales, daily', y: 0 },
    ],
  });
  vi.mocked(runWidget).mockImplementation(async (_dashboard, id) => ({
    columns: [{ name: id === 1 ? 'count' : 'item', type: 'text' }],
    rows: id === 1 ? [] : [['"today"\ntotal'], ['=1+2']],
    row_count: id === 1 ? 0 : 2,
    truncated: false,
    elapsed_ms: 1,
  }));
  render(
    <MemoryRouter initialEntries={['/dashboards/7']}>
      <Routes>
        <Route path="/dashboards/:id" element={<DashboardPage />} />
      </Routes>
    </MemoryRouter>,
  );
  const download = await screen.findByRole('button', { name: 'Export CSV' });
  await waitFor(() => expect(download).toBeEnabled());
  fireEvent.click(download);
  expect(runWidget).toHaveBeenCalledTimes(2);
  const [blob, filename] = vi.mocked(triggerBlobDownload).mock.calls[0]!;
  expect(filename).toBe('Sales.csv');
  const csv = await new Promise((resolve) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result);
    reader.readAsText(blob);
  });
  expect(csv).toBe(
    '"Sales, daily"\r\n"item"\r\n"""today""\ntotal"\r\n"\'=1+2"\r\n\r\n"Empty"\r\n"count"\r\n',
  );

  vi.mocked(runWidget).mockRejectedValueOnce(new Error('Access denied'));
  fireEvent.click(screen.getByRole('button', { name: 'Refresh Sales, daily' }));
  await screen.findByText('Access denied');
  expect(download).toBeDisabled();
});
