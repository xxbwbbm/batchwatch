// The web demo must agree with the Python results in report.json. Run: node tests/demo_matches.cjs
const {check, fixedCheck} = require('../docs/check.js');
const demo = require('../docs/demo.json'), report = require('../docs/report.json');
const got = {history: {}, fixed: {}};
for (const [key, values] of Object.entries(demo.scenarios)) {
  const [day, fault, i] = key.split('|');
  for (const name in got) (got[name][fault] ??= Array(demo.shares.length).fill(0));
  got.history[fault][i] += check(demo, day, values).some(a => a.score > 1);
  got.fixed[fault][i] += fixedCheck(demo, values).length > 0;
}
require('assert').deepStrictEqual(got, report.caught);
console.log(`Demo and Python agree on ${Object.keys(demo.scenarios).length} broken batches`);
