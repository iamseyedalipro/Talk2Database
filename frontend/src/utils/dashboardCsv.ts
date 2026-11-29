import type { ExecuteResponse } from '../api/types';
import { cell } from './format';

/** Each widget keeps its own headers because dashboard queries can have different schemas. */
export function dashboardCsv(sections: { title: string; result: ExecuteResponse }[]): Blob {
  function record(values: unknown[]): string {
    return (
      values
        .map((value) => {
          let text = value == null ? '' : cell(value);
          // Keep text that looks like a spreadsheet formula literal when the file opens.
          if (typeof value === 'string' && /^(?:\s*[=+@-]|[\t\r\n])/.test(text)) text = "'" + text;
          return '"' + text.replaceAll('"', '""') + '"';
        })
        .join(',') + '\r\n'
    );
  }

  const parts: BlobPart[] = ['\uFEFF'];
  for (const [index, { title, result }] of sections.entries()) {
    if (index > 0) parts.push('\r\n');
    parts.push(record([title]), record(result.columns.map((column) => column.name)));
    parts.push(result.rows.map(record).join(''));
  }
  return new Blob(parts, { type: 'text/csv;charset=utf-8' });
}
