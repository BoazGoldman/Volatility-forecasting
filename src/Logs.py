from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

from src.models.Forecast import Forecast

# Every timestamp column stores this shape so string comparison is also time ordering.
# sqlite's own datetime('now') uses a space separator and no offset, which would not
# compare correctly against pandas/datetime isoformat() output.
_SQL_NOW = "strftime('%Y-%m-%dT%H:%M:%S+00:00','now')"

FORECAST_COLUMNS = (
    "forecast_id",
    "symbol",
    "series",
    "forecast_time",
    "target_time",
    "anchor_close",
    "sigma",
    "low",
    "high",
    "baseline_forecast",
    "fit_id",
    "created_at",
)


def _connect(db_path: str) -> sqlite3.Connection:
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    journal_mode = (os.getenv("SQLITE_JOURNAL_MODE") or "WAL").strip().upper()
    # WAL is best for concurrency on Linux servers, but some Docker Desktop bind mounts can error with it.
    conn.execute(f"PRAGMA journal_mode={journal_mode};")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


def _iso(value) -> str:
    """Normalise any timestamp to the one stored format."""
    ts = pd.Timestamp(value)
    if ts.tz is None:
        ts = ts.tz_localize("UTC")
    return ts.tz_convert("UTC").isoformat()


def _retire_legacy_forecasts(conn: sqlite3.Connection) -> str | None:
    """Move a pre-Forecast `forecasts` table aside so the new one can be created.

    Old rows stored only a bare sigma under a `garch_forecast` column -- with no
    anchor_close there is no way to reconstruct the band that was published, so they
    cannot be migrated. They are kept under a versioned name rather than dropped.
    """
    cols = {row[1] for row in conn.execute("PRAGMA table_info(forecasts)")}
    if not cols or "garch_forecast" not in cols:
        return None

    existing = {
        row[0]
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }
    n = 1
    while f"forecasts_v{n}" in existing:
        n += 1
    archived = f"forecasts_v{n}"
    conn.execute(f"ALTER TABLE forecasts RENAME TO {archived}")
    return archived


def init_forecasts_db(db_path: str) -> str | None:
    """Create the schema if absent. Returns the archive name if a legacy table was moved."""
    with _connect(db_path) as conn:
        archived = _retire_legacy_forecasts(conn)

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS fits (
                fit_id     INTEGER PRIMARY KEY,
                symbol     TEXT    NOT NULL,
                series     TEXT    NOT NULL,
                fitted_at  TEXT    NOT NULL,
                mu         REAL    NOT NULL,
                omega      REAL    NOT NULL,
                alpha      REAL    NOT NULL,
                beta       REAL    NOT NULL,
                n_obs      INTEGER NOT NULL,
                converged  INTEGER NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_fits_lookup
            ON fits(symbol, series, fitted_at DESC)
            """
        )

        conn.execute(
            f"""
            CREATE TABLE IF NOT EXISTS forecasts (
                forecast_id       INTEGER PRIMARY KEY,
                symbol            TEXT    NOT NULL,
                series            TEXT    NOT NULL,
                forecast_time     TEXT    NOT NULL,
                target_time       TEXT    NOT NULL,
                anchor_close      REAL    NOT NULL,
                sigma             REAL    NOT NULL,
                low               REAL    NOT NULL,
                high              REAL    NOT NULL,
                baseline_forecast REAL    NOT NULL,
                fit_id            INTEGER REFERENCES fits(fit_id),
                created_at        TEXT    NOT NULL DEFAULT ({_SQL_NOW}),
                UNIQUE (symbol, series, forecast_time)
            )
            """
        )
        # No explicit lookup index: the UNIQUE constraint above already builds one on
        # (symbol, series, forecast_time), which serves the API read, the export and the
        # retention delete alike. A second index on the same columns would also collide
        # by name with the one carried over from a renamed legacy table, and
        # CREATE INDEX IF NOT EXISTS fails that collision silently.

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS forecast_errors (
                symbol TEXT NOT NULL,
                series TEXT NOT NULL,
                event_time TEXT NOT NULL,
                anchor_price REAL,
                actual_price REAL,
                sigma REAL,
                low REAL,
                high REAL,
                outside_frac REAL,
                side TEXT,
                created_at TEXT NOT NULL DEFAULT (datetime('now')),
                PRIMARY KEY (symbol, series, event_time)
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_forecast_errors_lookup
            ON forecast_errors(symbol, series, event_time DESC)
            """
        )
    return archived


def insert_fit(
    *,
    db_path: str,
    symbol: str,
    series: str,
    mu: float,
    omega: float,
    alpha: float,
    beta: float,
    n_obs: int,
    converged: bool,
    fitted_at=None,
) -> int:
    """Record one GARCH fit. Returns its fit_id, which forecasts then point at."""
    with _connect(db_path) as conn:
        cur = conn.execute(
            f"""
            INSERT INTO fits(symbol, series, fitted_at, mu, omega, alpha, beta, n_obs, converged)
            VALUES (?, ?, COALESCE(?, {_SQL_NOW}), ?, ?, ?, ?, ?, ?)
            RETURNING fit_id
            """,
            (
                symbol,
                series,
                _iso(fitted_at) if fitted_at is not None else None,
                float(mu),
                float(omega),
                float(alpha),
                float(beta),
                int(n_obs),
                int(bool(converged)),
            ),
        )
        return int(cur.fetchone()[0])


