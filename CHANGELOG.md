# Changelog — aihydro-tools

All notable changes to the `aihydro-tools` Python package are documented here.
Format follows [Keep a Changelog](https://keepachangelog.com/en/1.0.0/).
Versioning follows [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [2.13.0] - unreleased

### BREAKING-VALUE: `extract_geomorphic_parameters` stream-network keys are measured from the MERIT-Basins network

Needs `aihydro-watershed>=0.5,<0.6` and (`attributes` extra) `aihydro-lsh>=0.5,<0.6`. `D_km_per_km2`, `Rn`, `C_km2_per_km`, `Rf`, `Cf_per_km2`, `MCh_km`, `Cs_m_per_m`, `Slope_10_85_m_per_m`, `HKR` and `G_Gray` were empirical stand-ins until 2.12.1 (labelled `APPROXIMATED_NO_STREAM_NETWORK`). They are now computed from MERIT-Basins reaches and a MERIT Hydro longest flow path, or are `null` with a reason. **Every value of these keys changes**; sessions, experiment tables and evidence packages that hold the old numbers (for example anything pinned to tools 2.10.0 through 2.12.1) keep stand-in values and must be recomputed before they are quoted. MERIT-Basins starts a reach at about 25 km2 of upstream area, so D, Cf, C, Rf and Rn are far lower than NHD-based densities and are `null` (`BELOW_NETWORK_THRESHOLD`) for small basins.

- **Tool.** `extract_geomorphic_parameters` passes the delineation method of the session watershed (`method_used`; a registered feature's own `method_used`/`delineation_method` metadata; unknown for a `geometry_geojson` override) to the producer. `data.stream_network` records `stream_network_source`, `stream_network_threshold_km2`, `flowpath_source`, `clip_rule`, `n_reaches`, `delineation_method_used`; `data.quality_flags` carry `STREAM_NETWORK_TIER_MISMATCH` (basin delineated by a non-MERIT method, for example NLDI; the MERIT network is still used, owner decision D2), `STREAM_NETWORK_TIER_UNKNOWN`, `BELOW_NETWORK_THRESHOLD`, `stream_network_unavailable:<reason>`, `flowpath_unavailable:<reason>`, beside `RELIEF_UNAVAILABLE`. The tool-side stand-in labelling (`stream_metrics_flag`, `approximated_attrs`, `APPROXIMATED_NO_STREAM_NETWORK`) is removed.
- **Data.** The first call per MERIT region stages `rivers##.db` and `flowdir##.tif` under the existing MERIT auto-stage policy (`AIHYDRO_MERIT_AUTO_STAGE=never` disables it; then the keys are `null` with `stream_network_unavailable:rivers_not_staged`). The flow path needs pyflwdir (the `delineation` extra); without it `flowpath_unavailable:pyflwdir_not_installed`. One metrics call may stage the MERIT vector set (`basins`, `rivers`, `megabasins`) and the flow direction of the region, up to about 4 GB on the first call in a region; if the policy declines (over the size limit), its own message is in the reason. Non-commercial, share-alike licence (as for the MERIT hybrid tier).
- **Cache.** The geomorphic result slot key now includes `stream_network="merit-v1"`, so sessions persisted before 2.13 (holding the old estimated stream values) miss and are recomputed.
- **Experiment defaults unchanged.** `D_km_per_km2` and `Slope_10_85_m_per_m` stay out of the default metrics (owner decision D1, 2.12.1); whether to restore them now that they are measured is an owner decision. Both remain selectable.
- **Citations.** `TOOL_CITATIONS["extract_geomorphic_parameters"]` no longer lists `nhd_nhdplus` (NHD is not used) and gains `merit_basins` and `merit_hydro` (entries use only strings already in repo code: the MERIT-Basins URL and the MERIT Hydro DOI; the Lin et al. full reference is not verified offline).
- Tests: `tests/test_geomorphic_stream_network.py` (replaces `tests/test_geomorphic_approx_flag.py`).

## [2.12.1] - unreleased

_Superseded by 2.13.0, which computes these keys and removes the label._

### Changed: ten geomorphic keys labelled as empirical stand-ins (no value change); two leave the default experiment metrics

`D_km_per_km2`, `Rn`, `C_km2_per_km`, `Rf`, `Cf_per_km2`, `MCh_km`, `Cs_m_per_m`, `Slope_10_85_m_per_m`, `HKR` and `G_Gray` come from empirical stand-ins in aihydro-watershed (drainage density from relief, main-channel length 1.5 x basin length), not from a stream network. Values are unchanged.

- `extract_geomorphic_parameters` appends `APPROXIMATED_NO_STREAM_NETWORK` to `data.quality_flags` (beside `RELIEF_UNAVAILABLE`) and sets `data.approximated_attrs` and `data.stream_metrics_flag` when the producer did not.
- **Experiment defaults (owner decision D1, 2026-11-30).** `D_km_per_km2` and `Slope_10_85_m_per_m` are no longer in the default metrics of `extract_geomorphic_parameters` experiments (now `DA_km2`, `Re`, `H_m`, `Rc`). They are empirical stand-ins until network-derived metrics replace them; they remain selectable by passing them in `metrics`. An experiment that relied on the old defaults will have two fewer columns.
- Pins: `aihydro-watershed>=0.4.8,<0.5` (the flag and constants), `aihydro-lsh>=0.4.4,<0.5` (the `attributes` extra: per-key flags, report tags, `attr_quality_flags` batch column).
- Tests: `tests/test_geomorphic_approx_flag.py`.

## [2.12.0] - 2026-11-18

### Added

- **`delineate_watershed_from_point` runs the area check shipped in aihydro-watershed 0.4.6 (audit 2026-11-14 Q-A, supported on held-out data in delineation-holdout-2).** New `gauge_id` (USGS station number, validated and zero-padded like the other gauge tools) and `verify_area` (default true). With a `gauge_id` the tool calls the router with `gauge_id=` and `lookup_reported_area=True`, so the polygon area is compared with the gauge's reported drainage area (USGS Water Data API, `api.waterdata.usgs.gov`, one request); an explicit `expected_area_km2` still wins and no request is made; `verify_area=False` skips the lookup. Without `gauge_id` the call is exactly as before. The result carries `data.area_check` (`reported_area_km2`, `source`, `rel_err`, `status`, `reason`), `data.reliability_state` (`verified` | `ambiguous` | `unverified`) and `data.ambiguous_outlet` (with `location_class` and `affects_reliability`, informational inside the conterminous US); the `_note` states them in words and the map layer metadata gains `reliability_state` and `area_check_status`. On `area_mismatch` the result gets a `quality_flags` warning and `watershed_reliability_warning` (the same shape the downstream middleware uses) and is not presented as verified; the watershed already marks it `unreliable`, so downstream tools warn as before. A failed lookup is reported as `area_unverified` with its reason and never raises. The lookup is recorded in `meta.area_lookup` (host, gauge id, whether attempted, status); the gauge id is kept there and not copied to `meta.gauge_id`, which stays null for a pour-point delineation because the id is only the lookup key, not an identity the delineation established. `verified` means area-consistent only, not proof of the outlet. Tests: `tests/test_delineate_area_check.py` (no network).
- **Coverage, stated plainly.** With aihydro-watershed 0.4.6 exactly as released, the check runs on the MERIT hybrid, MERIT/GEE, raw DEM and `small_catchment` tiers (the common tail of the router) but **not on results served by NLDI**, which is the default CONUS path (`auto` and `method="nldi"`): 0.4.6 returns those before the check (live smoke, gauge 01013500, `method="nldi"`: `area_check`, `reliability_state` and `reliability` all null). aihydro-watershed 0.4.7 fixes this (every polygon-returning path, NLDI included, runs the check), and this release requires it. If a tier ever returns no `area_check` despite a requested lookup, the tool says so: the `_note` carries `AREA CHECK NOT PERFORMED: tier <method_used> returned no area_check` and `meta.area_lookup.reason` repeats it with `attempted: false`. The tool does not repeat the check itself. The floor is `>=0.4.7` (see Changed).

### Changed

- **`aihydro-watershed` floor raised to `>=0.4.7,<0.5`** (was `>=0.4.0`): the area check needs the `gauge_id` / `lookup_reported_area` arguments and the `area_check`, `reliability_state` result keys (introduced in 0.4.6), and 0.4.7 is the first release that runs the check on NLDI-served results, the default CONUS path. Chosen over feature detection so the tool cannot silently skip a check it advertises. Behaviour change a user will notice: calling `delineate_watershed_from_point` with a `gauge_id` now makes one request to `api.waterdata.usgs.gov`; and, from watershed 0.4.6 itself, results can be `unreliable` more often (area mismatch, off-reach outlet outside the conterminous US).

### Fixed

- **`create_cn_grid` seals `basin_statistics` and the canonical `stats_basis`, and names the basis of every area field (DEMO-1 live F15/F11).** The polygon-masked statistics (`cn_mean_basin`, `cn_median_basin`, `cn_min_basin`, `cn_max_basin`, `cn_cells_basin`; aihydro-watershed >= 0.4.5) were only in the unsealed saved statistics file, so a caller had to read outside the sealed record. Now `data.basin_statistics` and `data.stats_basis` (only the package's `statistics.stats_basis`: `basin_polygon`, or `raster_extent` (the released 0.4.5 reports this while its `basin_statistics` and provenance say `basin_polygon`); `"unknown"` when it is absent, never taken from the basin block) are in the sealed `data`, together with `quality_flags` and `quality_warnings` (e.g. `basin_cn_stats_unavailable`). New `data.field_bases` labels each area field: the CN statistics and zone shares follow `stats_basis`; `lulc_classes`, `soil_group_percentages`, `hsg_coverage`, `kw_mean` and `pct_dual_hsg` are `raster_extent` (they cover the basin's bounding box, cells outside the polygon included); `lulc_class_fractions` (new in `data`, with `lulc_fraction_basis` and `open_water_fraction`) and the dual-group CN means carry the basis the package reports. Tests: `tests/test_cn_grid_basin_statistics.py` (6, stubbed package result; all fail on the previous code).

- **`compute_drought_index` derives `source_calendar` from the forcing's dates (DEMO-1 rehearsal F13).** The label `no_leap_dec31` was given whenever the forcing product was GridMET/Daymet by name, even when the forcing held 31 December of every leap year in its span (rehearsal: a forcing with the day present was reported as missing it, so the kernel would have forgiven a real gap on that day). Now the product check is only a precondition: the label is given only if the record's span contains at least one leap-year 31 Dec and none is present. All present, a mix, or none in the span gives `source_calendar: null`. A forcing without a `dates` array keeps the product-based answer (it cannot be checked). Tests: `tests/test_period_integrity.py` (2 new; both fail on the previous code).

- **`compute_twi` says when it fell back, and cites the DEM it actually used (DEMO-1 rehearsal F2).** When the full computation (rasters + map) failed and the tool returned statistics only, the result carried no flag in `data`, only a `_visualization_warning` side key. Now `data.twi_method` is `"fallback"` and `data.twi_method_reason` names the failure; aihydro-watershed's own `twi_method` is kept as `data.package_twi_method`, and `twi_method_reason`/`twi_mask_basis`/`n_valid_cells` (watershed >= 0.4.5) pass through unchanged on both paths. The tool-level `"fallback"` means "no rasters or map"; it is not a different numeric method (the statistics are the same computation), and the package's own `twi_method` is in `data.package_twi_method`. An exception with an empty message is flagged too. A statistics-only run with no failure (no workspace, `create_map=False`) is not called a fallback. The DEM source is derived from `dem_product` (new `meta.dem_product` / `meta.dem_source`): citations are `usgs_3dep` for 3DEP products and `copernicus_glo30` for GLO30 products (previously both were always added), and the map-layer `source` caption names the product instead of a fixed "py3dep". Tests: `tests/test_twi_fallback_flag.py`.

- **`compute_spectral_index`: bounded, recorded fetching and a request-keyed cache (DEMO-1 rehearsal F10).**
  - **Earth Engine request-size failures are retried, bounded, and the resolution is recorded.** The size estimate that under-coarsens lives in aihydro-data (`_coarsen_scale_for_budget`; the rehearsal requested 57.8 MB against a 50.3 MB cap at "33 m"); it is not changed here. The tools layer now makes the pinned-sensor attempt strict (`fallback=[]`) so the backend's error is visible, and on a request-size error retries once with tiled native-resolution export (not bound by the cap). Each period's `fetch_records` entry carries `resolution_m` (the final export resolution reported by the backend), `tiled_native_retry`, the served product, `product_substituted`, and every attempt; the result has a top-level `resolution_m`.
  - **The fall-through is recorded and bounded.** A size error never walks on to the policy chain (other sensors, Planetary Computer STAC); only a non-size failure does, and that attempt is recorded. A time series stops after `MAX_CONSECUTIVE_PERIOD_FAILURES` (3) consecutive failed periods and returns a structured partial result: `partial: true`, `stopped_early {after_consecutive_failures, limit, n_not_attempted, reason}`, `periods_not_attempted`, and per-period `attempts` in `periods_failed`. If nothing was served the `NO_DATA` error carries the same fields. A partial stack is not cached.
  - **The session cache is keyed by the request.** `index_<name>__<key>` (key = sensor, start, end, frequency, `mask_clouds`, `native_resolution`) is the cache entry, so a second call with another window or sensor computes its own result instead of colliding with the first. `index_<name>` still holds the latest result; `clear_session(['index_<name>'])` clears every keyed entry too. **Behaviour change:** `CACHED_INDEX_PARAMS_MISMATCH` is no longer returned (a different request is now simply computed); `test_cached_index_with_other_parameters_is_refused` became `..._is_not_served_and_not_refused`. Basin identity: the geometry is resolved before the lookup and its digest is part of the request key, and `index_*` slots (prefix) are now basin-gated in the session (`basin_identity.is_basin_dependent`), so re-delineation drops them, alias included, and a re-delineated basin never reads the previous basin's index. A size error, once seen, rules out the policy chain even if the tiled retry then fails for another reason (503). Sensor aliases (`Landsat-8`) share one key. Tests: `tests/test_spectral_index_bounds.py` (11; the 7 original and 4 review tests fail on the previous code).

### Documentation

- **Which USDA Soil Data Access host is tried, per aihydro-watershed version (DEMO-1 rehearsal F12).** New `docs/network-hosts.md`: every version read contacts `sdmdataaccess.nrcs.usda.gov` first and only (`SDA_URL` in aihydro-watershed), not the older `sdmdataaccess.sc.egov.usda.gov`. Transport differs: 0.4.0-0.4.4 retry with `requests` and then call a `curl` subprocess to the same URL (it bypasses proxies; read in 0.4.4, observed in 0.4.3, 0.4.0-0.4.2 not read); 0.4.5 and later use `requests` only (4 attempts, sleeps 2, 4, 6 s between attempts), raise on failure, and `fetch_soil_data` falls back to POLARIS. `soils.blob.core.windows.net` is marked unverified (it comes from STAC asset hrefs). No alternative canonical host was verified; the constant lives in aihydro-watershed. Also: `_leap_dec31_presence` (from #65) strips time zones before comparing dates, and malformed dates give `source_calendar: null`; test in `tests/test_period_integrity.py`.

## [2.11.0] - 2026-11-10

### Changed

- **The model step's observed-flow source is explicit: `streamflow_source` (`"session"` default, `"camels"` opt-in) on `train_hydro_model`, `propose_and_train` and `run_autoresearch` (P5).** `extract_basin_data` used to call `pygeohydro.get_camels()` first and fall back to the study's flow only when the gauge was not in CAMELS or the download failed, so a model silently trained on the CAMELS-US series (1980-2014, a different observed record) after contacting a host the study never listed. Now:
  - **BREAKING: HBV training now requires a fetched streamflow slot in the default mode** (previously it needed only watershed + forcing and could silently use CAMELS). Run `fetch_streamflow_data`, or pass `streamflow_source="camels"` to keep the old CAMELS data deliberately. No `aihydro-modelling` change is needed (the option lives in the tools layer; `ModelSpec` is untouched). Tests: `tests/test_streamflow_source.py`; `test_camels_streamflow_keeps_camels_label` now passes the option explicitly.
  - **Default `"session"`**: trains on the flow already fetched into the study; no `get_camels` call, no network. If the study has no flow, the tool refuses (`MISSING_PREREQUISITES` at kickoff, `MISSING_STREAMFLOW` from `extract_basin_data`) instead of reaching for CAMELS.
  - **`"camels"`** is an explicit opt-in. A gauge outside CAMELS (`not_in_camels`) or a failed download (`download_failed: ...`) raises `CAMELS_STREAMFLOW_UNAVAILABLE` with the reason in the message and `details`; it never falls back to session flow. An unknown value is refused (`INVALID_STREAMFLOW_SOURCE`) before a job is spawned.
  - The choice is recorded: the training result (`session.model`) and the run-log inputs carry `streamflow_source` (a closed enum: `session` / `camels`; no free-text data-nature field here, richer labels come from aihydro-data); autoresearch writes it to its final job status. The `data_source` label (`USGS+<forcing>` / `CAMELS+<forcing>`) is unchanged.
  - **Lineage for newer aihydro-modelling**: `extract_basin_data` also fills `streamflow_source`, `streamflow_area_km2`, `streamflow_unit_conversion`, `streamflow_fallback_reason` (always `None`: no fallback exists) and the gauge latitude (`latitude`, `latitude_deg`) on `TrainingData`, and the legacy HBV call forwards them to `train_hbv`, each only if the installed release declares/accepts the field. Older releases are unaffected.
  - Also: background jobs report modelling refusals (`QuarantinedError`, `BackendQuarantinedError`, `UncertaintyHeadQuarantinedError`, `LatitudeRequiredError`, `WaterBalanceError`) by their own `.code` instead of `TRAINING_ERROR` (duck-typed, works whether or not the class exists in the installed modelling); a `None` `gauge_lat`/`gauge_lon`/`area_gages2` in the static attributes is now replaced by the watershed value; the tool docstrings no longer advertise NeuralHydrology (neural backends are unavailable pending verification); the `modelling` extra is `aihydro-modelling[torch]>=0.6.2,<0.8` (NeuralHydrology backends are quarantined in modelling 0.7.0).

### Added

- **The model step's lineage (DEMO-1 rehearsal finding 4; H005 packets P2 and P6).** Four changes to what a training job reads, stores and seals:
  - **Training loads the series the study actually retained.** `fetch_streamflow_data` / `data_fetch` write `streamflow_<gauge>_<sha256[:12]>.json` (or, with no workspace, a file in the session data directory), but the job read a fixed `streamflow_<gauge>.json`: with a workspace the name never matched, without one no file existed, so `propose_and_train` failed with `streamflow data is missing daily arrays`. `_load_full_data` now follows the slot's own pointer (`data._data_file`, `meta.retained_series`), re-digests the file and refuses a sha256 that differs from the one recorded at fetch time (it never falls back to another file when the digest fails). The file read is declared in the call's lineage (`input_refs`, role `served_data`, with its digest). The old fixed name is used only when the slot names no file at all (forcing, sessions older than the pointer). New module `ai_hydro/modelling/retained_series.py`.
  - **The simulated series is referenced in the result as `simulation_series`** `{status, path, sha256, sha256_verified, rows, columns, scope, producer, producer_version}`. With aihydro-modelling >= 0.7.0 that is the package's `simulation.csv` and `simulation_sha256` (tools re-digests the file and flags a mismatch; it does not rewrite it). With 0.6.x, whose spec path returns no series, the record says `status: "not_available"` and why; its legacy HBV path exposes the scored test-period observed/simulated pairs, which are written to `simulation_scored_test.csv` (`k, obs_mm_day, sim_mm_day`; no dates, because that release returns none, and the record says so, `scope: "scored_test_days_only"`). Nothing is reconstructed or re-simulated. New module `ai_hydro/modelling/simulation_artifact.py`.
  - **The job's own run-log rows are sealed (P6).** The training job is a separate process the recording middleware never saw, so its `propose_and_train` / `model` slot rows had no sealed record (`rows_without_sealed_record`). The job now opens the same per-call capture around the work that writes those rows and calls the same `run_records.record_call` when its result is final: input digest over the job's own inputs (spec or flat parameters, `streamflow_source`), output digest over the reported result, parents from the slot reads, `extra.executed_by = "background_job"`, `extra.job_id`, `extra.simulation_sha256`. No new record format; best-effort (a recording failure never fails a finished model). New module `ai_hydro/modelling/job_seal.py`.
  - **`data_nature` is carried next to `spatial_support` (P2).** aihydro-data main (#17, shipping in 0.2.10) puts one of six classes (`gauge_observed`, `gridded_obs_derived`, `reanalysis`, `modelled`, `satellite_derived`, `mapped`) on `FetchResult` and the `data_fetch` result. Tools now copies it, as recorded, into the retained series payload and its `meta`, `data.retained_series`, the streamflow slot written from `data_fetch`, the served attempt in the sealed attempt trail, and, for the deprecated `fetch_streamflow_data`, the registry's declared label for `NWIS_STREAMFLOW`. The key is emitted only when the label is non-empty: aihydro-data 0.2.9 has no such field, so there the key is absent and output digests, the trail and the record digest are byte-identical to before; they change only once a non-empty label is present (aihydro-data >= 0.2.10). A value outside the six classes is treated as not recorded; nothing is inferred from a product name. New module `ai_hydro/data/nature.py` (its registry lookup catches only import and lookup errors and logs anything else).
  - **Retained-series loader never falls back when the slot names a file.** A missing file, invalid JSON or a file without `dates` is a refusal; the legacy `<slot>_<gauge>.json` is read only when the slot names no file. A file read with no recorded digest to check is flagged `digest_unverified` in the returned data and in the call's lineage (`<slot>_digest_unverified`, observed sha256).
  - **The job reports its own seal**: `seal_status` in `status.json` `partial_results` (`recorded`, `no_session`, `error: ...`). A job that fails after `post_run` wrote its row leaves that row unsealed (no final result to digest); the failed status says so.
  - Tests: `tests/test_model_step_lineage.py` (offline; the loader reproduces finding 4b with and without a workspace, digest tamper refused; series reference for 0.7.0 and 0.6.x shapes; sealed job rows verify and fail when a field is flipped; `data_nature` present, absent and invalid). `tests/test_runner_refusal_codes.py` now also checks the real `LatitudeRequiredError`, `WaterBalanceError` and `InsufficientDataError` from `aihydro_modelling.backends.hbv` (`importorskip`; the first two exist from modelling 0.7.0).

### Fixed

- **Bench task B-037 (`register_research_plan`) no longer fails with `STUDY_NOT_FOUND`.** Since 2.8.5 (R-01 / R-29, #24) `register_research_plan` refuses a study that does not exist, but B-037 was declared `call_style: mcp_tool`, which never creates the session, so the call hit a non-existent `bench-prereg-037`. The task is now `session_op` (the harness creates and saves the study first, as B-038 does). The oracle is unchanged: no `error`, and `prereg_id`, `content_hash`, `locked_at` present with `n_planned == 2`. Test-fixture change only; no product code touched. No other bench task registers on a missing study.
- **The offline bench now runs on pull requests.** `.github/workflows/bench.yml` gains a `pull_request` trigger (the `bench-fixture` job: catalog schema test, `-m bench`, scorecard). It previously ran only on push to `main`, nightly and manual dispatch, while `test.yml` excludes `bench`, so a red bench task could not be seen until after merge. `bench-live` is unchanged (nightly / manual only; its `if:` excludes pull requests). All 78 offline bench tasks pass locally.

## [2.10.0] - 2026-11-10 (dependency floors: aihydro-lsh 0.4.1, aihydro-data 0.2.9; lsh_attributes sealed)

### Changed

- **Dependency floors raised: `aihydro-lsh>=0.4.1,<0.5` (`[attributes]` extra) and `aihydro-data>=0.2.9,<0.3` (core dependency and every `aihydro-data[stac]` extra).** Both are on PyPI (published 2026-11-09).
  - **aihydro-lsh 0.4.1**: a shorter `lsh_attributes` description that fits under the 1500-character cap (`test_tool_description_cap`), the `session_id` argument that lets `lsh_attributes` calls be sealed into the run record (see below; 0.4.0 does not declare it), and outlet-based modelled flow.
  - **aihydro-data 0.2.9**: STAC multi-tile mosaic, source-grid fidelity, GEE tile loss now raises instead of leaving holes, 3DEP bilinear resampling, modelled-flow site identity, and cache markers. Tools already reads `site_resolution` from aihydro-data results (`mcp/tools_data_fetch.py`, `mcp/streamflow_slot.py`, `session/study_index.py`) and tolerates it being absent, so no tools code requires 0.2.9-only content and the raise is not a hard API dependency (0.2.9 extends `site_resolution` to modelled-flow site identity). The raise is justified because 0.2.9 fixes silent DEM holes for every DEM user (topography, relief, TWI, delineation DEM tiers); a floor keeps a fresh install from resolving a build that still has them.
  - `.github/workflows/install-alone.yml`: the `[attributes]` co-install job now also runs `tests/test_tool_description_cap.py` and `tests/test_lsh_attributes_sealed.py` against the PyPI-installed lsh (with `-rs`, so a skip is visible), which keeps the cap and the `session_id` seal proven against the real lsh descriptions. Its comment no longer says lsh is unpublished; the job now resolves lsh 0.4.1 from PyPI. `tests/test_camels_reference_pr4b.py` pin test follows the new data floor.

### Added

- **`lsh_attributes` calls are sealed into the session run record when they pass `session_id`.** No new rule: `resolve_call_session_rule` already reads `arguments["session_id"]` for every tool, so the argument that aihydro-lsh 0.4.1 added (`lsh_attributes(..., session_id="")`, unused by lsh itself) is all the middleware needs. Without `session_id` and without a bound chat/study the call is not recorded, as before. **This needs aihydro-lsh >= 0.4.1**: lsh 0.4.0 does not declare the argument, so its schema does not offer it and the call stays unsealed. The `[attributes]` extra now requires `aihydro-lsh>=0.4.1,<0.5` (see Changed). Tests: `tests/test_lsh_attributes_sealed.py` (stub with lsh's signature sealed and verified; unbound call counted as `no_session`; the installed plugin's `session_id` must be optional, skipped on lsh < 0.4.1).
- `lsh_attributes` is not added to the watershed-reliability `DOWNSTREAM_TOOLS`: lsh does not read the session watershed, so a watershed warning on its result would be wrong. The stale TODO and the `promotion_policy` docstring now say so.

## [2.9.0] - 2026-11-07 (data_fetch oddities, stdio protocol guard, delineation reliability surface, stac extras)

**Requires aihydro-data 0.2.8** (`aihydro-data>=0.2.8,<0.3`): the tools layer passes `fallback=` to aihydro-data's MCP `_data_fetch`, which 0.2.7 does not accept, and the point-dict fix lives there.

**Migration (behaviour change).** `data_fetch(mode="manual", product=...)` and `data_fetch_background(product=...)` no longer fall back to another product when the pinned one fails: they return the pinned product's error (the attempt trail records it). Before, a failed pin could be answered by a different product (GRIDMET_PRECIP failed, CHIRPS_IRI served). To keep the old behaviour, pass `fallback=[<product ids>]` explicitly; the result then sets `product_substituted: true` and `requested_product`, and the sealed run record gets `extra.product_substituted`, `extra.requested_product`, `extra.served_product`. Auto mode is unchanged.

### Added

- **Delineation reliability is surfaced (needs an aihydro-watershed that returns `reliability`; older ones are a no-op).** `delineate_watershed_from_point`'s `_note` states `RELIABILITY UNRELIABLE|PROVISIONAL`, the reason and the remedy; the map layer metadata carries `reliability`, `reliability_reason` and `remedy`. A new `WatershedReliabilityMiddleware` (inside the run-record seal) adds a `watershed_reliability` quality flag (`warning`, severity high, with the remedy) and `watershed_reliability_warning` to the result of every tool that consumes the session watershed when it is `unreliable`: `compute_twi`, `extract_geomorphic_parameters`, `extract_hydrological_signatures`, `create_cn_grid`, `fetch_forcing_data`, `fetch_soil_attributes_ssurgo`, `compute_soil_loss_rusle`. The released `lsh_*` tools take no `session_id` and read no session watershed, so they are not covered (TODO in `watershed_reliability.py`: add `lsh_attributes` once aihydro-lsh PR #6 is released). It warns and never refuses; the sealed record gets `extra.watershed_reliability: "unreliable"`. `provisional` is stated in the note and layer only. Tests: `tests/test_watershed_reliability_surface.py` (14, stubbed watershed results; one test checks the listed tools exist with a real `session_id` parameter).

### Fixed

- **`data_fetch(geometry={"lat":..,"lon":..})` returned `GEOMETRY_UNSUPPORTED_TYPE` ("Unsupported geometry input: float").** Root cause was in aihydro-data's collection auto-dispatch, which read the documented point dict as a `{label: geometry}` mapping; fixed there. The same misreading made `data_fetch(variable="streamflow", gauge_id=...)` fail with `GAUGE_WITH_COLLECTION` in every session (the gauge is resolved to a `{"lat","lon"}` point): it now routes to the pinned USGS fetch as documented. `GAUGE_WITH_COLLECTION` now says how many entries the geometry was read as and names the single-place forms.
- **`mode="manual"` + `product=` (and `data_fetch_background(product=)`) could serve a different product** (GridMET failed, CHIRPS_IRI answered). Over MCP a pin is now strict: the pinned product serves or the call returns its error (the attempt trail records the failure). New optional `fallback=[...]` opts in to named fallbacks; a substitute is flagged at the top level (`product_substituted: true`, `requested_product`, a `SUBSTITUTED PRODUCT` note). Auto mode is unchanged.
- **The no-Earth-Engine DEM tiers are installable.** `aihydro-tools[attributes]`, `[delineation]` and `[analysis]` now include
  `aihydro-data[stac]>=0.2.6,<0.3`. `GLO30_STAC` / `GLO30_ELEMENT84`, the only DEM sources without Earth Engine credentials outside the
  US, need `stackstac`, which no tools extra installed, so topography, geomorphic relief, TWI and the delineation DEM tiers failed
  off-EE (`aihydro-data[stac]` already carries it; `stackstac` was only reachable by installing that extra by hand). Resolver dry-runs in a
  fresh venv (Python 3.13): `[delineation]` and `[all]` add `stackstac` alone (0.1 MB); `[analysis]` adds `stackstac`, `pystac-client`,
  `planetary-computer`, `dask` and about 25 `pystac-ext-*` packages (about 2.7 MB of wheels); `[attributes]` adds the same plus `rasterio`,
  `rioxarray`, `xarray` (about 28 MB of wheels, most of it `rasterio`). One side effect: `stackstac 0.5.1` requires `pandas<3`, so these
  extras (and `[all]`) now resolve `pandas 2.3.3` instead of `3.1.1`; no conflict, and `aihydro-tools` itself only needs `pandas>=2.0`.
  The `with-attributes` CI job also imports `stackstac` now.
- **Critical: library `print()` output no longer corrupts the MCP stdio stream.** The server now reserves the process's original stdout
  for the protocol: at startup it saves fd 1 (`os.dup`), points fd 1 at stderr (`os.dup2(2, 1)`), rebinds `sys.stdout` to stderr, and
  serves the stdio transport on the saved fd (`ai_hydro/mcp/stdio_guard.py`, used by `aihydro-mcp` and `mcp_server.py`). Python prints,
  third-party prints, child processes inheriting stdout and C-level `write(1, ...)` all go to the log stream. Before, a tool that printed
  more than about 8 KB (the geomorphic, TWI and forcing paths do) flushed a fragment glued onto the front of a JSON-RPC response; the
  client dropped the unparseable line and waited out the call timeout, and smaller prints flipped the server to "disconnected" in the
  extension. This needs a small replacement for FastMCP's `run_stdio_async` (it has no stdout parameter) that relies on two private
  FastMCP names, so `mcp>=1.24,<2` is declared next to the existing `fastmcp>=2.14,<3` bound. Regression test:
  `tests/test_stdio_protocol_guard.py` (real subprocess, raw pipes; Python print, `\r`/`end=""` progress, `os.write(1, ...)`, 800 KB burst,
  child process; with and without `PYTHONUNBUFFERED`; plus an unguarded control that shows the corruption). Not covered: output written to
  fd 1 before `main()` runs (import time of `ai_hydro.mcp`) happens before the guard is installed. CI runs the guard test on Windows and
  macOS as well as Linux (`stdio guard` jobs in `test.yml`). The guard also protects stdin: the protocol's stdin is moved to a private
  non-inheritable fd (`os.dup(0)`) and fd 0 / `sys.stdin` point at the null device, so spawned children (a bare `Popen`, the core
  background-job worker, `pip`, `gcloud`, a `ProcessPoolExecutor`) can neither swallow protocol input nor, on Windows, block in start-up
  on the pipe the transport is reading (found in CI). Tools do not need to pass `stdin=DEVNULL`; the tests spawn a bare `Popen` and a
  `subprocess.run` with no stdin argument.

### Tests

- `tests/test_data_fetch_oddities.py` (11): background runner strict / opt-in / forwarded, sealed-record assertion; point and bbox dicts, `gauge_id` alone and with a point, strict pin, opt-in fallback flagged, served pin unflagged; all through the in-process FastMCP client (schema, middleware, wrapper).

## [2.8.9] - 2026-11-06 (aihydro-watershed 0.4.0 / aihydro-lsh 0.4.0 train, attempt trail, install-alone)

### Added

- **Attempt trail in the sealed run record** (AGU abstract claim: "each request records the sources attempted, the source ultimately used,
  and any limitations"). One rule in the record writer, no per-tool code: a call whose result (top level or `data`) or failure carries a
  `fallback_history` (aihydro-data fetches, aihydro-watershed delineation) gets `extra.attempt_trail` in its record: `attempts`
  (`source, outcome, reason`, plus `provider` when a product ran through another source), `source_used`, `limitations` (the string
  `quality_flags`, for example `RAW_DEM_EXPERIMENTAL_FALLBACK`) and, on failure, `error_code`. It is bounded (32 attempts, 16 limitations,
  `attempts_omitted` counts the rest), scrubbed of local paths, URL query strings and secret-shaped text, and sits inside the record seal,
  so editing or deleting an attempt fails `record_digest` verification and `replay.py`. The capsule carries it in `run_log.json`. It is kept
  on success and on total failure; before, only a 200-character `error_summary` survived a failed delineation and no list survived a success.
- **Cache and reuse never claim the origin's attempts.** A `cache_hit` result and a reuse row get `served_from: "cache" | "reuse"`,
  `attempts: []`, `origin_attempts` and the origin's `source_used`.
- **Coverage.** `data_batch_fetch` has a trail per label; `data_fetch_background`'s job keeps its history, returned by `get_data_fetch_result`
  on success and failure; `fetch_forcing_data` now surfaces the inner aihydro-data history per variable (`data.fallback_history`; before it
  was dropped); single-source fetchers (`fetch_streamflow_data`, `fetch_camels_us`, `fetch_soil_attributes_ssurgo`, and any `acquires = true`
  tool that declares its source) get a one-attempt `declared_source` trail; an unexpected exception that carries `fallback_history` keeps it
  through `_tool_error_to_dict`. `docs/session-integrity.md` lists exactly which tools carry a trail and which do not (the `lsh_*` tools do not yet).
- **`scrub_error_text` redacts more**: `file://` URLs and `~/` paths (basename only), URL userinfo, `Authorization`/`Bearer`/`Basic`, token
  prefixes (`ghp_`, `gho_`, `ghu_`, `ghs_`, `github_pat_`, `sk-`, `xox*-`, `AKIA`/`ASIA`). It also applies to `error_summary`.
- **Re-review fixes.** A batch result gets no `declared_source` of its own (its `product: "geomorphic"` is not a source): per-label trails only, nothing for an
  errored label without history, and an all-failed batch never reads as served. The serving backend (`upstream.backend`) outranks the static `meta.sources` list
  (`AIHYDRO_USGS_BACKEND=legacy_waterservices` is recorded as `legacy_waterservices`). The scrubber no longer redacts `sk-SoilGrids-250m-...`, "Basic Authentication"
  or "Bearer authentication", and keeps query strings on DOI and scholarly-index hosts (`mailto=` is still redacted).
- `Bearer <token>` is redacted at 16+ token characters (digit or not); `create_cn_grid`'s trail lists the land-cover source and the soil product (`data.*_product`).
- When more than one source served a call (`create_cn_grid`: NLCD and gNATSGO; forcing: one product per variable), the trail sets `sources_used` in order and `source_used` null; a single source is unchanged.
- **Older records.** Records written before this change have no `attempt_trail`. Absence there means "not recorded", not "no source was
  tried"; sealed rows are insert-only and are not rewritten, so they are not backfilled, and they keep verifying. A call that reports no
  `fallback_history` gets no key and its record digest is exactly what earlier versions produced (tested).
- A failed delineation carries its trail only with an aihydro-watershed that attaches `fallback_history` to the `ToolError` (the companion
  change in that package); with an older one the failure record has the error code and summary as before.
- **`[attributes]` extra** (`aihydro-lsh>=0.4,<0.5`), also part of `[all]`: puts the 11 `lsh_*` attribute tools (107 scalar CAMELS-like keys) on the
  installed server through the `aihydro.tools` entry point (audit C8: zero attributes on the installed build). **Needs aihydro-lsh 0.4.0 on PyPI first**
  (0.3.0 requires `aihydro-watershed<0.3` and cannot co-install with this package); until then `[attributes]` and `[all]` do not resolve.
- `install-alone` CI workflow: wheel-only install in a fresh venv, then the MCP server driven in-process with sockets refused (173 tools, a knowledge lookup, an
  aihydro-data product listing, the structured `MODELLING_NOT_INSTALLED` envelope). A second job, `with-attributes`, installs `[attributes]` from PyPI and checks the `lsh_*` tools register; it is blocking now that lsh 0.4.0 is on PyPI.

### Changed

- **Requires aihydro-watershed 0.4.0** (`aihydro-watershed>=0.4.0,<0.5`). Global delineation now defaults to the MERIT-Basins hybrid on pinned,
  SHA-256-verified `basins##.db` / `rivers##.db` (no Google Drive, no reachhydro shapefiles). `merit_ensure_basin` reports `delineator_ready` as
  "verified `basins##.db` and `rivers##.db` staged", and its `_note` says so.
- **`delineate_watershed_from_point`** takes `allow_downstream_expansion` (default `False`, passed to the router) and accepts `method="merit_hybrid"`
  (alias of `merit_basins`). When NLDI cannot tell a tributary reach from a larger stem the result carries `outlet_ambiguity` and the
  `NLDI_OUTLET_AMBIGUOUS` flag, and the `_note` says how to choose.
- `scripts/install_merit_minimal.py` and `scripts/merit-download-basin.py` stage through `ensure_basins_region` (verified, size-checked) instead of
  the Google Drive / delineator-clone route.
- `test_snap_outlet_nldi_conus` patches `aihydro_watershed.delineation.nldi_point.hydrolocation_comid` (watershed now makes its own percent-encoded NLDI hydrolocation request instead of pynhd's `comid_byloc`); no live calls.
- `delineate_watershed_from_point` docstring documents the `NLDI_OUTLET_AMBIGUOUS` quality flag (the outlet is not moved downstream without consent).

### Fixed

- **`extract_geomorphic_parameters`** keeps the string `relief_flag` ("relief_unavailable:...") as text and adds a `RELIEF_UNAVAILABLE` quality flag.
- **No slope without a metric grid.** `SlopeUnavailableError` from `slope_from_dem` / `compute_twi` reaches the caller as a structured
  `SLOPE_UNAVAILABLE` error (and `compute_twi` no longer retries the stats-only path that needs the same slope). The inundation HAND stack
  fails closed (`DEM_REPROJECTION_FAILED`) instead of continuing on the native CRS, and the UTM zone wraps (`% 60 + 1`, longitude 180 is zone 1).
- **`pip install aihydro-tools[all]` resolves from PyPI again.** `[all]` no longer includes `[modelling]`: `aihydro-modelling` is private and not
  on PyPI, so `[all]` failed with `No matching distribution found for aihydro-modelling` (AGU audit C1b). `[modelling]` remains as a separate,
  documented-private extra. The `MODELLING_NOT_INSTALLED` recovery text says the package is private and names the pinned `>= 0.6.2`.

### Tests

- Ported or retired the tests that patched functions removed in aihydro-watershed 0.4.0 (`merit_traverse_upstream_catchments`,
  `merit_load_catchment_topology`, `_try_download`); their behaviour is covered by aihydro-watershed `tests/test_merit_hybrid_default.py`.
  `ai_hydro.data.merit_download` stays a re-export shim: it emits a `DeprecationWarning` only when its functions are called (pinned in
  `tests/test_merit_download_shim.py`). The install-alone `with-attributes` job is blocking (aihydro-lsh 0.4.0 is on PyPI).

## [2.8.8] - 2026-11-05 (subagent identity and floor, layer aliases, layer facts, model-facing path scrubbing)

Extension 0.4.7 reads the trace facts and layer aliases this release adds; with older tools its trace card reads "not recorded".

A call can now name the subagent that made it, and the server keeps a floor under what such a call may do. Calls that name no
agent behave and record exactly as before (a sealed record's digest is unchanged). `agent` is asserted by the client: it narrows
what a call may do and never grants anything. Evaluation runs refuse calls that name an agent.

### Added

- **`delegable` column on every row of `tool_annotations.toml`** (`read | scoped | lead`, served as `_meta["aihydro/delegable"]`):
  73 read, 17 scoped, 94 lead (184 rows). Claims, the research plan, interpretation, claim binding, study lifecycle, profile and skills and host
  operations are lead-only. A tool with no row or no key reads as lead. A test fails a new row without it.
- **`AgentPolicyMiddleware`**: for a call naming an agent (`_meta["aihydro/context"].agent`), refuses a lead or host-audience tool
  (`AGENT_NOT_DELEGABLE`), an explicit `session_id` other than the call's study (`AGENT_CONTEXT_MISMATCH`), and any call in an evaluation run.
- **`extra.agent`** in the sealed run record of a call that named an agent (`agent_id, parent_agent_id, role, definition_sha256, team_id,
  lease`, `asserted_by: "client"`).
- **`aihydro_record_agent_run`** (host-audience) and an insert-only `agent_runs` table; **`export_session` writes `agents/<id>.json`** and an
  `agent_runs` manifest section (prompt text only with `include_agent_prompts=True`).

### Changed

- **Evaluation tool surface:** `aihydro_record_agent_run` is added to `HIDDEN_ALL_ARMS`, so every evaluation arm (C1-C3) lists exactly the tools it
  listed before this change; the diff against 2.8.7 is empty. P1 and Paper A stay pinned to their older tools versions and no bundle is edited.
- **Explorers lose five tools, deliberately:** `find_studies_for_gauge`, `get_project_summary`, `get_researcher_profile`, `list_skills` and
  `load_skill` are `lead`. They are read-only but reach beyond the agent's own study (every study on the machine, any project) or are the lead's
  (profile, skills). A shipped explorer that called them now gets `AGENT_NOT_DELEGABLE`; the extension's own READ list must follow.
- An agent's explicit `session_id` must be the study of its call context, or, when the host sends no `study_id` (the 0.4.6 extension sends
  `chat_id` only), the study its chat is bound to. `search_experiments` / `search_literature` accept `project_name` only for a project whose
  sessions include that study; for an agent `search_experiments` searches that study only (no other session of the project is loaded) and
  `search_literature` returns the project's shared literature index.
- Known gap: `aihydro:// resource reads do not pass through tool middleware; a host must not hand a child the resource surface.
- A call that names an agent never rebinds the chat (`helpers._bind`).
- `merge_session_shards` is `audience = host`.


### Changed

- **Map layer ids follow the host catalog's `layer_aliases`** (old id to surviving id, recorded when the extension merges duplicate layers). One resolver
  (`resolve_catalog_layer`, with chain, cycle and depth-cap protection, depth 8) serves `find_catalog_layer`, `map_update_layer`, `map_apply_symbology`,
  `map_remove_layer`, `map_fit_layer` and `bind_claim_to_item`; a tool that followed an alias acts on the surviving id and adds `alias_followed` and
  `requested_layer_id` (`requested_item_id` for `bind_claim_to_item`) to its result. A new link to an alias is recorded under the surviving id.
- **Claims bound to a merged-away id show on the surviving item, marked.** `claim_ids` stays direct links only; links recorded under an id the catalog says was
  merged into the item are listed as `claim_ids_via_alias: [{claim_id, bound_to}]` (survivor only; merged siblings never see each other), because `layer_aliases` is host
  data and must not pass for a link. The stored `map_item_claim_links` is never rewritten; a bind that followed an alias also records `map_item_claim_link_via`
  (`{item_id: {claim_id: requested_id}}`) in the study. `map_remove_layer` given an alias id refuses and names the surviving id. A study item recorded under a merged id reports `layer_alias_of`. `map_get_state` and `map_list_layers`
  return `layer_aliases` when the host recorded any.
- **`map_get_state` and `map_list_layers` no longer send absolute paths to the model.** The path fields of catalog entries and `metadata_snapshot`,
  `workspace_root`, `active_roi.workspace_path` and `host_workspace_ownership` are shown workspace-relative when inside the workspace and as
  `<outside-workspace>` otherwise; `recent_events` and `map_save_roi`'s `saved_to` get the same treatment (path-named fields at any depth, camelCase, `uri`/`url`, `file://` and `vscode-file://`, backslash-rooted and `..` paths; every string also goes through `session.refs.scrub_paths`, and the resolver, not-found and file-not-found messages are scrubbed); `load_geojson_for_layer` and the catalog file keep the absolute values.
- No change when the catalog has no `layer_aliases`.


### Added

- **A tool can state facts about the layer its run will make, and the layer carries them.** A result's `meta.layer_meta` (flat scalars, values cut at 200 characters; only the allowlisted keys `gauge_id`, `direction`, `distance_km`, `truncated` and `n_features` are kept, in `LAYER_FACT_KEYS`; any other key is dropped, so a result cannot put a path, status, claim link or host-owned id on a layer) is stored in the run row, and `map_add_layer_from_run` copies it onto the layer envelope beside `_run_id`, `study_id` and `tool`. Any tool may set those facts. A run that sets none writes the same row as before (no new key), and a layer from it gets no extra keys. Nothing is inferred.
- `gauge_flowlines` sets it: `gauge_id`, `direction`, `distance_km`, `truncated` (the tool's own flag, true when the 750-per-direction cap cut any direction) and `n_features`. The extension reads these instead of a file name or a layer name.

---

## [2.8.7] - 2026-11-02 (lookup class, series codes, reference-layer stamps, gauge index, flowlines)

Citation lookups get an `effect = "lookup"` class without weakening `readOnlyHint`; retained series keep USGS approval and qualifier codes and an information class; reference layers say when and for which view they were retrieved; a study index of the runs that hold a gauge; and `gauge_flowlines` for the map.

### Added

- **`effect = "lookup"` annotation class** (served as `_meta["aihydro/effect"]`) for `lookup_citation` and `get_citation_by_doi`: a pure question to a public
  reference service that changes no study state and writes only its own response cache. Their hints are unchanged (`readOnlyHint=false`, `openWorldHint=true`),
  so a host's read-only rule is not weakened; a host that wants Plan mode to verify a citation reads the class instead.
- **A retained series keeps its USGS codes and says what kind of line it is.** `data_fetch` now stores per-value `approval_codes` and `qualifier_codes`
  (aligned with `dates`, `null` where absent) when the served frame has them, and `information_class`: `observation` (a station's measurement),
  `model_simulation` (GloFAS, GEOGLOWS, Open-Meteo flood) or `unclassified`; a product is classed only where its nature is known. `load_run_series`
  returns the codes, `retained_series` reports `has_approval_codes` / `has_qualifier_codes` / `information_class`, and the series tools echo
  `information_class`. A hydrograph can then draw provisional days differently. Retained files written before this have no codes.
- **`find_studies_for_gauge`** (read-only, tier 3): the studies bound to a USGS gauge or holding runs that name it, with those runs (id, tool, slot, time, and where the
  gauge appears: key outputs, inputs or resolved place; never guessed from a name). Default scope is the current study's workspace folder; `scope="all"` searches every
  study on the machine. Up to 50 studies (`studies_truncated`), workspaces named by folder name only. Run logs are opened `immutable=1`, so no `-shm`/`-wal` file is
  created; a study with an uncheckpointed `-wal` is reported `run_log_recent_rows_may_be_missing`, and one whose log cannot be read `run_log_readable: false`. An
  SQL `LIKE` prefilter parses only rows that could hold the id (an integer-typed id still matches).

- **`gauge_flowlines`**: NHDPlus flowline geometry upstream (`UT`, all tributaries) and/or downstream (`DM`, main stem) of a USGS gauge within `distance_km`
  (1-200, default 50), from NLDI; US only (another country's id, or one NLDI does not know, gives `available: false`). At most two requests, a response-size
  cap and 750 features per direction (`truncated` says when it cut). The GeoJSON (NHDPlus COMID, direction, length from the coordinates) is written to the study workspace,
  recorded with the run and kept out of the model's context; `map_add_layer_from_run(run_id=_run_id)` draws it. The result has counts, lengths, bbox, the file
  and its SHA-256, request URLs and response digests, and a `limits` text. Tier 2; open-world, not read-only (network, and a file is written).

### Changed

- **Reference layers say when and for which view.** The gauge (`nwis-gauges-view`), dam (`nid-dams-view`) and WBD layers carry `metadata.retrieved_at` (UTC) and
  `metadata.query_bbox` (`west,south,east,north`, EPSG:4326); the gauge layer also carries the USGS request URLs, including the discharge-record queries. Each gauge point has its USGS
  `drainage_area_raw` (with `drainage_area_unit_note`: the API does not state the unit; USGS documents square miles) and `drainage_area_km2_if_sqmi`, and its
  daily-discharge record: `daily_discharge_record` is `yes` (with `daily_discharge_begin`/`_end`), `none` (asked, no daily-mean discharge series) or
  `unknown` (the record query failed), never `none` for a failure. No area is invented where USGS states none.
- **The map CLI's gauge and dam queries are recorded calls** (`gauges_in_view`, `dams_in_view`): the sealed record has the
  view, the counts and the retrieval time. **Recording needs `--session-id`** (the extension must pass it); without one the call is unrecorded and leaves no row. The layer does not yet name the run that produced it.
### Fixed

- `describe_tool` worked examples for `gauge_id` parameters use a valid site number (`01031500`) instead of a `<gauge_id>` placeholder, which the tool refused before doing anything; the read-only runtime guard's mislabel check now reaches the network code of gauge tools.

## [2.8.6] - 2026-10-31 (units, fetch summaries, lineage, literature search)

Unit labels on signatures, a data summary on every `data_fetch`, `trace_lineage`, BM25 literature search, `gauge_network_context`, and an
advisory check for numbers with no observed-data lineage. The audit now flags the wrong unit on old signature rows too.


### Changed

- **A tool's reads of stored results are recorded as its parents, at the read.** `HydroSession.get` / `get_result` now tell the
  recording middleware which run produced the slot value (`meta.run_id`), so every recorded tool that reads a stored result gets that
  run in `record.parents` without declaring it. Skipped: a tool reading its own earlier output (a cache check), tools that are not
  recorded (status and view tools), and any call that explicitly said `parent_unresolved` (that note wins). A recorded call that is not
  arbitrary code also gets `record.extra.lineage_basis = "slot_reads"`, meaning every slot read went through this path (files read
  directly are not covered). In a synthetic study, 0 of 5 slot-reading tools named their input run before and 5 of 5 do now.
### Added

- **`data_fetch` returns `data.summary`.** The result carried the first five rows and a row count, and no statistics, so an agent
  that wanted a mean went to a deprecated tool that returned one. `data.summary` has `n_dates`, `n_finite`, `first_date`,
  `last_date`, the requested window, `mean`, `min`, `max`, `units`, `n_missing_days` (calendar days in the window with no served
  date; daily series only), `n_dates_without_value`, and, when aihydro-data reports them (USGS), the approval and qualifier counts.
  `fraction_with_value` (finite values over the days the window spans) and `partial` (true below 1) say when a mean covers only part of the window (daily series; null for other timesteps). A `basis` string labels what the statistics are. The maths is `summarize_series`'s. It is about 650 characters with USGS counts.
  `data.units` maps `mean`/`min`/`max` to the unit so `[run:<id>#key_outputs.summary.mean]` carries its unit through the audit. Nothing
  already in the result was removed. With `cache=False` nothing is retained and there is no summary.
### Fixed

- **An old signatures row with no `units` map no longer lets "2.02 m3/s" through for `q_mean`.** `declared_unit` falls back to the signatures
  table (mm/day for `q_mean`, `q_std`, `q5`, `q95`, `q_median`) for a row whose slot or tool is signatures and which records no unit; other rows are
  untouched. The fixture of the original wrong answer (`tests/fixtures/audit_session_01031500`) now reports a `unit_mismatch` for it instead of
  passing it. `units` is also kept first, and whole, in a result's `key_outputs` when the 40-key limit applies.
### Changed

- **Passage search is BM25 (SQLite FTS5), not substring overlap.** `search_passages` now ranks with FTS5 `bm25()` (English stemming,
  any query word may match, rarer words count more). The old scorer counted substring hits divided by passage length with no IDF, so a
  four-word passage of `flow`/`index` fragments outranked a real baseflow-index passage. `resolve_passage_hash` is a keyed lookup
  instead of a scan. `passage_hash` is unchanged (a test pins two values from the previous implementation), as is
  `passage_index.jsonl`. A derived `passage_index.sqlite3` beside it is written by `index_passages` and needs no new dependency. A search
  never writes (the search and resolve tools are read-only): if the file is missing or older than the JSONL, the table is built in
  memory for that call. `search_passages_tool` results gain `score`.
- **Renamed `ai_hydro.knowledge.embeddings` to `ai_hydro.knowledge.passages`.** There were never embeddings; the module is keyword
  search and says so. The old name still imports and is the same module object. This is keyword matching: a query of "discharge"
  will not find a passage that says "streamflow".
- A query with no usable word (empty, or only stop words) now returns nothing instead of the first passages in file order.

### Added

- `bench/literature/run.py`: compares BM25, a grep-style baseline and the retired scorer by Recall@k on a gold file. The seed gold set
  (29 questions, agent-written from this repository's prose docs) is a harness check, not the decision set; see `bench/literature/README.md`.
- **`trace_lineage` (read-only).** What produced a run or claim (`up`), and what depends on it (`down`), from edges the records
  already carry: `record.parents`, run-valued `input_refs`, and a claim's run evidence spans. A plain Python walk
  (`ai_hydro.session.lineage`); no graph store. It keeps "no parents" apart from "unknown": a fetch is an `acquisition_root`
  (parents known, none); a sealed record with no parent and no reason is `undeclared`; `no_record`, `declared_unresolved` and
  `not_in_log` are also unknown. `upstream.complete` and `downstream.complete` are true only when nothing on the walk is unknown;
  `downstream.may_also_depend` lists later runs whose inputs are not declared. Tier 3, `readOnlyHint`.
- **Answer audit: advisory `no_observed_lineage`.** When a cited run's sealed record shows no path to observed data, the audit adds
  an advisory (never a block). Flagged: a run whose declared parents never fetched data, and a run of arbitrary code (`run_python`)
  whose inputs the record cannot show. Declared parents count only when every run the walk ends at is recorded as having read no stored result (`record.extra.lineage_basis`); otherwise the lineage is unknown, which is counted in `lineage_unknown_count` and never flagged. Advisories are listed once per run id in `lineage_advisories`, outside `violations` and `advisory_count`. "Fetched data" is read from the tool annotation table, so no
  tool names are listed (a new `acquires = true` key in the annotation table marks the true fetchers; open-world is not enough). What the audit accepts as evidence is unchanged. New report fields: `lineage_checked_count`,
  `lineage_flagged_count`, `lineage_unknown_count`, `lineage_advisories`.
- **`audit_interpretation(outcome=, unmet=)`.** `outcome` is `done | partial | infeasible`, with `unmet` listing what was not done.
  It is validated and sealed in the audit call's own run record (`record.extra.completion_outcome`, `completion_unmet`). The extension's
  `attempt_completion` is the intended caller; until it passes the fields, nothing changes.
- **`gauge_network_context`.** Streamgages upstream and downstream of a USGS gauge within `distance_km` (1-500, default 100) along the
  river network, from NLDI navigation (`UT` above, `DM` down the main stem), kept only if the USGS Water Data API shows a daily-mean
  discharge series (00060/00003) so lake and other NWIS sites are dropped and counted. Each gauge has name, location, USGS drainage
  area (square miles, plus km2) and its ratio to the starting gauge, the daily-record begin and end, and the Geoconnex mainstem PID;
  the starting gauge gets its Geoconnex gage PID. Every answer carries the request URLs and response digests and a `limits` text.
  United States only: another country's id, or an id NLDI does not know, gives `available: false` with a code, not a guess. A neighbour is
  a network fact, not evidence of independence or of no regulation. The tool changes nothing in the study; it makes network requests, so
  it is annotated open-world and not read-only. Tier 2.
  Bounded: at most 12 requests and 45 s per call, 80 candidates checked nearest-first (straight-line), 20 gauges per side. If a limit, an HTTP 429 or a
  service fault stops it, the result carries what was gathered with `incomplete: true` and the reasons. `API_USGS_PAT` is sent as `X-Api-Key` to
  `api.waterdata.usgs.gov` only. With a study, the answer is sealed: neighbours are a dict keyed by USGS id and the request URLs and response
  digests are strings, so a marker can cite `key_outputs.upstream_gauges.USGS-0xxxxxxx.drainage_area_sqmi`.
### Fixed

- **`q_mean` and its siblings are shown with their unit, mm/day.** The study digest (`aihydro://project/<prj>/context`) printed
  `q_mean = 2.01686 [run:...]` with no unit, and an agent wrote "Q_mean 2.017 m3/s". The signature flows (`q_mean`, `q_std`, `q5`,
  `q95`, `q_median`) are basin-depth rates in mm/day, not discharge. The digest now prints the unit the run recorded, falling back to a
  table (`ai_hydro/science/signature_units.py`, pinned to aihydro-watershed's `SIGNATURE_UNITS` by a test) for results that have no
  `units` map; dimensionless values print as before. `synopsis_for_llm`, the workspace `signatures_*.json` and the sealed result gain the
  same `units` map when the watershed did not supply one, and each row of `reference_comparison.table` carries a `unit`. Sealed rows already written are not changed.
- **`[run:<id>]` with no `#<field>` gets a specific fix hint.** It is still a hard `malformed_marker` that binds nothing; the
  message now says the value beside it was not checked, and the hint gives the marker to write.

### Tests

- `aihydro_chat_status` answers only for the calling chat: a test through the MCP handler pins the `CHAT_ID_MISMATCH` refusal
  (the guard itself shipped in 2.8.2).

## [2.8.5] - 2026-10-31 (tool integrity Wave T1)

Tool integrity Wave T1: fixes across the data, study, modelling and statistics tools from the 2026-10-30 audit, plus a
server that stays responsive while a tool runs. Requires aihydro-data >= 0.2.6 and aihydro-watershed >= 0.3.

**Results change.** SPI/SPEI, annual maxima, flood frequency, 7Q10, trend p-values, mean annual totals and aridity can
differ from earlier releases, or return None with a reason where the record does not support them. Bare coordinate
pairs and unknown study ids are refused, not guessed. Any stored HBV result needs re-running.

**Modelling integrity (T1-M, tool audit 2026-10-30 F2/F5/F6/F7/F9/F12):**

Requires aihydro-modelling >= 0.6.2 (the `modelling` extra is pinned to it; `gate_spec` refuses an older one with `MODELLING_TOO_OLD`), carrying the matching fixes (HBV water conservation,
`ModelSpec` `extra="forbid"` and per-backend defaults, `window_coverage`). **Any stored HBV result
from before that release came from a non-conservative kernel; re-run it.**

### Fixed

- **`get_model_results(job_id=...)` returns that job's own result or a refusal (F2).** An unknown, failed, cancelled, autoresearch or
  other-session job used to fall through to `session.model` and report `model_trained: true` with a different run's NSE. It now returns
  `JOB_NOT_FOUND`, `JOB_FAILED`, `JOB_CANCELLED`, `NOT_A_TRAINING_JOB` (`next_tools: ["get_leaderboard"]` for autoresearch),
  `JOB_SESSION_MISMATCH`, or `JOB_NO_SKILL`; `model_trained` is false in every one. A failed job was also missed because its
  `status.json` `error` dict was read as a lookup failure. A job needs no session resolution: it names its own.
- **Untrained models are not complete (F7).** The runner validates the resolved record against every window
  (`validate_with_data`, now with per-window coverage) and fails with `INSUFFICIENT_DATA` when a window is not covered; a run with no
  test-period NSE ends `failed`, never `complete`, and is not cached in the session. The runner keeps a refusal's own error code
  instead of `TRAINING_ERROR`. `get_model_results` reports a cached model without NSE as `model_trained: false`.
- **`train_hydro_model` shares the `propose_and_train` gate (F6, F12, F5).** Both reduce to one `ModelSpec` and pass
  `gate_spec` (`ai_hydro/modelling/spec_gate.py`): unknown keys refused with `did_you_mean`, overlapping fit/select/report periods
  refused, ranges checked, backend availability checked. Unset `epochs`/`learning_rate` resolve per backend (HBV 500 / 0.05, neural
  30 / 0.001); the job records the resolved values.
- **Mixed-basin and unit-mismatched sessions refuse (F9).** `BASIN_MISMATCH` when the watershed, streamflow or forcing slot declares a gauge
  other than the session's `site_id`; `UNIT_MISMATCH` when the streamflow slot declares units other than m3/s. Checked at kickoff and in
  `extract_basin_data`. Slots that do not declare a gauge are not checked.

### Changed (behavioural)

- `train_hydro_model` now refuses what it used to start: overlapping periods, an unknown `framework` (for example `ealstm`; use
  `framework="lstm", model="ealstm"`) or `model`, out-of-range values. Its `epochs`, `n_restarts`, `hidden_size` and `learning_rate`
  default to `None`. A neural job started without them trains at 30 epochs / lr 0.001 (was 500 / 0.05).
- HBV results carry `scored_period` and `n_scored`, and their test skill covers the whole reported test window.

### Fixed (T1-R: the server stays responsive while a tool runs)

- **No tool can block the event loop any more.** FastMCP 2.14 runs a plain `def` tool inline on the asyncio loop
  (`FunctionTool.run` -> `type_adapter.validate_python`). In tools 2.8.4 one sync tool waited on a lock that a worker thread of a
  35-year `fetch_forcing_data` held, the loop stood still for over an hour, every later call hit the client timeout and the
  final-answer audit never ran ("Audit not run"). Registration now turns every sync tool and resource function into an `async`
  wrapper that runs it in a dedicated worker pool (`AIHYDRO_TOOL_THREADS`, default 64) with the caller's contextvars
  (`_chat_id` / `_workspace` / study context, run-record capture, call notes), the original signature and docstring (the published
  tool schema is unchanged; checked tool by tool), and a cooperative cancel flag. One mechanism in `ai_hydro/mcp/offload.py`,
  applied where `mcp.tool` / `mcp.resource` are wrapped in `app.py`; no FastMCP internals are patched. The `async` tools' own
  `asyncio.to_thread` calls use the same pool and cancel flag. Sealing the run record (SQLite, up to a 30 s lock wait) also runs
  off the loop. A watchdog logs the blocking frame if the loop ever stalls again (`AIHYDRO_LOOP_STALL_WARN_S`, default 3 s).
  `wait_for_job` no longer sleeps on the loop.
- **Concurrent calls on one study no longer overwrite each other.** `HydroSession.save()` now three-way merges against what the
  object loaded when another call saved in between (a note written while a long fetch ran survives the fetch's later save),
  under a short, bounded write guard (in-process lock plus a sidecar `flock`) held only around compare-merge-write, never across a
  tool's network or compute. If the guard cannot be taken in `AIHYDRO_SESSION_WRITE_WAIT_S` (default 10 s; 0.25 s on the loop
  thread) the call returns a structured, retryable `SESSION_BUSY` naming the holder and the running tools, not a hang.
- **Forcing fetches are chunked, bounded and cancellable.** `fetch_forcing_data_routed` fetches `AIHYDRO_FORCING_CHUNK_YEARS`
  (default 5) at a time; between chunks it honours a client cancel and the request budget `AIHYDRO_FORCING_BUDGET_S` (default
  480 s, under the client's ~600 s timeout, then a retryable `TIME_BUDGET_EXCEEDED` with `chunks_done` / `chunks_total`; completed chunks are in aihydro-data's cache so "call again" resumes); every upstream
  call is bounded by `AIHYDRO_FETCH_CHUNK_TIMEOUT_S` (default 300 s) and reports MCP progress per chunk. The first chunk's product is
  pinned for the rest so the series is one product's; if a pinned chunk cannot be served the variable is fetched as one range, as
  before. Returned values and the result envelope are unchanged (tested against a single-call reference).
  `extract_hydrological_signatures` (which fetches streamflow and, for `precipitation="auto"`, precipitation) is bounded by
  `AIHYDRO_SIGNATURES_BUDGET_S` (default 480 s) and stops waiting on a client cancel; its inner fetch is not chunked, so its budget message says to fetch forcing first or use `precipitation="skip"`.
- **Review hardening (data safety under concurrency).** Claim, plan and registry tools (`register_research_plan`, `add_claim`,
  `update_claim_status`, `add_assumption`, `promote_claim_to_registry`, `check_registry_staleness`) hold the study's write guard
  from load to save, so check-then-set is atomic (two concurrent plan locks: exactly one wins). The save merge never replaces a
  locked or sealed record another call stored (structured `SESSION_CONFLICT`), treats any record with a `digest` / `sealed` /
  `locked` marker as one unit (no field mixing), no longer revives a list item the caller removed, and re-applies the basin-change
  drop after merging so slots computed for a replaced basin do not land next to the new watershed. matplotlib figure bodies are
  serialised and use their own figure object (two basins' figures could be written into each other's PNG). `file_lock_bounded`
  reports contention only for EAGAIN/EWOULDBLOCK (EACCES on Windows); a filesystem without `flock` (ENOLCK, ENOTSUP) degrades to the
  in-process lock with one warning instead of failing every save as `SESSION_BUSY`. A cancelled call is sealed as cancelled (the
  record says its worker may still finish) and its `session.save()` / `commit()` raise once the cancel is seen, so it cannot write
  a result after the client gave up. A reserved worker pool (`AIHYDRO_RESERVED_THREADS`, default 6) serves `audit_interpretation`,
  read-only tools and run-record sealing; `wait_for_job` is capped at 4 concurrent calls (`TOO_MANY_CONCURRENT_CALLS`); abandoned
  worker threads and pool saturation are logged by the watchdog. Async tools save off the loop with the normal wait. `SESSION_BUSY`
  now says what is and is not kept.
- Race fix: the file-digest caches in `session/store.py` and `session/basin_identity.py` returned a key another thread could have
  cleared between the store and the read.

Tool integrity Wave T1 (audit findings `tool-audit-{data,record,misc}-2026-10-30`; no version bump), grouped by lane: T1-S study and claim integrity, T1-G geometry boundary and gauge-first `data_fetch`, T1-A argument repair, T1-B basin identity, plus review follow-ups. Source for T1-S: `docs/vision-2040/findings/tool-audit-record-2026-10-30.md`.

### Fixed

**T1-S: study and claim integrity**

- **`data_fetch` and `data_fetch_background` refuse a mistyped `session_id`** with `STUDY_NOT_FOUND` instead of running as an unrecorded call. The session stays optional: with no id, the call runs as before.
- **R-06 The knowledge and workflow data files now ship in the wheel.** `pyproject.toml` package-data omitted `knowledge/*.yaml`, the
  bundled concept JSON and `workflows/*.workflow.yaml`, so in an installed build `get_variable_definition`, `list_known_variables`,
  `get_metric_definition`, `list_known_metrics`, `get_dataset_info`, `list_known_datasets`, `list_available_workflows` and
  `get_workflow_manifest` returned nothing (and "not found" for every id). `tests/test_wheel_packaging.py` builds the wheel from a clean
  tree, asserts every git-tracked non-Python file under `ai_hydro/` is in it, installs it and checks the registries and one tool of each kind
  from the installed copy. **`get_equation_definition` still returns "not found" for every id**: the loader reads `knowledge/equations.yaml`
  (schema `EquationDefinition`) and no such file has ever existed in the repository. That is missing content, not packaging; none was invented.
  `get_equation_definition` now says plainly that no equations are bundled. `get_metric_definition` accepts an id without the `metric.` prefix (`kge`).
- **R-02 `add_claim` runs the comparison gates it documents.** `comparison_ref` was copied into the claim after the status gate ran, so a
  comparison claim the producer said could not be claimed (`comparison_gate`) or whose CI excludes the forcing product
  (`forcing_scope_gate`) was recorded as `supported`/`weakly_supported`. It is now part of the claim before the gate.
- **R-01 / R-29 One study resolver: writing to an unknown study is a refusal.** `HydroSession.load` returns an empty session for an unknown
  id and `save()` made it real, so `add_claim(session_id="typoX")` silently created a study. New `resolve_existing_study` (and
  `HydroSession.exists`) is used by `add_claim`, `update_claim_status`, `add_assumption`, `list_claims`, `list_assumptions`,
  `promote_claim_to_registry`, `check_registry_staleness`, `draft_claim_from_run`, `register_research_plan`, `run_skeptic`, the 7
  validators, `define_experiment`, `run_experiment`, `get_experiment_table`, and the session tools `get_session_summary`,
  `get_session_health`, `get_session_raw_state`, `clear_session`, `add_note`, `archive_session`, `merge_session_shards`,
  `write_research_interpretation`, `export_session`, `register_feature`, `list_features`, `set_active_feature`, `bind_map_to_claim`, `bind_claim_to_item`, `audit_interpretation`, and `get_model_results` (without `job_id`). An id that names no saved study returns `STUDY_NOT_FOUND` with candidates and creates
  nothing. `start_session`, the delineation tools and the GeoWorkspace map tools still create; the compute tools (`fetch_*`, `extract_*`, `compute_*`, `separate_baseflow`, training tools) still open a study for an unknown explicit id (deferred, listed in the scan test). A scan test fails if a tool that takes
  `session_id` bypasses a resolver. **Behaviour change:** `list_claims` / `list_assumptions` report an unknown study as `STUDY_NOT_FOUND`
  (was `SESSION_NOT_FOUND`).
- **R-03 Retraction propagates to the registry.** `update_claim_status` / `add_claim` with `status="retracted"` retract the claim's
  registry row (`registry_retracted` in the result; the row records `retracted_by`, and an unreadable registry is reported as `registry_retraction_failed`, or refuses a reinstatement with `REGISTRY_UNREADABLE`); `check_registry_staleness` finds retractions made elsewhere, propagates them and
  reports `retracted_claims`; its note no longer says "All checked claims have current evidence" over a retraction. A retracted claim cannot be
  set back to `supported`/`weakly_supported` (`retracted_claim_gate`). `add_claim` on an existing claim keeps its `registry_id` and
  `promoted` link instead of dropping them.
- **R-07 A stale claim is not reinstated by a sentence.** From `stale`, `supported`/`weakly_supported` is refused (`stale_claim_gate`) while
  the claim still cites any source that changed; it is allowed once the evidence is re-bound to a different run, and the registry row stays
  `stale` until a human re-approves (`aihydro-approve`, then `promote_claim_to_registry`). Nothing here can promote. The skeptic's
  `registry_conflict` check, `check_registry_staleness` (`status_conflicts`) and `start_session` (`claim_flags`) now compare the study status
  with the registry row.
- **R-04 "Confirmatory" has to be earned.** `add_claim(prereg_id=...)` must name the study's own locked plan (`prereg_gate`). A claim is confirmatory only if it cites at least one run and every cited run is provably (timezone-aware timestamp) recorded after the lock, otherwise `post_hoc_plan` or `unverified_order` (so a free-text plan such as "baseflow analysis" cannot hide that the run came first), and plan entries that name no tool or slot are reported as unmatched. A plan locked
  after a planned analysis had already run is stamped `post_hoc`: claims on it are not confirmatory (`PREREG_POST_HOC` warning) and the
  defensibility report says so. The report counts a planned analysis as executed only when a run of that exact tool name happened after
  `locked_at` (substring matching removed). Plans and claims already on disk keep working: the report judges them from their timestamps and
  shows an unverified `prereg_id` as exploratory.
- **R-05 / R-32 Citation lookup is verified and honest about failure.** `get_citation_by_doi` resolves at the DOI endpoint (CrossRef, DataCite,
  Semantic Scholar) and returns only a record whose DOI equals the one asked for; a string that is not a DOI is refused. Free-text hits need
  title-word overlap of at least 0.6 on whole words (author names and years are not counted against a title, and fewer than two content words can never match); a capitalised query word absent from the title must be a family name in the hit's author list and a query year must be within one year of the record's (online-first dates), else the hit is only an unverified candidate; `high` needs title, authors and year to match, or a near-full-title match when the query has neither; weak hits come back as `not_confirmed` with unverified `candidates`, never as "no citation exists". A provider that cannot be reached is
  `CITATION_LOOKUP_UNAVAILABLE` (`unavailable: true`, `not_found: false`), never `not_found`; `not_found` is returned only when every provider
  answered. An unsupported `source_hint` is refused; `_render_apa` no longer crashes on an empty `container-title`.

#### Lane T1-P: period and statistics correctness

##### Fixed (tool audit T1-P, D07-D12)

Requires `aihydro-data>=0.2.6` and `aihydro-watershed>=0.3,<0.4` (pins changed; the SPI, annual-maxima and 7Q10 values change in
watershed 0.3.0). CI is red until both are on PyPI.

- **D07 `compute_spectral_index` trend.** `trend_slope_per_year` was the slope per time STEP (a monthly series rising 0.12/yr
  reported 0.01, a 12x error), fitted with failed months spliced out, and silently became an OLS slope with `p_value` None when
  `pymannkendall` was missing. A plain Mann-Kendall over a monthly series is also wrong in kind: the annual cycle is larger than
  any trend. Now, for `frequency="monthly"`, the seasonal Kendall test and seasonal Sen slope (Hirsch, Slack & Smith 1982; season =
  calendar month), abscissa in decimal years, so a failed month is a missing value in its own season. Theil-Sen plus Mann-Kendall
  (scipy `kendalltau`: exact p for small samples without ties, tie-corrected normal approximation otherwise) remains for `yearly`
  only. `trend_slope_per_year` and `p_value` are None with a `reason` when the series is under 2 full cycles or fewer than 6 calendar months have 2 or more values. With fewer than 3 years shared by some pair of used months the Hirsch & Slack covariance is undefined: `p_value` is None (reason given) and the slope is kept, rather than a p-value that ignores year effects. Records under about 5 years: the p-value is conservative in simulation (size 0.000 to 0.002 at 3-4 years). The p-value includes the Hirsch & Slack (1984) between-season covariance (size near nominal in simulation under AR(1) and year effects;
  the covariance form was validated by simulation, not checked against the paper's text); long-term persistence and short records are not
  handled, and the `trend` block says so. Months with 2 or more values are used (`seasons_used`, `seasons_dropped`); refused only if fewer than 6
  remain. A yearly series drops years clipped by `start`/`end` (`periods_dropped`); none left is `NO_COMPLETE_YEAR`. New: `n_periods_requested`, `n_periods_served`, `periods_failed`. `pymannkendall` is no longer used.
- **D08 `compute_drought_index`.** Passes `min_month_fraction`; reports `months_excluded`, `n_months_complete`,
  `month_convention`. A record ending on the 3rd of a month no longer reports that month as the `latest` extreme (SPI-1 -3.09 on
  the audit series); a gap is NaN months, not zeros (2010-07 -1.83 -> None). Behaviour comes from aihydro-watershed. The tool passes `calendar='no_leap_dec31'` when a forcing product never holds 31 Dec of a
  leap year (GridMET, Daymet), so leap Decembers are kept (SPEI only when BOTH precipitation and PET come from such products; CHIRPS plus GridMET PET gets none); the result reports `source_calendar`, `months_calendar_adjusted`,
  `n_months_in_span`, `n_per_calendar_month`.
- **D09 `compute_flood_frequency`.** New `year_type` (default `water_year`) and `min_year_fraction`; result states
  `statistic` ("annual maximum of daily mean discharge"), `year_convention`, `years`, `excluded_years`. The locked fixture
  `tests/test_period_integrity.py::test_locked_q100_fixture_...` (recipe in the test) gives Q100 988.1 -> 688.2 m3/s and Q2 292.5 -> 335.5
  once the partial first and last years are excluded. `lp3` is described accurately: method of moments on the logs, NOT Bulletin
  17C (no EMA, regional skew or PILF screening). The refusal for too few years points to `min_year_fraction` as well as a longer record.
  `map_flood_inundation` records `discharge_statistic` so a daily-mean Q100 is not labelled a peak; `_design_rainfall_from_record`
  now uses complete water-year maxima (disclosed in the design-hydrograph notes; its depth can differ from earlier releases).
- **D26 (part) `compute_flow_duration_curve`.** 7Q10 uses the climatic year and never windows across a missing day; result
  carries `low_flow_year_type`, `low_flow_years`, `low_flow_excluded_years`, `low_flow_windows_per_year`, `year_start_month` (also on `compute_flood_frequency`), and the convention is stored in
  `session.flow_duration` meta. A year also needs 95% of its 7-day windows evaluable (see aihydro-watershed 0.3.0).
- **D10 tool-side GEE extraction** (`ai_hydro/gee/timeseries.py`, `map_layers.py`): the same inclusive-end fix as aihydro-data.
- **D11 `fetch_forcing_data`.** `_strip_forcing_arrays` kept only numeric summaries and deleted every list, including
  `_warnings` and `variables` (the response said "0 variables" and no failure). It now keeps lists of strings/records, adds
  `variable_coverage` (finite days per variable), and the response carries top-level `_warnings`, `variables_failed`,
  `forcing_complete`. The forcing data gains `variables_requested`, `variables_failed`, `variable_provenance` (per
  variable: product, source, units, coverage_complete, missing ranges, notes). `mean_annual_precip_mm` / `mean_annual_pet_mm`
  are the sum over the 12 calendar months of (mean of the finite days in the month x days in the month): a missing day is not zero
  (3 mm/day with every fifth day NaN read 876 under the old rule, now 1095.75; with every other day NaN the old rule read 543 and the result is now None with a reason) and a missing season does not re-weight the year. None with a
  `..._reason` when a calendar month lacks a valid monthly mean in at least 80% of the record's years. The estimator is a monthly mean: a
  year-month is valid with at most 10 missing days and no run of 5 or more (WMO-No. 1203 s4.4.1(a), the sourced definition for a mean
  parameter; run test implemented as longest run < 5); the 80% of years is s4.4.2, defined for climate normals and applied by analogy; mean annual temperature and `calculate_water_balance_metrics` use the same basis, as does `wet_day_frequency` (a ratio per month, s4.4.1(d); None + `wet_day_reason` when unusable); `aridity_index` is computed on that same basis for P and PET (None + reason
  otherwise). `forcing_complete` is False when any column has NaN cells (`variables_with_missing_days`).
- **D12 sub-daily data in daily tools.** `separate_baseflow`, `compute_flow_duration_curve` and `compute_flood_frequency`
  refuse, through one shared loader (`_load_daily_streamflow`), and `extract_hydrological_signatures` applies the same guard (`STREAMFLOW_NOT_DAILY`) to a streamflow slot whose `interval` is not `daily` or whose dates are spaced under a day,
  whatever its label. `fetch_streamflow_data` refuses an `interval` other than `daily`/`hourly` (`interval="monthly"` used to
  return 15-minute data labelled monthly) and reports `median_step_s`; "hourly" is documented as instantaneous values at the gauge's step.
**T1 review follow-ups**

- **Citation matching (`ai_hydro/mcp/tools_citations.py`).** Words are accent-folded before matching ("Müller" matches "Muller"); a hyphenated or particle surname matches on any part (`Smith-Jones` is `smith`, `jones`, `smithjones`). A capitalised query word absent from the title counts only as a confirmed family name of the hit; any other (a surname the hit does not have, or a place name such as "Mississippi River" missing from the title) makes the hit an unverified candidate, wherever it sits in the query, because a wrong DOI is worse than a missed match. A near-full-title match with no author or year can reach `high` only when the title has at least five content words; a short topic phrase never does.
- **A same-gauge re-delineation keeps the gauge's streamflow record** (T1-B). Streamflow is observed at the gauge, so it is judged on the gauge alone when the stored stamp names one; slots computed from the polygon are still dropped. A slot recomputed in a legacy session is no longer listed in the unverified note (a product derived after reading the unverified copy still carries `basin_identity_inputs_unverified`). An override geometry in a study with no delineated watershed returns `NO_SESSION_BASIN` (was `UNEXPECTED_ERROR: 'NoneType' object is not subscriptable`).
- **Geometry boundary (T1-G).** `BOUNDARY_CHECKED` is set only when an `{"lat","lon"}` outlet was converted. A box-shaped world-wide geometry (-180 to 180, filling >= 90% of its bounding box) with an outlet or gauge is refused as "not a basin", not described as an antimeridian crossing.

**T1-G: geometry boundary and gauge-first `data_fetch`**

Owner feedback on the installed 0.4.3 build: `data_fetch(variable="streamflow", geometry=[-68.5828, 47.2375], ..., gauge_id="01013500")`
was refused with "geometry is in region 'global'" (the pair is GeoJSON order, read as lat,lon it is in the Southern Ocean), and the
agent then fell back to the deprecated tool and tripped on `start_date` / `end_date`. Without `gauge_id` the same call raised no
refusal and was routed to modelled products for the wrong place.

- **A bare coordinate pair is refused, never guessed (one boundary for every tool).** `ai_hydro/mcp/geometry_boundary.py`
  (`GeometryBoundaryMiddleware`, plus the same check inside `data_fetch` / `data_fetch_background` for direct calls) holds every tool
  argument named `geometry` or `geometries` to one rule: `[a, b]`, `(a, b)`, `"a,b"` and `"[a, b]"` return a retryable structured error.
  `GEOMETRY_AXIS_AMBIGUOUS` (both values within +/-90) shows both readings and the exact `{"lat":..,"lon":..}` fix;
  `GEOMETRY_AXIS_SWAPPED` (one value cannot be a latitude) states the only possible reading and still refuses. `{"lat","lon"}`, GeoJSON,
  a 4-number bbox (range and order checked: `GEOMETRY_BBOX_INVALID`), WKT and a gauge id pass. The tool schemas now tell the agent to use
  the dict form.
- **Every coordinate gets the same validator (tool audit R-11, D43).** Parameters are classified by name (`geometry`, `geometries`,
  `roi`, `*geojson`, `outlet`, `lat`/`latitude`/`*_lat`, `lon`/`lng`/`longitude`/`*_lon`), so a new tool is covered without being listed.
  `register_feature(lat=-100, lon=500, outlet_lat=95)` and the like return `GEOMETRY_RANGE_INVALID`; GeoJSON positions (including
  inside `*_geojson` strings and Feature collections) must be [lon, lat] within range, so projected coordinates such as
  `[500000, 5200000]` are refused; `outlet` is range-checked in its documented (lat, lon) order. A bare 4-number bbox with all values
  within +/-90 is axis-ambiguous like a pair (`GEOMETRY_BBOX_AXIS_AMBIGUOUS`, both readings and the fix); the explicit form is
  `{"west","south","east","north"}`, converted to a GeoJSON Polygon at the boundary. A scan test fails if any tool with such a
  parameter is not behind the validator.
- **A swapped `outlet` can no longer drive a modelled product.** A bare `outlet` pair is refused like a geometry pair (`{"lat","lon"}` is
  accepted and converted), and an outlet farther than 5 km from its geometry is `GEOMETRY_OUTLET_MISMATCH` (`data_fetch`, `data_batch_fetch`).
- `outlet` is part of the sealed call inputs; `data_fetch(outlet=...)` is typed `tuple | {"lat","lon"}`. Distances to a geometry use longitudes
  wrapped to the geometry, and a geometry written across +/-180 is refused (`GEOMETRY_ANTIMERIDIAN_UNSUPPORTED`) instead of mis-measured.
- **Every `data_fetch` result echoes `resolved_place`** (lat, lon, region or bbox, centroid, region), also sealed in the call inputs; a
  session `site_id` / BasinRef that names the place adds a top-level `session_note`.
- **`data_fetch` and `data_fetch_background` need no geometry when a gauge names the place.** `gauge_id` (or a session BasinRef with a
  verified `usgs:` alias, or a session whose `site_id` is a USGS gauge) locates the request: the point comes from the USGS Water Data API
  monitoring-location record and is reported as `resolved_location` and recorded in the call's inputs. The request is still pinned to
  `NWIS_STREAMFLOW` with no fallback (ADR-003 A2 unchanged). With neither: `GEOMETRY_REQUIRED` (retryable).
- **A gauge and a place that disagree are refused by name.** More than 5 km (aihydro-data's pre-registered gauge-to-outlet distance) between
  `gauge_id` and the geometry returns `GAUGE_LOCATION_MISMATCH` with both locations and the distance, instead of the misleading
  "region 'global'" text. If the gauge lookup cannot be made the old region rule still applies.
- **Deprecated `fetch_streamflow_data` accepts `start` / `end`** (arg-repair aliases to `start_date` / `end_date` when the tool has no
  `start` / `end` of its own). The tool stays deprecated; no parameter was added.

**T1-A: argument repair (D06, F20)**

- **Argument repair no longer changes what a call means (tool-integrity T1-A; audit D06, F20).** `area_m2=2.5e9` used to become
  `area_km2=2.5e9` with the value unchanged (peak 5,349,166,650 m3/s instead of 5,349); `rainfall_m` to `rainfall_mm`,
  `expected_area_m2`, `slope_length_mm` and `mode` to `model` behaved the same way. A rename is now applied only when the parsed
  semantic tokens of the two names are identical: units (`m`, `mm`, `km2`, `m3s`, `hr`, ...), bounds and axes (`min`/`max`,
  `start`/`end`, `lat`/`lon`), sides (`a`/`b`, `train`/`val`/`test`), single letters and anything with a digit. The rule is on tokens, not
  tool names, so it covers every tool. Beyond that, fuzzy renames now allow only a case or separator change or one typo inside a word of
  six letters or more, never a singular/plural change (`metrics`/`metric`, `gauge_ids`/`gauge_id`), never an added or dropped word
  (`feature_id`/`feature`, `dem_resolution`/`resolution`), and never a list or object pushed into a scalar parameter.
- A near-miss across units is refused with a structured `ARG_UNIT_MISMATCH` error naming the supplied and expected parameter and the
  expected unit (`rescaled: false`); the tool does not run and no value is rescaled. A bare name never picks a unit (`discharge` is not
  `discharge_m3s`).
- **Every applied repair is in the result.** Renames and type coercions are returned as `_arg_repairs` (a list of
  `{kind, from, to, rule}`), also on error results and on the self-help error. A tool that returns a list gets one extra text block.
- **The sealed run records the arguments that ran.** `RunRecordMiddleware` wraps `ArgRepairMiddleware`, so repair now hands the
  post-repair arguments to the capture: `input_digest` and session resolution use them (`sid=` now resolves as `session_id=`), and the
  record gains `extra.arg_repairs` and `extra.supplied_input_digest` (the digest of what the caller sent). `_arg_repairs` is a transport key,
  excluded from the output digest.
- A tool's own structured refusal (for example `SESSION_RESOLUTION_FAILED`) now carries `_arg_repairs` when a repair was applied.
- `"nan"`, `"inf"` and `"Infinity"` strings are no longer coerced to numbers.

**T1-B: basin identity (audit findings D01-D05, D33, D46)**

- **A new basin in a used session is no longer answered with the old basin's numbers.** Every basin-dependent session result
  (`streamflow`, `signatures`, `geomorphic`, `forcing`, `twi`, `cn`, `soil`, `ssurgo`, `baseflow`, `flow_duration`,
  `flood_frequency`, `drought`, `design_hydrograph`, `soil_loss`, `inundation*`) is stamped `meta.basin_identity`
  (`geometry_digest` + `gauge_id`). The session serves a cached result only when the stamp matches the basin it is asked about
  (`get_result`), and a slot only when it is not stamped for another basin (`get`). Replacing the session watershed with a
  different geometry drops every result held for the old basin, clears `site_id`/`site_type`/`site_name` (unless the new
  watershed names the same gauge) and logs the change in `session.extra["basin_changes"]` (D01, D02: `compute_twi` returned the
  old TWI as a cache hit; the signature kernel got the old gauge with the new area; flood frequency used the old gauge's flow).
  `camels` and `model` are multi-basin by design and are not dropped.
- **`feature=` binds or refuses.** `_feature_cache_resolve` now resolves through `_resolve_registered_feature`, so
  `compute_twi`, `create_cn_grid`, `fetch_soil_attributes_ssurgo` and `fetch_forcing_data` refuse an unregistered id (or a raw
  GeoJSON string) with `FEATURE_NOT_RESOLVED` instead of computing on the session basin (D03). `map_flood_inundation` maps the
  registered feature's geometry; a feature that is not the session basin needs an explicit `discharge_m3s`
  (`FEATURE_DISCHARGE_REQUIRED`) because the session's flow slots belong to the session basin (D04).
- `extract_hydrological_signatures(geometry_geojson=<another basin>)` is refused (`GEOMETRY_OVERRIDE_NOT_SESSION_BASIN`): the
  kernel used to get that geometry's forcing with the session basin's gauge, area and flow (D05). Register the basin with its
  gauge and pass `feature=`.
- `fetch_soil_attributes_ssurgo` writes the session `soil` slot (read by RUSLE) only for the session basin (D33).
- `delineate_watershed_from_point` slugs carry the sign of each coordinate (`basin_47p237_m68p583`), so mirrored points no longer
  share a session or file name (D46). Points with both coordinates >= 0 keep their earlier name; an auto-created session for a
  southern or western point is named differently from before.

### Changed

**T1-G**

- `data_fetch(variable, start, end, geometry=None, ...)` and `data_fetch_background(variable, start, end, geometry=None, ...)`: `geometry`
  moved after `start` / `end` and is optional (Python positional callers; MCP calls are by name). `data_fetch_background` also takes `session_id`.
- Tests that passed a bare `[lat, lon]` pair or a point several km from the gauge were changed to `{"lat","lon"}` at the gauge's recorded
  location (`tests/test_usgs_u3.py`, `test_series_tools.py`, `test_map_provenance.py`).

### Removed

**T1-A**

- Alias `site` and `site_id` to `gauge_id`: a site is not always a stream gauge. They now go through the teach path with `did_you_mean`.
- Fuzzy renames that were applied before and are now refused (39 distinct in the F20 sweep over all tool schemas), among them
  `mode` to `model` (`train_hydro_model`), `model` to `mode` (`data_fetch`), `series_a`/`series_b` to `series`, `series` to `series_b`,
  `gauge_ids` to `gauge_id`, `metric` and `metrics`, `variable` and `variables`, `feature_id`/`features` to `feature`,
  `dem_resolution` and `resolution`, `interpretation` and `interpretation_text`.

### Existing sessions

**T1-B**

A slot or cache entry written before this release has no stamp. It is **unverified**, never silently trusted and never a crash:
cache lookups treat it as a miss (the tool recomputes and stamps), slot consumers still read it, `session.summary()` lists it under
`basin_identity`, the consuming tools (`separate_baseflow`, `compute_flow_duration_curve`, `compute_flood_frequency`,
`compute_drought_index`) return a `basin_identity` block, and a result derived from it stays unverified
(`meta.basin_identity_inputs_unverified`). Sealed run records and the run log are untouched.

---

## [2.8.4] - 2026-10-30 (answer audit: USGS data codes)

### Fixed

- **Answer audit: USGS parameter and statistic codes are no longer flagged as uncited quantities.** "parameter 00060, statistic 00003
  (daily mean)" produced two hard `uncited_number` findings. A 5-digit zero-padded number is now exempt (reason `data_code`) only
  when a code keyword (`parameter`, `param`, `pcode`, `parameter code`, `parameterCd`, `parm_cd`; `statistic`, `stat`, `statCd`,
  `stat_cd`) sits directly before it, or the full word `parameter`/`statistic` directly after it in a sentence that names no metric. A metric word qualifying the keyword ("peak statistic 01234") blocks the exemption. A unit, sign, decimal, percent or a metric word in that slot ("discharge
  00060 cfs") still leaves it a quantity. HUC, EPSG, FIPS and NLCD codes were already exempt and now have tests. No other
  classification changes.

---

## [2.8.3] - 2026-10-29 (UX program Wave 1: map provenance T-M1, project registry v2 T-P1, active-study context T-R1)

The line stays on 2.8.x (owner decision, 2026-10-28). Three Wave 1 PRs ship together: map provenance (tools#16), project registry v2 (tools#15) and the active-study context resource (tools#17).

### Map provenance (T-M1)

Read `docs/context.md`, "Map provenance".

### Added

- **Provenance envelope on every pushed layer.** `push_layer`, `push_raster_layer`, `push_tile_layer` and
  `push_inundation_3d_manifest` stamp `chat_id`, `study_id`, `_run_id`, `tool` and `retrieved_at` into the layer metadata, and
  `source` when the tool named none (`aihydro:<tool>`; a tool's own source such as "USGS NLDI" is kept). The server stamps them
  (the host adds only `project_id` and the item id). They are not caller-overridable. A value that is not known is left out, never
  empty. `_run_id` is the id of the run row the call stores: a row a writer already stored in the call, else an id reserved at the
  first push (`run_records.run_ref_for_layer`) that `post_run` and the run recorder then store the row under. The study recorder keeps
  `chat_id`, `source` and `retrieved_at` on the `layer:<id>` manifest entry.
- **`bind_claim_to_item(claim_id, item_id)`.** One ledger link in the study (`extra.map_item_claim_links`) plus a
  `map_item_claim_linked` ledger event. Claim status is never stored on the item, the manifest entry or the link.
  `CLAIM_NOT_FOUND` and `ITEM_NOT_FOUND` are structured errors. Idempotent. (`bind_map_to_claim` is unchanged.)
- **`map_get_state(scope="chat"|"project", chat_id?, workspace?)`** adds `items` (each with `item_id`, `study_id`, `run_id`, `tool`,
  `chat_id`, `source`, `retrieved_at`, `sha256`, `in_host_catalog`, `claim_ids`), `scope`, `resolved` and, for the chat scope,
  `unattributed_item_ids` (layers recorded before the envelope). Default scope `chat`; the existing host fields are unchanged.
  `INVALID_SCOPE` for any other value. A project is keyed `dir:<sha256(realpath)>` (`ai_hydro/session/project_key.py`, the one
  helper T-P1 switches to `prj_...`).
- Capability flags `map.provenance_envelope`, `map.layer_from_run_artifact`, `map.claim_links`, `map.state_scope`, `jobs.context_echo`.

### Changed (behaviour)

- **`map_add_layer_from_run` reads the run row through the session store and the geometry from the run's recorded artifact.** It used
  to parse the study JSON for `_run_log` (empty since the run log moved to SQLite) and scan `key_outputs` for GeoJSON. Now a run
  with no recorded GeoJSON artifact returns `NO_GEOMETRY_ARTIFACT`; also `RUN_NOT_FOUND`, `STUDY_NOT_FOUND`, `ARTIFACT_MISSING`,
  `ARTIFACT_MODIFIED` (the file no longer matches the digest recorded for the run) and `ARTIFACT_NOT_GEOJSON`. `geojson_key` now
  selects an artifact (`artifact_id` or workspace path). The `add_layer_from_run` map command carries a `provenance` object.
- **`data_fetch_background` captures `chat_id`, `study_id` and `workspace` at submit time** (`job_config.json` `context`), and
  `BaseJobRunner` echoes `context` into every `status.json` it writes. The job is a detached subprocess (`Popen`), so the
  ContextVars of the submitting call never reach it (tested).

## Also in 2.8.3: project registry v2 (T-P1) and active-study context (T-R1)

### T-R1: active-study context resource; `research.md` retired

- **Added** resource `aihydro://project/{project_id}/context?chat=`: the digest of the chat's active study (and only that
  study) plus the researcher profile (<= 1 KB, user-edited fields). Values are re-read from the run log and rendered in
  audit grammar (`name = value [run:<id>#key_outputs.name]`, B6); a final gate withholds any line with a number outside a
  `[run:]`/`[claim:]` marker. Read-only. No memory entries yet. Capability `project.context_resource`.
  New module `session/study_context.py`; see `docs/context.md`.
- **Changed** `.aihydrorules/research.md` is a one-release stub (M8) pointing at the resource. It is written when absent or
  holding an old digest and never rewritten once it is the stub (`HydroSession.write_research_context`,
  `ProjectSession.write_research_context` and every `save(sync_context=True)` path now only ensure the stub).
- **Backup:** a `research.md` that is neither the stub nor a digest AI-Hydro generated (a hand-edited file) is copied once to
  `.aihydrorules/research.md.bak-<UTC timestamp>` before the stub replaces it; a generated digest is replaced without a copy.
- **Hardened** (review of the first push): free-text fields are neutralised (`[run:`/`[claim:`/`[lit:` defused) before the numeric
  gate, so an agent-written profile field, site name, label or project title cannot supply a forged marker; the grammar's
  plain-integer and long-digit exemptions apply only to the study's own site id; numbers render as plain decimals
  (`1000000`, not `1e+06`).
- **Removed** the project digest writer with bare `(BFI=...)`/`(NSE=...)` values (`session/project.py`).
- **Tests** `tests/test_study_context.py`; the research.md tests in `test_rules_dir`, `test_provenance_units`,
  `test_context_diet`, `test_staleness` and `test_camels_reference_pr4b` now pin the stub.

### T-P1: project registry v2

### Added

- **Project registry v2** (`session/project_registry.py`): `prj_<ULID>` projects, one per workspace directory, at
  `projects/<prj_id>/project.json` (schema `aihydro.project/2`, `root_dir_aliases`, `revision`). Atomic write (temp + fsync +
  rename) under the project's cross-process lock, both reused from the binding store (`registry.locking.atomic_write_text`);
  `expected_revision` detects a lost update. Slug-keyed `ProjectSession` projects are untouched; `prj_` is a reserved name prefix, compared case-insensitively and retroactively: `ProjectSession` refuses any name starting `prj_` in any case (a case-variant name overwrote a registry file on case-insensitive filesystems), and `ProjectSession.list_all` skips such directories.
- **Host-audience tools** (`audience = "host"`, the first tools to carry it; `list_available_tools` and `aihydro_describe_capability` do not name them, `describe_tool` still resolves them by name): `ensure_project`, `rename_project`,
  `set_project_default_study`, `add_project_study`, `remove_project_study`.
- **Resources** `aihydro://project/by-dir{?path}` and `aihydro://project/{project_id}`: labelled studies, default study and its
  confirmation, duplicate groups, `moved_candidates`.
- **Resolver rule `project_default`** (chain step 4): the CONFIRMED default of the call's project (`_meta.project_id`, new
  context field, else the project of the call's own `_meta` workspace; never `active_workspace.json`). An unconfirmed default never resolves; it is the first candidate of
  `SESSION_RESOLUTION_FAILED` (`suggested_default: true`).
- Every bind (auto-create, rebind, explicit id, project default) adds the study to the chat's project (`added_by: auto`).
- Creating a project links the studies of its folder (M3/M4, `added_by: migration`) with an unconfirmed suggested default.
  Duplicate studies of a project are alias-grouped on read (D8); nothing is merged.
- Capabilities: `project.registry_v2`, `project.host_ops`, `project.revision_check`, `binding.project_default`,
  `binding.meta_project_id`, `study.minted_ids`.

### Changed

- A study created with no id is minted `st_<ULID>` (was `hydro-<8hex>`). Named studies keep their ids.

---

## [2.8.2] - 2026-10-28 (UX program Wave 0: study binding v2 and the study recorder; T-B1, T-B2)

Fixes the 2026-10-28 owner failure: a chat launched from the map called the read-only `measure_feature` and
ended in `SESSION_RESOLUTION_FAILED` with no recovery path. The recovery tools read no chat id and bound
nothing, the binding file was one-chat-per-study (a second chat stole the first's binding), and no tool
recorded which study owns which file. No tool is renamed; one optional argument is added (`include_hidden` on `aihydro_rebind_chat`). Read `docs/context.md`.

### Changed (behaviour)

- **The global "most recent study on disk" guess is OFF by default** (owner decision 2: it picked `test-*` and
  unrelated studies). `AIHYDRO_RECENT_SESSION_FALLBACK=on` (also `1`/`true`/`yes`) turns it back on for this release
  only; it stays off in an evaluation run. The guess no longer picks from hidden (test, archived) studies. The
  project default (T-P1) replaces it.
- **One study in the workspace resolves** (new rule `workspace_single_study`): exactly one visible study whose
  `workspace_dir` is the call's workspace. The result carries a `session_note`; a read-only tool does not bind the
  chat, a writer does. Closed to `audit_interpretation`, evaluation runs, and state-changing admin tools
  (`clear_session`, `archive_session`, `add_note`, ...), which need a named or bound study.
- **`SESSION_RESOLUTION_FAILED` lists candidates**: at most 5 `{study_id, label, last_run}` (the workspace's studies,
  else the most recent visible ones) and `next_tools` naming `aihydro_rebind_chat`.
- **`aihydro_rebind_chat(study_id)` and `aihydro_chat_status()` read the injected chat id** and actually bind. An explicit
  `chat_id` must equal it (`CHAT_ID_MISMATCH`); without a chat context it must be a ULID and not a study id. Rebinding to a
  study that does not exist no longer creates it: `STUDY_NOT_FOUND` with candidates. The `aihydro_chat_status` output keys are
  frozen by a contract test (`bound`, `study_id`, `chat_id`, `computed_slots`, `notes`, `message`; unbound: `bound`, `study_id`,
  `chat_id`, `message`); candidates for an unbound chat are named in `message`.
- **`start_session(session_id)` binds the chat** (not with `shard_id`, not in an evaluation run, not when `session_id` is omitted).
- **`active_workspace.json` is ignored when the call carries its own context** (`_meta` or the legacy hidden arguments). It was
  machine-global, written by the last-focused VS Code window.
- Results gain `session_binding` (`{chat_id, study_id, label, previous_study_id, bound_by}`) when the call changed a chat's
  binding (an auto-create on delineation, a rebind, an explicit `session_id` on a writer). Not added in evaluation runs.

- **Review fixes (same release).**
  - `aihydro_rebind_chat` gains `include_hidden` (default false). Archived and test studies are refused with `STUDY_HIDDEN`
    unless it is true; the tool is unavailable in evaluation runs (`NOT_AVAILABLE_IN_EVALUATION`).
  - An explicit `session_id` / `_meta.study_id` binds only a study that already exists. `start_session(session_id)` binds an
    existing study unless it belongs to a different workspace, and then returns `session_binding_skipped` with the reason, binds
    nothing and does NOT change the study's `workspace_dir` (re-homing is never a side effect). A new study binds only when the
    call carries a workspace. With no call context, `workspace_single_study` serves read-only calls only.
  - The binding file is written under a cross-process lock (`chat_bindings.v2.json.lock`) with temp + fsync + rename; reads
    never write. A corrupt file is quarantined as `chat_bindings.v2.json.corrupt-<ts>` with a warning and never overwritten.
  - Recorder: files over 64 MB are listed with `hash_deferred: true` and no `sha256`; shard writes are not recorded.

### Added

- **Binding store v2** (`session/chat_binding.py`): `chat_bindings.v2.json`, many chats to one study, no stored inverse, `bound_at`
  and `bound_by` per binding. Chat ids must be ULIDs and not equal a study id (`bind("basin_x", "basin_x")` raises). The v1 file
  `chat_studies.json` is imported once (original kept as `chat_studies.json.v1.bak`; entries that are not valid chat ids are
  skipped and counted), then never read. A derived v1-shaped projection (active studies only) is still written for one release
  so the installed extension's header chip keeps working. The pinned 2.3.7 server reads and writes only v1: give it its own
  `AIHYDRO_HOME` (OD-1), since the projection overwrites a shared v1 file.
- **Study recorder** (`session/artifact_recorder.py`, one call site in `run_records._record_call`): every file a tool writes
  through `HydroSession.write_workspace_file` and every layer it pushes through `map_events.push_*` is recorded in the owning
  study's `artifact_manifest` as `{artifact_id, kind, type, path, sha256, size_bytes, study_id, run_id, tool, recorded_at}`;
  `run_id` is the call's run row. Before this the manifest was empty in all 25 live studies.
- **Study labels** (`session/study_index.py`): user label, else site name plus gauge alias, else outlet coordinates, else
  "<id> (unnamed study)"; never a bare id.
- **Resources**: `aihydro://study/list{?workspace,include_hidden}` (labels, no full session loads; archived studies and
  `test-*` / `e2e-proof-*` studies with no workspace are hidden by default, never deleted),
  `aihydro://study/by-artifact{?path,workspace}` (rule `manifest`, or `artifact_name_heuristic` returning candidates only for
  files written before the recorder), and `aihydro://capabilities` (flags such as `binding.v2`, `study.by_artifact`;
  hosts detect features by flag, not by version).

### Tests

- New: `test_binding_store_v2.py`, `test_study_resolution.py`, `test_study_recorder.py`, `test_binding_acceptance.py` (the
  failure replayed: host binds, read-only `measure_feature` resolves by `chat_binding`; an unbound two-study folder returns
  labelled candidates and the recovery tool works; a one-study folder resolves).
- Updated for the new defaults: the recent-study guess is opt-in, chat ids are ULIDs, a study may have many chats.

## Also in 2.8.2 (Wave 0: context diet T-C1, annotation vocabulary T-A1; tools#13)

### Changed

- `list_available_tools` no longer dumps the registry. With no arguments it returns one deterministic page (sorted by name,
  name plus one-line summary) capped at about 4,000 characters (it was 135,896 characters on 162 tools; measured as the length of the text block of the `tools/call` result as the in-memory
  FastMCP client returns it, the same method before and after, in an environment without the private lsh/modelling plugins; other
  installs differ, e.g. 142,556 with more tools). New optional arguments:
  `domain=` (that domain's tools, same domains as `aihydro_describe_capability`), `name=` (one tool in full: description and
  parameters), `offset=` / `limit=` (paging; the answer carries `next_offset`, `None` on the last page). `n_tools` is now the total
  that matches, not the length of `tools`. The server instructions, the hot-mode note and the unknown-tool hint no longer send the
  agent to the full listing.
- `write_research_interpretation` no longer rewrites `.aihydrorules/research.md` (it is part of the agent's prompt; the rewrite
  busted the provider's prompt cache mid-task). The interpretation is stored in the session as before; `research.md` is regenerated at
  `start_session` (and archive, shard merge, export) only. `written_path` is now the session file, and `_note` says so.
  `_write_tools_md` leaves `tools.md` untouched when the content is identical.

- `start_session` returns the last 5 notes (each trimmed to 240 characters) plus `notes_total`, so a long study cannot push it past
  about 4,000 characters; `get_session_summary` still returns every note. `list_available_tools`: `limit` of 0, `None` or below 1 means no
  limit beyond the size cap (a negative `limit` used to mean 1); `offset` below 0 is 0.
- `map_add_layer_from_run` resolves its session file through the session store's path rule, so a `session_id` such as `../x` cannot
  read outside the sessions directory.

### Added

- Annotation vocabulary in `tool_annotations.toml` (data only, inert until a host reads it), served in `tools/list` `_meta`:
  `effect = "ui"` -> `aihydro/effect` (13 UI-only map and preview tools), `requiresConsent = true` -> `aihydro/requiresConsent`
  (`log_researcher_observation`, `update_researcher_profile`), `audience = "host"` -> `aihydro/audience` (mechanism only; no tool uses it
  yet). No `readOnlyHint`, `destructiveHint`, `idempotentHint` or `openWorldHint` value changed. The mechanism is generic
  (`tool_surface.META_KEYS`); no code branches on a tool name.
- Tests: `tests/test_context_diet.py` (cap, paging, `start_session` result size and no package map, `research.md` untouched);
  vocabulary, static and runtime `ui` checks in `tests/test_tool_surface.py`.

### Not done (follow-up)

- Hot-set trim (45 tools, 58.8k characters of schema and description) needs the A/B against task success; it is deliberately not
  done here.

---

## [2.8.1] - 2026-10-28

### Changed

- Reworded the slope_fdc definition provenance to describe the definition neutrally; values unchanged. The `slope_fdc` caution in
  `knowledge/camels_metadata.json` (both copies) and the reference ATTRIBUTION note now describe the definition only. (The earlier
  wording remains in git history; that is accepted.) The `signature_definitions` provenance strings are emitted by
  aihydro-watershed, whose neutral wording ships in 0.2.1, so the dependency floor is now `aihydro-watershed>=0.2.1,<0.3`.
- Corrected the label of the packaged/compared attribute file `camels_hydro.txt`: it is CAMELS attributes v2.0 ("CAMELS-US v1.2" is the time-series version). Wording only; values unchanged. The machine-readable `CAMELS-US v1.2` reference name (`camels_reference.REFERENCE_NAME`, `comparison_ref`) and the `reference/camels_us_v1_2` directory are unchanged.

## [2.8.0] - 2026-10-22 (Science Wave 3, PR-4b: series-bound validators, CAMELS reference, gates on real producer output)

Requires **aihydro-core >= 0.2.11, aihydro-data >= 0.2.5, aihydro-watershed >= 0.2.0** (pins `>=...,<0.3`). All three are on
PyPI (core 0.2.11, data 0.2.5, watershed 0.2.0; watershed#4 merged as 96feff2). CI installs them from PyPI through the pyproject pins;
`.github/ci/install-siblings.sh` (pinned git SHAs, added while they were unpublished) and its workflow steps are removed.
`pygeoglim`, which that script also installed, is not a dependency and nothing in the code or tests imports it.

### BREAKING-VALUE (inherited from aihydro-watershed 0.2.0; sessions that hold older results should be re-run)

- `slope_fdc` is the CAMELS attributes v2.0 file definition `(Q66 - Q33) / (mean(Q) * 0.33)` (01013500: 1.528, was 2.697); the old log-space
  Sawicz et al. (2011) value is `slope_fdc_sawicz2011`. `separate_baseflow` and `baseflow_index` use the Ladson et al. (2013) kernel
  (01031500: BFI 0.36 -> 0.445). Intervals are water-year grouped (`method: bootstrap_group`, no `block_size`; no interval below 10
  complete water years). `runoff_ratio` / `stream_elas` use complete water years only. Sealed records gain `slope_fdc_sawicz2011`,
  `signature_definitions`, `qualifier_exposure` (when watershed fetches the series itself) and `camels_reference` /
  `reference_comparison` (below). `knowledge/camels_metadata.json` (both copies) and `knowledge/tools/camels_tools.json` are updated
  to the file definition; the `todo` is gone.
- `separate_baseflow` on a series of 30 days or fewer is refused with a typed teaching error (`SERIES_TOO_SHORT_FOR_BASEFLOW`);
  31-364 days is computed and the result and the `baseflow` slot meta carry `warmup_bias` (watershed's `warmup_bias_disclosure`).
- The 4 validators below, and `extract_hydrological_signatures`, now return more `quality_flags`; `check_stationarity` labels water
  years by their ending year (aihydro-core `water_year`; it labelled by start year).

### Added

- **The series signatures consumed is retained and digest-bound.** `_served_series` (dates, m3/s, qualifier/approval codes) is written to
  a content-named session data file (`write_session_data_file`), recorded as `meta.retained_series = {path, digest}` with
  `data._data_file`, declared in the sealed record's `retained_files`, and removed from the result before caching, workspace write or
  sealing. The 2.7.0 slot-health check reads such a slot as `ok`. When the series came from the streamflow slot, the slot's per-value
  USGS codes are put on it (served dates must equal the slot's dates).
- **Validators resolve their series by digest.** `check_record_length`, `check_usgs_qualification_codes`, `check_stationarity` and
  `check_regulated_basin` gain `source="signatures"|"streamflow"` (default `"streamflow"`: unchanged) and `series_digest`. A retained
  file that changed, a series that is not the one the signatures recorded (`streamflow_digest`) or that the caller named returns
  `insufficient_data` with `series_mismatch`; a series that was never retained returns `series_not_retained`. They never validate a
  different series. They run automatically inside `extract_hydrological_signatures` (on the in-memory series) and are appended to
  `quality_flags`; the old post-run `check_stationarity` registration on the slot is removed.
- **`camels_reference` + `reference_comparison` in the signatures output.** aihydro-watershed's `reference_comparison` against the
  packaged CAMELS attributes v2.0 tables (hydro, `area_gages2`, `frac_snow`, `aridity`, `p_seasonality`; CC-BY 4.0, attribution, md5 and
  sha256 provenance JSON, md5 re-checked before use), overridden by the session `camels` slot (`fetch_camels_us`) when it holds the
  gauge. The block carries the source and its hash (S6), `period` used/ref/differs (the CAMELS signatures are WY1990-2009), area and
  rescaling, the "GridMET vs Daymet" forcing disclosure, climate context and `can_claim_difference` with blockers per signature. The
  table is at one place in the run row: `key_outputs.reference_comparison`. Not packaged (not available locally, not fetched): the
  soil, vegetation and geology tables.
- `tests/test_signatures_wave3_integration.py`: the recorded USGS body for 01013500 WY1990-2009 through the real fetch -> signatures
  path with aihydro-watershed 0.2.0 (precipitation synthetic). Plain claim accepted; `comparison_ref` claim on a forcing-excluded CI
  refused; `can_claim_difference=false` refused; a comparable metric without an interval passes the structural gates.

### Changed

- **Status gate.** `reference_comparison()` reads exactly `key_outputs.reference_comparison` (the depth-4 search is removed). The
  forcing test is aihydro-core's conservative `scope_excludes`: a cited interval whose scope does not vary `forcing_product`, absent
  or malformed scopes included, counts as excluding it (2.7.0 treated those as inert). A metric with no interval entry is left to the
  uncertainty gate.
- **Run-row evidence keeps interval scope.** Short lists of strings inside `evidence.uncertainty` survive compaction. Before, the
  scope lists were dropped from every real run row, so the 2.7.0 forcing gate could not fire on real output.
- **Precipitation consumers key on reason codes.** `check_water_balance_consistency` accepts `used_with_gaps` when its only gap
  reason is `client_calendar_assumption` and no water year was excluded (`precipitation_usable`).
- **Readers of `computed()` use slot health** (the follow-up named in 2.7.0): `get_session_raw_state` (healthy slots + `degraded`),
  `research.md`, the sync reminder, `export_session` (`computed` healthy, `degraded` added; capsule README and methods table mark a
  degraded slot), project search and overview, `bind_study` and `get_current_study`. Not changed: shard merge, `synopsis_for_llm`.
- **Capsule BFI** (`ai_hydro/capsule/data_artifacts.py`) is re-ported to the Ladson 2013 kernel (stdlib: 30-day reflection, 3 passes,
  runs of more than 30 days, dropped rows read as gaps via dates). Cross-checked against the watershed kernel to 1e-12 in
  `tests/test_camels_reference_pr4b.py`. When the signatures used another series than the exported slot (`streamflow_digest` differs)
  the check reports `not_comparable` instead of `differs`.
- `ai_hydro/analysis/signatures.py` no longer imports the private `_lyne_hollick_baseflow`; the kernel is the public
  `aihydro_watershed.signatures.baseflow.lyne_hollick_ladson2013`.
- `slope_fdc_sawicz2011` is a valid experiment metric and a metric-conflict signature.
- Bench: B-013 gains `slope_fdc_sawicz2011` in range and a rewritten rationale (slope_fdc 1.46, Sawicz 3.53 on the synthetic series);
  B-009's rationale is updated for the Ladson kernel (BFI 0.2915, same bounds). No assertion weakened.
- Tests updated for values that changed: `TestBaseflowFilter` (constant flow 0.986 not 1.0 because of the start-up transient, storm
  series 0.867 -> 0.8476, flashy 0.203 -> 0.2064, each cross-checked against the independent stdlib port), the capsule BFI oracle,
  precipitation `used` -> `used_with_gaps` where the window starts inside a water year, the experiment table window (12 water years so
  intervals exist), and the 2.7.0 scope-shape cases (absent or malformed scope now refuses a comparison claim).

### Fixed

- A streamflow slot with dropped days is passed to the signatures function with its dates (it was passed as a bare list, which the
  function reads as consecutive days from `start_date`, shifting every value after a gap onto an earlier date).
- Package version 2.8.0 (`pyproject.toml`, `ai_hydro/__version__`, `CITATION.cff`).

### Advisory: earlier versions mis-dated a streamflow slot with missing days (tools 2.3.7-2.7.0; earlier versions not checked)

- **Trigger.** `extract_hydrological_signatures` consuming the session `streamflow` slot (same gauge and window) when the
  window contains null or missing days. The slot drops days without a value, so its `q_cms` list is not consecutive from
  `start_date`; the list was read as consecutive daily values, which moved every value after a gap onto an earlier date.
- **Wrong in such runs:** `runoff_ratio`, `stream_elas`, `hfd_mean`, `half_flow_date_std`, the water-year grouping (and so the
  interval counts), `streamflow_end` and `streamflow_digest`.
- **Unaffected:** `q_mean`, `q5`, `q95`, `q_median`, `q_std`, `slope_fdc` and the flow-frequency counts (they do not use dates).
- **Detecting an old sealed run.** The slot's `missing_dates` / `n_missing_dates` is greater than 0 and the run's
  `streamflow_n_days` is less than the number of days in its window. Re-run those signatures on 2.8.0.
- **2.8.0.** The slot's series is passed with its dates. If the slot has no dates, or its dates and values differ in length,
  the call still runs on the bare list but now says so: a `streamflow_dates_unavailable` warning in `quality_flags` (never silent).

### Review fixes (on the same branch)

- Comparison gate no longer over-refuses. The forcing-scope refusal is skipped when the metric's comparison entry reports `forcing_differs: false`; with no entry it applies only to metrics whose definition uses precipitation (watershed's `FORCING_DEPENDENT`: `runoff_ratio`, `stream_elas`; fallback list kept in `status_gate`). A comparison on an interval with no readable scope where forcing does not apply (a model-vs-model NSE) is refused as `interval_scope_gate` (scope unknown), without talking about forcing. The "forcing-spread CI" advice now says no tool produces one yet.
- The workspace `signatures_<gauge>.json` carries `_data_file` as a `session-data:` ref, not an absolute path.
- Standalone `source="signatures"` validators take `run_id` / `feature`; `series_digest` also selects. With several stored signatures results and no selector the call returns `ambiguous_signatures_result` with a teaching error and the candidates.
- `evidence._compact`: the list branch uses the keepable-string-list guard (a long list uncertainty is dropped).
- Packaged reference: `.gitattributes` `ai_hydro/knowledge/reference/** -text`; sha256 of the three files pinned in a test; the Newman et al. data citation (2014) and paper (2015, HESS 19:209) are in `ATTRIBUTION.md`, copied verbatim from the Zenodo record's description.
- Output honesty: `qualifier_exposure_unavailable` (with reason) on the slot path; the "no codes" validator message states the real reason (`codes_reason` on the retained series); `session_slot_ignored` for a multi-gauge or empty `camels` slot.

### Follow-ups

- `separate_baseflow` and the FDC `seven_q10` splice across gaps (BFI effect about 0.002 on the test series).
- Slot consumption does not check the slot's `interval`.
- `ProjectSession.search` re-digests slot files on every call.
- `qualifier_exposure` is only produced when watershed fetches the series itself (it needs the flags frame); a series taken from the
  slot has none. Accepting flags with `q_cms_series` in watershed would close it.
- Standalone `source="signatures"` validators find the session's active/legacy signatures result, not one stored under `__override__`
  or another feature; `series_digest` guards against a wrong resolution.
- `fetch_camels_us` caches no hash of its own table; the slot source hash is of the attribute row used.

## [2.7.0] - 2026-10-22 (Science Wave 3, PR-4a: session artifact health, one status gate, metric conflicts)

No new package pins. Minor bump: additive response fields (`slot_health`, `degraded`, `claim_flags`,
`metric_conflicts`), a new skeptic check, and **new refusals** on claim status (below).

### Added

- **Session artifact health.** `HydroSession.summary()` (so `start_session` and `get_session_summary`) adds
  `slot_health` (`{slot: ok | missing_artifact | digest_mismatch | digest_missing | legacy_convention}`):
  - `missing_artifact`: the slot's `_data_file` is gone, unreadable, or outside the session/workspace data dirs
    (reason `outside_session_dir`; relative paths resolve against those dirs, symlinks are followed and must stay inside).
  - `digest_mismatch`: the file's digest differs from `meta.retained_series.digest`.
  - `digest_missing`: the slot declares `meta.retained_series` (or is the streamflow slot) with no digest, or a different
    path than `_data_file` (same rule as the consumer in `extract_hydrological_signatures`).
  - `legacy_convention` (signatures only): no `flow_quantile_convention`; or, from a producer new enough to emit
    `signature_definitions` (aihydro-watershed >= 0.2.0), no `_precipitation` report. A `completeness` of `None`
    (precipitation unavailable / not attempted / skipped) is legitimate. A fresh slot from watershed 0.1.x that has the
    convention key reads `ok`.
  Unhealthy slots are listed under `degraded` (`slot`, `health`, `reason`, `fix`), leave `computed`, **appear in `pending`**
  and are not counted by `n_computed_slots` or the defensibility report (`HydroSession.computed_healthy()`). Digests are
  hashed in chunks and cached by (path, size, mtime). Stored results are never rewritten. Other `computed()` readers
  (research.md, exports, tool listings) still see the raw list: follow-up.
- **One status gate** (`ai_hydro/claims/status_gate.py`, applied by `_status_gate` in `tools_ledger.py` to `add_claim` and
  `update_claim_status`). After the existing `uncertainty_gate`:
  - `evidence_gate`: `supported` and `weakly_supported` need at least one evidence span, and every span must be real. For
    `run` spans: non-empty `source_id`; the run exists in the session run log; it is not hollow (no `error`, not a
    `minimal` middleware row, non-empty `key_outputs`); a given `metric_ref` is among its outputs. `paper` and `dataset`
    spans: non-empty `source_id` only (nothing local to resolve them against at status time). Typed, traceback-free
    refusal with a `teaching_error` and `span_problems`.
  - `forcing_scope_gate` / `comparison_gate` (structural, keyed on scope metadata only, no tool or metric names): a
    `supported`/`weakly_supported` claim is refused when it is a comparison claim and a cited metric's CI declares `scope.excludes` containing `forcing_product`
    (documented shape `{"varies":[...],"assumes":[...],"excludes":[...]}`). A comparison claim is one that sets the new
    optional `add_claim(comparison_ref=...)` / `ScientificClaim.comparison_ref` (the reference compared against, e.g.
    "CAMELS-US v1.2"; sealed in the revision digest only when set). A run that merely carries a `reference_comparison`
    block does not make a plain claim citing it a comparison. A `reference_comparison` entry with
    `can_claim_difference: false` is honoured directly, **for comparison claims only** (a plain claim citing the same
    metric is unaffected). **The gate is inert until
    aihydro-watershed 0.2.0 / PR-4b supply the scope and `reference_comparison` outputs**; absent, free-text or malformed
    scopes never trigger it. A wording heuristic ("differs from the reference ...", negation-aware) only adds a
    non-blocking `FORCING_SCOPE_PROSE` warning.
  - Stored claims that break either rule are **flagged, never rewritten**: `start_session` returns them as `claim_flags`.
    A stored `supported` claim must gain real evidence (re-record it with `add_claim`) or move to another status before
    `update_claim_status` can save it again as `supported`, even to change only its confidence.
- **Skeptic check 5, `metric_conflicts`.** Same signature metric (allowlist: the hydrologic signature set; aliases resolved,
  e.g. `bfi` = `baseflow_index`), same feature, same *known* period (`start_date`/`end_date`/`years`/`water_year`), different
  values (relative difference above 1%, an engineering threshold), latest run per (tool, method/model, container). Model
  skill (`nse`, `kge`, ...) and generic keys are never compared; runs with an unknown period are not flagged; only top-level
  outputs and direct children of container dicts (`signatures`, `data`, ...) count, so `obs`/`sim` outputs of one run never
  collide. Reported by `run_skeptic` (`metric_conflict`, warning) and by `start_session` as `metric_conflicts`. It stays for
  legacy sessions after the BFI kernel is fixed upstream.

### Fixed

- `knowledge/concepts/camels_metadata.json`, `ai_hydro/knowledge/camels_metadata.json` and `knowledge/tools/camels_tools.json`:
  `high_q_freq` and `low_q_freq` are days per year, not events per year; `zero_q_freq` is the fraction of days with Q <= 0.
  The `slope_fdc` entry is untouched apart from a `todo` pointing at PR-4b / the Wave 3 plan.

### Changed

- **Behaviour change:** `add_claim` / `update_claim_status` now refuse `supported` and `weakly_supported` without real
  evidence (previously accepted anything). Bench tasks B-034 and B-059 and the test modules that built such claims now
  create and cite real runs; defensibility fixtures use current-convention signature slots.
- Follow-up (PR-4b): an integration test of the gates against real aihydro-watershed 0.2.0 `reference_comparison` and CI
  `scope` output; until then they are tested with fixtures of the documented shape only.
- Package version 2.7.0 (`pyproject.toml`, `ai_hydro/__version__`, `CITATION.cff`).
- **A tool with no `tool_annotations.toml` row is no longer served unannotated.** `apply_tool_annotations`
  now stamps explicit conservative hints (`readOnlyHint=false`, `destructiveHint=true`,
  `idempotentHint=false`, `openWorldHint=true`) on any registered tool without a row (a third-party
  plugin tool, or a tool added without its row), keeping any hint the tool declares itself. Hosts that
  fold read-only tool activity therefore never see such a tool as "unknown", and it is never treated as
  read-only. First-party tools are unchanged: all 173 (154 builtin, 11 `aihydro-lsh`, 8 `aihydro-data`)
  already have rows; 76 are `readOnlyHint=true`. New tests: every served tool has explicit
  `readOnlyHint`/`destructiveHint`, the unrowed fallback, and representative tools of each class.

---

## [2.6.0] - 2026-10-21 (Wave V: one AIHYDRO_HOME, provenance/units, token-typed auditor, NumPy 2.5)

Requires `aihydro-core>=0.2.10`, `aihydro-data>=0.2.4`, `aihydro-watershed>=0.1.6`; the `modelling` extra requires
`aihydro-modelling>=0.6.1,<0.7`. Minor bump: new behaviour (AIHYDRO_HOME everywhere, reuse run records, auditor
violation kinds) with additive response fields.

### Fixed (NumPy 2.5 / pysheds `np.in1d`)

- `ai_hydro/analysis/inundation.py` and `inundation_spike.py` import pysheds directly and call `accumulation`
  (an `np.in1d` site, missing from NumPy 2.4+). Both now call `aihydro_watershed.ensure_numpy_compat()` after the
  import; the spike's local `np.in1d = np.isin` alias (non-flat) is replaced by it. Requires
  `aihydro-watershed>=0.1.6` (pin raised).

### Fixed (session study 01031500: provenance, units, schema hygiene)

Requires `aihydro-watershed` with the signature `units` map (see its changelog).

- **S1 units.** `extract_hydrological_signatures` passes through the `units` map that
  `aihydro-watershed` now emits for every signature (`q_mean`, `q_std`, `q5`, `q95`, `q_median` are
  **mm/day**, not m3/s; `high/low_q_freq` days/year; `hfd_mean` day of water year; ...). It rides in the
  tool response and in the run log row's `key_outputs.units` and `evidence.data.units`.
- **S2 reuse records.** A tool that answers from the session cache (`_cached` / `_cache_hit`, found
  generically in the recording middleware, no per-tool code) now gets a first-class *reuse* run record
  instead of an empty minimal row: it copies the original run's `key_outputs`/`evidence`, carries
  `derived_from` (also a sealed `parents` edge), the ORIGINAL `computed_at` and `reused: true`. The response
  gets `reused`, `reused_from`, `computed_at`, its `_run_id` becomes the reuse row, and `_note` starts with
  "REUSED, NOT RECOMPUTED ... Disclose the reuse". The original is found by the id the result names, else by
  `meta.computed_at`, else the latest row of the tool; an unresolvable origin is disclosed as such.
  A cached `delineate_watershed` slot without a `basin_ref` returns `basin_ref_missing` and says to
  `clear_session(['watershed'])` first; the `BASIN_REF_REQUIRED` / `BASIN_REF_UNKNOWN` recoveries say the same,
  so the agent no longer loops on a slot that can never bind. (Identity is not back-filled from a legacy label.)
- **Reuse origin must agree with the response (review B1).** A `computed_at` / latest-row candidate is linked only
  when its identity agrees with the cached response (shared `basin_ref` / `gauge_id` / `feature_id` / index equal;
  with no shared identity, every shared scalar equal and at least one), so an NDVI cache hit can no longer inherit the
  NDWI row. Otherwise the origin is `unresolved` and disclosed as such (the note no longer says "copied from the
  original"). The response exposes `origin_match` (`run_id` | `computed_at` | `latest_by_tool` | `unresolved`);
  an inferred (`latest_by_tool`) origin says so in `_note`.
- **Cache vs request is refused, not served.** `delineate_watershed` with a cached watershed of another gauge
  (ids normalised: `USGS-` stripped, zero-padded to 8) returns `CACHED_WATERSHED_GAUGE_MISMATCH` with no slot data;
  `compute_spectral_index` with a cached index computed for another sensor/dates (the request is now stored with the
  result) returns `CACHED_INDEX_PARAMS_MISMATCH`. Neither seals a reuse row. `clear_session` now accepts
  `index_<name>` slots so the recovery works.
- **Tighter identity rule.** If either side carries identity fields they must match exactly (a field on one side
  only is unresolved, never a fallback to value matching); with no identity on either side at least two equal
  scalars that are evidence (not bool, 0, None, empty) are required and none may differ.
- `UNCERTAINTY_ASSERTED_NOT_EVIDENCED` is a heuristic (word match, not meaning): it ignores negated clauses
  ("no confidence interval was computed", "not quantified") and also recognises standard error, sigma and
  "95% interval". Warning only.
- `skeptic` hint no longer suggests the unaccepted `claim_type='assumption'`. `ErrorHygieneMiddleware` logs the
  dropped traceback at debug level. Pin: `aihydro-watershed>=0.1.6,<0.2`.
- **One run id per execution.** A tool that stores its result in a slot and then calls `post_run` used to
  record two rows (`signatures.<hash>` from the slot write and `sigs.<date>...` from `post_run`); the response
  cited one and the slot named the other. `post_run` now adopts the slot row written during the same recorded
  call and merges its fields into it, so `_run_id`, the slot's `meta.run_id` and the run log agree.
  Outside a recorded call nothing changes.
- **S3 ledger.** `add_claim` returns a non-blocking `warnings[]` (`UNCERTAINTY_ASSERTED_NOT_EVIDENCED`, plus a
  `_note`) when the statement or confidence rationale mentions CIs / bootstrap / uncertainty but a cited
  run-backed `metric_ref` has no entry in that run's `_uncertainty`. `claim_type`, `status` and `confidence`
  of `add_claim`, and `status`/`confidence` of `update_claim_status`, are `Literal` enums, so the JSON schema
  lists the allowed values (a guessed `claim_type` is refused by the schema, not by a traceback).
- **Error hygiene.** `_traceback` is gone from `UNEXPECTED_ERROR` envelopes (the traceback is logged
  server-side), and absolute local paths in error text are scrubbed. A new `ErrorHygieneMiddleware`
  (inside `RunRecordMiddleware`) applies the same rule to error dicts a tool built itself, before sealing.
- **M3 research.md.** `HydroSession.save()` no longer regenerates `.aihydrorules/research.md`. That file is
  part of the agent's system prompt: rewriting it on every save changes the agent's instructions mid-task and
  busts the provider's prompt cache. It is written by `save(sync_context=True)` at `start_session`, `archive`,
  `write_research_interpretation`, shard merge, and by `export_session`. (The project-level digest in
  `session/project.py` is unchanged.)
- **M4 payloads.** `start_session` no longer returns `available_packages` (~12k characters, and a slow
  `pip list`) unless `include_packages=True`. `fetch_camels_us` returns each attribute once (flat
  `attributes`, plus `attribute_group_index` = group -> names; the duplicated `attribute_groups` is gone), and
  a cached single-gauge answer is decided before the 671-gauge dataset is loaded (it took 29.6 s) and only for
  the same gauge.

### Changed

- **Answer auditor: token-typed number grammar, citation resolution and severities (session study
  S4).** The 01031500 session answer produced 29 "numbers", 8 "cited" (all through a +/-60-character
  year whitelist), 21 violations, 0 of 5 markers resolved, the gauge id flagged 4 times, and the one
  real sample size (7,305) excused by a nearby "1989". The auditor now tokenises before matching:
  digits in code spans, URLs, file paths, marker brackets and identifier-shaped tokens (run/claim ids,
  versions, `EPSG:5070`) are not numbers; the number regex no longer splits `.` `-` `:` `_` neighbours.
  Each remaining number is classified: exempt (session/gauge ids and 8-15-digit ids near
  USGS/gauge/COMID/HRU, HUC/EPSG/FIPS/NLCD codes, year/date tokens, `Figure N`, list indices,
  meta-counts such as "17 signatures", bare integers with no unit), **sample sizes** ("7,305 daily
  observations") that must be cited, **method parameters** ("bootstrap 90% CIs") that only draw an
  advisory, and **quantities** (a decimal, a unit, or a metric name nearby) that must be cited. A
  marker binds only inside its own sentence / bullet / table cell. `data.X`, `key_outputs.X` and
  `evidence.data.X` resolve to the same stored field (canonical: `key_outputs.<field>`); the grammar
  shown to the model in `research.md` now says so. New violation kinds `hollow_evidence` (marker ->
  run with no recorded outputs; suggests the `derived_from` run) and `unit_mismatch` (prose unit
  differs from the run's `units` map). Every violation carries `severity` (`hard` | `advisory`),
  `category`, `suggested_marker`; reports are sorted hard-first, `passed` means no hard violation,
  and `hard_count` / `advisory_count` / `exempt_by_reason` are added (fields only added, none renamed).
  Behaviour change: a percent now only matches a stored fraction at the scaled tolerance ("5%" no longer
  matches 0.5). Regression: `tests/test_audit_grammar.py` + `tests/fixtures/audit_session_01031500/`.

### Fixed

- **Multi-basin experiments no longer return the session's basin for every row (WP-1a, S1).**
  `run_experiment` over several gauges used to fall back to `"__legacy__"` for any id that was not a
  registered feature, so every row shared one cache key and the second and later rows were the first
  row's numbers; even for a registered feature the gauge (`session.site_id`) and the area
  (`session.watershed`) came from the session. Now: an unregistered id fails closed with
  `FEATURE_NOT_RESOLVED` (per feature in an experiment, and in `extract_hydrological_signatures` /
  `extract_geomorphic_parameters` when `feature=` is passed); a registered feature needs
  `gauge_id` (new optional argument of `register_feature`, with `area_km2`, `outlet_lat`,
  `outlet_lon`) or the tool returns `FEATURE_GAUGE_UNKNOWN`; the session streamflow slot is consumed
  only when it is that feature's own gauge and period; the area is the feature's (registered
  `area_km2`, else geodesic from its polygon); the cache key now includes the gauge (and, for a
  registered feature, its geometry and area). `basin_gauge_id` / `basin_area_km2` are sealed in the
  result. Per-feature workspace files (`signatures_<canonical>_<feature>.json`) replace one shared
  name, and no FDC plot is drawn from the session's series for a feature.
- **Experiment table is complete and honest.** Default signature metrics were `fdc_slope` and
  `streamflow_elasticity`, which the tool never emits (real keys `slope_fdc`, `stream_elas`); the
  geomorphic defaults were all invalid (real keys `DA_km2`, `Re`, `H_m`, ...). Defaults now come from
  the real output keys and `define_experiment` rejects a metric the tool cannot emit. Every defined
  feature is a row with a `status` (`ok`, `error`, `no_metrics`, `no_run_id`, `not_run`) and a `reason`;
  a feature that matched no metric is no longer dropped. Each row carries its own `run_id` and
  `run_id_origin` (`fresh` or `cache`); cache hits name the run that produced them (the run id is now
  persisted on the cached entry, and `source_run_id` is returned on a hit). Null metrics list the
  reason in `missing_metrics`. Rows without a run id are excluded from `aggregate_stats`.
  `extract_geomorphic_parameters` now records a run id (it did not call `post_run`).
- **`separate_baseflow` is no longer a supported experiment tool.** It has no `feature` argument, reads
  the session's single streamflow slot and returns `bfi`, so every row errored. `define_experiment`
  refuses it and points to `baseflow_index` from `extract_hydrological_signatures`.
- **`session/list`, `session/{id}` and `session/{id}/experiments` MCP resources** counted the
  `{data, meta}` envelope (always 2) instead of the experiments, and sorted on a key that does not exist.
- **Retained streamflow files are content-addressed and never overwritten (H0).**
  `persist_streamflow_slot` wrote `streamflow_<gauge>.json` into the shared workspace with a plain
  overwrite, so a re-fetch (any window, any session in the folder) rewrote a file an earlier sealed run
  had digest-bound, and capsule export then reported that run's binding as "differs". The file is now
  `streamflow_<gauge>_<sha256[:12]>.json` (full digest on a prefix collision); an existing file is
  never replaced and identical content reuses the same file. Records and slots written before this
  change keep working: consumers read by recorded path and digest, not by name. The capsule copy is
  named the same way (`data/streamflow_<gauge>_<sha12>.json`).

- **Modelling jobs never use the session id as a gauge.** `search_runner` read a non-existent
  `session.usgs_gauge_id` and fell back to the session id; `modelling/runner` used
  `session.site_id or session_id`. Both now use `site_id` only; an empty one is `GAUGE_NOT_SET`
  (`ai_hydro/modelling/gauge.py`). `train_hydro_model`, `propose_and_train` and `run_autoresearch`
  refuse with that error before spawning a job.
- **`get_leaderboard` serves the episode facts.** New `episode` key from
  `aihydro_modelling.autoresearch_summary` (0.6.1): `n_trials`, `promotions[*]` (`ci_excludes_zero`,
  `p_adjusted_holm`, `significant_after_multiplicity`), `seeds_recorded`, `prereg`. No score or grade is
  returned. No other tools consumer of the old score/grade exists. Pin raised to
  `aihydro-modelling>=0.6.1,<0.7`.

- **Experiments reject basin-selecting params (review B1).** `geometry_geojson`, `feature` and
  `session_id` in an experiment's shared `params` are refused by `define_experiment` (and by
  `run_experiment` for definitions stored earlier): `geometry_geojson` overrode every feature's polygon,
  so each row held the session basin's numbers under its own gauge's label.
- **The active feature is scoped like an explicit one (review C1).** With `feature=None` and an active
  registered feature, `extract_hydrological_signatures` / `extract_geomorphic_parameters` now use that
  feature's gauge, area, outlet and slot rules (or return `FEATURE_GAUGE_UNKNOWN`); they no longer file the
  session gauge's numbers under the active feature's id. With no registered feature the session-basin
  behaviour is unchanged.
- **`get_leaderboard` on aihydro-modelling < 0.6.1** omits `episode` and returns a `version_note`
  instead of presenting the old structure as facts. **Release note:** aihydro-modelling 0.6.1 must be
  uploaded to PyPI before this aihydro-tools release (the pin is `>=0.6.1,<0.7`).
- `get_experiment_table` returns a `units` map; `run_experiment` no longer counts `no_run_id` rows in
  `n_success` (new `n_no_run_id`).

### Added

- **`aihydro-approve` refuses in an agent context (exit 6).** `approve` and `enroll --user-trust` refuse,
  before the TTY check, when `AIHYDRO_AGENT_CONTEXT` is truthy or `AIHYDRO_ACTIVE` is present (the
  extension's agent terminals set it). `revoke` and plain `enroll` stay allowed. There is no override flag
  or env var. This is a speed bump, not a boundary (same-user code can unset the variables); the real
  boundary is a touch-required `sk-` key. `python -m ai_hydro.approval` is not an entry point (no
  `__main__.py`; the console script is `aihydro-approve`). See DECISIONS.md 2026-10-19.
- **One home: `AIHYDRO_HOME` is honoured end to end (WP-0).** Only approvals and the claim registry used
  to follow `AIHYDRO_HOME`; sessions (and their run-log and claim-revision SQLite files), ledger events,
  caches, data jobs, map and preview bridges, comments, chat studies, citations, skills, the knowledge
  index, projects, persona, exports, course state and the model/inundation output fallbacks were fixed at
  `~/.aihydro`. Every one now goes through `ai_hydro/registry/paths.py`: `aihydro_home()` for inline
  paths and `home_path(...)` for module-level constants (`store.SESSIONS_DIR`/`_SESSIONS_DIR`,
  `ledger_commands._LEDGER_EVENTS_DIR`, ...), both evaluated at call time; an unset variable still means
  `~/.aihydro`. A test that assigns a plain `Path` to such a constant still overrides it.
- `mcp_server.py` and `setup_mcp.py` take the cache/working directory from the same resolver. `aihydro_home()` returns an absolute path, and `pin_aihydro_home()` rewrites a relative `AIHYDRO_HOME` in the environment before the server `chdir`s into the cache directory, so the home cannot move after startup.
- Not covered here: `aihydro-core` (`jobs`: `~/.aihydro/jobs`, `subagents`), `aihydro-data` (disk cache,
  `cds_glofas`/`geoglows_retro` fallbacks) and `aihydro-watershed` (`delineation` cache, `merit`
  manager and `config.json`) keep their own defaults; only `identity.py` there reads `AIHYDRO_HOME`.
- `tests/test_aihydro_home.py`: a guard that fails if any module outside the resolver spells the
  `.aihydro` directory, and tests that put sessions, the run log, ledger events, approval-store reads and
  the other state directories under a scratch `AIHYDRO_HOME` (with `HOME` also scratch, so a leftover
  hard-code is caught).

---

## [2.5.0] - 2026-10-18 (Wave U, U5a tool surface)

No tool is added or removed (U5b, retiring `fetch_streamflow_data` / `fetch_forcing_data`, is not done:
see DECISIONS.md 2026-10-18). HRB fixture bench: 78/78 passed at 2.4.1 and at 2.5.0 (no delta).

### Added

- **MCP tool annotations.** `ai_hydro/mcp/tool_annotations.toml` has one row per registered tool
  (173, including the `aihydro-data` and `aihydro-lsh` entry-point tools) with `readOnlyHint`,
  `destructiveHint`, `idempotentHint`, `openWorldHint` and an `evidence` column (a grouped
  justification plus the guard result for the tool). `ai_hydro/mcp/tool_surface.py` stamps them after
  registration and they are served in `tools/list`. "Read-only" means no session or state mutation; the call may still append sealed run-log rows, and the
  series tools mint citable `_run_id`s. The classification was made by reading the code;
  it is checked, not proved: a static deny-list scan (`tests/test_tool_surface.py`) and a runtime
  `sys.addaudithook` guard that calls every read-only tool against a fixture session
  (`tests/test_readonly_runtime_guard.py`), plus a mutation test that relabels all 97 non-read-only
  tools as read-only and requires a guard to flag each. A read-only call may append run records (the
  middleware's sealed record, `post_run`'s run-log row) and create an empty cache directory, nothing
  else. Rules and limits: `docs/tool-surface.md`.
- **`AIHYDRO_TOOL_SURFACE=full|hot`** (default `full`; always `full` in an evaluation run, i.e. when
  `AIHYDRO_EVAL_NONCE` is set). `hot` makes `tools/list` return the hot tools (every Tier 1 tool plus
  `HOT_TOOL_ALLOWLIST`, which includes the discovery tools) and nothing else, for hosts that, unlike
  the VS Code extension, show whatever `tools/list` returns. Other tools stay callable by name and
  are found through `aihydro_describe_capability`, `list_available_tools` and `describe_tool`.
- **`session_warning`.** A result whose session came from the recent-study guess carries a top-level
  `session_warning` ("No study was named or bound; used most-recent study <id> ..." for a read-only tool, "wrote to" for a writer) in addition
  to `extra.session_resolution = "recent_fallback"`.

### Changed

- **Read-only calls resolve their session without side effects.** For a tool whose annotation row has
  `readOnlyHint = true`, `_resolve_session` no longer rebinds the chat to the session it read and no
  longer backfills `workspace_dir` (a save that bumped the session's mtime and so fed the
  recent-study guess). `get_model_results` now echoes the `session_id` it read, like `list_features`.
- **Recent-study fallback.** `AIHYDRO_RECENT_SESSION_FALLBACK` accepts `off`/`0`/`false`/`no`, and the
  fallback is always off in an evaluation run (`AIHYDRO_EVAL_NONCE`, via `in_evaluation_run()`). Default stays on for interactive use.
  `audit_interpretation` also passes `allow_recent_fallback=False`: hardening only, it already
  refused to guess (`allow_auto_create=False`).
- `list_cached_citations` no longer creates its cache directory; `get_data_fetch_result` rejects a
  `job_id` with path separators or `..`.
- `draft_claim_from_run` and `preview_get_pending_changes` are annotated read-only (they only read).
- `tools/list` is sorted by tool name, so the order no longer depends on import or entry-point
  iteration order.
- Nine tool descriptions over 1500 characters were tightened to at most 1500 (`add_claim`,
  `compute_spectral_index`, `data_fetch`, `create_cn_grid`, `map_flood_inundation`,
  `run_autoresearch`, `show_on_map`, `fetch_forcing_data`, `export_session`); parameters, error codes
  and return keys are kept. Total description size 90,057 -> 83,938 characters.

## [2.4.1] - 2026-10-17 (Wave U patch, proof 3 findings E6/E7)

### Changed (precedence; see DECISIONS.md 2026-10-17)

- **`RunRecord.tool_version` is now always `ai_hydro.__version__`** (`version_source = "package"`), no longer
  `meta.version` ("result_meta"). Distribution metadata is a last-resort fallback only. The result's
  `meta.tool` / `meta.version` move to `record.extra.producer` / `extra.producer_version`. Records sealed
  before 2.4.1 keep their old semantics; `verify` and replay check seals and digests only and are unaffected.

### Fixed

- A record's version is the running code's, never `dist-info`. `streamflow`, `tools_docs`, `mcp.app`,
  `mcp.__main__` and the environment.yml pin list (`tools_session`) use `ai_hydro.__version__`.
  `run_records.version_check` records, in `extra.version_check` with `version_mismatch: true`, a stale
  `aihydro-tools` dist-info and any producer `meta.version` that disagrees with its imported module.
  The environment digest still lists installed distribution versions, by design (it describes the environment).
- Floors: `aihydro-data>=0.2.4` (E6 content digests in upstream provenance), `aihydro-watershed>=0.1.4` (E7).

## [2.4.0] - 2026-10-17 (Wave U)

- **USGS Water Data API consumers (Wave U, U3).** Requires aihydro-data >= 0.2.3 and
  aihydro-watershed >= 0.1.3; `hydrofunctions` is no longer a dependency.
  - `ai_hydro/data/streamflow.py` routes to `aihydro_data.sources.usgs_waterdata`; its own NWIS
    fetcher, site-info lookup and ft3/s constant are gone (the adapter converts once, exact
    0.028316846592; values shift by <= 1.6e-6 relative from the old 0.0283168). A refusal is a
    `ToolError` with `details["terminal"]` (True for GAUGE_NOT_FOUND, USGS_NO_DATA, ...).
  - `fetch_streamflow_data` has one fetcher and no fallback; `_legacy_data_shim` re-raises
    `TerminalSourceError` instead of returning `(None, err)`, and the capsule re-query is pinned
    to `NWIS_STREAMFLOW` and records terminal refusal vs transient failure.
  - `data_fetch(variable="streamflow", session_id=...)` writes the session `streamflow` slot
    (single writer, `mcp/streamflow_slot.py`): per-value `qualification_codes` (A/P/e or raw
    qualifier tokens), `qualifiers_other`, `quality_summary` (n_negative, n_missing,
    provisional_fraction), `site_resolution`, `upstream`, retained-file digest. The streamflow
    validators now fire on this path. New `gauge_id` argument on `data_fetch` and
    `data_fetch_background`; a session BasinRef with verified `usgs:` aliases for the same
    geometry is passed as `basin_ref`. The A2 thresholds are not exposed.
  - `check_usgs_qualification_codes` reads the counts; qualifiers outside A/P/e are a warning with
    their raw values, never "unreadable". Before: always `insufficient_data` on the data_fetch path.
  - Signatures: `_streamflow_source` (observation, product, site, quality summary, upstream and
    any refusal code/message/terminal) is mirrored into non-underscore `streamflow_*` fields so
    it reaches the sealed row and the run-log key_outputs.
  - Gauge search/in-view layers use `get_monitoring_locations` (id, bbox, EXACT name; partial name
    is matched client-side inside the map bbox only). Library cards: `usgs_waterdata`,
    `dataretrieval_waterdata`; NWIS removed from `pygeohydro`; `hydrofunctions` retired.
  - **U3 review fixes.**
    - A named gauge (`gauge_id`, or a session BasinRef with verified `usgs:` aliases) is a strict
      observation request: `data_fetch` / `data_fetch_background` call aihydro-data pinned to
      `NWIS_STREAMFLOW` with `fallback=[]`, so a 429 is a transient error and never modelled flow.
      A conflicting `product` or a non-CONUS geometry is refused (`GAUGE_ID_NOT_APPLICABLE`).
      Refusal envelopes carry `terminal`. The session BasinRef is reused only when it verifies
      and the geometry is the session watershed (digest equality, else IoU >= 0.99 with areas
      within 1 %); a near miss declines with `basin_ref_hint`.
    - `fetch_streamflow_data` reuses its cached slot only for the same gauge, period, interval
      and backend. It honours `AIHYDRO_USGS_BACKEND=legacy_waterservices` through the data
      path's own function (daily only).
    - Both slot writers drop null-value rows and record them (`n_null_values`, null/missing
      dates). Session meta holds counts and run-length-encoded codes (`qualification_codes_rle`);
      the per-value list lives in the digest-bound retained file.
    - `data_fetch(cache=False)` returns `validators_not_run` instead of an empty `quality_flags`.
    - Gauge search / in-view layers report an outage or an oversized view (`problems`) apart from
      "no gauges". Removed dead `ai_hydro/data/fetch_runner.py` and `async_dispatch.py`.
    - Evaluation arm C1 strips advisory/gate output only (`validators_not_run` joins
      `quality_flags`, `promotion_check`, `next_steps`, `skeptic*`); a data tool's provenance about
      its own data (quality/approval/qualifier counts, site_resolution, upstream, streamflow_*
      mirrors, area-check values) stays visible in every arm (DECISIONS.md).
    - `map_set_time_range` accepts strict ISO-8601 only (date, or date-time with Z/offset), with
      end >= start.
  - Behaviour change: `fetch_streamflow_data` slot `data.units` is `m3/s` (was `m^3/s` on the
    direct path, which the unit validator flagged).

- **Error contract (Wave U, U4).** A failed tool call is an MCP error (`isError` true) whose
  text is the JSON envelope.
  - `ArgRepairMiddleware` raises `StructuredToolError(help_payload)`; the fastmcp-4-fragile
    `ToolResult` import is gone.
  - New `ErrorContractMiddleware` (innermost) turns any result dict with `error is True` into
    `StructuredToolError(envelope)`. One rule, no per-tool carve-outs.
  - `RunRecordMiddleware` seals `failure.envelope`: the output digest of a dict-error call is
    identical to 2.3.7 and status stays `error`. No `_run_id` is injected on an error.
  - Any `ToolError` whose text is a JSON dict with `error` true and a `code` counts as an
    envelope (`errors.envelope_from_exception`), for arg-repair, the run record and the eval
    layer alike. aihydro-data's queued redirect is one, so its sealed row is the envelope
    (digest = digest(envelope), `error_summary` = `USE_ASYNC_TOOL`).
  - Eval arm behaviour change: C1 now strips advisory fields (`quality_flags`,
    `promotion_check`, `next_steps`, `skeptic*`) from every structured error, not only from
    returned dicts. An error dict that names a hidden tool now reaches the client as the
    envelope with the name replaced by "[tool unavailable in this configuration]", instead of
    a plain "Unknown tool" refusal.
  - Failed calls seal with the envelope's byte size, so `MAX_DIGEST_BYTES` still applies to
    large error bodies. A `_record_error` on a failed call is logged, not injected (an error
    call has no result to carry it).

## [2.3.7] - 2026-10-16

It requires aihydro-core 0.2.10 or later.

- **Approvals.** Each approval is verified against the revision it
  signed. A later revision with a different digest makes it `superseded`
  (reported as a NOTE).
- **Exporter.** It refuses the crate when a carried approval fails.
- **Partial outcomes.** "Partial" is derived from content:
  - privacy stubs give `withheld`;
  - any unsealed run-log row gives `unsealed`.
  - **Behaviour change:** a capsule with any unsealed legacy row now
    exits 3.
- **VER-HEAD.** It covers deleted projected keys.
- **Registry staleness.** `check_registry_staleness` reports
  `claim_revised_since_promotion`.

Requires aihydro-core 0.2.10 or later.

### Fixed
- Approval currency (T-M1): an approval is *current* when the head revision's digest equals the digest it signed (promotion
  appends a bookkeeping revision with the same digest, so a promoted claim is not "superseded"); the stronger recomputation
  from the current claim then runs. It is reported `superseded` only when a LATER revision with a DIFFERENT digest exists, and
  the note names that revision. For an approval written before `evidence_seals` existed the superseded branch re-derives the
  evidence fingerprints against the run log. A bound run row whose digest differs is reported as "present but its record digest
  (or fingerprint) differs from the one the approval bound", distinct from "not in this capsule".
- `check_registry_staleness` returns `claim_revised_since_promotion` (informational, not stale evidence): promoted claims whose
  latest revision digest is no longer the registry row's.

### Changed
- (core C-S2) any unsealed run-log row makes the result partial with reason `unsealed`, whatever else verified; plain `ok`
  needs every run-log row to be sealed or a counted privacy stub. A session whose run log still holds unsealed legacy rows
  therefore exits 3 under `replay.py`.
- Partial results derive from content (core C-S1): any run-log row with the privacy-stub shape makes the result partial
  (`withheld`) whatever the bundle declares, and `VER-RUN-ROWS` fails if `run_rows.withheld_for_privacy` undercounts them.
  A capsule where nothing was verified (`records_verified == 0` and some non-stub row has no sealed record, or
  `run_rows.legacy_no_record > 0`) is partial with reason `unsealed`: outcome `ok_partial_unsealed`. Both partial outcomes
  exit 3; `replay.py` prints `partial_reasons: ...` and `replay_outcome: ...`, `export_session` returns
  `crate_status` (`ok` / `ok_partial_withheld` / `ok_partial_unsealed`), `crate_partial` and `crate_partial_reasons`.
  **Behaviour change:** an export of a session with no sealed run records now exits 3 under `replay.py` (it was 0).
- A chained claim that is absent from `session.json` fails `VER-HEAD`; under a withheld head a missing enumerated key is
  unverifiable (partial) and a missing string key fails.

### Fixed
- Approve, promote, then revise the claim: `replay.py` no longer fails the approval with "recomputed claim_revision_digest
  differs". An approval is verified against the sealed revision whose digest it signed (carried in
  `records/claim_revisions.json`); if the claim has since moved on it is reported as `superseded` (a NOTE; the registry row
  still refers to the approved revision). It fails only when no carried revision matches, the approved revision does not
  verify, or the run rows it was bound to are not in the capsule. For the head revision the stronger recomputation from the
  current claim is kept. `export_session` refuses the crate when a carried approval fails verification, so it no longer
  reports an ok crate for a capsule replay rejects.
- A projected key deleted from `session.json` (for a claim with a sealed chain) is now a difference in the head comparison
  (`VER-HEAD` in the mirror; core needs the same change for exact parity).

## [2.3.6] - 2026-10-16

The fault-matrix-3 follow-ups. It requires aihydro-core 0.2.9 or later.

- **Behaviour change.** `replay.py` now has three outcomes:
  - `ok` exits 0;
  - `ok_partial_withheld` exits 3;
  - `failed` exits 1.

  A capsule with privacy-withheld records now exits 3 instead of 0.
- `VER-HEAD` parity with core.
- Export results carry `status` and `partial`.

Requires aihydro-core 0.2.9 or later.

### Changed
- Three-way outcome (F13) in `replay.py` and in `export_session`: `ok` (exit 0), `ok_partial_withheld` (exit 3: verified
  except privacy-withheld records or an unverifiable withheld head) and `failed` (exit 1); `--live` with nothing comparable
  stays exit 2. `replay.py` prints a `replay_outcome: <status>` line. `export_session` returns `crate_status` and
  `crate_partial` (and `export_crate` returns `status` / `partial`) from core's `VerifyResult`. **Behaviour change:** a
  capsule with privacy-withheld records now exits 3, not 0; the capsule-replay CI job accepts 3 with a notice. A consumer
  that wants to reject withholding should treat 3 as failure.
- The stdlib mirror gains `VER-HEAD` (session claim vs sealed head, identical semantics to core's) and keeps `VER-BAGIT`
  for a missing `manifest-sha256.txt` (F11/F12 parity tests).

## [2.3.5] - 2026-10-16

- The `LOCAL_PATH_IN_TEXT` recovery is field-aware:
  - evidence ids: cite a run id, DOI or named dataset;
  - scope values: use names and identifiers;
  - prose: rephrase.
- The S9 residual is documented.

## [2.3.4] - 2026-10-16

Claim path handling. It requires aihydro-core 0.2.8 or later.

- Concrete local prefixes are normalised at write time: workspace, home,
  AI-Hydro home and temp.
- A claim write whose revision would be withheld at export is refused
  with `LOCAL_PATH_IN_TEXT`, and nothing is recorded.
- New revisions are never stubbed.
- An interim reader rule applies to legacy stub heads.
- A run stub that is not listed is refused by the exporter.

Requires aihydro-core 0.2.8 or later.

### Changed
- `add_claim` and `update_claim_status` replace the concrete local prefixes of this machine in claim prose (statement,
  rationale, limitations) before the revision is sealed: the session workspace, `AIHYDRO_HOME`, the home directory and
  the system temp directory (absolute spellings only) become `<workspace>`, `<aihydro-home>`, `<home>` and `<tmp>`.
  Nothing else is rewritten, evidence and other identifiers are never touched, and the stored claim, the sealed revision
  and the capsule's `session.json` hold identical text. The result carries `paths_scrubbed` (fields changed). A revision
  written because of this carries `cause.path_scrub`.
- If prose still holds something that looks like a local file path after that (one shared test, also used by the capsule
  exporter: core's leak pattern, the run-log scrub, case-insensitive `/users/...`, `~/` and `$HOME`), the tool returns a
  structured error `LOCAL_PATH_IN_TEXT` naming the field and the offending text, and records nothing. Rephrase it, or cite
  the file through `evidence_spans`. The test runs on the whole projected revision, so a path-like evidence id is refused
  too (field named, for example `evidence_spans[2].source_id`), ids are never rewritten, and an accepted write is never
  stubbed by the exporter. Consequence: text such as `HDF /var/streamflow` or `A:/B ratio` is refused; write
  `HDF streamflow files` or `the ratio of A to B` (table in docs/evidence-integrity.md). Tilde approximations such as
  `~mm/day` are accepted (only `~/` and `$HOME` are home). Institutional mounts such as `/data/...` are outside the heuristic.
  A legacy claim whose stored text holds an un-normalisable path takes `add_claim` (same id, rephrased text) first.
- Replay: a legacy scrub marker excuses a difference only if it STARTS its token, and the write-time placeholders do not
  excuse anything.
- `claim_revision_fields` stays a pure projection (no scrub), so claims stored before this change keep reading in sync with
  their approvals and are normalised at their next write.
- Replay compares `session.json` claims with the last non-withheld revision when the head is a privacy stub: a differing
  claim text fails unless only marker-bearing tokens differ; a differing status, confidence or claim type is reported as
  "unverifiable: head withheld" (partial coverage), not a failure.
- The exporter and converter refuse a privacy stub (claim revision or run row) that the manifest does not list as redacted
  at export, and any capsule that fails its own integrity checks.

## [2.3.3] - 2026-10-03

The fault-matrix-2 follow-ups. It requires aihydro-core 0.2.6 or later.

- A crate marker in the manifest: deleting the crate files now fails replay.
- Per-row session ids are checked in replay.
- Only proven privacy stubs count as partial coverage.
- The session claim is compared with its sealed head revision.

### Added
- `extract_hydrological_signatures(precipitation="auto"|"skip")`. `"skip"` makes
  no precipitation request (offline / network-guarded runs: some backends read
  through the netCDF C library, invisible to Python-level network guards);
  `runoff_ratio`/`stream_elas` are None and the run record declares
  `precipitation.status = "not_attempted"`. Default unchanged; a non-default
  value is part of the feature-cache key. Requires aihydro-watershed with the
  `precipitation` parameter.

### Fixed
- D4 sweep, "a validator never passes on a missing or non-physical input":
  `check_record_length` (NaN/inf/negative/non-numeric `n_days` passed),
  `check_temporal_alignment` (equal unparseable or inverted dates passed),
  `check_usgs_qualification_codes` (unreadable or unknown codes were reported
  as approved), `check_stationarity` (NaN/negative discharge gave p = nan, which
  passed; undefined statistic now `insufficient_data`),
  `check_uncertainty_present` (an empty `_uncertainty` block passed).
  `check_unit_consistency` and `check_regulated_basin` were reviewed: no
  violation.
- D4: `check_water_balance_consistency` never passes on a missing or
  non-physical runoff ratio. `None`, non-numeric, non-finite, <= 0 or outside
  [1e-3, 3.0] (engineering bound; > 1 still warns) reports `insufficient_data`,
  as does a ratio whose signatures record marks the precipitation as not used.
  Previously `runoff_ratio = 2.3e-33` passed ("Runoff Ratio: 0.00").
- D4: the signatures run record declares the precipitation the signatures
  received (`status`, `product`, `data_digest`, `reason`) instead of a fixed
  `product: None, data_digest: None`. Requires aihydro-watershed with the
  `_precipitation` result field; older watershed records `status: not_reported`.

## [2.3.1] - 2026-10-03

The q5/q95 fix release (defect P2-D0).

- It requires aihydro-watershed 0.1.1 or later for the corrected values.
- Records produced at `tool_version` 2.3.0 or earlier, or without a
  `flow_quantile_convention` key, predate the fix.

### Fixed

- **`q5` / `q95` signatures follow CAMELS (defect P2-D0).** `extract_hydrological_signatures` (engine in aihydro-watershed) returned `q5` as the 95th percentile of daily flow and `q95` as the 5th, the opposite of CAMELS (Addor et al. 2017, Table 3: `q5` = 5% flow quantile, low flow; `q95` = 95% flow quantile, high flow). It was a computation error, so the value under each key changed (proof-1 gauge 01013500: before q5 6.357 / q95 0.240; CAMELS 0.241 / 6.373; after 0.2405 / 6.3566 mm/day). Results now carry `flow_quantile_convention = "camels_nonexceedance_v1"`; **a run record or session whose signature result lacks that key predates the fix and has `q5`/`q95` swapped.** The key is deliberately not underscore-prefixed, because the evidence capture drops `_` keys; it is retained in the sealed row's `evidence.data` (test: `test_marker_reaches_the_sealed_row`). Requires aihydro-watershed >= 0.1.1 (whose version also moves `env_digest`). Pre-fix = no `flow_quantile_convention` key AND watershed < 0.1.1; `tool_version` <= 2.3.0 is pre-fix, and the release carrying this fix must bump it again. Sealed run records, `session.json` and capsules are never rewritten; the claim `metric_ref` of any pre-fix `q5`/`q95` claim should be treated as referring to the opposite tail (see `docs/vision-2040/findings/defect-q5-q95.md`). Metadata (`camels_metadata.json` x2, `camels_tools.json`), the tool docstring and the FDC plot labels now state the convention; the exceedance flows of `compute_flow_duration_curve` (`Q5` high, `Q95` low) are a different documented convention and are unchanged. Tests: `tests/test_q5_q95_convention.py`; `tests/test_hydrology_tools.py` now asserts `q5 < q95`.

## [2.3.0] - 2026-10-03

Released after e2e proof 2. It contains:

- the neutral analysis tools;
- `data_fetch` retention and `_run_id` on every recorded result;
- seal binding (`evidence_seals`);
- the replay mirror follow-ups;
- stable promotion refusal codes and one shared uncertainty gate;
- carry-through of provider-declared units.

It requires aihydro-core 0.2.5 or later.

### Added

- **Five deterministic series/geometry tools, identical in every evaluation arm** (P1 design ruling, packet P1-T). `summarize_series(series, start?, end?, quantiles?)`, `detect_threshold_runs(series, threshold | threshold_relative={stat, factor}, comparison="gt", gap_policy="break")`, `compare_series(series_a, series_b, convert_to=None)`, `bootstrap_statistic(series, statistic, method, n_resamples, level, seed, block_length?)` and `measure_feature(feature)`. Each `series` argument is the `run_id` of a prior run that retained a series (`data_fetch`, `fetch_streamflow_data`); the producer is declared as a parent of the call, so lineage and the retained file's digest are sealed in the new record, and every success returns `_run_id`. Results echo recorded metadata (units, product, variable) in neutral fields and name their method (quantile method, KGE sd convention, bootstrap interval, geodesic method). Neutrality contract: no warnings, recommendations, `next_steps` or adequacy judgements; the only refusal is a plain `{error, code, message}` for malformed input (unknown run, aggregate-only record where values are needed, bad arguments, a retained file whose digest no longer matches). `detect_threshold_runs` works on the dates actually present and never re-indexes (`gap_policy="break"` ends a run at a missing date or a date with no value; `"skip"` is an explicit choice that bridges them); it does not use the `q.dropna()` event detector in aihydro-lsh. `bootstrap_statistic` has no default `method` (iid vs block must be chosen). `compare_series` converts units only when `convert_to` is given and never refuses on mismatched units. `measure_feature` was chosen over filling `area_km2` in `register_feature` because it works on any registered feature or inline GeoJSON, does not change an existing tool's output in every arm, and leaves its own sealed record. Maths lives in `ai_hydro/analysis/series_ops.py` and wraps `aihydro_core.science._bootstrap`, `aihydro_modelling.search.comparison._kge`, `aihydro_watershed.signatures.signatures._consecutive_event_lengths` and `aihydro_data.geometry.measures.geodesic_area_km2`. Tests (synthetic series only): `tests/test_series_tools.py`; the per-arm tool differences are unchanged (C3-C2 and C2-C1 are the same sets, the new tools are in all arms): `tests/test_series_tools_arms.py`.

### Fixed

- **Wider unit-spelling normalisation for `compare_series(convert_to=...)`.** Spelled-out and exponent forms (`cubic meters per second`, `m\u00b3 s\u207b\u00b9`, `m3 s^-1`, `cubic feet per second`, `mm d-1`, `deg_C`, `\u00b0C`, degrees Celsius/Fahrenheit) fold to the table's units; unrecognised spellings are unchanged.

- **Declared units are carried into the retained series.** The `data_fetch` wrapper writes `units_spec` and `units_declared` (from an aihydro-data that provides them; `vision2040/payload-units`) beside `units`, and the series tools echo all three; unit spellings such as `ft\u00b3/s`, `m\u00b3/s`, `m3 s-1` are recognised by `compare_series(convert_to=...)`.

- **Series tools refuse a producer whose sealed record fails verification** (`RETAINED_SERIES_RECORD_INVALID`; legacy unsealed producers unchanged). Inline GeoJSON in `measure_feature` is capped (depth 12, 5,000,000 vertices, unparseable nesting) with a plain `INVALID_INPUT`. `compare_series` documents that zero-variance inputs give r/sd_ratio/kge = None. Tests assert the `data_fetch` wrapper signature is a superset of aihydro-data's `_data_fetch` and that `data_fetch` results carry `_run_id`.

- **`data_fetch` time series now leave a sealed run record with a retained, addressable series.** Root cause, three compounding gaps: the tool took no `session_id` (passing one failed validation), so a call without chat or study context resolved no session and was never recorded (`no_session`); a call that did resolve got only a minimal row and no `_run_id` in its result; and the result kept a 5-row head only, so the series itself was retained nowhere a later tool could address. `ai_hydro/mcp/tools_data_fetch.py` registers a wrapper under the same name that calls aihydro-data's implementation unchanged, accepts `session_id`, writes the served series (read back from aihydro-data's own cache entry for the call) next to the session, binds its digest to the record (`extra.retained_files`) and returns `_run_id` plus `data.retained_series`. With `cache=False` there is no cache entry, nothing is retained and the record is aggregate-only (`data.series_retained: false`). Calls with no resolvable session are still not recorded.
- **Every recorded tool result now carries `_run_id`.** Tools that did not go through `post_run` (`compute_flow_duration_curve`, `compute_flood_frequency`, `compute_twi`, the delineation tools, ...) were sealed by the middleware but never told the caller the id. `RunRecordMiddleware` now adds `_run_id` (the id of the row it sealed) to a successful dict result that lacks one. Mechanism, not per tool: tools that return `_run_id` already are untouched, error results and non-dict results are untouched, and `_run_id` is a transport key excluded from the output digest, so sealed records do not change. The contract "the middleware never alters the result except `_record_error`" becomes "except `_record_error` and `_run_id`" (`tests/test_run_record_middleware.py`, `tests/test_series_tools.py`).
### Fixed
- **Promotion policy refusals now carry their own stable code.** `promote_claim_to_registry`
  surfaced `EVIDENCE_REQUIRED`, `LIMITATIONS_REQUIRED`, `STATUS_NOT_ELIGIBLE`,
  `UNCERTAINTY_NOT_VERIFIED` and `MODELLED_LIMITATION_REQUIRED` (and a missing claim) as
  `UNEXPECTED_ERROR` with a `_traceback`, because the policy raised bare `ValueError`s. They
  now raise `PolicyRefusal` (same messages) and the envelope's `code` is the first blocking
  violation's code, with every violation in `violations` and no traceback; a missing claim is
  `CLAIM_NOT_FOUND`. `tests/fixtures/promotion_refusals_golden.json` pinned the old
  `UNEXPECTED_ERROR` envelopes; that pin recorded the defect and was updated deliberately.
  Policy refusals from the other families also gain `violations`.
- **The uncertainty gate no longer depends on which tool sets the status.** `add_claim`
  accepted `status="supported"` for a metric-scoped empirical claim without verified
  uncertainty while `update_claim_status` refused it. Both (and redefinition of an existing id
  through `add_claim`) now call one shared check and return the same `uncertainty_gate`
  teaching error; `add_claim` cannot assert `uncertainty_verified`, so record the claim with
  another status and call `update_claim_status(uncertainty_verified=True)`. The gate is in
  every evaluation arm. Claims already stored as supported without verified uncertainty are
  not rewritten: `promotion_check` flags them and promotion refuses them as before.

## [2.2.0] - 2026-10-03

This release is the pin for e2e proof 2.

- It covers everything listed under "Unreleased" below, which was merged
  since 2.1.0: the P1 evaluation layer, structured errors, the run-log
  re-seal, sha256-v3 evidence fingerprints, `EVIDENCE_SEAL_INVALID`, ledger
  revision events, and the slice-5 Bundle/RO-Crate export.
- **Version bump.** Before this bump, `tool_version` stayed at `2.1.0`
  across all of those merges, so sealed run records could not tell the code
  apart.
- **Environment digest.** `ENV_DISTRIBUTIONS` now includes
  `dataretrieval`, the NWIS client.


### Added

- **Fixed: `list_claims` / `list_assumptions` no longer report a missing or unreadable session as "no claims".** They swallowed every exception and returned `[]`. A session with no saved file now fails with `SESSION_NOT_FOUND`, a corrupt one with the load error, both as a `ToolError` whose text is the JSON error envelope (an array-output tool cannot return the error dict); a genuinely empty saved session still lists `[]`. `ArgRepairMiddleware` now re-raises such a deliberate structured `ToolError` instead of turning it into an input-schema "teaching" success (which for these tools was then rejected by output-schema validation). Also `_list_tools_sync` no longer depends on `asyncio.get_event_loop()` (it returned `[]` in processes where an earlier `asyncio.run` had cleared the loop, silently skipping `tools.md`). Tests: `tests/test_ledger_list_errors.py`.
- **Fixed: generated `.aihydrorules` files are no longer written beside the code checkout.** `research.md` (session and project digests) and `tools.md` were written relative to the package checkout (`_REPO_ROOT`, four levels above `store.py`) whenever a session had no `workspace_dir`, so a save wrote outside `$HOME`/`$AIHYDRO_HOME`, concurrent runs and worktree servers overwrote one shared file, and a read-only install failed the save. One resolver, `ai_hydro.registry.paths.rules_dir(workspace_dir=None)`, now serves every writer and reader: `<workspace>/.aihydrorules` when the session has a workspace (the extension reads that directory as user rules, unchanged), else `<AIHYDRO_HOME>/.aihydrorules`. `tools.md` (server start, `write_research_interpretation`) is always under `AIHYDRO_HOME`, never a workspace, because the extension injects every file in a workspace `.aihydrorules`. `store._REPO_ROOT` stays only as an unused name so existing test patches resolve. The unused `persona._RESEARCH_MD` constant is removed. Test: `tests/test_rules_dir.py`. Files already written by older versions (`<checkout parent>/.aihydrorules/`) are stale and can be deleted.
- **Eval condition: refusals raised by the layer are MCP errors; the hidden-name scrub uses live tool names.** Hidden-tool, context-mismatch, invalid-marker and sanitise-failure refusals are now `ToolError(json.dumps(envelope))` instead of shaped successes, so output-schema validation on `-> list[...]` tools (`list_claims`, `list_assumptions`) can no longer replace the `EVAL_CONTEXT_MISMATCH` envelope with "Output validation error" (runner reads `code` from the error text). The C1 `check_*` scrub is built from the live registered hidden tool names instead of a prefix regex, so tokens such as `acquisition_policy="check_only"` are untouched. Test: `tests/test_eval_condition.py`.
- **Evaluation condition layer (P1 / W2, ADR-007).** `ai_hydro/mcp/eval_condition.py` (the only place evaluation-arm logic lives) adds `EvalConditionMiddleware`, registered in `mcp/app.py` after the context middleware and BEFORE `RunRecordMiddleware`, so the sealed run record is built from the unstripped result and stripping happens only on the way out. It is inert unless `$AIHYDRO_HOME/eval_home.json` exists and its `nonce` equals `AIHYDRO_EVAL_NONCE`; the arm (`condition`: C1/C2/C3) comes from the marker, never from a free environment variable. All arms hide `write_research_interpretation`; C1 and C2 also hide the registry tools; C1 also hides every `check_*` tool, `run_skeptic`, `audit_interpretation`, `register_research_plan` and strips `quality_flags`, `promotion_check`, `next_steps` and `skeptic*` fields from agent-visible results (`_run_id` kept). Every call must carry `_meta["aihydro/context"]["client"] = "p1eval/<arm>/<sha256(nonce)[:16]>"` (sealed by the existing mechanism as `extra.context_client`); anything else is refused with `EVAL_CONTEXT_MISMATCH` and not recorded. A matching nonce with an invalid arm fails closed. Production and no-marker runs are unchanged. Test: `tests/test_eval_condition.py`.
- **Evaluation-only approval principal is refused in production (ADR-007, P1 / W3).** The verifier refuses any approver or enrolled principal matching `eval-approver@` when the trust root is `system` (so the writer will not store it either), and `aihydro-approve enroll` refuses to emit an enrolment line for it, with or without `--user-trust`. Under a user-writable trust file it verifies as before, integrity only (`ssh_sig_user_trust`). Nothing else in verification changes. Test: `tests/test_approval_eval_principal.py`.
- **Promotion policy as one pure function (P1 / W1).** `ai_hydro/claims/promotion_policy.py::promotion_violations(session, claim)` returns every reason a claim would be refused, as `Violation{code, message, family, blocking}` (families `id`, `basin_identity`, `evidence`, `limitations`, `status`, `uncertainty`, `observed_modelled`, `metric_binding`); it reads only the claim and retained records. `promote_claim_to_registry` now raises the exception of the first blocking violation, so every refusal code and message is byte-identical to before (`tests/test_promotion_refusal_golden.py`, captured from `5bf155e`); the approval and revision-chain checks stay after it. `add_claim` and `update_claim_status` responses gain advisory `promotion_check: [violations]` from the same function (`tests/test_promotion_policy.py` proves each family appears there and blocks promotion). New non-blocking `EVIDENCE_QUALITY_WARNING` for cited run evidence whose validator flags are `warning`/`insufficient_data` (a `fail`/`error` flag already blocked as `EVIDENCE_CHECK_FAILED`); it never changes a refusal. The former private helpers in `tools_ledger.py` moved to the policy module and remain importable under their old names.
- **Privacy scrubber narrowed and redaction hardened (review of 33cc509).** The scrubber now rewrites only demonstrably local paths (session dir, workspace, home, an allowlist of local roots with >= 2 segments, Windows drive/UNC) and never units, `+/-`, group/endpoint paths or URIs. `declare_lineage` notes and refs are scrubbed before sealing. Export verifies a sealed row before redacting it: a mismatch exports as `seal_mismatch_at_export` (replay FAIL); verified stubs carry `session_id`, `timestamp`, `record_digest`, `entry_digest`, `record`; replay status becomes `archive_integrity_partial`; manifest lists redacted run ids. `.html`/`.svg` exports are scrubbed; workspace lookup is cached.
- **Privacy: run-log row bodies and capsule exports.** Row bodies (`key_outputs`, `evidence`, `inputs`, ...) are path-scrubbed at the store writer before they are sealed (`entry_digest`), so `geometry_geojson_path` etc. become `session-data:` refs. `export_session` scrubs every other exported text/JSON file; legacy sealed rows containing a path are exported as `redacted_for_privacy` stubs (carry `record_digest`), counted in manifest `privacy.legacy_paths_scrubbed_on_export`, and reported by replay as redacted, not PASS/FAIL. `refs.scrub_value`, `capsule/privacy.py`.
- **Canonical place identity in claims (ADR-003, slice 3 P5).** `ClaimScope.basin_refs` (`[{id, label}]`, `aihydro:basin:sha256:<hex>`) is omitted from every dump while unset, so existing claim revision digests and approval bindings are byte-identical (golden test). `add_claim(basin_refs=...)` verifies full BasinRef dicts and auto-binds the watershed slot's `basin_ref` when its usgs alias or gauge label matches `basins` (response `auto_bound`). `promote_claim_to_registry` refuses a basin-scoped claim without `basin_refs` with `BASIN_REF_REQUIRED` (fail closed; older sessions must re-delineate, labels are never back-filled). New `ai_hydro/identity.py`: one USGS site-id rule (8-15 digits) and alias equivalence used by the skeptic scope check (alias ids count as covered; it now also recognises 9-15 digit ids) and the signature-metric gate; the 7-digit legacy acceptance in `session/store.py` stays label-only. `aihydro-approve` shows the claim's basin refs. `add_claim` and promotion refuse session/claim ids outside `^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$` with `INVALID_ID` (stored legacy ids stay readable but cannot be promoted). Requires `aihydro-core>=0.2.3`. Review fixes: bare digit labels bind and count as covered only through `usgs` aliases (other schemes only as `scheme:id`), so a COMID can no longer launder a USGS site id; a bound basin id must equal a verified ref the session retains (any watershed result, or the full ref passed to `add_claim`, kept as the claim's `basin_ref_records`), else `BASIN_REF_UNKNOWN` at `add_claim` and again at promotion; `replay.py` recomputes `scope.basin_refs` with the same omission-when-None rule.
- **Fixed: silent run-log data loss under concurrency.** Concurrent writers could lose a run-log row: the journal-mode PRAGMA run on every connect raised `database is locked` under contention and the writer swallowed it, returning `error` while the tool call succeeded. The writer now sets WAL only when needed and retries lock contention with backoff for up to 30 s, for both connection setup and the transaction. Measured on the old writer: 8 of 25 runs of the concurrency test lost a row; the fixed writer lost 0 of 800 writes under CPU load.
- **Capsule approvals and external verification (ADR-002b, packet A3).** `export_session` writes `approvals/` (the approval record each promoted claim consumed, signatures included, plus `index.json` with the registry row stamp; sha256 in the manifest, counts under `approvals`); claims with no approval are listed as `no_approval`, never implied approved. The standalone `replay.py` gains `--allowed-signers FILE`: each approval is verified with `ssh-keygen -Y verify` (stdlib subprocess) against the supplied file, namespace `aihydro-approval@v1`, principal = approver id, plus sealed-body digest and `claim_revision_digest` = registry stamp; prints PASS/FAIL per approval and `approvals: N verified against supplied signers, M failed, K unsigned (cli_same_user/opt-out)`; any FAIL exits 1. Without the flag signed approvals are "not verified (no signer file supplied)", never PASS. New `ai_hydro/capsule/approvals.py`; test: `tests/test_capsule_approvals.py`. Review fixes: replay requires the record's `claim_id` to equal the index entry's, one session id across record, index and `session.json`, and recomputes `claim_revision_digest` in stdlib from `session.json` + `run_log.json` (claim edits, cited run-row edits, stamp swaps and cross-session replay now FAIL; non-run-backed evidence FAILs as not reproducible); approval files are confined to `approvals/<64 hex>.json` named by the record digest; approver must be human; index status `approved` renamed `record_carried`.
- **Location-independent file refs in sealed records and capsules (privacy).** Run records no longer store absolute local paths: `extra.retained_files[].path` and served-data `input_refs` use `session-data:<file name>` / `workspace:<relative path>` (`ai_hydro/session/refs.py`: `to_ref`, `resolve_ref`, `ref_name`, `portable`); the digest remains the identity. Capsule `session.json` (and `export_session` JSON) rewrite session-dir/workspace/home paths to refs or `~/`. Legacy records with absolute paths still resolve and capsule matching by name; sealed rows are never rewritten. Test: `tests/test_record_privacy_paths.py`.
- **Explicit request context (ADR-004, P2).** `_ContextInjectionMiddleware` reads `_meta["aihydro/context"] = {study_id?, workspace?, chat_id?, client?}` first and the legacy hidden `_chat_id`/`_workspace` arguments second (still stripped before validation; one deprecation warning per process). `study_id` is the `session_id`. Run records gain `extra.context_source` (`meta`/`legacy_args`/`none`) and `extra.session_resolution` (`explicit_arg`/`meta`/`chat_binding`/`result`/`writer_row`/`auto_create`/`recent_fallback`), plus `extra.context_study_id` and `extra.context_mismatch` when the record's session differs from the requested study; new `helpers._resolve_session_with_rule`. The chat binding file now resolves via `aihydro_home()` (`$AIHYDRO_HOME`). See `docs/context.md`.
- **Fix: tool-registry tests no longer fail when the optional `aihydro-lsh` plugin is installed.** Commit 9a81960 deliberately removed the `lsh_*` tiers and domain from the built-in registry (aihydro-lsh is an optional `aihydro.tools` plugin, not installable in public CI; its tools default to tier 2), but the three registry tests still required every registered tool to be in `TOOL_TIERS`. `tests/_plugin_tools.py` identifies tools contributed by `aihydro.tools` entry points whose distribution is not a declared dependency of aihydro-tools (read from `pyproject.toml`), and the tests exclude only those (a declared dependency such as aihydro-data is never exempt, covered by a negative test); built-in and aihydro-data tools stay strictly checked in both directions.
- **Location-independent file refs in sealed records and capsules (privacy).** Error text sealed in minimal rows (`error_summary`) is path-scrubbed at write time (`refs.scrub_paths`: home to `~/`, session dir to `session-data:`, workspace to `workspace:`, other absolute to `<abs>/basename`); Windows drive/UNC paths handled. Run records no longer store absolute local paths: `extra.retained_files[].path` and served-data `input_refs` use `session-data:<file name>` / `workspace:<relative path>` (`ai_hydro/session/refs.py`: `to_ref`, `resolve_ref`, `ref_name`, `portable`); the digest remains the identity. Capsule `session.json` (and `export_session` JSON) rewrite session-dir/workspace/home paths to refs or `~/`. Legacy records with absolute paths still resolve and capsule matching by name; sealed rows are never rewritten. Test: `tests/test_record_privacy_paths.py`.
- **Claim revisions (ADR-001/002, slice 2).** New sealed, insert-only `aihydro.claim_revision_record/1` store (`ai_hydro/session/claim_revisions.py`, `<session_id>.claims.sqlite3`) written by `add_claim`, `update_claim_status`, `promote_claim_to_registry` and `check_registry_staleness`. One revision per authority-bearing change, with `cause.reason` `created`/`redefined`/`status_update`/`promotion`/`staleness`/`evidence_drift`/`out_of_band_edit`/`legacy_unrecorded`. Claims that predate the store get a `legacy_unrecorded` revision 0 on first touch; nothing is back-filled. See `docs/evidence-integrity.md`.
- Registry rows gain `claim_revision_digest` and `claim_revision`.
- `check_registry_staleness` returns `revision_chain_mismatches` (`revision_chain_mismatch`: `missing_revision`, `different_digest`, `chain_corrupt`) by comparing stamped registry rows with the claim revision chain. This is the only external anchor of the chain; the chain alone cannot detect tail truncation or edit-and-reseal of the latest row.
- `claim_revisions.history()` returns per-claim `{ok, rows | error}`; new `get_revision()` and pure `revision_drift()` helpers.

- **Signed approvals (ADR-002b, packet A1).** `aihydro-approve` signs the confirmed approval with an SSH key (`ssh-keygen -Y sign -n aihydro-approval@v1`, stdlib subprocess, no new dependency) and writes `aihydro.approval/2` (`signer` sealed, `signature` over `record_digest` outside the seal). `ai_hydro/approval/trust.py` verifies against `allowed_signers` (`/etc/aihydro/allowed_signers` = `system`, else `$AIHYDRO_HOME/trust/allowed_signers` = `user_writable`; `valid-after`/`valid-before` honoured), derives a channel that names key class and trust root (`ssh_sig[_sk]_system_trust`, `_user_trust`, `_supplied`, `cli_same_user`; `system` only for a file and directory the user can neither write nor owns) and refuses missing/invalid signatures, unenrolled, expired and revoked keys. New CLI subcommands `enroll` (prints the line and sudo command, never runs sudo) and `revoke` (sealed revocation line). Fails closed: with no allowed_signers nothing verifies; unsigned v1 approvals need an explicit `AIHYDRO_REQUIRE_SIGNED=0` opt-out (logged, stamped `policy: unsigned_opt_out`). `approver.id` must equal the enrolled principal. Local revocation is advisory (deletable); real revocation is `valid-before` in the system file. `approval_stamp(record)` and `verified_channel(record)` exported for the registry stamp (A2). Signing code is confined to `approval/signing.py`; the authority test now also fails if anything under `ai_hydro/mcp` can sign.
- **Run records for every tool call (ADR-001).** A FastMCP `RunRecordMiddleware` attaches a sealed `aihydro.run/2` record (`aihydro_core.records`) to the run-log row of every tool call that resolves a session: tool and version, input and output digests, environment digest, parents, and an explicit `record_error` when a digest is missing (the tool result gains `_record_error`; the middleware never fails a call). Failed calls are recorded. Catalog, read-only view, UI and lifecycle tools are exempt, each with a reason, in `ai_hydro/session/run_records.py::RECORD_EXEMPT`; `tests/test_run_record_coverage.py` fails when a registered tool is neither recorded nor exempt. Requires an `aihydro-core` that provides `aihydro_core.records`.
- **Insert-only run-log rows.** A row with a sealed record cannot be changed by a same-id write: identical writes are no-ops, a stale legacy snapshot never drops the record, anything else is refused and logged. Legacy rows and `set("_run_log")` keep working.
- **First lineage edge.** `extract_hydrological_signatures` records the streamflow run it consumed (`parents`, plus `served_data` input refs with the producer's output digest and the digest of the series read). Streamflow slots carry `meta.run_id`, stamped when stored; older slots carry none and get no edge.
- **Fix: the lineage edge now holds on the real fetch -> signatures path.** In a session without a workspace the lean session JSON kept only `q_cms_n`, so `extract_hydrological_signatures` never saw the series, silently refetched its own NWIS data, and recorded `parents=[]`. `fetch_streamflow_data` now writes the series next to the session file when there is no workspace (`store.write_session_data_file`); signatures uses the slot only when its recorded gauge, start and end explicitly equal the request (exact equality; empty params or a superset period do not match) and the retained file's digest, recorded at fetch time in the slot (`meta.retained_series`) and the fetch record (`extra.retained_files`, role `artifact`), still matches the file read. A mismatch is never consumed: no edge, `parent_unresolved` says why (`retained_series_digest_mismatch`), and signatures refetches. Acquisitions made inside signatures (its own streamflow fetch, and always the precipitation fetch) are listed in `extra.internal_acquisitions`; the precipitation product and series digest are not observable from aihydro-tools, so only request period and cited sources are recorded. Covered by `tests/test_run_record_lineage_real_tools.py` (real tools, NWIS client mocked).
- **Fix: `tool_version` comes from the package.** `ai_hydro.__version__` is now defined in source (kept equal to `pyproject.toml` by `tests/test_package_version.py`) and records use `version_source: "package"`; installed distribution metadata is only a fallback (a stale editable-install dist-info reported 2.0.0 for 2.1.0 source).
- **Fix: a missing prerequisite is `MISSING_PREREQUISITES`, not `UNEXPECTED_ERROR`.** "No watershed cached for session ... Run delineate_watershed first." now returns `MissingPrerequisiteError` -> code `MISSING_PREREQUISITES` with `next_tools=["delineate_watershed"]`.
- **Capsule retains the served streamflow series.** `export_session` writes `data/served_streamflow_<gauge>.csv` (`date,q_cms`) and `capsule_manifest.json` gains `data_artifacts` (sha256, producing run id and record digest, retrieval mechanism and cache-hit flag, export-time consistency checks, or an explicit `unavailable` reason). Previously no discharge series survived export, so no claim could be recomputed outside the platform. Consumes the series the fetch tool retained (`_data_file`, copied verbatim and also written as CSV), checks its digest against the consumer's recorded `<run_id>#q_cms` ref, and falls back to `aihydro_data.fetch` only for sessions written before retention; `replay_status` stays `archive_integrity` and `recomputation` stays `not_performed`.
- **Capsule series binding.** `data_artifacts[].binding` is `producer_sealed` when the producer's sealed record (`extra.retained_files`) names the retained file's digest and the export matches, else `self_attested`; `replay.py` verifies this from `run_log.json` and fails on a swap even with a regenerated manifest. Re-queries are no longer attributed to the run (`produced_by_run_id` null, `requested_by_run_id`, status `exported_requeried`/`exported_from_cache`, product-vs-slot check). `capsule_manifest.json` drops the absolute `capsule_dir`.
- Research snapshot: additive `record_coverage` and `record_errors` fields.
- Research snapshot (P3, additive, `schema_version` stays 1): run rows carry `minimal` and `record_error` and minimal rows always have `key_outputs: {}`; claims carry `revision`, `revision_digest`, `history_len`, `revision_drift`, `revision_error` and a fail-closed `approval` state (`none|approved|consumed|stale_evidence|stale_revision|evidence_unchecked|unverifiable`). Run-span evidence is re-fingerprinted read-only from the snapshot's run log, so `approved`/`in_sync` mean what the promotion gate means; dataset/paper spans read `evidence_unchecked`. One corrupt claim chain sets that claim's `revision_error` only. The read path never writes (`mode=ro`, no PRAGMA/DDL; read-only directories fall back to `immutable=1`, reported as `run_log_source`/`revision_source` `sqlite_immutable`); new read-only `claim_revisions.history_readonly()`. See `docs/research-snapshots.md`.
- `capsule_manifest.json`: `replay_status: "archive_integrity"`, `recomputation: "not_performed"`, and a `run_records` summary including the exporting environment.

### Changed

- **`replay.py --live` no longer passes vacuously.** The generated verifier (now `ai_hydro/capsule/standalone_replay.py`, written verbatim into each capsule) reads the real export shape (slots are top-level `session.json` keys, not `session["slots"]`), verifies every v2 record and its binding to its run-log row, prints `replay_status` and the comparison count, and exits 2 when `--live` finds nothing comparable. It never claims recomputation. `capsule.manifest.verify_live` delegates to the same code.
- `post_run` run ids carry 32 bits of entropy (`{hex8}` suffix, was 4 hex digits) and are checked for uniqueness within the session. Older ids remain valid; no consumer parses the suffix.
- `post_run` and the legacy `_record_run_log_entry` write one run-log row directly instead of re-sending the whole log.

### Changed (behaviour change)

- `promote_claim_to_registry` requires the approval's `claim_revision_digest` to equal the latest stored revision's digest. If the claim's retained evidence changed since that revision, a revision with cause `evidence_drift` is written and promotion is refused with `APPROVAL_REQUIRED` unless an unused approval already binds the new revision.
- Requires `aihydro-core>=0.2.2` (`ClaimRevision`).
- `promote_claim_to_registry` now requires a **human approval record** bound to the claim's current revision: text, `claim_type`, status, confidence and rationale, scope, evidence spans, limitations, `prereg_id`, `uncertainty_verified`, and the `sha256-v2` fingerprints of the retained evidence it cites (revision schema `aihydro.claim_revision/2`). `researcher_approved=True` is only a request flag and no longer suffices: without a matching record the tool returns `APPROVAL_REQUIRED` and the exact `aihydro-approve` command (not the digest). Editing the claim, or mutating retained evidence after approval, invalidates the approval. An approval is **single use**: the registry refuses a second row citing the same record. The check runs after the evidence/limitation gates. (ADR-002a)
- Approval records and registry stamps carry `channel: "cli_same_user"`. This blocks unintended self-approval through tools; it does not stop a same-OS-user process from forging a sealed record or driving the CLI through a pty. Closing that needs ADR-002b signing.
- Registry entries gain `approval: {"record_digest": ..., "channel": ...}`. Rows written before this change are not rewritten; `list_registry_claims` (new `n_self_asserted` count) and the defensibility report label them `approval: self_asserted`. The defensibility report gains a "Registry promotions and approval" table and `n_promoted_claims` / `n_self_asserted_promotions` summary keys; `build_defensibility_report` takes an optional `registry_entries` argument.
- The registry path honours `AIHYDRO_HOME` (default `~/.aihydro`), resolved when used rather than at import. `registry.store.REGISTRY_DIR` / `CLAIMS_FILE` are now `None`-by-default overrides; use `registry_dir()` / `claims_file()`.
- Registry read-modify-write (`append`, `mark_stale`, `mark_retracted`) runs under a cross-process lock (`fcntl.flock`; `msvcrt.locking` on Windows; logged no-op if neither exists).

### Added

- `aihydro-approve <session_id> <claim_id>` console script and `ai_hydro.approval` package: the only writer of the append-only approval store at `$AIHYDRO_HOME/approvals/`. Interactive terminal only; requires typing the claim revision digest prefix. A test fails if any MCP tool or module imports or calls the writer.
- Test and bench isolation: `tests/conftest.py` gives every test its own `AIHYDRO_HOME`; `aihydro-bench --run` sets a temporary one. Bench promotion tasks B-016 and B-045 declare `setup.approve_claims` and previously wrote promoted fixtures into the user's real `~/.aihydro/registry`.
- Golden test pinning one legacy `sha256-v2` evidence fingerprint.
- Requires `aihydro_core.records` (`digest`, `Actor`, `utc_now`) from the records-v2 core contract; the `aihydro-core` dependency pin needs to move to the release that ships it.

### Fixed

- Curve number: NLCD 81 (Pasture/Hay) now uses TR-55 pasture, good condition (39/61/74/80 for groups A-D). It previously used the row-crop values (67/78/85/89), which overstated CN on pasture by 9 to 28 points. (Fix lives in `aihydro-watershed`.)
- `create_cn_grid` and `fetch_lulc_data` default to NLCD 2021, the latest release `pygeohydro` serves (was 2019).
- `compute_soil_loss_rusle` read the session soil slot through an attribute that does not exist, so the "K from session soil texture" branch never ran. It now reads the slot correctly.

### Added

- `fetch_soil_attributes_ssurgo` tool (CONUS): SSURGO hydrologic soil group as recorded per component, surface-horizon erodibility Kw (US customary and SI), and sand/silt/clay, area-weighted over the watershed. Data: gNATSGO map units (Planetary Computer) + USDA Soil Data Access. `compute_soil_loss_rusle` uses the recorded Kw as K when present.
- `create_cn_grid` uses SSURGO recorded hydrologic groups by default in CONUS (POLARIS/SoilGrids texture inference remains the fallback and the route elsewhere). New `dual_hsg` parameter picks the drained or undrained condition for A/D, B/D, C/D soils; the CN mean for the other condition, `hsg_method`, and `kw_mean` are returned.
- `delineate_watershed_from_point(method="small_catchment")` (alias `3dep`) for CONUS catchments under ~5 km2 such as road culverts: USGS 3DEP 10 m, road-embankment notch, 40 m snap. `auto` uses it first when `expected_area_km2 < 5`.

---

## [2.1.0] — 2026-06-25

### Added

- Production-hardened HydroResearch-Bench / `aihydro-bench`: packaged benchmark code/data, schema validation, machine-readable certification JSON, installed CLI smoke support, and CI artifacts.
- Defensible flood inundation and meta-modelling tool surfaces from the `feat/result-contract` branch.
- `ARCHITECTURE.md` documenting the meta-package boundaries, `aihydro-data`-first live benchmark rule, and optional modelling dependency policy.

### Fixed

- Tightened base install dependency bounds to the compatible published line: `aihydro-core[contracts]>=0.2,<0.3`, `aihydro-data>=0.2.1,<0.3`, and `aihydro-watershed>=0.1,<0.2`.
- Kept `aihydro-modelling` behind the `modelling` extra until it is published on PyPI, preserving base install resolution.

---

## [2.0.0] — 2026-06-15

This major release cuts the accumulated Phase 1–5 work (defensibility core, fleet
experiments, skeptic, literature grounding, HydroResearch-Bench, headless
resources, certification) plus the agent-efficiency and context-injection fixes
below. It supersedes the never-published `[2.0.0] — 2026-04-24` doc entry further
down this file (PyPI latest was 1.7.0).

### Added

- **HydroResearch-Bench production hardening**: `bench/schema.py` validates the benchmark catalog (`schema_version`, suite id, task ids, marks, call styles, required rationale, target package defaults, and oracle assertions); `tests/test_bench_schema.py` makes schema validity a CI gate. `bench/gen_scorecard.py` now validates the catalog before rendering and can emit machine-readable certification JSON via `--json-out`; CI uploads both `hrb_scorecard.html` and `hrb_certification.json`. `aihydro-bench` console entry point exposes the scorecard/certification generator from installed wheels. `bench/BENCHMARK.md` updated to the current B-001–B-079 suite and data-access policy.
- **Install-resolution hardening**: base dependencies now require the compatible `aihydro-core[contracts]>=0.2,<0.3`, `aihydro-data>=0.2.1,<0.3`, and `aihydro-watershed>=0.1,<0.2` line. `aihydro-modelling` is no longer a base dependency until published on PyPI; it remains behind the `modelling` extra.
- **Token-efficient long-job waiting — `wait_for_job(job_id)`** (`tools_modelling.py`, Tier 3): blocks server-side, polling the job's `status.json` every few seconds at zero token cost, and returns only when the job reaches a terminal state (or after a ~280 s budget, just under the MCP transport timeout — then the agent calls once more). Replaces the previous pattern of calling `get_job_status` in a loop, where every poll was a full LLM turn re-reading the whole context. Returns a terse status plus a `retrieve_with` hint; `train_hydro_model` and `data_fetch_background` now point at it. Added to the `execution` discovery domain.
- **Phase 5.2 — HydroResearch-Bench artifact**: `bench/gen_scorecard.py` — self-contained HTML scorecard generator over the 60 benchmark tasks (B-001–B-060). `--run` mode executes pytest with JUnit XML and overlays per-task pass/fail; catalog mode renders the task inventory. Tasks grouped by 16 categories with color-coded status badges and a summary grid (total/passed/failed/skipped/live/pass-rate). CI (`bench.yml`) generates the scorecard after every fixture run and uploads it as the `hrb-scorecard` artifact (90-day retention). `bench/BENCHMARK.md` — standalone benchmark documentation (category table, oracle-operator reference, task format, usage).
- **Phase 4.4 — Agent-native map control**: three new Tier-2 MCP tools in `tools_map.py` — `map_fly_to` (smooth camera navigation to a lon/lat/zoom via deck.gl `FlyToInterpolator`), `map_add_layer_from_run` (reads a session's `_run_log`, auto-detects GeoJSON in `key_outputs`, pushes it as a provenance-tagged layer with `run_id`/`session_id` metadata), and `map_set_time_range` (drives the map time slider / `BrushContext`). New push helpers in `map_commands.py`: `push_fly_to`, `push_add_layer_from_run`, `push_set_time_range`.
- **Phase 3.3 — Marketplace certification + citable credit**: `Gallery/scripts/certify_manifests.py` — schema-specific certification functions for Gallery (citation/trustLevel/badges/license), Skills (description/when_to_use/tools_used/tags), and Modules (citation.text/description/tags/estimatedMinutes). Certification injected into generated `api/*.json` in all three surface `build-api.yml` CI workflows (advisory, non-blocking). `CITATION.cff` (CFF 1.2.0) created in aihydro-tools, aihydro-core, and aihydro-data. Recognition worker gains `cite` event type (fires on formal citation export, distinct from `copy_citation`). 23 tests.
- **Phase 3.2 — Headless platform**: `ai_hydro/mcp/resources.py` — 4 new session-level MCP resources: `aihydro://session/list` (enumerate all sessions), `aihydro://session/{id}` (summary), `aihydro://session/{id}/claims` (full ledger), `aihydro://session/{id}/evidence_board` (kanban by status), `aihydro://session/{id}/experiments` (experiment slot). All resources are read-only, degrade gracefully on missing session, and require only an explicit `session_id` — no VS Code or chat binding needed. `tests/test_resources.py` — 26 tests including headless-mode verification.
- **Phase 2.5 — HydroResearch-Bench**: `bench/oracle.py` — 4 new operators: `ge`, `len_gte`, `len_eq`, empty-path support for bare-list results. `tests/test_bench.py` — `run_log` setup key in `_build_session` (seeded run-log entries for provenance tests). `bench/tasks.yaml` GROUP O — 11 end-to-end tasks B-050/B-060 covering: audit pass/fail, `[lit:tag]` and `[run:id#path]` resolution, value mismatch, `write_research_interpretation` gate, claim lifecycle, `list_claims`, `export_session(defensibility_report)`, `get_session_health`.
- **Phase 2.4 — Literature grounding**: `ai_hydro/knowledge/embeddings.py` — passage-level index (SHA-256[:16] `passage_hash`, 200-word sliding chunks, TF-IDF search, no ML model). Three new MCP tools: `index_passages` (Tier 2), `search_passages_tool` (Tier 2), `resolve_passage` (Tier 3). Auditor upgraded: `[lit:<hash>]` tags resolve against passage index; `lit_unresolvable` advisory (non-blocking); `AuditReport` gains `lit_span_count`, `lit_resolved_count`, `lit_advisories`. Bench B-048/B-049.
- **Phase 2.3 — Skeptic/referee agent**: `ai_hydro/skeptic/` package — four deterministic checks (stale citations, scope overreach, unvalidated high-risk assumptions, registry conflicts). `run_skeptic` MCP tool (Tier 1). Advisory pass integrated into `write_research_interpretation` — findings are advisory, never blocking.
- **Phase 2.2 — Global claim registry + living claims**: `ai_hydro/registry/store.py` — append-only JSONL registry at `~/.aihydro/registry/claims.jsonl` with `append`, `find_by_*`, `mark_stale`, `mark_retracted`, `build_registry_id`, `snapshot_evidence_versions`, and `check_evidence_staleness`. `promote_claim_to_registry` now writes real JSONL entries with evidence version hashes. New tools: `check_registry_staleness` (detects data drift), `list_registry_claims` (query). Evidence Board shows `stale` status column.
- **Phase 2.1 — Fleet-scale experiments**: `ai_hydro/experiments/` package, `tools_experiments.py` (`define_experiment`, `run_experiment`, `get_experiment_table`). VS Code `ExperimentTable` panel reads session JSON directly. Bench tasks B-043/B-044/B-045.

- **Pour-point delineation** (`ai_hydro/analysis/delineation/`): tiered `delineate_from_point` (`auto`, `fast`, `merit_basins`), cloud DEM + pysheds fast tier, NLDI COMID for CONUS.
- **`delineate_watershed_from_point`** MCP tool and **`hydro_map_cli delineate-point`** for the VS Code map Quick delineate button.
- **`resolve_comid_for_quick`** — walks `downstreamMain` when nearest COMID is a tiny tributary reach.
- **`scripts/profile_delineation.py`** and **`tests/test_delineation.py`**.

### Fixed

- **CRITICAL: total MCP outage for the VS Code extension — `_chat_id` / `_workspace` injection (2026-06-13).** Every `aihydro-tools` tool call from the extension failed with `ValidationError: Unexpected keyword argument _chat_id` (and `_workspace`). Root cause: the interceptor that strips these injected identity params was installed by monkeypatching `mcp._call_tool_mcp` *after* `FastMCP.__init__`, but FastMCP 3.x binds that method into its low-level request handler during construction — so the patch was dead code and the injected keys reached Pydantic validation on every call. The agent could not work around it (the keys are server-injected, not agent-supplied), and would drift to unrelated servers/pipelines. Replaced the monkeypatch with a proper FastMCP `_ContextInjectionMiddleware` (registered via `add_middleware`) whose `on_call_tool` hook strips both keys before validation and stores them in the `ACTIVE_CHAT_ID` / `ACTIVE_WORKSPACE` ContextVars. Ordered before `ArgRepairMiddleware` so the injected keys are never misread as typos. Regression guard: `tests/test_context_injection.py` drives the real `CallToolRequest` handler path with injected params (the original patch shipped with no test exercising that path).
- **Agent persona — systematic-failure stop rule.** Added guidance: when several *different* tools fail with the same structural error (identical unexpected-keyword / connection / auth message), the cause is the server/config, not the arguments — stop after two such failures and report the blocker plainly rather than silently switching to a different server or an unrelated pipeline, or reimplementing a failed tool with shell heredocs. (Persona trimmed elsewhere to stay under the 700-word budget.)
- **Agent persona — discover-before-commit + scope-matching (general routing robustness).** Two general principles (naming no specific server/tool): (1) do not infer a tool, library, or another server's abilities from its name — the native toolset is the primary instrument; verify capabilities with `aihydro_describe_capability`/`list_available_tools` and use another connected server only when a task explicitly needs its specialty; (2) prefer the most direct tool that satisfies the request — do not launch a long-running or multi-stage pipeline unless the request requires it. This is the platform-side half of the native-primacy routing fix (the extension-side half reorders/frames MCP servers in the system prompt). Motivated by a traced session where the agent routed a lightweight "delineate + signatures" task to a heavyweight third-party model-building server purely by name-association.
- **B-009 benchmark re-adjudication (2026-06-13).** The B-009 bench task (`baseflow_index` for the humid synthetic series) had expected bounds [0.40, 0.75] calibrated against the old inverted filter (which returned the quick-flow fraction). The corrected Lyne-Hollick filter yields BFI ≈ 0.29 for this series. Bounds re-adjudicated to [0.20, 0.40] — calibrated against the corrected algorithm and verified across 5 seeds. The `synthetic.py` docstring also corrected (CAMELS [0.45, 0.70] uses the Eckhardt filter, not Lyne-Hollick). All 59 fixture bench tasks now pass.
- **`baseflow_index` correctness (behaviour change).** The Lyne-Hollick filter in `extract_hydrological_signatures` returned the quick-flow component instead of the baseflow residual (`q − f`), and the multi-pass loop re-fed quick-flow as input. As a result `baseflow_index` reported the *quick-flow* fraction, not the baseflow fraction (e.g. USGS 01109000 returned 0.089 instead of the correct 0.607). Replaced with the standard Nathan-McMahon multi-pass form (baseflow = `q − f` per sweep, output feeds the next alternating-direction sweep). Added known-answer regression tests (`tests/test_hydrology_tools.py::TestBaseflowFilter`). **Anyone who computed `baseflow_index` with any prior published version received the quick-flow fraction and should recompute.**
- **CONUS map quick delineate** no longer returns tiny tributary basins (~6 km²) from nearest COMID alone.
- **CONUS `auto` without `expected_area_km2`** uses fast NLDI (~1–5 s) when basin area is in range; falls back to cloud DEM only when NLDI is unavailable or out of range.
- **`delineate_watershed(gauge_id)`** — NLDI `get_basins` fallback via COMID at gauge coordinates when site-id lookup fails.

### Added

- **Map orchestration MCP tools** (`tools_map.py`): `map_get_state`, `map_list_layers`, `map_update_layer`, `map_apply_symbology`, `map_remove_layer`, `map_set_basemap`, `map_fit_layer`, `map_set_working_geometry`, `map_save_roi` — agent-governed symbology and layer control via `~/.aihydro/map_commands/` + `map_layer_catalog.json`.
- **`map_commands.py`** — host command bridge (`update_layer`, `set_basemap`, `fit_layer`, …).
- **`map_layer_catalog.py`** — graduated symbology break computation; reads host layer catalog written by the VS Code extension.
- **`_resolve_active_roi_geojson`** in `helpers.py`; **`working_geometry_path`** on `HydroSession`.

---

## [1.7.0] — 2026-05-25

### Added — Course mode

Five MCP tools that make the agent course-aware and able to author courses. Targets the HTML Preview panel's course feature (folders with a `course.json` manifest grouping multiple HTML modules into a guided learning path).

- **`course_get_state`** (tier 3) — read the active-course pointer at `~/.aihydro/active_course.json` plus the per-course progress file; return current module, completion %, locked modules, and a `next_recommended` module id.
- **`course_get_curriculum`** (tier 3) — full manifest + prerequisite graph; defaults to the active course or accepts an explicit `course.json` path.
- **`course_set_progress`** (tier 2) — `complete | uncomplete | unlock_prereqs | set_current`. Records `agentGranted: true` + caller-supplied `reason` for transparency.
- **`course_navigate`** (tier 2) — write `~/.aihydro/course_nav_intent.json`; the HTML Preview panel watches it and switches to the requested module (prerequisite gate enforced webview-side).
- **`course_scaffold`** (tier 2) — write `course.json` + AI-Hydro-styled HTML skeletons for each module. Auto-slugifies ids from titles, validates the prerequisite graph for cycles via iterative 3-colour DFS.

### Companion artifact

- `course-authoring` skill added to the AI-Hydro Skills marketplace (separate repo: `github.com/AI-Hydro/Skills`) — pairs with `course_scaffold` per the established skill+tool pattern.

### System prompt

- New `COURSE MODE` section instructing the agent to call `course_get_state` at the start of any course-related conversation and to require explicit user agreement before mutating progress.

### Disk contracts (shared with the VS Code extension)

| File | Reader | Writer |
|---|---|---|
| `~/.aihydro/active_course.json` | tools | webview |
| `~/.aihydro/course_progress/<id>.json` | tools, webview | tools, webview |
| `~/.aihydro/course_nav_intent.json` | extension host | tools |

---

## [2.0.0] — 2026-04-24

### Removed (breaking changes)

- **`sync_research_context`** MCP tool removed. Deprecated in 1.6.0. Replace with `get_session_raw_state` (Phase 1) + `write_research_interpretation` (Phase 2). See [MIGRATION.md](MIGRATION.md).
- **`_train_hydro_model_sync_alias`** private function removed. Deprecated in 1.7.0. Use `train_hydro_model` (kickoff) + `get_training_status` (poll) directly.
- **`findings` field** on `get_session_summary` and `get_project_summary` responses. Deprecated in 1.6.0. Use `get_session_raw_state` to read computed data.
- All `DeprecationWarning` emissions on normal usage are eliminated. Clean import emits zero warnings.

### Added

- **P2 library cards** under `ai_hydro/knowledge/library_refs/`: `pandas`, `numpy`, `shapely`, `matplotlib`, `folium`. Each contains ≥8 gotchas, ≥4 common patterns, and `version_compatible` range. Discoverable via `get_library_reference()`.
- **`export_session` `capsule_path` parameter** — explicit output path for the capsule folder. Signature: `export_session(session_id, capsule_path=None, format="capsule")`.
- **`model/` directory in research capsule** — copies trained model artifacts (HBV params, simulated discharge CSV, metrics summary) alongside `data/`, `figures/`, `environment.yml`, `citations.bib`.
- **`MIGRATION.md`** — migration guide covering every removed 1.x signature with before/after examples.
- **knowledge-compat.yml CI extended** with P2 card smoke tests (pandas, numpy, shapely, matplotlib, folium).

### Changed

- `get_library_reference` façade retained (M3 façade decision: MCP resource support not yet uniform across Cline/Claude Code/Claude Desktop; see §7.6). Decision documented in function docstring.
- `_sync_reminder` in `helpers.py` updated to reference `write_research_interpretation` instead of removed `sync_research_context`.
- All internal documentation and `research.md` templates updated to reference the two-phase split tools.

---

## [1.7.0] — 2026-04-24

### Added

- **`get_training_status(job_id)`** — poll a training job started by `train_hydro_model`. Reads `status.json` from the job artifact directory. Returns `{job_id, status, progress, partial_results, error, log_path, updated_at}`.
- **`ai_hydro/modelling/runner.py`** — detached subprocess runner for training jobs. Reads `job_config.json`, runs training, writes checkpoints + `status.json` at completion or failure.
- **Six built-in v1 skills** (loaded by `list_skills()`, stored under `ai_hydro/skills/`):
  - `flood-frequency-analysis` — extreme-value FFA, USGS Bulletin 17C workflow, distribution selection.
  - `baseflow-separation` — Lyne-Hollick vs UKIH method selection, BFI interpretation by climate/geology.
  - `model-selection` — HBV-light vs LSTM vs regionalization decision guide (Nearing 2021, Beck 2020).
  - `calibration-diagnostics` — NSE/KGE decomposition, common pathologies, next-step recommendations (Gupta 2009, Clark 2021).
  - `signature-interpretation` — FDC shape, BFI, runoff ratio, Q95/Q05 → basin-storyline paragraph (Addor 2018).
  - `watershed-analysis-workflow` — end-to-end pipeline orchestrating all core analysis tools.
- **P1 library cards:** `torch.json` and `geopandas.json` under `ai_hydro/knowledge/library_refs/`. Both include `version_compatible` range and hydrology-specific gotchas.
- **`.github/workflows/knowledge-compat.yml`** — weekly + release-triggered CI workflow that smoke-tests each library card against its `version_compatible` lower-bound and validates required JSON fields (B2 Tier 3 enforcement).

### Changed

- **`train_hydro_model` rewritten as kickoff tool (R2 compliance):** Now returns `{job_id, status: "pending", artifact_dir, log_path, started_at}` immediately after spawning a detached subprocess. Heavy work (HBV restarts, LSTM training) runs in the background.
- **`get_model_results`** extended to accept an optional `job_id` argument — reads results directly from the artifact directory when a complete job is available, without requiring session cache.

### Deprecated

- **`train_hydro_model` synchronous call** (`_train_hydro_model_sync_alias`): calling with session_id only kicks off then polls (backward-compat wrapper). Emits `DeprecationWarning("Calling train_hydro_model synchronously will be removed in 2.0...")`; removal in 2.0.

---

## [1.6.0] — 2026-04-23

### Added
- **`get_session_raw_state(session_id)`** — Phase 1 of the two-phase interpretation workflow (G1 compliance). Returns raw computed slot data for the LLM to read before authoring scientific prose.
- **`write_research_interpretation(session_id, site_name, interpretation)`** — Phase 2 of the two-phase workflow. Writes LLM-authored interpretation into `research.md` and session. Replaces the write path of `sync_research_context`.
- **`run_python(script, workspace_dir, timeout_seconds, allow_network)`** — first-party workspace-scoped Python execution tool. Replaces the out-of-tree `mcp_python` reference. Workspace-scoped CWD, no network by default, stdin-only (no shell interpolation), 120s default timeout.
- **`list_relevant_clis()`** — enumerate AI-Hydro-aware CLI tools installed in the environment. Discovers tools via `aihydro.clis` entry-point group; falls back to best-effort detection of `swat` and `camels-extract` binaries.
- **`list_skills(domain, workspace_dir)`** — enumerate workflow skills across built-in / plugin / workspace tiers. Returns empty list in 1.6.0 (no built-in skills yet); plugin and workspace tiers polled.
- **`load_skill(name, workspace_dir)`** — load the full content of a named workflow skill (frontmatter + body).
- **`separate_baseflow(session_id, method, alpha, n_passes)`** — baseflow separation via Lyne-Hollick (1979) recursive filter or UKIH five-day interval method (Gustard et al. 1992). Writes full daily series + BFI to `session.baseflow`. Existing BFI scalar in `extract_hydrological_signatures` unchanged.
- **`ai_hydro/mcp/resources.py`** — native MCP resource layer for knowledge cards. URI scheme: `aihydro://knowledge/library/{name}` and `aihydro://knowledge/list`. Runtime drift detection compares installed library version against card `version_compatible` range; injects `stale: true` + `stale_reason` when outside range.
- **`ai_hydro/skills/`** package — three-tier skill registry (built-in / `aihydro.skills` entry-point / workspace `.aihydrorules/skills/`). YAML frontmatter parsed; workspace tier overrides plugin overrides built-in.
- `aihydro.skills` and `aihydro.clis` entry-point groups in `pyproject.toml`.

### Changed
- **Persona rewrite (T2.1):** Replaced 126-line nominal persona with ~55-line categorical persona. Zero named tools, libraries, or CONUS assumptions. Six capability layers enumerated abstractly. Discoverable via enumeration calls.
- **`sync_research_context` deprecated** in favour of `get_session_raw_state` + `write_research_interpretation` (G1: LLM authors interpretation, Python returns raw state). Old tool aliased with `DeprecationWarning`; removal planned for 2.0.
- **`get_library_reference`** — added no-arg branch (returns catalog of all available references, fixing R6 discoverability gap). Single-arg callers unaffected. Now delegates to `resources._load_card` for consistent drift-warning behaviour.
- All 8 built-in library reference cards gain `version_compatible` semver range field.

### Deprecated
- `sync_research_context`: use `get_session_raw_state` + `write_research_interpretation`. Will be removed in 2.0.

---

## [1.5.2] — 2026-04-23

### Removed
- Deleted dead `ai_hydro/workflows/` stubs (`__init__.py`, `compute_signatures.py`, `fetch_data.py`, `modeling.py`) that referenced the pre-refactor module layout.

### Changed
- Removed remaining legacy `Tier 2` / `Tier 3` wording in live package and test surfaces.
- Removed stale `ai_hydro.tools.hydrology` and `ai_hydro.tools.watershed` references in live package and test code.

---

## [1.5.1] — 2026-04-19

### Added — Raster map support
- **`plot_raster_tile(array, bounds_wgs84, output_dir, name, colormap)`** in `analysis/plots.py` — clean, decoration-free PNG export (transparent NoData, P2–P98 colour clipping) for use as a deck.gl `BitmapLayer` image.
- **`push_raster_layer()`** in `map_events.py` — raster variant of the map event writer; stores PNG path + WGS84 bounds so the TypeScript watcher can base64-encode the image at pick-up time.
- **`_bounds_to_wgs84(bounds, crs_str)`** in `tools_analysis.py` — reprojects raster bounds to EPSG:4326 via pyproj; silent fallback for geographic CRS or missing pyproj.
- **`compute_twi` raster push** — after TWI computation, a `viridis_r` tile is pushed as layer `twi_<session_id>`.
- **`create_cn_grid` raster push** — `YlOrRd` CN tile pushed as `cn_<session_id>`.
- **5 new raster tests** in `TestRasterMapEvents`.

### Added — Vector map support
- **`ai_hydro/mcp/map_events.py`** — Python → VS Code map bridge. `push_layer()` writes a JSON event file to `~/.aihydro/map_events/` which the extension's `MapEventWatcher` picks up and renders. `push_gauge_point()` helper for single-station markers. Four style presets: `watershed`, `flowlines`, `gauge`, `default`.
- **`show_on_map` MCP tool** — new tool (10th analysis tool, 29th total) to push any GeoJSON string to the AI-Hydro map panel directly from an agent session. Validates GeoJSON, applies style presets, returns `ok`/`layer_id`/`message`.
- **`delineate_watershed` auto-push** — after every successful watershed delineation the boundary polygon and gauge point are pushed automatically; map panel opens side-by-side.
- **7 new tests** in `tests/test_mcp_integration.py` covering `push_layer`, style presets, overrides, dict input, error handling, and `show_on_map` smoke + invalid-JSON rejection.

---

## [1.5.0] — 2026-04-18

### Added
- **`ai_hydro/citations.py`** — three-tier BibTeX citation registry. Tier 1: per-tool data source citations (USGS NWIS, NHDPlus, 3DEP, GridMET, NLCD, POLARIS, CAMELS-US, HBV). Tier 2: platform citations (AI-Hydro + aihydro-tools Zenodo DOIs) always included. Tier 3: plugin citations via `register_plugin_citation(key, bibtex, tool_names)`.
- **`HydroSession.add_citations(keys)`** — accumulates citation keys per tool call (no extra save).
- **`HydroSession.export_bibtex()`** — builds a ready-to-use `.bib` string from accumulated keys; `cite_all()` is a backward-compat alias.
- **`_citations` field** persisted in session JSON and restored on `load()`.
- **`sync_research_context`** Phase 2 now writes `citations.bib` to the workspace alongside `research.md`.
- **`export_session`** includes BibTeX in all export formats.

### Fixed
- **Shadow `ai_hydro/session.py` deleted** — was unreachable (Python prefers `session/` package) but wrote to `.clinerules/research.md` if ever imported directly; removed the confusion.
- **`session/persona.py`** path corrected: `.clinerules/research.md` → `.aihydrorules/research.md`.
- **`mcp/helpers.py`** `_session_store()` now accepts `tool_name=` kwarg; auto-adds citations in the same `session.save()` call as slot data (zero extra I/O).
- **`mcp/tools_analysis.py`** — all 10 `_session_store()` calls updated with `tool_name=` for citation tracking.
- **`mcp/tools_modelling.py`** — HBV citation (`seibert2012hbv`) added after model training.
- **`mcp/tools_docs.py`** docstring: `.clinerules/tools.md` → `.aihydrorules/tools.md`.
- **`workflows/camels_extraction.py`** — `extract_camels_attributes` renamed to `fetch_camels_attributes` (stale name removed from codebase).

---

## [1.4.0] — 2026-04-17

### Removed
- **`extract_camels_attributes` tool** — the incomplete per-site CAMELS-like attribute
  extractor has been removed from the public tool set. A dedicated `camels-attrs` MCP
  server will be released as a community plugin via the `aihydro.tools` entry point.
- **`[camels]` extra** (`camels-attrs>=0.1.0`) removed from `pyproject.toml`.
- **`_get_camels_attrs_version()`** removed from `tools_docs.py`.

### Changed
- **Tool count: 28 → 27.** `list_available_tools` now returns exactly 27 built-in tools.
- **CAMELS-US benchmark data is unaffected.** The 671-gauge CAMELS-US dataset continues
  to be fetched internally by `train_hydro_model` via `fetch_camels_streamflow()` for
  HBV and LSTM training — this is a data source, not a user-facing tool.

### Note for upgraders
If you were calling `extract_camels_attributes` directly, remove those calls.
Static catchment attributes for any USGS gauge are available from `delineate_watershed`
(morphometric) and `extract_geomorphic_parameters` (DEM-derived). A full CAMELS-attribute
extractor will be available as a separate plugin package.

---

## [1.3.0] — 2026-04-16

### Added
- **Python env context in `start_session`** — response now includes:
  - `mcp_python`: path to the interpreter running the MCP server
  - `mcp_pip`: corresponding pip path
  - `available_packages`: `{name: version}` dict for all installed packages
  Agents use this to write correct Python scripts without guessing interpreter paths
  or assuming what is installed.
- **`list_available_tools` tool** — returns all registered MCP tools at runtime
  with names, descriptions, and parameter schemas. Includes community plugin tools.
  Call this instead of relying on documentation for an accurate picture of capabilities.
- **`get_library_reference` tool** — per-library reference cards for 8 core hydro
  libraries covering field-name gotchas, unit assumptions, CRS requirements, and
  copy-paste code patterns. Prevents hallucination in generated scripts.
  - `pynhd` — NLDI watershed polygons and NHD data
  - `pygeohydro` — USGS NWIS streamflow and NLCD land cover
  - `pygridmet` — GridMET daily climate (precipitation, temperature)
  - `py3dep` — 3DEP elevation (DEM) access
  - `hydrofunctions` — simple NWIS streamflow client
  - `pysheds` — DEM-based flow direction, accumulation, TWI
  - `rasterio` — raster I/O, masking, reprojection
  - `xarray` — N-dimensional labeled arrays for gridded data
- **`ai_hydro.knowledge` module** — hosts built-in library reference cards as
  structured JSON. Located at `ai_hydro/knowledge/library_refs/*.json`.
- **`aihydro.knowledge` entry point** — community plugins can contribute additional
  library reference cards by registering a `get_refs_dir` callable:
  ```toml
  [project.entry-points."aihydro.knowledge"]
  my_lib = "my_package.knowledge:get_refs_dir"
  ```
  where `get_refs_dir()` returns a `pathlib.Path` to a directory of `*.json` files.
- **Agent instructions** updated with explicit Python scripting decision tree:
  call `start_session` → call `get_library_reference` → use `mcp_python`.
  Also fixed `.clinerules/` → `.aihydrorules/` path reference.

### Changed
- **`session_id` / `gauge_id` separation** — `session_id` is now a free-form research
  identity (any string); USGS gauge IDs are a separate `gauge_id` parameter on the two
  USGS-specific data tools only (`delineate_watershed`, `fetch_streamflow_data`). All
  analysis tools (`extract_hydrological_signatures`,
  `compute_twi`, etc.) take `session_id` only and operate on whatever data is cached.
  - Backward-compatible: sessions where `session_id` looks like an 8-digit USGS gauge
    still resolve correctly via the `_resolve_usgs_gauge()` helper.
  - Stored sessions now track `site_id` (e.g. `"01031500"`) and `site_type` (`"usgs_gauge"`)
    separately from the session identifier.
- **`add_gauge_to_project` renamed to `add_session_to_project`** — parameter renamed from
  `gauge_id` to `session_id`; old name remains as a backward-compat alias.
- **`ProjectSession.session_ids`** — replaces `gauge_ids`; backward-compat `gauge_ids`
  property kept for existing project JSON files.
- **`fetch_streamflow_data` now uses `dataretrieval`** instead of `hydrofunctions`.
  Fixes a `pd.Timedelta(Day)` incompatibility with pandas ≥ 2.2 on Python 3.13.
- Tool count: 26 → 28 (added `list_available_tools`, `get_library_reference`)

---

## [1.2.0] — 2026-04-10

### Added
- **ProjectSession** (`ai_hydro.session.project`): project-scoped research state
  that spans multiple gauges, topics, and literature — not tied to a single USGS gauge.
  Storage: `~/.aihydro/projects/<name>/project.json`.
- **ResearcherProfile** (`ai_hydro.session.persona`): persistent researcher persona
  built from agent interactions over time, analogous to memory features in Claude.ai
  and ChatGPT but domain-specific to computational hydrology.
  Storage: `~/.aihydro/researcher.json`.
- **10 new MCP tools** (26 total):
  - `start_project` — create or resume a named research project
  - `get_project_summary` — overview: gauges, journal, literature, metrics
  - `add_gauge_to_project` — associate a USGS gauge session with a project
  - `search_experiments` — full-text search across all gauge sessions in a project
  - `index_literature` — scan a folder of PDFs/txt/md → build searchable index
  - `search_literature` — query the index; returns excerpts for LLM synthesis
  - `add_journal_entry` — log a timestamped experiment note to the project journal
  - `get_researcher_profile` — return the persistent researcher persona
  - `update_researcher_profile` — update profile fields (agent or user driven)
  - `log_researcher_observation` — agent logs an observation about the researcher
- **Folder-based literature mode**: no vector database, no embeddings. Drop
  PDF/txt/md files into the project `literature/` folder, call `index_literature`,
  then `search_literature`. LLM synthesizes from plain-text excerpts.
- **Cross-session experiment search**: `search_experiments` queries stored results
  across all gauges in a project — "show me all basins where I ran LSTM",
  "which gauges have BFI > 0.6".
- **Researcher profile in research.md**: `HydroSession.write_research_context()`
  now appends the researcher profile block to `.clinerules/research.md` so the
  agent has persona context in every conversation automatically.
- **Updated agent instructions** in `app.py` documenting the full memory hierarchy:
  `ResearcherProfile → ProjectSession → HydroSession → research.md`.

### Changed
- `ai_hydro/session/__init__.py`: exports `ProjectSession` and `ResearcherProfile`
  alongside `HydroSession`.
- `ai_hydro/mcp/__init__.py`: imports `tools_project` module on startup.
- Agent system prompt rewritten to reflect v1.2 architecture and memory layers.

---

## [1.1.0] — 2026-03-31

### Added
- Published to PyPI as `aihydro-tools` (`pip install aihydro-tools`).
- Console script `aihydro-mcp` → starts MCP server on stdio.
- Plugin entry-point system: `[project.entry-points."aihydro.tools"]` for
  community tool registration via pip packages.
- `--version` / `--diagnose` CLI flags.
- `python -m ai_hydro.mcp` fallback entry point.

### Removed
- **RAG system** (`rag/`, `registry/`, `knowledge/` directories): removed due to
  heavy dependencies (chromadb, sentence-transformers) and immaturity.
  Archived at `github.com/AI-Hydro/aihydro-rag`.
- `query_hydro_concepts` MCP tool (was part of RAG system).
- `[rag]` extras in `pyproject.toml`.

### Changed
- All hardcoded "17 tools" references replaced with generic language throughout
  docs, tests, and setup scripts — tool count is now dynamic.
- Version bumped from 1.0.5 → 1.1.0.
- `setup_mcp.py`: updated expected tool set, docstrings, print output.
- `tests/test_mcp_integration.py`: tool count assertion now uses
  `len(EXPECTED_TOOLS)` instead of hardcoded 17.

---

## [1.0.5] — 2026-03-28

### Added
- `--diagnose` / `--check` flag to `aihydro-mcp` CLI for verifying server health.
- `python -m ai_hydro.mcp` module entry point as fallback for environments where
  the console script is not on PATH.

### Fixed
- Box Drive read-only filesystem workaround: `os.chdir(~/.aihydro/cache/)` at
  server startup prevents write errors on macOS with Box Drive sync.

---

## [1.0.4] — 2026-03-27

### Fixed
- MCP server registry and session import path corrections after Phase 2
  modularisation.
- `setup_mcp.py` dual-mode detection: prefers `which aihydro-mcp` (pip install),
  falls back to `python mcp_server.py` (monorepo dev).

---

## [1.0.3] — 2026-03-26

### Added
- `export_session` tool: exports session as JSON, BibTeX, or plain-text methods
  paragraph. Saved to disk (not returned inline) to preserve context window.
- `sync_research_context` tool: refreshes `.clinerules/research.md` and
  `.clinerules/tools.md` from live server state.

---

## [1.0.2] — 2026-03-25

### Added
- Phase 2 MCP server modularisation: monolithic `mcp_server.py` split into
  `tools_analysis.py`, `tools_session.py`, `tools_modelling.py`, `tools_docs.py`,
  `app.py`, `helpers.py`, `registry.py`.
- Plugin discovery via `importlib.metadata.entry_points(group="aihydro.tools")`.

---

## [1.0.1] — 2026-03-24

### Added
- Phase 1 package restructure: `ai_hydro/` now organized into `core/`, `data/`,
  `analysis/`, `modelling/`, `session/` subpackages.
- `HydroSession` dynamic slot system: plugins can add custom result slots without
  modifying core code.
- `HydroSession.write_research_context()`: auto-writes `.clinerules/research.md`
  on every session save.
- `cite_all()`: generates combined BibTeX for all computed session results.

---

## [1.0.0] — 2026-03-20

### Added
- Initial release: 16 MCP tools across analysis, session, and modelling.
- Data tools: `delineate_watershed`, `fetch_streamflow_data`, `fetch_forcing_data`,
  `extract_camels_attributes`, `create_cn_grid`.
- Analysis tools: `extract_hydrological_signatures`, `extract_geomorphic_parameters`,
  `compute_twi`.
- Session tools: `start_session`, `get_session_summary`, `clear_session`,
  `add_note`, `export_session`, `sync_research_context`.
- Modelling tools: `train_hydro_model` (HBV-light + LSTM), `get_model_results`.
- `HydroSession`: per-gauge persistent research state at
  `~/.aihydro/sessions/<gauge_id>.json`.

---

[Unreleased]: https://github.com/AI-Hydro/aihydro-tools/compare/v1.2.0...HEAD
[1.2.0]: https://github.com/AI-Hydro/aihydro-tools/compare/v1.1.0...v1.2.0
[1.1.0]: https://github.com/AI-Hydro/aihydro-tools/compare/v1.0.5...v1.1.0
[1.0.5]: https://github.com/AI-Hydro/aihydro-tools/compare/v1.0.4...v1.0.5
[1.0.4]: https://github.com/AI-Hydro/aihydro-tools/compare/v1.0.3...v1.0.4
[1.0.3]: https://github.com/AI-Hydro/aihydro-tools/compare/v1.0.2...v1.0.3
[1.0.2]: https://github.com/AI-Hydro/aihydro-tools/compare/v1.0.1...v1.0.2
[1.0.1]: https://github.com/AI-Hydro/aihydro-tools/compare/v1.0.0...v1.0.1
[1.0.0]: https://github.com/AI-Hydro/aihydro-tools/releases/tag/v1.0.0
