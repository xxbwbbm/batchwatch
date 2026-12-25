"""Download the flights dataset and load it into DuckDB."""

import hashlib
import urllib.request
from pathlib import Path

import duckdb

URL = "https://raw.githubusercontent.com/vega/vega-datasets/main/data/flights-3m.parquet"
SHA256 = "dbeb920c90f59b6ccaff823dcc3d08f25a97fa1ce128d93f40be4e931f5900b0"
DEFAULT_PATH = Path("data/flights-3m.parquet")


def download(path: Path = DEFAULT_PATH) -> Path:
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".part")
        urllib.request.urlretrieve(URL, tmp)
        digest = hashlib.sha256(tmp.read_bytes()).hexdigest()
        if digest != SHA256:
            tmp.unlink()
            raise RuntimeError(f"Dataset changed upstream: expected {SHA256}, got {digest}")
        tmp.rename(path)
    return path


def connect(source: str) -> duckdb.DuckDBPyConnection:
    """Load `source` (a parquet path or any DuckDB relation name) and build reference tables."""
    con = duckdb.connect()
    con.execute(
        f"""
        CREATE TABLE flights AS
        SELECT row_number() OVER () AS id, date AS ts, date::DATE AS day,
               delay::DOUBLE AS delay, distance::DOUBLE AS distance, origin, destination
        FROM '{source}'
        """
    )
    prepare(con)
    return con


def prepare(con: duckdb.DuckDBPyConnection) -> None:
    # The first day each airport and route appeared. Checks for day D only use rows with
    # first_day < D, so a batch is never compared with its own future.
    con.execute(
        "CREATE TABLE airports AS SELECT origin, min(day) AS first_day FROM flights GROUP BY 1"
    )
    con.execute(
        """
        CREATE TABLE routes AS
        SELECT origin, destination, min(day) AS first_day, arg_min(distance, ts) AS distance
        FROM flights GROUP BY 1, 2
        """
    )
