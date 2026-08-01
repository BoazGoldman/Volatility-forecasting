# TODO

## Urgent

- [x] Data pipeline (`src/pipelines/productionDataPipeline.py`): implement `ProductionDataLoader` so `ForecastLive.update_forecast()` and `recalibrate()` can actually run end-to-end.
- [ ] Main (`main.py`): replace the skeleton with the new flow — schedule `update_forecast()` (frequent), `recalibrate()` (rare), and a periodic evaluation pass over due forecasts.
- [ ] Graphs (`web/src/graphs/*`, `web/src/app.ts`): align frontend with the new forecast series (`4h`, `24h`) and JSON exports.
- [ ] Logs (SQLite via `src/storage.py`): persist every forecast and its evaluation result so accuracy can be checked after 4h / 24h.
- [ ] API (`api/app.py`): rework to match the new storage schema and `Forecast` shape.
  - Replace `timeframe` query param with `series` (`4h` | `24h`).
  - Return `forecast_time`, `target_time`, `anchor_close`, `sigma`, `low`, `high` (not just `garch_forecast`).
  - Add an `/evaluations` endpoint backed by `read_evaluations(...)` for accuracy display.
  - Drop `include_delta_to_latest` (no longer meaningful once forecasts have bands).

## Tasks

- [ ] `src/models/LiveGarchModel.py`: implement the stationarity warning log when `alpha + beta > 0.999` (currently a placeholder `None`). Use `print` or `logging.warning` and include the values.
- [ ] Create a `Forecast` object (e.g. `@dataclass` in `src/models/forecast.py`) with at least: `series`, `forecast_time`, `target_time`, `anchor_close`, `sigma`, `low`, `high`. Have `ForecastLive.update_forecast()` build and store this instead of a bare sigma number.
