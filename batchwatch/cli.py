"""Command line: check one day, or measure the detectors."""

import argparse
import json
import sys
from datetime import date
from pathlib import Path

from .data import download
from .detect import Alert
from .evaluate import TEST, build, write
from .faults import FAULTS
from .holidays import nearby_holiday
from .profile import HINTS, METRICS, profile


def summary(day: date, alerts: list[Alert], fault: str | None, share: float) -> dict:
    """The result of one check, as plain values that can be printed as JSON."""
    return {
        "day": day.isoformat(),
        "decision": "hold" if alerts else "accept",
        "injected": {"fault": fault, "share": share} if fault else None,
        "alerts": [
            {
                "metric": a.metric,
                "label": METRICS[a.metric][0],
                "value": a.value,
                "expected": a.expected,
                "score": a.score,
                "hint": HINTS[a.metric],
            }
            for a in alerts
        ],
        "nearby_holiday": nearby_holiday(day) if alerts else None,
    }


def print_text(result: dict) -> None:
    print(f"{result['day']}: {result['decision'].upper()}")
    for a in result["alerts"]:
        print(f"  {a['label']}: {a['value']:.4g}, expected about {a['expected']:.4g}")
        print(f"    {a['hint']}")
    if result["nearby_holiday"]:
        print(
            f"  Close to {result['nearby_holiday']}, so check whether the day itself was unusual"
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="batchwatch", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    check = sub.add_parser("check", help="check one day; exits with code 1 if it should be held")
    check.add_argument("--day", type=date.fromisoformat, required=True)
    check.add_argument("--inject", choices=FAULTS, help="break the batch first")
    check.add_argument("--share", type=float, default=0.1, help="share of rows to break")
    check.add_argument("--json", action="store_true", help="print the result as JSON")
    sub.add_parser("evaluate", help="measure both detectors and rebuild the demo data in docs/")
    args = parser.parse_args(argv)

    source = str(download())
    if args.command == "evaluate":
        report = write(source, Path("docs"))
        total = report["test"][2]
        for name in report["caught"]:
            print(f"\n{name}: false alarms on {len(report['false_alarms'][name])} of {total} days")
            print(f"{'share of rows broken':22}" + "".join(f"{s:>6.0%}" for s in report["shares"]))
            for fault, counts in report["caught"][name].items():
                print(f"{fault:22}" + "".join(f"{c / total:>6.0%}" for c in counts))
        return 0

    if not TEST[0] <= args.day <= TEST[-1]:
        parser.error(f"--day must be between {TEST[0]} and {TEST[-1]}")
    if not 0 < args.share <= 1:
        parser.error("--share must be above 0 and at most 1")
    con, _, detector, _ = build(source)
    values = profile(con, args.day.isoformat(), args.inject, args.share if args.inject else 0)
    alerts = detector.check(args.day, values)
    result = summary(args.day, alerts, args.inject, args.share)
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print_text(result)
    return 1 if alerts else 0


if __name__ == "__main__":
    sys.exit(main())
