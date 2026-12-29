import assert from 'node:assert/strict';
import test from 'node:test';
import { nextPunch, teamPunch, punchLocation, attendanceTime } from './workday.js';

const day = {
  linked: true, can_punch: true, today: '2026-06-30',
  attendance: { version: 'empty', current: null, locked: false },
};

test('a fresh workday uses the server day and empty version for check-in', () => {
  assert.deepEqual(nextPunch(day), {
    path: '/attendance/check-in/',
    headers: { 'X-Attendance-Day': day.today, 'X-Attendance-Version': 'empty' },
  });
});

test('an overnight shift checks out using the original version and current business day', () => {
  const current = { date: '2026-06-29', in: '2026-06-29T22:00:00Z', out: null };
  const action = nextPunch({ ...day, attendance: { version: 'v1', current } });
  assert.equal(action.path, '/attendance/check-out/');
  assert.equal(action.headers['X-Attendance-Version'], 'v1');
  assert.equal(action.headers['X-Attendance-Day'], day.today);
});

test('incomplete, unavailable, locked or finished shifts have no punch action', () => {
  for (const change of [{ linked: false }, { can_punch: false }, { today: '' }, { attendance: null },
    { attendance: { version: '' } }, { attendance: { version: 'v1', locked: true } },
    { attendance: { version: 'v2', current: { out: '2026-06-30T15:00:00Z' } } }]) {
    assert.equal(nextPunch({ ...day, ...change }), null);
  }
  assert.equal(nextPunch(null), null);
});


test('team actions require the current roster version and a markable row', () => {
  const row = { id: 'A', version: 'v2', can_mark: true, in: '2026-06-29T23:00:00Z' };
  assert.deepEqual(teamPunch(row, day.today), {
    body: { employee_id: 'A', action: 'OUT' },
    headers: { 'X-Attendance-Day': day.today, 'X-Attendance-Version': 'v2' },
  });
  assert.equal(teamPunch({ ...row, in: null }, day.today).body.action, 'IN');
  for (const changes of [{ version: '' }, { can_mark: false }, { out: '2026-06-30T09:00:00Z' }]) {
    assert.equal(teamPunch({ ...row, ...changes }, day.today), null);
  }
  assert.equal(teamPunch({ id: 'historical-record' }, day.today), null);
});

test('browser coordinates fit the punch API without adding a position when unavailable', () => {
  assert.deepEqual(punchLocation(null), {});
  assert.deepEqual(punchLocation({ latitude: 12.987654321, longitude: -120.123456789, accuracy: 4.567 }),
    { latitude: '12.9876543', longitude: '-120.1234568', accuracy: '4.57' });
});

test('punch times use the company timezone', () => {
  assert.match(attendanceTime('2026-06-30T18:35:00Z', 'Asia/Kolkata'), /12:05.*am/i);
  assert.equal(attendanceTime(null, 'Asia/Kolkata'), '-');
});
