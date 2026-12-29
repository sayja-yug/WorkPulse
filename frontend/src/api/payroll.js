export function payrollDate(timeZone, now = new Date()) {
  let formatter;
  try {
    formatter = new Intl.DateTimeFormat('en-CA', { timeZone, year: 'numeric', month: '2-digit', day: '2-digit' });
  } catch {
    // Older workspaces may have no valid IANA timezone.
    formatter = new Intl.DateTimeFormat('en-CA', { year: 'numeric', month: '2-digit', day: '2-digit' });
  }
  const parts = Object.fromEntries(formatter.formatToParts(now).map(({ type, value }) => [type, value]));
  return [parts.year, parts.month, parts.day].join('-');
}

export function payrollPage(body) {
  const rows = body?.results ?? body?.data ?? body;
  if (!Array.isArray(rows)) throw new Error('Unexpected payroll response');
  return { rows, count: body.count ?? rows.length };
}

export function payrollError(err, fallback) {
  const error = err.response?.data?.error;
  const details = error?.details;
  const first = Array.isArray(details) ? details[0] : Object.values(details ?? {})[0];
  const message = Array.isArray(first) ? first[0] : first;
  return typeof message === 'string' ? message : error?.message || fallback;
}
