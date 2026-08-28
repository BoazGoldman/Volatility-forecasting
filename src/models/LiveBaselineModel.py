import pandas as pd


class LiveBaselineModel:
    """Realized volatility over the trailing horizon -- the benchmark GARCH has to beat.

    Deliberately has no parameters, no fit and no state: it only measures the returns
    that already happened, over the same span the forecast covers. Returned on the same
    scale as LiveGarchModel.update_forecast so the two are directly comparable.
    """

    def update_forecast(self, df: pd.DataFrame, horizon_steps: int = 1) -> float:
        recent = df["log_returns"].tail(horizon_steps).dropna()
        if len(recent) < horizon_steps:
            raise ValueError(
                f"baseline needs {horizon_steps} returns, got {len(recent)}"
            )
        return float((recent**2).sum() ** 0.5)
