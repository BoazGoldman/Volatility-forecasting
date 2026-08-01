class Forecast:
    def __init__(self, series: str, 
                 forecast_time: str,
                 target_time: str,
                 anchor_close: float, sigma: float,
                 low: float,
                 high: float,
                 fit_id: int,
                 forecast_id: int,
                 baseline_forecast: float,
                 ):

        self.series = series
        self.forecast_time = forecast_time
        self.target_time = target_time
        self.anchor_close = anchor_close
        self.sigma = sigma
        self.low = low
        self.high = high
        self.fit_id = fit_id
        self.forecast_id = forecast_id
        self.baseline_forecast = baseline_forecast