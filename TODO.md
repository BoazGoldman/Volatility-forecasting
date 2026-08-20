# TODO

## Next up

- [ ] **Deploy.** Push, clone on home-server-2, create the Cloudflare Tunnel and put its
      token in `docker/.env`, `docker compose -f docker/docker-compose.yml up -d --build`.
      Then point `web/.env.production` at the tunnel hostname and
      `npm run build && firebase deploy --only hosting`.

- [ ] **Evaluation** — deferred by choice, and the single highest-value addition once the
      site is live. The schema already leaves room for it:
  - New `evaluations` table keyed on `forecast_id` (which is why the surrogate key exists).
  - A pass in the loop over forecasts whose `target_time` has passed: fetch the actual
    close, compare against the stored `low`/`high`, record the outcome and the error
    against `baseline_forecast`.
  - `/evaluations` endpoint, and archive the legacy `forecast_errors` table the way
    `forecasts_v1` was archived — it keys on `(symbol, series, event_time)` and predates
    this design.
  - **Decide first:** the 4h series produces ~143 forecasts/day but only 6 *non-overlapping*
    4h windows. Scoring all of them treats correlated errors as independent samples and
    will make the accuracy look far more certain than it is.

## Known rough edges

- [ ] **Series naming is inconsistent.** `10m_4h` reads as `{cadence}_{horizon}`, but
      `1h_24h_at_00utc` reads as `{source_timeframe}_{horizon}` — it runs daily, not
      hourly. Renaming means touching the stored `series` column, the frontend constant,
      the API default and the JSON filename, so it gets more expensive with every row.

- [ ] **Research track still has the units bug the live path fixed.**
      `Testing_Model.volatility_baseline_model` builds the baseline from
      `.rolling().std()` — a *per-bar* quantity — while `evaluation.error_calculation`
      compares it against `sqrt(rolling sum of squares)`, a *horizon* quantity. They
      differ by roughly `sqrt(window)`, so any MAE/RMSE from that pipeline measured a unit
      mismatch rather than forecast skill. `LiveBaselineModel` already does it correctly.

- [ ] **Static fallback freshness.** `web/public/forecasts_*.json` is gitignored, so the
      fallback only ships if the site is built on a machine where the loop has run —
      which would publish stale local data. Better: a predeploy step that fetches the live
      API into `web/public/` before `npm run build`.

- [ ] **Loop exits 0 when every series is disabled.** `restart: unless-stopped` restarts it
      either way, but monitoring would read that as a clean shutdown. Also
      `schedule_next()` sits outside `run_tick()`'s try/except — the one path where an
      exception kills the loop instead of being handled.

## Model questions worth revisiting

- [ ] **Persistence is unstable.** `alpha + beta` has been observed at 1.00, 0.58, 0.44 and
      0.16 on the same series within a day. At ≥1 there is no long-run variance and the
      multi-step projection stops mean-reverting. Currently logged as a warning and
      accepted, which is defensible at these horizons — the omega-drift term is 2–27% of
      horizon variance — but it would not stay harmless if the horizon grew.

- [ ] **One-step lag after a refit.** `recalibrate()` seeds `last_variance` from
      `conditional_volatility[-1]`, the variance of the bar that already closed, so the
      projection sums `sigma^2_t .. sigma^2_{t+h-1}` instead of `t+1 .. t+h`. It corrects
      itself as new bars arrive, except on the daily series, which refits every run.

- [ ] **Cone widths use the square-root-of-time rule.** Exact only when per-step variance
      is flat across the horizon. Storing the variance path (or a few checkpoints) would
      make the intermediate widths exact rather than approximate.
