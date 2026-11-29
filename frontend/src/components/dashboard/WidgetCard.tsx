import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { runWidget } from '../../api/endpoints';
import type { ExecuteResponse, WidgetItem } from '../../api/types';
import { errorMessage } from '../../utils/format';
import { normalizeViz } from '../../utils/viz';
import ResultsChart from '../ResultsChart';
import ResultsTable from '../ResultsTable';
import { Spinner } from '../ui';

interface Props {
  dashboardId: number;
  widget: WidgetItem;
  editing: boolean;
  /**
   * Whether the card exposes a drag handle. The phone layout is a plain
   * vertical stack, so it edits without dragging.
   */
  draggable?: boolean;
  /** Bump to re-run the widget ("Refresh all"). */
  refreshToken: number;
  result?: ExecuteResponse;
  onResult: (id: number, result: ExecuteResponse | null) => void;
  onEdit?: (widget: WidgetItem) => void;
  onDelete?: (widget: WidgetItem) => void;
}

/** Measure the rendered height of the widget body so charts fill the card. */
function useMeasuredHeight(): [React.RefObject<HTMLDivElement>, number] {
  const ref = useRef<HTMLDivElement>(null);
  const [height, setHeight] = useState(240);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const observer = new ResizeObserver((entries) => {
      const h = entries[0]?.contentRect.height;
      if (h && h > 40) setHeight(Math.floor(h));
    });
    observer.observe(el);
    return () => observer.disconnect();
  }, []);
  return [ref, height];
}

/**
 * One dashboard window: runs its SQL on mount and on refresh, and renders the
 * result as the configured table/chart. Errors (including "no access to this
 * data source" on shared dashboards) stay local to the card.
 */
export default function WidgetCard({
  dashboardId,
  widget,
  editing,
  draggable = true,
  refreshToken,
  result,
  onResult,
  onEdit,
  onDelete,
}: Props) {
  const { t } = useTranslation('dashboards');
  const [refresh, setRefresh] = useState(0);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [showSql, setShowSql] = useState(false);
  const [bodyRef, bodyHeight] = useMeasuredHeight();

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError(null);
    onResult(widget.id, null);
    runWidget(dashboardId, widget.id)
      .then((data) => {
        if (active) onResult(widget.id, data);
      })
      .catch((err) => {
        if (active) setError(errorMessage(err));
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
      onResult(widget.id, null);
    };
  }, [dashboardId, widget.id, widget.sql, widget.connection_id, refreshToken, refresh, onResult]);

  const view = widget.viz.view;

  return (
    <div className="widget-card card">
      <div
        className={
          editing && draggable ? 'widget-card__head widget-card__head--drag' : 'widget-card__head'
        }
      >
        <h3 className="widget-card__title" title={widget.title}>
          {widget.title}
        </h3>
        <div className="widget-card__actions">
          <button
            type="button"
            className={showSql ? 'widget-card__btn widget-card__btn--active' : 'widget-card__btn'}
            title={showSql ? t('hideSql') : t('showSql')}
            aria-label={
              showSql
                ? t('hideSqlAria', { title: widget.title })
                : t('showSqlAria', { title: widget.title })
            }
            aria-pressed={showSql}
            onClick={() => setShowSql((v) => !v)}
          >
            {'</>'}
          </button>
          <button
            type="button"
            className="widget-card__btn"
            title={t('refresh')}
            aria-label={t('refreshWidgetAria', { title: widget.title })}
            onClick={() => setRefresh((n) => n + 1)}
            disabled={loading}
          >
            ↻
          </button>
          {editing && onEdit && (
            <button
              type="button"
              className="widget-card__btn"
              title={t('editWidget')}
              aria-label={t('editWidgetAria', { title: widget.title })}
              onClick={() => onEdit(widget)}
            >
              ✎
            </button>
          )}
          {editing && onDelete && (
            <button
              type="button"
              className="widget-card__btn widget-card__btn--danger"
              title={t('deleteWidget')}
              aria-label={t('deleteWidgetAria', { title: widget.title })}
              onClick={() => onDelete(widget)}
            >
              🗑
            </button>
          )}
        </div>
      </div>

      {showSql && (
        <pre className="widget-card__sql" aria-label={t('showSql')}>
          <code>{widget.sql}</code>
        </pre>
      )}

      <div className="widget-card__body" ref={bodyRef}>
        {loading && <Spinner label={t('running')} />}
        {!loading && error && (
          <div className="banner banner--error widget-card__error">{error}</div>
        )}
        {!loading &&
          !error &&
          result &&
          (view === 'table' ? (
            <ResultsTable result={result} />
          ) : (
            <ResultsChart
              result={result}
              viz={normalizeViz(widget.viz)}
              hideControls
              height={Math.max(bodyHeight - 8, 120)}
            />
          ))}
      </div>
    </div>
  );
}
