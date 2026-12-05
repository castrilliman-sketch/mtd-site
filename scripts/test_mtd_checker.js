#!/usr/bin/env node
/* Logic tests for src/mtd-checker.js. Run: node scripts/test_mtd_checker.js */
var path = require('path');
var api = require(path.join(__dirname, '..', 'src', 'mtd-checker.js'));
var check = api.check;
var parseMoney = api.parseMoney;
var failed = 0;

function eq(actual, expected, label) {
  if (actual !== expected) {
    console.error('FAIL', label, '\n  expected:', expected, '\n  actual:  ', actual);
    failed += 1;
  } else {
    console.log('ok  ', label);
  }
}

eq(parseMoney('').value, null, 'empty money is null');
eq(parseMoney('£25,000').value, 25000, 'parses £25,000');
eq(parseMoney('25000.50').value, 25000.5, 'parses pence');
eq(parseMoney('abc').ok, false, 'rejects letters');

var today = '2026-12-05';
function run(partial) {
  var input = Object.assign({ today: today, onSa: true, incomeSource: 'both', incomes: {} }, partial);
  return check(input);
}

eq(run({ onSa: false }).status, 'not-in-scope', 'not on Self Assessment');
eq(run({ incomeSource: 'none' }).status, 'may-not-need', 'no current self-employment or property income');
eq(run({ incomes: {} }).status, 'error', 'blank incomes are an error');
eq(run({ incomes: { y2024: 'abc' } }).status, 'error', 'invalid money is an error');

var over50 = run({ incomes: { y2024: '50000.01' } });
eq(over50.status, 'already-started', 'just over £50,000 in 2024-25 already started in April 2026');
eq(over50.startISO, '2026-04-06', 'start date is 6 April 2026');

var exact50 = run({ incomes: { y2024: '50000', y2025: '20000' } });
eq(exact50.status, 'not-yet', 'exactly £50,000 is not over the 2024-25 threshold');
var exact50exempt = run({ incomes: { y2024: '50000', y2025: '20000', y2026: '20000' } });
eq(exact50exempt.status, 'exempt', 'exactly £50,000 then £20,000 in later years is exempt');

var april27 = run({ incomes: { y2024: '40000', y2025: '30000.01' } });
eq(april27.status, 'will-need', 'over £30,000 in 2025-26 starts April 2027');
eq(april27.startISO, '2027-04-06', 'start date is 6 April 2027');

var exact30 = run({ incomes: { y2024: '10000', y2025: '30000' } });
eq(exact30.status, 'not-yet', 'exactly £30,000 does not trigger April 2027');

var april28 = run({ incomes: { y2024: '10000', y2025: '25000', y2026: '20000.01' } });
eq(april28.status, 'will-need', 'over £20,000 in 2026-27 starts April 2028');
eq(april28.startISO, '2028-04-06', 'start date is 6 April 2028');

var earliest = run({ incomes: { y2024: '60000', y2025: '40000' } });
eq(earliest.status, 'already-started', 'earlier start date wins when two thresholds are met');
eq(earliest.startISO, '2026-04-06', 'uses April 2026 rather than April 2027');

var under20 = run({ incomes: { y2024: '15000', y2025: '18000', y2026: '20000' } });
eq(under20.status, 'exempt', '£20,000 or less is an automatic exemption');

var waiting = run({ incomes: { y2024: '20000', y2025: '25000' } });
eq(waiting.status, 'not-yet', 'under the 2025-26 threshold, 2026-27 not entered, is not yet in');
if (waiting.detail.indexOf('6 April 2028') === -1) {
  console.error('FAIL waiting result should mention April 2028');
  failed += 1;
} else {
  console.log('ok   waiting result mentions April 2028');
}

var landlord = run({ incomeSource: 'property', incomes: { y2025: '35000' } });
eq(landlord.compare, 'landlord', 'property income links to the landlord filter');
var sole = run({ incomeSource: 'sole', incomes: { y2025: '35000' } });
eq(sole.compare, 'sole', 'self-employment income links to the sole trader filter');

if (failed) {
  console.error('\n' + failed + ' failed');
  process.exit(1);
}
console.log('\nAll tests passed');
