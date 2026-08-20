import logging

import pandas as pd
from arch import arch_model

logger = logging.getLogger(__name__)


class LiveGarchModel:
    def __init__(self, label: str = ""):
        self.label = label
        self.mu = None
        self.omega = None
        self.alpha = None
        self.beta = None
        self.last_variance = None
        self.last_ts = None
        self.n_obs = None
        self.converged = None

    def params(self) -> dict:
        """The current fit, in the shape the fits table records."""
        return {
            "mu": self.mu,
            "omega": self.omega,
            "alpha": self.alpha,
            "beta": self.beta,
            "n_obs": self.n_obs,
            "converged": self.converged,
        }

    def update_forecast(self, df: pd.DataFrame, horizon_steps: int = 1):
        if self.mu is None:
            self.recalibrate(df)
        forecast = 0
        new_log_returns = df.loc[
            df["timestamp"] > self.last_ts, ["timestamp", "log_returns"]
        ].dropna(subset=["log_returns"])
        for row in new_log_returns.itertuples():
            log_return_pct = row.log_returns * 100
            epsilon = log_return_pct - self.mu
            variance_next = (
                self.omega + self.alpha * epsilon**2 + self.beta * self.last_variance
            )
            if variance_next is None or variance_next < 0:
                break
            self.last_variance = variance_next
            self.last_ts = row.timestamp
        persistance = self.alpha + self.beta
        projected_variance = self.last_variance
        total_horizon_variance = 0
        for i in range(horizon_steps):
            total_horizon_variance = projected_variance + total_horizon_variance
            projected_variance = self.omega + persistance * projected_variance
        forecast = (total_horizon_variance**0.5) / 100
        return forecast

    def recalibrate(self, df: pd.DataFrame):
        log_returns = df["log_returns"] * 100
        am = arch_model(
            log_returns, vol="GARCH", p=1, o=0, q=1, dist="studentst", mean="Constant"
        )
        res = am.fit(disp="off")
        self.mu = float(res.params["mu"])
        self.omega = float(res.params["omega"])
        self.alpha = float(res.params["alpha[1]"])
        self.beta = float(res.params["beta[1]"])
        self.n_obs = int(len(log_returns))
        self.converged = res.convergence_flag == 0

        persistance = self.alpha + self.beta
        if persistance > 0.999:
            # At alpha+beta >= 1 there is no long-run variance to revert to, so the
            # horizon projection drifts on omega instead of decaying. Tolerable at the
            # horizons we run; revisit if they grow.
            logger.warning(
                "%salpha+beta=%.6f -- no long-run variance, projection will not "
                "mean-revert (alpha=%.4f, beta=%.4f, omega=%.6f, n=%d)",
                f"[{self.label}] " if self.label else "",
                persistance,
                self.alpha,
                self.beta,
                self.omega,
                len(log_returns),
            )

        sigma_last = pd.Series(res.conditional_volatility).dropna().iloc[-1]
        self.last_variance = float(sigma_last**2)
        self.last_ts = df["timestamp"].iloc[-1]
