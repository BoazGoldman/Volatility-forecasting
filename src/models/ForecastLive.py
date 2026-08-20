import pandas as pd

from src.models.Forecast import Forecast
from src.models.LiveBaselineModel import LiveBaselineModel
from src.models.LiveGarchModel import LiveGarchModel
from src.pipelines.ProductionDataPipeline import production_data_pipeline


class ForecastLive:
    """Owns one (symbol, series) pair: fetches its bars, asks both models for a
    volatility over the horizon, and assembles the Forecast from the same dataframe
    so the band is anchored to the close the model actually used.
    """

    def __init__(
        self,
        symbol: str,
        exchange_name: str,
        timeframe: str,
        series: str,
        horizon_steps: int,
        fit_limit: int,
        anchor_to_utc_midnight: bool = False,
    ):
        self.symbol = symbol
        self.exchange_name = exchange_name
        self.timeframe = timeframe
        self.series = series
        self.horizon_steps = horizon_steps
        self.fit_limit = fit_limit
        self.anchor_to_utc_midnight = anchor_to_utc_midnight
        self.live_garch_model = LiveGarchModel(label=f"{symbol} {series}")
        self.live_baseline_model = LiveBaselineModel()
        self.forecast: Forecast | None = None
        # Set by the caller after it records a fit; carried onto every forecast built
        # from that fit until the next refit replaces it.
        self.current_fit_id: int | None = None

    def get_forecast(self) -> Forecast | None:
        return self.forecast

    def load_bars(self) -> pd.DataFrame:
        return production_data_pipeline(
            self.symbol,
            self.exchange_name,
            self.timeframe,
            self.fit_limit,
        )

    def horizon(self) -> pd.Timedelta:
        return self.horizon_steps * pd.Timedelta(self.timeframe)

    def update_forecast(self, *, recalibrate: bool = False) -> None:
        """Produce one forecast, refitting first if asked.

        Refitting is a flag rather than a separate public method so that a refit tick
        costs one fetch instead of two -- which matters most for the daily series,
        where every single run is a refit.
        """
        df = self.load_bars()

        if self.anchor_to_utc_midnight:
            # A "midnight to midnight" forecast has to describe that window whenever it
            # runs, not just when it runs at midnight. Trimming to the last bar closing
            # at or before 00:00 keeps forecast_time honest -- a restart at 09:00 then
            # reproduces the same forecast rather than one that quietly saw nine extra
            # hours of price while still claiming to start at midnight.
            step = pd.Timedelta(self.timeframe)
            midnight = pd.Timestamp.now(tz="UTC").normalize()
            df = df[df["timestamp"] + step <= midnight].reset_index(drop=True)

        if recalibrate:
            self.live_garch_model.recalibrate(df)

        sigma = self.live_garch_model.update_forecast(df, self.horizon_steps)
        baseline = self.live_baseline_model.update_forecast(df, self.horizon_steps)

        anchor_close = float(df["close"].iloc[-1])
        # Bar timestamps are open times, but the anchor is that bar's close -- so the
        # forecast is made one bar-width after the timestamp, not at it. Without this the
        # daily series stamps 23:00 while anchoring on the midnight price.
        forecast_time = df["timestamp"].iloc[-1] + pd.Timedelta(self.timeframe)

        self.forecast = Forecast(
            symbol=self.symbol,
            series=self.series,
            forecast_time=forecast_time,
            target_time=forecast_time + self.horizon(),
            anchor_close=anchor_close,
            sigma=sigma,
            low=anchor_close * (1 - sigma),
            high=anchor_close * (1 + sigma),
            baseline_forecast=baseline,
            fit_id=self.current_fit_id,
        )
