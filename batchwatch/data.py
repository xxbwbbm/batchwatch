"""Download the flights dataset and load it into DuckDB."""

import hashlib
import urllib.request
from pathlib import Path

import duckdb

URL = "https://raw.githubusercontent.com/vega/vega-datasets/main/data/flights-3m.parquet"
SHA256 = "dbeb920c90f59b6ccaff823dcc3d08f25a97fa1ce128d93f40be4e931f5900b0"
DEFAULT_PATH = Path("data/flights-3m.parquet")


def download(path: Path = DEFAULT_PATH) -> Path:
    return fetch(URL, SHA256, path)


def fetch(url: str, sha256: str, path: Path) -> Path:
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".part")
        urllib.request.urlretrieve(url, tmp)
        if (digest := _digest(tmp)) != sha256:
            tmp.unlink()
            raise RuntimeError(f"Dataset changed upstream: expected {sha256}, got {digest}")
        tmp.rename(path)
    elif _digest(path) != sha256:  # cut off or edited since, so every limit would be wrong
        raise RuntimeError(f"{path} is not the expected dataset. Delete it to download it again.")
    return path


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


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
    undated = con.execute("SELECT count(*) FROM flights WHERE day IS NULL").fetchone()[0]
    if undated:
        raise ValueError(f"{undated:,} rows have no date, so they belong to no batch")
    prepare(con)
    return con


def prepare(con: duckdb.DuckDBPyConnection) -> None:
    # The first day each airport and route appeared, in either direction for an airport. Checks for day D only use rows with
    # first_day < D, so a batch is never compared with its own future.
    con.execute(
        """
        CREATE TABLE airports AS
        SELECT code, min(day) AS first_day
        FROM (SELECT unnest([origin, destination]) AS code, day FROM flights)
        WHERE code IS NOT NULL GROUP BY 1
        """
    )
    con.execute(
        """
        CREATE TABLE routes AS
        SELECT origin, destination, min(day) AS first_day, arg_min(distance, ts) AS distance
        FROM flights GROUP BY 1, 2
        """
    )
