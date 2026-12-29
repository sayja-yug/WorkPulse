// The backend checks these against the employee's current company-local workday.
export function nextPunch(data) {
  const attendance = data?.attendance;
  const current = attendance?.current;
  if (!data?.linked || !data.can_punch || !data.today || !attendance?.version ||
      attendance.locked || current?.out) return null;
  return {
    path: current?.in ? '/attendance/check-out/' : '/attendance/check-in/',
    headers: {
      'X-Attendance-Day': data.today,
      'X-Attendance-Version': attendance.version,
    },
  };
}

export function teamPunch(row, today) {
  if (!row?.can_mark || !row.id || !row.version || !today || row.out) return null;
  return {
    body: { employee_id: row.id, action: row.in ? 'OUT' : 'IN' },
    headers: { 'X-Attendance-Day': today, 'X-Attendance-Version': row.version },
  };
}

export function punchLocation(coords) {
  if (!coords) return {};
  return {
    latitude: coords.latitude.toFixed(7),
    longitude: coords.longitude.toFixed(7),
    accuracy: coords.accuracy.toFixed(2),
  };
}

export function attendanceTime(value, timeZone) {
  if (!value) return '-';
  return new Date(value).toLocaleTimeString('en-IN', {
    timeZone, hour: '2-digit', minute: '2-digit',
  });
}
