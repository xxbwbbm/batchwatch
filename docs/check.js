// The history check, the same rule as HistoryDetector.check in batchwatch/detect.py.
// The Python code prepares `expected`, `scale` and `limits`; this only compares.
function check(demo, day, values) {
  return Object.keys(demo.metrics).map((metric, i) => {
    const expected = demo.expected[day][i], room = demo.scale[day][i] * demo.limits[metric];
    return {metric, value: values[i], expected, low: expected - room, high: expected + room,
            score: Math.abs(values[i] - expected) / room};
  });
}
function fixedCheck(demo, values) {
  return Object.keys(demo.metrics).filter((m, i) => values[i] < demo.bounds[m][0] || values[i] > demo.bounds[m][1]);
}
if (typeof module !== 'undefined') module.exports = {check, fixedCheck};
