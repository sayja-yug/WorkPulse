// datetime-local has no timezone. Use company wall time throughout the form.
export function localPunch(stamp, timeZone) {
  if (!stamp) return '';
  const format = new Intl.DateTimeFormat('en-CA', {
    timeZone, year: 'numeric', month: '2-digit', day: '2-digit',
    hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23',
  });
  const p = Object.fromEntries(format.formatToParts(new Date(stamp)).map(t => [t.type, t.value]));
  return [p.year, p.month, p.day].join('-') + 'T' + [p.hour, p.minute, p.second].join(':');
}

export function correctionPayload(row, zone, start, end, status, reason) {
  // Keep untouched timestamps on the server, including fractional seconds.
  const changed = (input, previous) => {
    const value = input.length === 16 ? input + ':00' : input;
    return value !== localPunch(previous, zone);
  };
  return {
    attendance: row.id, expected_version: row.version, corrected_status: status, reason: reason.trim(),
    ...(changed(start, row.check_in) && { corrected_check_in: start }),
    ...(changed(end, row.check_out) && { corrected_check_out: end }),
  };
}
