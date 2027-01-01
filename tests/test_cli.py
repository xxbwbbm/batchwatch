import json
from datetime import date

import pytest

from batchwatch import cli
from batchwatch.detect import Alert
from batchwatch.profile import METRICS

ALERT = Alert("rows", 9000.0, 16000.0, 2.5)


@pytest.fixture
def run(monkeypatch, capsys):
    """Run `batchwatch check` with a detector that returns the given alerts, without the dataset."""

    def _run(alerts, *args):
        class Detector:
            def check(self, day, values):
                return alerts

        monkeypatch.setattr(cli, "download", lambda: "unused")
        monkeypatch.setattr(cli, "build", lambda source: (None, None, Detector(), None))
        monkeypatch.setattr(cli, "profile", lambda *a: dict.fromkeys(METRICS, 0.0))
        code = cli.main(["check", *args])
        return code, capsys.readouterr().out

    return _run


def test_json_accept(run):
    code, out = run([], "--day", "2001-05-14", "--json")
    assert code == 0
    assert json.loads(out) == {
        "day": "2001-05-14",
        "decision": "accept",
        "injected": None,
        "alerts": [],
        "nearby_holiday": None,
    }


def test_json_hold(run):
    args = ("--day", "2001-05-28", "--inject", "km_units", "--share", "0.2", "--json")
    code, out = run([ALERT], *args)
    result = json.loads(out)
    assert code == 1
    assert result["decision"] == "hold"
    assert result["injected"] == {"fault": "km_units", "share": 0.2}
    assert result["nearby_holiday"] == "Memorial Day"
    assert result["alerts"] == [
        {
            "metric": "rows",
            "label": "Rows received",
            "value": 9000.0,
            "expected": 16000.0,
            "score": 2.5,
            "hint": "Partial load, or a repeated one",
        }
    ]


def test_text_is_still_the_default(run):
    code, out = run([ALERT], "--day", "2001-05-28")
    assert code == 1
    assert out == (
        "2001-05-28: HOLD\n"
        "  Rows received: 9000, expected about 1.6e+04\n"
        "    Partial load, or a repeated one\n"
        "  Close to Memorial Day, so check whether the day itself was unusual\n"
    )


def test_clean_day_near_a_holiday_does_not_mention_it():
    assert cli.summary(date(2001, 5, 28), [], None, 0.1)["nearby_holiday"] is None
