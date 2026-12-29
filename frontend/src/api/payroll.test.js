import test from 'node:test';
import assert from 'node:assert/strict';
import { payrollDate, payrollError, payrollPage } from './payroll.js';

test('payment dates follow the company across month and year boundaries', () => {
  const instant = new Date('2025-12-31T20:00:00Z');
  assert.equal(payrollDate('Asia/Kolkata', instant), '2026-01-01');
  assert.equal(payrollDate('America/New_York', instant), '2025-12-31');
});

test('totals use the server count even on a partial final page', () => {
  const results = [{ id: 21 }];
  assert.deepEqual(payrollPage({ results, data: results, count: 21 }), { rows: results, count: 21 });
  assert.deepEqual(payrollPage({ data: results }), { rows: results, count: 1 });
  assert.throws(() => payrollPage({ success: false }));
});

test('the form shows validation details and falls back when offline', () => {
  const error = { message: 'Invalid request', details: { payment_date: ['Enter a valid date.'] } };
  assert.equal(payrollError({ response: { data: { error } } }, 'Failed'), 'Enter a valid date.');
  assert.equal(payrollError({}, 'Offline'), 'Offline');
});
