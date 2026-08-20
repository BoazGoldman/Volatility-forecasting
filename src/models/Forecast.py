from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass
class Forecast:
    """One volatility forecast: the band, the benchmark it is judged against, and
    when it becomes scoreable.

    Built complete by ForecastLive at the moment of forecasting, from the same
    dataframe sigma came from, so anchor_close is the close the model actually used.
    forecast_id is stamped by the storage layer after insert.
    """

    symbol: str
    series: str
    forecast_time: datetime
    target_time: datetime
    anchor_close: float
    sigma: float
    low: float
    high: float
    baseline_forecast: float
    fit_id: int | None = None
    forecast_id: int | None = None

    def __post_init__(self) -> None:
        if self.sigma < 0:
            raise ValueError(f"sigma must be non-negative, got {self.sigma}")
        if self.low > self.high:
            raise ValueError(f"low {self.low} is above high {self.high}")
        if self.target_time <= self.forecast_time:
            raise ValueError("target_time must be after forecast_time")
