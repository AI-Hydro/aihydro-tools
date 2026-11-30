# Hosts the tools reach for soil tables (USDA Soil Data Access)

For operators running with a network allow-list (a proxy or an egress firewall). Each statement names its source and the aihydro-watershed version it was read in. `aihydro-tools` accepts `aihydro-watershed>=0.5,<0.6`, so only the 0.4.5-and-later SDA behaviour below can occur on a fresh install; the 0.4.0 to 0.4.4 bullet is kept for environments that predate the floor.

## USDA Soil Data Access (SDA)

- **Host, all versions read: `sdmdataaccess.nrcs.usda.gov`, first and only.** `SDA_URL = "https://sdmdataaccess.nrcs.usda.gov/Tabular/post.rest"` in `aihydro_watershed/terrain/ssurgo.py` (read in 0.4.4 and 0.4.5; the DEMO-1 rehearsal ran 0.4.3). No second hostname is tried. The older `sdmdataaccess.sc.egov.usda.gov` name is not used, so an allow-list that has only that name refuses every SDA request.
- **Transport and retries differ by version.**
  - **0.4.0 to 0.4.4: `requests`, then a `curl` subprocess.** `sda_query` posts with `requests` up to 4 times (sleeping 2, 4, 6, 8 s after each failure), then, if `curl` is on `PATH`, once more through a `curl` subprocess to the same URL. That subprocess bypasses Python-level proxy and policy hooks; a restricted run had to route `curl` itself through its proxy (for example `HOME/.curlrc`). Read in 0.4.4 and observed in 0.4.3 (DEMO-1 rehearsal); 0.4.0 to 0.4.2 were not read.
  - **0.4.5 and later: `requests` only.** Up to 4 attempts, sleeping 2, 4, 6 s between attempts only (none after the last). There is no `curl` fallback, so nothing needs to be done for `curl`. On final failure `sda_query` raises `RuntimeError` and `fetch_soil_data` falls back to POLARIS texture thresholds, recording the reason in `attrs['_soil_fallback_reason']`.
- **Who calls it.** `create_cn_grid` and `fetch_soil_attributes_ssurgo` (hydrologic soil group from SSURGO component and horizon tables). When SDA is unreachable they fall back to POLARIS and report the method (`hsg_method`, `soil_fallback_reason`); the fallback is not silent.
- **Other hosts in the same step (not SDA).** The gNATSGO raster is searched through the Planetary Computer STAC API (`planetarycomputer.microsoft.com`). The raster's storage host is taken from the STAC asset hrefs; `soils.blob.core.windows.net` was seen in the DEMO-1 rehearsal's blocked-request log and is **unverified** as a fixed host (it was not read from code).

Not verified here: whether NRCS documents `sdmdataaccess.sc.egov.usda.gov` and `sdmdataaccess.nrcs.usda.gov` as aliases. If the host in `SDA_URL` should change, that is an `aihydro-watershed` change, not a tools one.

## USGS Water Data API (optional reported-area lookup)

- **Host: `api.waterdata.usgs.gov`**, URL `https://api.waterdata.usgs.gov/ogcapi/v1/collections/monitoring-locations/items` (`USGS_MONITORING_LOCATIONS_URL` in `aihydro_watershed/delineation/area_verification.py`, read in 0.4.6). One GET per call, 10 s timeout, `requests`, no retries, no `curl`. The host is already used for streamflow by `fetch_streamflow_data` (`ai_hydro/data/streamflow.py`, `ai_hydro/data/gauge_network.py`), so an allow-list that serves those needs no new entry.
- **Coverage.** From aihydro-watershed 0.4.7 the lookup and check run on every tier, NLDI-served results included. In 0.4.6 they did not run on NLDI-served results (the CONUS default); if a result ever lacks `area_check`, the `_note` and `meta.area_lookup.reason` say `AREA CHECK NOT PERFORMED`.
- **When it is called.** Only by `delineate_watershed_from_point` when `gauge_id` is given, `verify_area` is true (the default) and no `expected_area_km2` is given. Without `gauge_id` nothing is requested. An allow-list that blocks the host makes the check `area_unverified` with the reason in `area_check.reason`; the delineation still succeeds. The call is recorded in the result's `meta.area_lookup`.
- aihydro-tools has no code-level host allow-list or network-policy layer; `security_policy.yaml` classifies tools, not hosts. Nothing was added to any policy file.

## MERIT-Basins / MERIT Hydro (stream-network keys of `extract_geomorphic_parameters`, 2.13.0)

The first geomorphic call in a MERIT region can stage the vector set (`basins##.db`, `rivers##.db`, `megabasins.db`) and the flow direction (`flowdir##.tif`) from the pinned mirror (`mghydro.com/watersheds/data/`, SHA-256 verified): up to about 4 GB in one call, under the tiered auto-stage policy of aihydro-watershed (sets over the size limit are declined and the reason carries the policy's "confirm large download" message). Operators with an allow-list should allow that host or pre-stage the region. `AIHYDRO_MERIT_AUTO_STAGE=never` turns staging off; the stream-network keys are then `null` with `stream_network_unavailable:rivers_not_staged`.
