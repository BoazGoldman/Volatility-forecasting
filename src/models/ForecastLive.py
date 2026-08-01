from src.models.LiveGarchModel import LiveGarchModel
from src.pipelines.ProductionDataPipeline import production_data_pipeline


class ForecastLive:
    def __init__(
        self,
        symbol: str,
        exchange_name: str,
        timeframe: str,
        series: str,
        horizon_steps: int,
        fit_limit: int,
    ):
        self.symbol = symbol
        self.exchange_name = exchange_name
        self.timeframe = timeframe
        self.series = series
        self.horizon_steps = horizon_steps
        self.fit_limit = fit_limit
        self.live_garch_model = LiveGarchModel()
        self.forecast = None

    def get_forecast(self):
        return self.forecast

    def update_forecast(self):
        df = production_data_pipeline(
            self.symbol,
            self.exchange_name,
            self.timeframe,
            self.fit_limit,
        )
        self.forecast = self.live_garch_model.update_forecast(df, self.horizon_steps)

    def recalibrate(self):
        df = production_data_pipeline(
            self.symbol,
            self.exchange_name,
            self.timeframe,
            self.fit_limit,
        )
        self.live_garch_model.recalibrate(df)
