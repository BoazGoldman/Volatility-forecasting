import pandas as pd
import numpy as np
from src.data_loader import DataLoader


def production_data_pipeline(
    symbol: str, exchange_name: str, timeframe: str, fit_limit: int
) -> pd.DataFrame:
    df = DataLoader(
        symbol=symbol, exchange_name=exchange_name, timeframe=timeframe, limit=fit_limit
    ).load()
    # The exchange returns the bar currently being formed as the last row. Keeping it
    # would feed a partial return into the variance recursion, which then advances past
    # that timestamp and never revisits the bar once it completes -- a permanent
    # understatement of roughly every second bar at a 10m cadence over 5m candles.
    step = pd.Timedelta(timeframe)
    now = pd.Timestamp.now(tz="UTC")
    df = df[df["timestamp"] + step <= now]

    df["log_returns"] = np.log(df["close"] / df["close"].shift(1))
    df = df[["timestamp", "close", "log_returns"]]
    df = df.dropna(subset=["log_returns"])
    df = df.drop_duplicates(subset=["timestamp"], keep="last")
    df = df.reset_index(drop=True)
    return df
