import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { ExecuteResponse } from '../api/types';
import { cell } from '../utils/format';

interface Props {
  result: ExecuteResponse;
}

const PAGE_SIZE = 100;

/** Renders an execute/rerun result set as a scrollable table. */
export default function ResultsTable({ result }: Props) {
  const { t } = useTranslation('results');
  const { columns, rows, row_count, truncated, elapsed_ms } = result;

  const [page, setPage] = useState(0);
  useEffect(() => setPage(0), [result]);
  const start = page * PAGE_SIZE;

  return (
    <div className="results">
      <div className="results__meta">
        <span>{t('rows', { count: row_count })}</span>
        <span>·</span>
        <span>{t('elapsedMs', { value: elapsed_ms })}</span>
        {rows.length > PAGE_SIZE && (
          <>
            <button
              type="button"
              className="btn btn--secondary"
              disabled={page === 0}
              onClick={() => setPage(page - 1)}
              aria-label={t('previousPage')}
            >
              {t('previousPage')}
            </button>
            <span>
              {start + 1}–{Math.min(start + PAGE_SIZE, rows.length)}
            </span>
            <button
              type="button"
              className="btn btn--secondary"
              disabled={start + PAGE_SIZE >= rows.length}
              onClick={() => setPage(page + 1)}
              aria-label={t('nextPage')}
            >
              {t('nextPage')}
            </button>
          </>
        )}
        {truncated && (
          <span className="results__truncated" title={t('truncatedTitle')}>
            · {t('truncated')}
          </span>
        )}
      </div>

      {rows.length === 0 ? (
        <p className="muted">{t('noRows')}</p>
      ) : (
        <div className="table-scroll">
          <table className="data-table">
            <thead>
              <tr>
                {columns.map((col) => (
                  <th key={col.name} title={col.type}>
                    {col.name}
                    <span className="col-type">{col.type}</span>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.slice(start, start + PAGE_SIZE).map((row, ri) => (
                <tr key={ri}>
                  {columns.map((col, ci) => (
                    <td key={col.name}>{cell(row[ci])}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
