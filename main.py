from __future__ import annotations

import json
import logging
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from src.Logs import (
    delete_forecasts_older_than,
    init_forecasts_db,
    insert_fit,
    read_forecasts,
    upsert_forecast,
)
from src.models.ForecastLive import ForecastLive
from src.payload import forecasts_payload
from src.series import SERIES, SeriesTemplate

# Everything else in this system is UTC -- bar timestamps, forecast_time, the database.
# Local-time log lines next to UTC forecast times read as hours of drift that isn't there.
logging.Formatter.converter = time.gmtime
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)sZ %(levelname)-7s %(message)s",
    datefmt="%Y-%m-%dT%H:%M:%S",
)
logger = logging.getLogger("forecast-loop")

DB_PATH = os.getenv("DB_PATH", "data/forecasts.db")
WEB_PUBLIC_DIR = Path(os.getenv("WEB_PUBLIC_DIR", "web/public"))
SYMBOL = os.getenv("SYMBOL", "BTC/USDT")
EXCHANGE = os.getenv("EXCHANGE", "binance")
RETENTION_DAYS = int(os.getenv("RETENTION_DAYS", "30"))

# A series that keeps failing gets parked rather than burning a fetch every cadence.
MAX_CONSECUTIVE_FAILURES = 5
RETRY_BACKOFF_BASE_SECONDS = 60.0
RETRY_BACKOFF_MAX_SECONDS = 900.0


class ForecastTask:
    """One series, with its own model state and schedule."""

    def __init__(self, symbol: str, exchange: str, series: SeriesTemplate) -> None:
        self.series = series
        self.live = ForecastLive(
            symbol=symbol,
            exchange_name=exchange,
            timeframe=series.source_timeframe,
            series=series.key,
            horizon_steps=series.horizon_steps,
            fit_limit=series.fit_limit,
            anchor_to_utc_midnight=series.daily_at_utc_midnight,
        )
        self.next_tick_at = time.time()
        self.next_refit_at = 0.0  # forces a refit on the first tick
        self.consecutive_failures = 0
        self.disabled = False


def next_tick_at(series: SeriesTemplate, now_ts: float) -> float:
    if series.daily_at_utc_midnight:
        now = datetime.now(timezone.utc)
        midnight = (now + timedelta(days=1)).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        return now_ts + (midnight - now).total_seconds()
    # Align to the wall clock rather than counting from completion, so ticks land on
    # predictable boundaries instead of drifting a few seconds further out each run.
    return (now_ts // series.cadence_seconds + 1) * series.cadence_seconds


def export_json(series: SeriesTemplate) -> None:
    df = read_forecasts(
        db_path=DB_PATH,
        symbol=SYMBOL,
        series=series.key,
        limit=series.export_rows,
        newest_first=True,
    )

    # Same builder the API uses, so the file and the endpoint cannot drift.
    payload = forecasts_payload(df, symbol=SYMBOL, series=series)

    WEB_PUBLIC_DIR.mkdir(parents=True, exist_ok=True)
    target = WEB_PUBLIC_DIR / f"{series.json_basename}.json"
    target.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def run_tick(task: ForecastTask) -> bool:
    series = task.series
    try:
        # The daily series refits every run by design; the fast one every 8h. Either
        # way this is one fetch, because refitting is a flag on update_forecast.
        due_refit = series.daily_at_utc_midnight or time.time() >= task.next_refit_at
        task.live.update_forecast(recalibrate=due_refit)

        if due_refit:
            fit_id = insert_fit(
                db_path=DB_PATH,
                symbol=SYMBOL,
                series=series.key,
                **task.live.live_garch_model.params(),
            )
            task.live.current_fit_id = fit_id
            task.next_refit_at = time.time() + series.refit_interval_seconds
            params = task.live.live_garch_model
            logger.info(
                "[%s] refit -> fit_id=%d (alpha=%.4f beta=%.4f persist=%.4f)",
                series.key,
                fit_id,
                params.alpha,
                params.beta,
                params.alpha + params.beta,
            )

        forecast = task.live.get_forecast()
        # Assigned after the fit row exists -- the reason both ids are nullable on the
        # dataclass and the reason it is not frozen.
        forecast.fit_id = task.live.current_fit_id
        forecast.forecast_id = upsert_forecast(db_path=DB_PATH, forecast=forecast)

        purged = delete_forecasts_older_than(
            db_path=DB_PATH, symbol=SYMBOL, series=series.key, days=RETENTION_DAYS
        )
        export_json(series)

        logger.info(
            "[%s] %s sigma=%.4f%% baseline=%.4f%% band %.2f-%.2f id=%d%s",
            series.key,
            forecast.forecast_time,
            forecast.sigma * 100,
            forecast.baseline_forecast * 100,
            forecast.low,
            forecast.high,
            forecast.forecast_id,
            f" purged={purged}" if purged else "",
        )
        return True
    except Exception:
        logger.exception("[%s] tick failed", series.key)
        return False


def schedule_next(task: ForecastTask, succeeded: bool) -> None:
    series = task.series

    if succeeded:
        task.consecutive_failures = 0
        task.next_tick_at = next_tick_at(series, time.time())
        return

    task.consecutive_failures += 1
    if task.consecutive_failures >= MAX_CONSECUTIVE_FAILURES:
        task.disabled = True
        logger.error(
            "[%s] disabled after %d consecutive failures",
            series.key,
            task.consecutive_failures,
        )
        return

    # Back off rather than waiting a whole cadence -- for the daily series that would
    # otherwise mean losing the entire day to one transient fetch error.
    backoff = RETRY_BACKOFF_BASE_SECONDS * (2 ** (task.consecutive_failures - 1))
    delay = min(backoff, RETRY_BACKOFF_MAX_SECONDS, float(series.cadence_seconds))
    task.next_tick_at = time.time() + delay
    logger.warning(
        "[%s] failure %d/%d, retrying in %.0fs",
        series.key,
        task.consecutive_failures,
        MAX_CONSECUTIVE_FAILURES,
        delay,
    )


def main() -> None:
    archived = init_forecasts_db(DB_PATH)
    if archived:
        logger.info("legacy forecasts table archived as %s", archived)

    tasks = [ForecastTask(SYMBOL, EXCHANGE, series) for series in SERIES]
    logger.info(
        "forecast loop starting: %s, %d series (%s), retention %dd",
        SYMBOL,
        len(tasks),
        ", ".join(s.key for s in SERIES),
        RETENTION_DAYS,
    )

    try:
        while True:
            active = [t for t in tasks if not t.disabled]
            if not active:
                logger.critical("all series disabled, nothing left to run")
                return

            now = time.time()
            due = [t for t in active if now >= t.next_tick_at]
            if due:
                for task in due:
                    schedule_next(task, run_tick(task))
            else:
                sleep_for = min(t.next_tick_at for t in active) - time.time()
                time.sleep(max(0.5, min(sleep_for, 30.0)))
    except KeyboardInterrupt:
        logger.info("forecast loop stopped")


if __name__ == "__main__":
    main()