def upsert_forecast(*, db_path: str, forecast: Forecast) -> int:
    """Write one forecast, replacing any earlier row for the same
    (symbol, series, forecast_time). Returns its forecast_id -- assign it back onto the
    object if the caller needs the link.
    """
    with _connect(db_path) as conn:
        cur = conn.execute(
            f"""
            INSERT INTO forecasts(
                symbol, series, forecast_time, target_time,
                anchor_close, sigma, low, high, baseline_forecast, fit_id
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(symbol, series, forecast_time) DO UPDATE SET
                target_time       = excluded.target_time,
                anchor_close      = excluded.anchor_close,
                sigma             = excluded.sigma,
                low               = excluded.low,
                high              = excluded.high,
                baseline_forecast = excluded.baseline_forecast,
                fit_id            = excluded.fit_id,
                created_at        = {_SQL_NOW}
            RETURNING forecast_id
            """,
            (
                forecast.symbol,
                forecast.series,
                _iso(forecast.forecast_time),
                _iso(forecast.target_time),
                float(forecast.anchor_close),
                float(forecast.sigma),
                float(forecast.low),
                float(forecast.high),
                float(forecast.baseline_forecast),
                forecast.fit_id,
            ),
        )
        return int(cur.fetchone()[0])


def read_forecasts(
    *,
    db_path: str,
    symbol: str,
    series: str,
    limit: int | None = None,
    newest_first: bool = False,
) -> pd.DataFrame:
    order = "DESC" if newest_first else "ASC"
    sql = f"""
        SELECT {", ".join(FORECAST_COLUMNS)}
        FROM forecasts
        WHERE symbol = ? AND series = ?
        ORDER BY forecast_time {order}
    """
    params: list = [symbol, series]
    if limit is not None and int(limit) > 0:
        sql += " LIMIT ?"
        params.append(int(limit))
    with _connect(db_path) as conn:
        return pd.read_sql_query(sql, conn, params=tuple(params))


def delete_forecasts_older_than(
    *, db_path: str, symbol: str, series: str, days: int
) -> int:
    """Age-based retention. Says what it means regardless of how the cadence changes,
    which a `keep the latest N rows` rule does not.
    """
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    with _connect(db_path) as conn:
        cur = conn.execute(
            "DELETE FROM forecasts WHERE symbol = ? AND series = ? AND forecast_time < ?",
            (symbol, series, cutoff),
        )
        return cur.rowcount


# ---------------------------------------------------------------------------
# Evaluation storage. Left as-is pending the deferred scoring work, which will
# key on forecast_id rather than on (symbol, series, event_time).
# ---------------------------------------------------------------------------


def insert_forecast_error(
    *,
    db_path: str,
    symbol: str,
    series: str,
    event_time_iso: str,
    anchor_price: float | None,
    actual_price: float | None,
    sigma: float | None,
    low: float | None,
    high: float | None,
    outside_frac: float | None,
    side: str | None,
) -> None:
    with _connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO forecast_errors(
              symbol, series, event_time,
              anchor_price, actual_price, sigma, low, high,
              outside_frac, side
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(symbol, series, event_time)
            DO UPDATE SET
              anchor_price = excluded.anchor_price,
              actual_price = excluded.actual_price,
              sigma = excluded.sigma,
              low = excluded.low,
              high = excluded.high,
              outside_frac = excluded.outside_frac,
              side = excluded.side,
              created_at = datetime('now')
            """,
            (
                symbol,
                series,
                event_time_iso,
                anchor_price,
                actual_price,
                sigma,
                low,
                high,
                outside_frac,
                side,
            ),
        )


def read_latest_forecast_errors(
    *, db_path: str, symbol: str, series: str, limit: int = 30
) -> pd.DataFrame:
    with _connect(db_path) as conn:
        return pd.read_sql_query(
            """
            SELECT
              event_time,
              anchor_price,
              actual_price,
              sigma,
              low,
              high,
              outside_frac,
              side,
              created_at
            FROM forecast_errors
            WHERE symbol = ? AND series = ?
            ORDER BY event_time DESC
            LIMIT ?
            """,
            conn,
            params=(symbol, series, limit),
        )


def keep_latest_n_forecast_errors(
    *, db_path: str, symbol: str, series: str, n: int = 30
) -> int:
    if n < 1:
        return 0
    with _connect(db_path) as conn:
        cur = conn.execute(
            """
            DELETE FROM forecast_errors
            WHERE symbol = ?
              AND series = ?
              AND event_time NOT IN (
                SELECT event_time
                FROM forecast_errors
                WHERE symbol = ?
                  AND series = ?
                ORDER BY event_time DESC
                LIMIT ?
              )
            """,
            (symbol, series, symbol, series, n),
        )
        return cur.rowcount
