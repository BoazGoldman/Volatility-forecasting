import pandas as pd
import numpy as np
from src.data_loader import DataLoader


def production_data_pipeline(
    symbol: str, exchange_name: str, timeframe: str, fit_limit: int
) -> pd.DataFrame:
    df = DataLoader(
        symbol=symbol, exchange_name=exchange_name, timeframe=timeframe, limit=fit_limit
    ).load()
    df["log_returns"] = np.log(df["close"] / df["close"].shift(1))
    df = df[["timestamp", "close", "log_returns"]]
    df = df.dropna(subset=["log_returns"])
    df = df.drop_duplicates(subset=["timestamp"], keep="last")
    df = df.reset_index(drop=True)
    return df
