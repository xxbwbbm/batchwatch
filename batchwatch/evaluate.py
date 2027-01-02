"""Measure both detectors on days they were not calibrated on."""

import json
from datetime import date, timedelta
from pathlib import Path

from .data import connect
from .detect import FixedDetector, HistoryDetector
from .faults import FAULTS, SHARES
from .profile import HINTS, METRICS, profile


def days(start: date, end: date) -> list[date]:
    return [start + timedelta(days=i) for i in range((end - start).days + 1)]


ALL = days(date(2001, 1, 1), date(2001, 6, 30))  # 1 July holds only 6 rows, so it is left out
CALIBRATION = days(date(2001, 2, 26), date(2001, 4, 22))
TEST = days(date(2001, 4, 23), date(2001, 6, 30))
WIDER = [0.0, 0.1, 0.2, 0.3]  # to see what fixed limits miss once they hold fewer clean days


def build(source: str):
    con = connect(source)
    history = {d: profile(con, d.isoformat()) for d in ALL}
    hist, fixed = HistoryDetector(history), FixedDetector(history)
    hist.calibrate(CALIBRATION)
    fixed.calibrate(CALIBRATION)
    return con, history, hist, fixed


def evaluate(source: str) -> tuple[dict, dict]:
    con, history, hist, fixed = build(source)
    detectors = {"history": hist, "fixed": fixed}
    false_alarms = {name: {} for name in detectors}
    for name, det in detectors.items():
        for d in TEST:
            if alerts := det.check(d, history[d]):
                false_alarms[name][d.isoformat()] = [a.metric for a in alerts]
    caught = {name: {f: [0] * len(SHARES) for f in FAULTS} for name in detectors}
    # The same count without the days that are held even when nothing is broken.
    caught_new = {name: {f: [0] * len(SHARES) for f in FAULTS} for name in detectors}
    scenarios = {}
    for d in TEST:
        for f in FAULTS:
            for i, share in enumerate(SHARES):
                values = profile(con, d.isoformat(), f, share)
                scenarios[f"{d}|{f}|{i}"] = values
                for name, det in detectors.items():
                    held = bool(det.check(d, values))
                    caught[name][f][i] += held
                    caught_new[name][f][i] += held and d.isoformat() not in false_alarms[name]
    widened = []
    for wider in WIDER:
        det = fixed.widened(wider)
        cut = [scenarios[f"{d}|truncated|{SHARES.index(0.05)}"] for d in TEST]
        widened.append(
            {
                "wider": wider,
                "false_alarms": sum(bool(det.check(d, history[d])) for d in TEST),
                "caught_truncated_5": sum(bool(det.check(d, v)) for d, v in zip(TEST, cut)),
            }
        )
    report = {
        "calibration": [CALIBRATION[0].isoformat(), CALIBRATION[-1].isoformat(), len(CALIBRATION)],
        "test": [TEST[0].isoformat(), TEST[-1].isoformat(), len(TEST)],
        "shares": SHARES,
        "false_alarms": false_alarms,
        "caught": caught,
        "caught_new": caught_new,
        "fixed_widened": widened,
    }
    demo = {
        "metrics": {m: label for m, (label, _) in METRICS.items()},
        "hints": HINTS,
        "faults": FAULTS,
        "shares": SHARES,
        "limits": hist.limits,
        "bounds": fixed.bounds,
        "history": {d.isoformat(): _round(v) for d, v in history.items()},
        "expected": {
            d.isoformat(): _round({m: hist.expected(d, m) for m in METRICS}) for d in TEST
        },
        "scale": {d.isoformat(): _round({m: hist.scale(d, m) for m in METRICS}, 8) for d in TEST},
        "scenarios": {k: _round(v) for k, v in scenarios.items()},
    }
    return report, demo


def _round(values: dict[str, float], digits: int = 6) -> list[float]:
    return [round(values[m], digits) for m in METRICS]


def write(source: str, out: Path) -> dict:
    report, demo = evaluate(source)
    out.mkdir(parents=True, exist_ok=True)
    (out / "report.json").write_text(json.dumps(report, indent=1))
    (out / "demo.json").write_text(json.dumps(demo | {"report": report}, separators=(",", ":")))
    return report
