"""Command line: check one day, or measure the detectors."""

import argparse
import sys
from datetime import date
from pathlib import Path

from .data import download
from .evaluate import TEST, build, write
from .faults import FAULTS
from .holidays import nearby_holiday
from .profile import HINTS, METRICS, profile


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="batchwatch", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    check = sub.add_parser("check", help="check one day; exits with code 1 if it should be held")
    check.add_argument("--day", type=date.fromisoformat, required=True)
    check.add_argument("--inject", choices=FAULTS, help="break the batch first")
    check.add_argument("--share", type=float, default=0.1, help="share of rows to break")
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
    print(f"{args.day}: {'HOLD' if alerts else 'ACCEPT'}")
    for a in alerts:
        print(f"  {METRICS[a.metric][0]}: {a.value:.4g}, expected about {a.expected:.4g}")
        print(f"    {HINTS[a.metric]}")
    if alerts and (holiday := nearby_holiday(args.day)):
        print(f"  Close to {holiday}, so check whether the day itself was unusual")
    return 1 if alerts else 0


if __name__ == "__main__":
    sys.exit(main())
