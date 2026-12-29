import assert from 'node:assert/strict';
import test from 'node:test';
import { correctionPayload, localPunch } from './corrections.js';

const zone = 'Asia/Kolkata';
const row = { id: 'staff-day', version: 'original', check_in: '2025-04-30T16:30:00.842Z', check_out: null };

test('the correction form uses company time across midnight', () => {
  assert.equal(localPunch(row.check_in, zone), '2025-04-30T22:00:00');
  assert.equal(localPunch('2025-04-30T18:30:00Z', zone), '2025-05-01T00:00:00');
  assert.equal(localPunch(null, zone), '');
});

test('a missing checkout preserves the original punch and carries the reviewed version', () => {
  const proposal = correctionPayload(row, zone, '2025-04-30T22:00', '2025-05-01T05:30', 'PRESENT', '  Clock failed  ');
  assert.deepEqual(proposal, {
    attendance: row.id, expected_version: row.version, corrected_status: 'PRESENT',
    corrected_check_out: '2025-05-01T05:30', reason: 'Clock failed',
  });
});

test('both timestamps can be changed together', () => {
  const data = correctionPayload(row, zone, '2025-04-30T15:30', '2025-04-30T18:30', 'HALF_DAY', 'Half shift');
  assert.equal(data.corrected_check_in, '2025-04-30T15:30');
  assert.equal(data.corrected_check_out, '2025-04-30T18:30');
  assert.equal(data.corrected_status, 'HALF_DAY');
});
