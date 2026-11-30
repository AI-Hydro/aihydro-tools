"""
Analysis MCP tools (9 tools).

Watershed delineation, streamflow, signatures, geomorphic parameters,
TWI, curve number grid, forcing data, CAMELS-US attributes, and library reference.

Tool parameter conventions
--------------------------
session_id : str | None  (optional from Wave 3)
    Research session identity — any string (slug, UUID, gauge ID used as a
    shorthand, or anything meaningful to the study). Keyed in HydroSession.

    **Wave 3 behaviour**: ``session_id`` is now optional.  If omitted, tools
    automatically resolve the active study from the chat context (``_chat_id``
    injected by the extension).  Explicit ``session_id`` always takes priority.
    A minted "st_<ULID>" id only as last resort for legacy callers.

gauge_id : str  (USGS-specific data tools only)
    8-digit USGS station number, e.g. '01031500'. Only required by tools that
    fetch data from USGS NWIS / NLDI (delineate_watershed, fetch_streamflow_data).
    After the first USGS call the gauge ID is stored in session.site_id so
    subsequent tools can resolve it automatically.

Source-agnostic analysis tools (extract_hydrological_signatures,
extract_geomorphic_parameters, compute_twi, create_cn_grid, fetch_forcing_data)
have NO gauge_id parameter — they work on session geometry and time-series data
regardless of where that data came from.
"""
from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import re
import logging
from datetime import datetime, timezone
from pathlib import Path

from ai_hydro.registry.paths import aihydro_home


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()

from ai_hydro.mcp.app import mcp, Context
from ai_hydro.mcp.offload import progress_sink_for, run_off_loop, set_progress_sink
from ai_hydro.mcp.enforcement import post_run as _post_run
from ai_hydro.mcp.helpers import (
    SessionResolutionError,
    _cached_response,
    _canonical_workspace_path,
    _ensure_session,
    _get_session_geometry,
    _normalize_session_id,
    _resolve_session,
    _result_to_dict,
    _session_store,
    _strip_forcing_arrays,
    _sync_reminder,
    _tool_error_to_dict,
    _validate_usgs_gauge_id,
    _workspace_write,
)


def _canonical_fname(session_id: str, prefix: str, ext: str = "json") -> str:
    """Return the session's canonical workspace filename, with a safe
    fallback to the legacy session-id-based name if resolution fails."""
    return _canonical_workspace_path(session_id, prefix, ext) or f"{prefix}_{session_id}.{ext}"


def _canonical_prefix(session_id: str, kind: str) -> str:
    """Return the bare canonical filename prefix (no extension), used as the
    ``output_prefix`` for analysis modules that build several files of their
    own (TWI raster + map + PNG; CN raster + NetCDF + map; ...).

    Equivalent to ``f"{kind}_{session.canonical_id}"`` when the session is
    loadable, with a safe fallback to the session-id form on failure.
    """
    full = _canonical_workspace_path(session_id, kind, "json")
    if full and full.endswith(".json"):
        return full[: -len(".json")]
    return f"{kind}_{session_id}"

log = logging.getLogger("ai_hydro.mcp")


# ---------------------------------------------------------------------------
# C4: Feature-keyed cache helper (shared by all spatial tools)
# ---------------------------------------------------------------------------

class FeatureNotResolvedError(ValueError):
    """``feature=`` names a feature that is not registered (carries the refusal envelope)."""

    code = "FEATURE_NOT_RESOLVED"

    def __init__(self, refusal: dict):
        super().__init__(refusal.get("message", "feature not resolved"))
        self.refusal = refusal

    def to_dict(self) -> dict:
        return dict(self.refusal)


def _feature_cache_resolve(
    session,
    product: str,
    params: dict,
    feature_ref,          # str | None — the feature= MCP param
    geometry_geojson: str | None,
):
    """
    Resolve a feature reference and check the three-level cache.

    Returns a tuple ``(feature_id, params_key, cache_hit_result, geojson_dict_or_none)``.

    - ``cache_hit_result`` is the cached result dict if found, else ``None``. The session
      only serves a result stamped for the basin it is asked about (see
      ``ai_hydro.session.basin_identity``), so a hit is always this basin's.
    - ``geojson_dict_or_none`` is the resolved watershed geometry (or ``None``
      if a ``geometry_geojson`` override was passed — the caller resolves it).

    A ``feature_ref`` that is given must name a registered feature (id or name):
    anything else raises ``FeatureNotResolvedError`` (refusal ``FEATURE_NOT_RESOLVED``)
    rather than being answered with the session's own basin. With no ``feature_ref`` the
    registry's active feature is used, else the session basin (``__legacy__``).

    The caller pattern::

        _feature_id, _key, _cached, _geom = _feature_cache_resolve(
            session, "twi", {"resolution": resolution}, feature, geometry_geojson
        )
        if _cached is not None:
            return {**_cached, "_cache_hit": True, "feature_id": _feature_id}
        watershed_geojson = _geom or _resolve_session_geometry(session_id, geometry_geojson)
    """
    from aihydro_core.primitives.hashing import param_hash as _param_hash

    key = _param_hash(params)

    if geometry_geojson:
        # Explicit raw-geom override → no stable feature_id; skip cache
        return "__override__", key, None, None

    if isinstance(feature_ref, str) and not feature_ref.strip():
        feature_ref = None
    if feature_ref is not None:
        _feat, _err = _resolve_registered_feature(session, feature_ref)
        if _err:
            raise FeatureNotResolvedError(_err)
    else:
        _feat = _active_registered_feature(session)

    if _feat is None:
        feature_id, geom = "__legacy__", None   # caller falls back to _resolve_session_geometry
    else:
        feature_id, geom = _feat.feature_id, _feat.geojson

    cached = session.get_result(product, feature_id, key)
    return feature_id, key, cached, geom


def _feature_cache_store(session, product: str, feature_id: str, key: str,
                          result: dict, citations: list[str] | None = None) -> None:
    """Store a result in the three-level slot and commit."""
    result.setdefault("meta", {})["feature_id"] = feature_id
    result.setdefault("meta", {})["computed_at"] = result["meta"].get("computed_at") or _now_iso()
    session.put_result(product, feature_id, key, result)
    if citations:
        session.add_citations(citations)
    session.commit()


def _resolve_registered_feature(session, ref) -> tuple:
    """Strictly resolve an explicitly named feature: registered ids and names only.

    Returns ``(feature, None)`` or ``(None, error_dict)``. Unlike
    ``FeatureRegistry.resolve`` this never registers anything on the fly and never
    falls back to the session's own watershed: a feature id that is not in the
    registry is an error, because answering it with the session's basin would put one
    basin's numbers under another basin's name.
    """
    if isinstance(ref, str) and ref.strip():
        feat = session.get_feature(ref)
        if feat is None:
            feat = next((f for f in session.list_features() if f.name and f.name == ref), None)
        if feat is not None:
            return feat, None
    available = [f.feature_id for f in session.list_features()]
    return None, {
        "error": True,
        "code": "FEATURE_NOT_RESOLVED",
        "message": (
            f"Feature {ref!r} is not registered in session '{session.session_id}'; refusing to "
            "substitute the session's own watershed for it."
            + (f" Registered features: {available}." if available else " No features are registered.")
        ),
        "recovery": (
            "Register the basin first: register_feature(geojson=<basin polygon>, name=<id>, "
            "gauge_id=<USGS gauge id>), then pass that id as feature=."
        ),
        "available_features": available,
    }


def _active_registered_feature(session):
    """The registry's active feature (the one ``resolve(None)`` returns), or ``None``."""
    from aihydro_core.features.registry import FeatureRegistry
    from aihydro_core.primitives.errors import FeatureNotFoundError
    try:
        return FeatureRegistry(session).resolve(None)
    except FeatureNotFoundError:
        return None


def _feature_geodesic_area_km2(feat) -> float | None:
    """Area of a feature from its own geometry (WGS84 geodesic), in km2."""
    try:
        from pyproj import Geod
        from shapely.geometry import shape
        area_m2, _ = Geod(ellps="WGS84").geometry_area_perimeter(shape(feat.geometry_dict()))
        return abs(float(area_m2)) / 1e6
    except Exception:
        return None


def _feature_scope(feat) -> tuple[str | None, float | None]:
    """``(gauge_id, area_km2)`` of a registered feature. Never read from the session:
    the session describes one basin, a feature describes its own."""
    gauge = (getattr(feat, "metadata", None) or {}).get("gauge_id")
    area = feat.area_km2 if feat.area_km2 else _feature_geodesic_area_km2(feat)
    return (str(gauge).strip() if gauge else None), area


def _feature_geom_key(feat) -> str:
    """Short content hash of a feature's geometry, folded into cache keys (the shared digest)."""
    from ai_hydro.session.basin_identity import geometry_digest
    return (geometry_digest(feat.geometry_dict()) or "")[:12]


async def _batch_feature_run(
    tool_fn,
    feature_list: list,
    session_id: str,
    ctx=None,
    **params,
) -> dict:
    """
    C3 batch fan-out for async MCP tools that cannot use @feature_tool.

    Calls ``tool_fn`` once per feature in ``feature_list`` and joins the
    results into a feature-keyed dict. Features are dispatched concurrently
    via ``asyncio.gather`` so independent DEM/NLCD downloads can overlap.

    Parameters
    ----------
    tool_fn : async callable
        The MCP tool coroutine (compute_twi, create_cn_grid, …).
    feature_list : list
        List of feature ids / names / GeoJSON dicts.
    session_id : str
        Active session id forwarded to each individual call.
    ctx : Context | None
        MCP context (passed through; progress is per-child).
    **params
        Shared keyword params forwarded to every child call.

    Returns
    -------
    dict with keys:
        batch        : True
        product      : str  (inferred from first successful result)
        n_features   : int
        n_success    : int
        n_error      : int
        results      : {feature_id: result_dict, …}
        errors       : {feature_id: error_message, …}   (absent if none)
    """
    import asyncio

    async def _run_one(ref) -> tuple[str, dict]:
        try:
            result = await tool_fn(
                session_id=session_id,
                feature=ref if not isinstance(ref, dict) else None,
                geometry_geojson=(
                    ref if isinstance(ref, str) and ref.startswith("{") else
                    json.dumps(ref) if isinstance(ref, dict) else None
                ),
                ctx=ctx,
                **params,
            )
            fid = result.get("feature_id") or str(ref)
            return fid, result
        except Exception as exc:
            return str(ref), {"error": True, "message": str(exc)}

    # Run sequentially — HydroSession is not concurrency-safe for writes.
    # Each tool call loads the latest committed state, computes, commits,
    # so the next iteration always sees all previously stored results.
    # True concurrent fan-out (C3+) requires a session lock or separate
    # per-feature sessions; defer until a trigger demands it.
    pairs = []
    for ref in feature_list:
        pair = await _run_one(ref)
        pairs.append(pair)

    results: dict = {}
    errors: dict = {}
    for fid, res in pairs:
        if res.get("error"):
            errors[fid] = res.get("message", "unknown error")
        else:
            results[fid] = res

    first_product = next(
        (r.get("meta", {}).get("tool", "").split(".")[-1] for r in results.values()),
        "unknown",
    )
    return {
        "batch": True,
        "product": first_product,
        "n_features": len(feature_list),
        "n_success": len(results),
        "n_error": len(errors),
        "results": results,
        **({"errors": errors} if errors else {}),
    }


def _bounds_to_wgs84(bounds: list, crs_str: str) -> list:
    """
    Convert [west, south, east, north] bounds to EPSG:4326 if needed.
    Falls back to returning bounds unchanged if pyproj is unavailable or
    CRS is already geographic.
    """
    try:
        from pyproj import CRS, Transformer
        src_crs = CRS.from_user_input(crs_str or "EPSG:4326")
        if src_crs.is_geographic:
            return bounds  # already lat/lon
        wgs84 = CRS.from_epsg(4326)
        transformer = Transformer.from_crs(src_crs, wgs84, always_xy=True)
        west, south = transformer.transform(bounds[0], bounds[1])
        east, north = transformer.transform(bounds[2], bounds[3])
        return [west, south, east, north]
    except Exception:
        return bounds  # best-effort fallback


def _resolve_usgs_gauge(session_id: str, gauge_id: str | None, session) -> str:
    """
    Resolve the 8-digit USGS station number for a session.

    Resolution order:
    1. ``gauge_id`` parameter (explicit)
    2. ``session.site_id`` (set by a previous USGS tool call)
    3. ``session_id`` itself, if it passes USGS format validation (backward compat)

    Raises ValueError with a clear recovery message if none of the above work.
    """
    if gauge_id:
        return _validate_usgs_gauge_id(gauge_id)
    if session.site_id:
        try:
            return _validate_usgs_gauge_id(session.site_id)
        except ValueError:
            pass
    # Backward compat: if the caller used the gauge ID as session_id
    try:
        return _validate_usgs_gauge_id(session_id)
    except ValueError:
        pass
    raise ValueError(
        f"No USGS gauge_id found for session '{session_id}'. "
        "Pass gauge_id='01031500' (8-digit USGS station number) explicitly. "
        "Find gauge IDs at https://waterdata.usgs.gov/"
    )


# ============================================================================
# Tool: Watershed Delineation
# ============================================================================

@mcp.tool()
def delineate_watershed(
    gauge_id: str | None = None,
    session_id: str | None = None,
    workspace_dir: str | None = None,
) -> dict:
    """
    Delineate USGS gauge watershed via NLDI + NWIS metadata.

    Parameters
    ----------
    gauge_id : str, optional
        8-digit USGS station number (e.g. '01031500'). Auto-resolved from
        session.site_id if omitted. If provided and session_id is None, the
        gauge ID is used as the session ID (backward-compat shorthand).
    session_id : str | None (optional from Wave 3)
        Research session identifier. Any string (slug, UUID, basin name).
        If None: auto-created from gauge_id when gauge_id is provided, or
        resolved from the active chat binding.
    workspace_dir : str, optional
        Absolute workspace path. Pass once — remembered for future calls.

    Stores the watershed polygon in session and sets session.site_id so
    downstream tools auto-resolve it. Returns area_km2, gauge_name/lat/lon,
    huc_02. Geometry stays in session (not returned inline).
    """
    try:
        # Auto-create session from gauge_id if not supplied (Wave 3 Axis 2)
        auto_hint = gauge_id or None
        session_id = _resolve_session(
            session_id, None, auto_create_hint=auto_hint, allow_auto_create=True
        )
        session = _ensure_session(session_id, workspace_dir)
        resolved_gauge_id = _resolve_usgs_gauge(session_id, gauge_id, session)

        # Cache hit — skip the expensive USGS API call
        if session.watershed is not None:
            _norm = lambda g: (lambda v: v.zfill(8) if v.isdigit() else v)(  # noqa: E731
                str(g or "").strip().upper().removeprefix("USGS-"))
            _cached_gauge = _norm((session.watershed.get("data") or {}).get("gauge_id"))
            if _cached_gauge and _cached_gauge != _norm(resolved_gauge_id):
                # Never serve (or seal a reuse record for) another basin's watershed as this answer.
                return {
                    "error": True,
                    "code": "CACHED_WATERSHED_GAUGE_MISMATCH",
                    "message": (f"Session '{session_id}' holds the watershed of gauge {_cached_gauge}, "
                                f"not the requested {resolved_gauge_id}. It was not returned."),
                    "recovery": (f"Call clear_session('{session_id}', ['watershed']) and then "
                                 "delineate_watershed again, or use a separate session for the other gauge."),
                    "next_tools": ["clear_session", "delineate_watershed"],
                    "cached_gauge_id": _cached_gauge,
                    "requested_gauge_id": _norm(resolved_gauge_id),
                }
            ws_data = session.watershed["data"]
            compact = {k: v for k, v in ws_data.items() if k != "geometry_geojson"}
            files_saved: list[str] = []
            # Ensure workspace copy exists; try path-ref first, then legacy inline geojson
            geojson_path_on_disk = ws_data.get("geometry_geojson_path")
            geojson = None
            if geojson_path_on_disk and Path(geojson_path_on_disk).exists():
                with open(geojson_path_on_disk) as _f:
                    geojson = json.load(_f)
            else:
                geojson = ws_data.get("geometry_geojson")
            if geojson and session.workspace_dir:
                ws_geojson = (
                    Path(session.workspace_dir) / f"watershed_{resolved_gauge_id}.geojson"
                )
                if not ws_geojson.exists():
                    saved = _workspace_write(
                        session_id, f"watershed_{resolved_gauge_id}.geojson", geojson
                    )
                    if saved:
                        files_saved.append(saved)
            _resp = {
                "data": compact,
                "meta": session.watershed.get("meta", {}),
                "_cached": True,
                "_workspace_dir": session.workspace_dir,
                "_files_saved": files_saved or None,
                "_note": (
                    "Watershed already in session — GeoJSON on disk, "
                    "downstream tools ready. Call clear_session to recompute."
                ),
            }
            if not compact.get("basin_ref"):
                # A slot from before basin identity existed: it can never bind a claim to a
                # basin, and calling this tool again returns the same slot. Say how to leave
                # the loop (identity is never back-filled from a label).
                _resp["basin_ref_missing"] = True
                _resp["_note"] += (
                    " This cached watershed predates basin identity and carries no basin_ref, so claims "
                    "cannot be bound to it (BASIN_REF_REQUIRED). Call "
                    f"clear_session('{session_id}', ['watershed']) and then delineate_watershed "
                    "again to mint one; repeating this call returns the same slot.")
            return _resp

        from ai_hydro.analysis.watershed import delineate_watershed as _fn
        result = _fn(gauge_id=resolved_gauge_id)
        d = _result_to_dict(result)
        geojson = d["data"]["geometry_geojson"]
        files_saved = []

        # Always save geometry to ~/.aihydro/sessions/<session_id>.geojson so the
        # path is stable and independent of workspace_dir. This keeps the session
        # JSON lean (stores a path, not 200-800 KB of coordinates).
        from ai_hydro.session.store import _SESSIONS_DIR
        sessions_geojson = _SESSIONS_DIR / f"{session_id}.geojson"
        _SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
        with open(sessions_geojson, "w") as _f:
            json.dump(geojson, _f)
        files_saved.append(str(sessions_geojson))

        # Replace full geojson with path reference in session slot
        d_lean = dict(d)
        d_lean["data"] = {
            **{k: v for k, v in d["data"].items() if k != "geometry_geojson"},
            "geometry_geojson_path": str(sessions_geojson),
        }
        _session_store(session_id, "watershed", d_lean, tool_name="delineate_watershed")

        # Persist gauge metadata in session so downstream tools don't need gauge_id
        from ai_hydro.session import HydroSession
        _sess_upd = HydroSession.load(session_id)
        if not _sess_upd.site_id:
            _sess_upd.site_id = resolved_gauge_id
            _sess_upd.site_type = "usgs_gauge"
            _sess_upd.save()

        # Also write to workspace for user-visible copy
        ws = session.workspace_dir or workspace_dir
        if ws:
            saved = _workspace_write(
                session_id, f"watershed_{resolved_gauge_id}.geojson", geojson
            )
            if saved:
                files_saved.append(saved)
            # Watershed boundary map PNG
            from ai_hydro.analysis.plots import plot_watershed_map
            png = plot_watershed_map(
                geojson=geojson,
                gauge_lat=d["data"].get("gauge_lat", 0.0),
                gauge_lon=d["data"].get("gauge_lon", 0.0),
                gauge_name=d["data"].get("gauge_name", ""),
                output_dir=ws,
                gauge_id=resolved_gauge_id,
            )
            if png:
                files_saved.append(png)

        # Push watershed boundary to map panel (non-fatal if VS Code not open)
        from ai_hydro.mcp.map_events import push_layer, push_gauge_point
        geojson_for_map = geojson if geojson else {}
        push_layer(
            layer_id=f"watershed_{resolved_gauge_id}",
            name=f"Watershed: {d['data'].get('gauge_name', resolved_gauge_id)}",
            geojson=geojson_for_map,
            layer_type="polygon",
            style_preset="watershed",
            auto_zoom=True,
            open_map=True,
            metadata={
                "gauge_id": resolved_gauge_id,
                "area_km2": str(round(d["data"].get("area_km2", 0), 1)),
                "source": "USGS NLDI",
            },
        )
        lat = d["data"].get("gauge_lat")
        lon = d["data"].get("gauge_lon")
        if lat is not None and lon is not None:
            push_gauge_point(
                layer_id=f"gauge_{resolved_gauge_id}",
                name=f"Gauge: {d['data'].get('gauge_name', resolved_gauge_id)}",
                lat=lat,
                lon=lon,
                metadata={"gauge_id": resolved_gauge_id, "source": "USGS NWIS"},
            )

        # Strip geometry from agent response — it's large and already on disk
        compact = {k: v for k, v in d["data"].items() if k != "geometry_geojson"}
        resp: dict = {
            "data": compact,
            "meta": d.get("meta", {}),
            "_files_saved": files_saved,
            # Wave 3 Axis 2 — session identity surface so the agent and
            # extension can bind this chat to the freshly-created study.
            "_session_id": session_id,
            "_auto_created": True,
            "_note": (
                f"geometry_geojson saved to file (not in session JSON). "
                f"gauge_id '{resolved_gauge_id}' stored in session.site_id. "
                f"Session '{session_id}' created and bound to this chat. "
                "Downstream tools (signatures, geomorphic, twi, forcing) "
                "load it automatically — no need to pass gauge_id or session_id again. "
                "Watershed boundary and gauge point pushed to AI-Hydro map."
            ),
        }
        reminder = _sync_reminder(session_id)
        if reminder:
            resp["_sync_required"] = reminder
        return resp
    except Exception as e:
        log.error("delineate_watershed failed: %s", e)
        return _tool_error_to_dict(e)


def _watershed_slug(name: str | None, lat: float, lon: float) -> str:
    if name:
        slug = "".join(c if c.isalnum() or c in "-_" else "_" for c in name.strip())
        slug = slug.strip("_")[:48] or "basin"
        return slug
    # Signed: southern/western points carry an "m" (minus) so (47.2, -68.6), (-47.2, 68.6) and
    # (47.2, 68.6) are three names. A point with both coordinates >= 0 keeps its earlier name.
    def _c(v: float) -> str:
        return ("m" if v < 0 else "") + f"{abs(v):.3f}"
    return f"basin_{_c(lat)}_{_c(lon)}".replace(".", "p")


def _store_point_watershed(
    session_id: str,
    d: dict,
    geojson: dict,
    slug: str,
    workspace_dir: str | None,
) -> list[str]:
    """Persist point-delineated watershed to session + workspace (mirrors gauge flow)."""
    files_saved: list[str] = []
    from ai_hydro.session.store import _SESSIONS_DIR

    sessions_geojson = _SESSIONS_DIR / f"{session_id}_{slug}.geojson"
    _SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
    with open(sessions_geojson, "w") as _f:
        json.dump(geojson, _f)
    files_saved.append(str(sessions_geojson))

    d_lean = dict(d)
    d_lean["data"] = {
        **{k: v for k, v in d["data"].items() if k != "geometry_geojson"},
        "geometry_geojson_path": str(sessions_geojson),
    }
    _session_store(session_id, "watershed", d_lean, tool_name="delineate_watershed_from_point")

    if workspace_dir:
        saved = _workspace_write(session_id, f"watershed_{slug}.geojson", geojson)
        if saved:
            files_saved.append(saved)
    return files_saved


@mcp.tool()
def merit_ensure_basin(
    lat: float,
    lon: float,
    download: bool = True,
) -> dict:
    """
    Ensure verified MERIT-Basins vectors exist for the Pfaf basin at (lat, lon) WGS84.
    With download=True, stages the SHA-256-pinned basins##.db and rivers##.db. Returns readiness flags.
    """
    try:
        from ai_hydro.data.merit_manager import MeritDataManager

        mgr = MeritDataManager()
        status = mgr.ensure_basin(lat, lon, download=download)
        return {
            "data": {
                "pfaf_code": status.pfaf_code,
                "level2_ready": status.level2_ready,
                "rivers_ready": status.rivers_ready,
                "catchments_ready": status.catchments_ready,
                "flowdir_ready": status.flowdir_ready,
                "delineator_ready": mgr.delineator_ready(status.pfaf_code),
                "merit_root": str(mgr.root),
            },
            "message": status.message,
            "downloaded": status.downloaded,
            "_note": (
                "delineator_ready is true only when the SHA-256-verified basins##.db and rivers##.db for the "
                "region are staged under $AIHYDRO_HOME/merit; a file that fails its pin is never used. "
                "Call with download=true to stage them (MERIT-Basins is non-commercial; cite Lin et al. 2019)."
            ),
        }
    except Exception as e:
        log.error("merit_ensure_basin failed: %s", e)
        return _tool_error_to_dict(e)


@mcp.tool()
def merit_ensure_routing_region(
    lat: float | None = None,
    lon: float | None = None,
    pfaf_region: str | None = None,
    acquisition_policy: str = "check_only",
) -> dict:
    """
    Check or stage flowdir-first regional MERIT routing assets.

    Default behavior is check-only and requires only the regional flowdir raster.
    Published accumulation is optional and never required for normal local routing.
    """
    try:
        from ai_hydro.analysis.delineation.merit_flowdir_pipeline import (
            MERIT_CITATION,
            MERIT_LICENSE,
            merit_ensure_routing_region as ensure_region,
        )

        data = ensure_region(
            lat,
            lon,
            pfaf_region=pfaf_region,
            required_assets=("flowdir",),
            acquisition_policy=acquisition_policy,
        )
        return {
            "data": data,
            "message": data.get("message", ""),
            "_note": (
                "Flowdir-first staging checks/downloads only MERIT flow direction by default. "
                "Large downloads are not triggered when acquisition_policy='check_only'."
            ),
            "license": MERIT_LICENSE,
            "citation": MERIT_CITATION,
        }
    except Exception as e:
        log.error("merit_ensure_routing_region failed: %s", e)
        return _tool_error_to_dict(e)


@mcp.tool()
def merit_ensure_basins_region(
    pfaf_region: str,
    acquisition_policy: str = "check_only",
) -> dict:
    """
    Check or stage regional MERIT-Basins vector/topology assets for hybrid routing.

    This is separate from flowdir-first routing. It is used only for large-basin
    overflow/hybrid workflows and never downloads accumulation rasters.
    """
    try:
        from ai_hydro.analysis.delineation.merit_flowdir_pipeline import (
            MERIT_CITATION,
            MERIT_LICENSE,
            merit_ensure_basins_region as ensure_region,
        )

        data = ensure_region(
            pfaf_region,
            acquisition_policy=acquisition_policy,
        )
        return {
            "data": data,
            "message": data.get("message", ""),
            "_note": (
                "MERIT-Basins staging is only for hybrid overflow routing. "
                "Normal online local MERIT routing still stages flowdir only."
            ),
            "license": MERIT_LICENSE,
            "citation": MERIT_CITATION,
        }
    except Exception as e:
        log.error("merit_ensure_basins_region failed: %s", e)
        return _tool_error_to_dict(e)


@mcp.tool()
def delineation_doctor(project_id: str | None = None) -> dict:
    """
    Check runtime readiness for global MERIT Hydro watershed delineation.

    Reports GEE auth/project status, pyflwdir availability, and local MERIT
    raster readiness without running a delineation.
    """
    try:
        deps = {
            "pyflwdir": importlib.util.find_spec("pyflwdir") is not None,
            "earthengine_api": importlib.util.find_spec("ee") is not None,
            "rasterio": importlib.util.find_spec("rasterio") is not None,
            "geopandas": importlib.util.find_spec("geopandas") is not None,
        }
        try:
            from ai_hydro.gee.auth import status as gee_status

            gee = gee_status(project_id=project_id)
        except Exception as exc:
            gee = {
                "ok": False,
                "type": "gee_status",
                "message": f"GEE status check failed: {exc}",
            }

        local_merit = {
            "available": False,
            "merit_root": None,
            "message": (
                "No point supplied; call merit_ensure_routing_region(lat, lon) "
                "for flowdir-first regional cache readiness."
            ),
        }
        recovery: list[str] = []
        if not deps["pyflwdir"]:
            recovery.append("Install pyflwdir with `pip install aihydro-tools[delineation]`.")
        if not deps["earthengine_api"]:
            recovery.append("Install Earth Engine support with `pip install aihydro-tools[gee]`.")
        if not gee.get("ok"):
            recovery.append(
                "Initialize Google Earth Engine with `aihydro-gee status` / project selection before method='merit_gee'."
            )
        if not recovery:
            recovery.append("Global GEE-first MERIT Hydro delineation dependencies are ready.")

        return {
            "data": {
                "default_global_method": "merit_gee_pyflwdir",
                "default_regional_asset": "MERIT flow direction only",
                "dependencies": deps,
                "gee": gee,
                "local_merit": local_merit,
                "license": (
                    "MERIT Hydro is used as a research default. Carry citation and "
                    "non-commercial/derived-data license notes in outputs."
                ),
            },
            "recovery": recovery,
        }
    except Exception as e:
        log.error("delineation_doctor failed: %s", e)
        return _tool_error_to_dict(e)


@mcp.tool()
def merit_ensure_region(
    preset: str,
    lat: float | None = None,
    lon: float | None = None,
    download: bool = True,
) -> dict:
    """
    Ensure MERIT river vectors for all Pfaf basins in a named region preset.

    Presets: ``conus``, ``south_asia``. Requires level-2 index (install via
    ``merit_ensure_basin`` first if missing).
    """
    try:
        from ai_hydro.hydro_map_cli import cmd_merit_ensure_region
        import argparse

        args = argparse.Namespace(
            preset=preset,
            lat=lat,
            lon=lon,
            no_download=not download,
        )
        return cmd_merit_ensure_region(args)
    except Exception as e:
        log.error("merit_ensure_region failed: %s", e)
        return _tool_error_to_dict(e)


@mcp.tool()
def merit_add_map_layers(
    lat: float,
    lon: float,
    min_lon: float | None = None,
    min_lat: float | None = None,
    max_lon: float | None = None,
    max_lat: float | None = None,
    include_catchments: bool = False,
    push_to_map: bool = True,
) -> dict:
    """
    Build MERIT vector layers for the map viewport and optionally push to the map panel.

    Clips local shapefiles to the view bounds. Install vectors first with
    ``merit_ensure_basin`` or ``merit_ensure_region``.
    """
    try:
        from ai_hydro.data.merit_map_layers import merit_map_layers_for_view
        from ai_hydro.mcp.map_events import push_layer

        layers = merit_map_layers_for_view(
            lat=lat,
            lon=lon,
            min_lon=min_lon,
            min_lat=min_lat,
            max_lon=max_lon,
            max_lat=max_lat,
            include_catchments=include_catchments,
        )
        pushed: list[str] = []
        if push_to_map:
            for spec in layers:
                gj = spec["geojson"]
                geojson_str = json.dumps(gj) if isinstance(gj, dict) else str(gj)
                push_layer(
                    layer_id=spec["id"],
                    name=spec["name"],
                    geojson=geojson_str,
                    layer_type=spec.get("layer_type", "line"),
                    style_preset=spec.get("style_preset", "flowlines"),
                    auto_zoom=len(pushed) == 0,
                    open_map=len(pushed) == 0,
                    metadata=spec.get("metadata"),
                )
                pushed.append(spec["id"])

        return {
            "ok": len(layers) > 0,
            "data": {"layer_ids": [s["id"] for s in layers], "pushed": pushed},
            "message": f"Added {len(pushed)} MERIT layer(s) to map"
            if pushed
            else (f"{len(layers)} layer(s) built (not pushed)" if layers else "No layers — install MERIT vectors first"),
        }
    except Exception as e:
        log.error("merit_add_map_layers failed: %s", e)
        return _tool_error_to_dict(e)


def _round_area(area_km2: float) -> float:
    """One decimal for river basins, three for culvert-scale catchments."""
    a = float(area_km2 or 0)
    return round(a, 1) if a >= 10 else round(a, 3)


@mcp.tool()
def delineate_watershed_from_point(
    lat: float,
    lon: float,
    session_id: str | None = None,
    workspace_dir: str | None = None,
    expected_area_km2: float | None = None,
    method: str = "auto",
    name: str | None = None,
    allow_downstream_expansion: bool = False,
    gauge_id: str | None = None,
    verify_area: bool = True,
) -> dict:
    """
    Delineate a watershed from a pour point (lat/lon, EPSG:4326): NLDI in CONUS, MERIT Hydro globally.

    method: auto | nldi | merit_gee | local_merit | merit_basins (alias merit_hybrid) |
        dem_raw_fallback | small_catchment (alias 3dep)
    small_catchment: CONUS catchments under ~5 km2 (culverts): 3DEP 10 m DEM, embankment notch, snap
        within 40 m; flags LIKELY_DITCH_SNAP under 0.05 km2.
    expected_area_km2: enables validation + adaptive snapping; under 5 km2 in CONUS auto uses small_catchment.
    gauge_id: USGS station number of the point. Its area is checked against the polygon (one request to
        api.waterdata.usgs.gov); expected_area_km2 wins. A failed lookup is area_unverified, not an error.
        verify_area=False skips it. Every tier is checked (watershed >= 0.4.7); the _note says
        AREA CHECK NOT PERFORMED if a tier returned no area_check.
    session_id: optional, auto-generated from coordinates/name if not supplied.
    Returns area_km2, method_used, quality_flags, area_check (verified_by_area | area_mismatch |
        area_unverified), reliability_state (verified = area-consistent | ambiguous | unverified),
        ambiguous_outlet. area_mismatch warns: the basin is NOT verified.
    NLDI_OUTLET_AMBIGUOUS: without expected_area_km2 the point may sit on a tributary (<80 km2) or a
        larger stem; outlet_ambiguity lists candidates. Pass expected_area_km2 or allow_downstream_expansion.
    """
    try:
        slug = _watershed_slug(name, lat, lon)
        # Auto-create session from watershed slug when not supplied (Wave 3 Axis 2)
        session_id = _resolve_session(
            session_id, None, auto_create_hint=slug, allow_auto_create=True
        )
        session = _ensure_session(session_id, workspace_dir)
        method_norm = method.strip().lower()
        if method_norm == "fast":
            method_norm = "dem_raw_fallback"
        if method_norm == "3dep":
            method_norm = "small_catchment"
        if method_norm == "merit_hybrid":
            method_norm = "merit_basins"
        allowed_methods = (
            "auto",
            "nldi",
            "merit_gee",
            "local_merit",
            "merit_basins",
            "dem_raw_fallback",
            "small_catchment",
        )
        if method_norm not in allowed_methods:
            raise ValueError(
                "method must be auto, nldi, merit_gee, local_merit, merit_basins, "
                "dem_raw_fallback, or small_catchment"
            )

        gid = _validate_usgs_gauge_id(gauge_id) if gauge_id is not None and str(gauge_id).strip() else None
        # An explicit expected_area_km2 takes precedence inside the watershed package (no request is made then).
        area_kwargs: dict = {"gauge_id": gid, "lookup_reported_area": bool(verify_area)} if gid else {}
        lookup_requested = bool(gid and verify_area)

        from ai_hydro.analysis.delineation import delineate_from_point

        result = delineate_from_point(
            lat,
            lon,
            expected_area_km2=expected_area_km2,
            method=method_norm,  # type: ignore[arg-type]
            verbose=False,
            name=name,
            # Only the non-default is passed: the router's own default stays the single source of "off".
            **({"allow_downstream_expansion": True} if allow_downstream_expansion else {}),
            **area_kwargs,
        )
        d = _result_to_dict(result)
        geojson = d["data"]["geometry_geojson"]
        files_saved = _store_point_watershed(
            session_id, d, geojson, slug, session.workspace_dir or workspace_dir
        )

        from ai_hydro.session import HydroSession

        _sess = HydroSession.load(session_id)
        _sess.site_type = "pour_point"
        if name:
            _sess.site_name = name
        _sess.save()

        layer_label = name or f"Watershed ({slug})"
        from ai_hydro.mcp import watershed_reliability as _wr
        from ai_hydro.mcp.map_events import push_layer, push_gauge_point

        push_layer(
            layer_id=f"watershed_{slug}",
            name=layer_label,
            geojson=geojson,
            layer_type="polygon",
            style_preset="watershed",
            auto_zoom=True,
            open_map=True,
            metadata={
                "area_km2": str(_round_area(d["data"].get("area_km2", 0))),
                "method_used": d["data"].get("method_used", method_norm),
                "source": "delineation",
                "pfaf_code": d["data"].get("pfaf_code") or "",
                "routing_dataset": d["data"].get("routing_dataset") or "",
                "quality_flags": ",".join(d["data"].get("quality_flags") or []),
                **_wr.layer_metadata(d["data"]),
            },
        )
        push_gauge_point(
            layer_id=f"outlet_{slug}",
            name=f"Outlet: {layer_label}",
            lat=lat,
            lon=lon,
            metadata={"source": "pour_point"},
        )

        compact = {k: v for k, v in d["data"].items() if k != "geometry_geojson"}

        # Build a human-readable method note that explains any auto-staging
        fallback_hist = compact.get("fallback_history", [])
        _stage_event = next(
            (h for h in fallback_hist if h.get("method") == "merit_auto_stage"), None
        )
        _method_note = ""
        if _stage_event and _stage_event.get("outcome") == "succeeded_after_auto_stage":
            _method_note = (
                "⬇ MERIT-Hydro flowdir was not cached locally — it was automatically "
                "downloaded and staged. Future delineations in this region will be instant. "
            )
        elif _stage_event and _stage_event.get("outcome") == "confirm_required":
            _method_note = (
                f"MERIT regional download requires confirmation — the region is "
                f"~{_stage_event.get('size_gb', '?')} GB. "
                "Call merit_ensure_routing_region(pfaf_region='...', "
                "acquisition_policy='download') to proceed, then re-delineate. "
            )

        _ambig = compact.get("outlet_ambiguity")
        if _ambig:
            _method_note += (
                "NLDI_OUTLET_AMBIGUOUS: the point may sit on a tributary reach or a larger stem; the nearest "
                "reach's basin was returned (outlet_ambiguity lists the candidates). Pass expected_area_km2 "
                "to choose, or allow_downstream_expansion=true to accept the larger stem. "
            )

        _method_note += _wr.reliability_note(compact)
        _method_note += _wr.area_check_note(compact, lookup_requested=lookup_requested)

        resp: dict = {
            "data": compact,
            "meta": d.get("meta", {}),
            "_files_saved": files_saved,
            # Wave 3 Axis 2 — surface session identity so downstream tools
            # auto-resolve without the user ever typing a session name.
            "_session_id": session_id,
            "_auto_created": True,
            "_watershed_slug": slug,
            "_note": (
                f"{_method_note}"
                f"Watershed stored in session '{session_id}' (slug: {slug}). "
                f"Session auto-created and bound to this chat — subsequent tools "
                "(compute_twi, extract_geomorphic_parameters, fetch_forcing_data, etc.) "
                "will resolve this session automatically. "
                "Map layer pushed."
            ),
        }
        _flag = _wr.area_mismatch_flag(compact)
        if _flag:
            _wr.attach_warning(resp, _flag)
        _lookup = _wr.area_lookup_provenance(compact, gauge_id=gid, requested=lookup_requested)
        if _lookup:
            if not isinstance(resp.get("meta"), dict):
                resp["meta"] = {}
            resp["meta"]["area_lookup"] = _lookup
        reminder = _sync_reminder(session_id)
        if reminder:
            resp["_sync_required"] = reminder
        return resp
    except Exception as e:
        log.error("delineate_watershed_from_point failed: %s", e)
        return _tool_error_to_dict(e)


# ============================================================================
# Tool: Fetch Streamflow Data
# ============================================================================

@mcp.tool()
def fetch_streamflow_data(
    session_id: str | None = None,
    gauge_id: str | None = None,
    start_date: str = "",
    end_date: str = "",
    interval: str = "daily",
) -> dict:
    """
    [DEPRECATED — prefer data_fetch] Fetch USGS streamflow time series (NWIS).

    Superseded by the unified data_fetch (aihydro-data). This shim still works
    and is scheduled for removal in the next minor release. New code should call
    data_fetch(variable='streamflow', ...).

    Parameters
    ----------
    session_id : str | None (optional from Wave 3)
        Research session identifier. Auto-resolved from chat context when omitted.
    gauge_id : str, optional
        8-digit USGS station. Auto-resolved from session.site_id if omitted.
    start_date : str (required)
        Period start, YYYY-MM-DD (e.g. '2000-01-01').
    end_date : str (required)
        Period end, YYYY-MM-DD.
    interval : str
        'daily' (default) | 'hourly'.

    Returns q_cms array + summary stats; full daily series saved to disk
    and referenced via the `_data_file` pointer in the response. data_nature is the data
    layer's label for the product ('' when the installed aihydro-data does not record one).
    """
    try:
        session_id = _resolve_session(session_id, None)
        from ai_hydro.session import HydroSession as _HS
        session = _HS.load(session_id)
        resolved_gauge_id = _resolve_usgs_gauge(session_id, gauge_id, session)

        # Cache-hit check — same gauge + date range + interval already computed
        if session.streamflow is not None:
            cached_params = session.streamflow.get("meta", {}).get("params", {})
            _bare = lambda g: str(g or "").upper().removeprefix("USGS-")      # noqa: E731
            _cached_backend = ((session.streamflow.get("meta", {}).get("upstream") or {}).get("backend")
                               or "usgs_waterdata")
            _want_backend = ("legacy_waterservices"
                             if os.environ.get("AIHYDRO_USGS_BACKEND", "").strip().lower() == "legacy_waterservices"
                             else "usgs_waterdata")
            # The slot is reused only for the same gauge, period, interval AND backend: a slot
            # fetched for another gauge (or by the other backend) is not this request's answer.
            if (_bare(cached_params.get("gauge_id")) == _bare(resolved_gauge_id)
                    and _cached_backend == _want_backend
                    and cached_params.get("start_date") == start_date
                    and cached_params.get("end_date") == end_date
                    and cached_params.get("interval", "daily") == interval):
                compact = _strip_forcing_arrays(session.streamflow.get("data", {}))
                from ai_hydro.mcp.streamflow_slot import response_meta as _rmeta
                return {
                    "data": compact,
                    "meta": _rmeta(session.streamflow.get("meta", {})),
                    "_cached": True,
                    "_note": "Streamflow already cached. Full time series on disk.",
                }

        # ── USGS Water Data API via the aihydro-data adapter (Wave U) ────────
        # One fetcher, no fallback: an identity or integrity refusal (GAUGE_NOT_FOUND,
        # USGS_NO_DATA, ...) is raised and returned as the refusal. It is never
        # answered by another source (D2).
        from ai_hydro.data.streamflow import fetch_streamflow_data as _fn
        result = _fn(
            gauge_id=resolved_gauge_id,
            start_date=start_date,
            end_date=end_date,
            interval=interval,
        )
        d = _result_to_dict(result)

        # Persist gauge metadata if not already set
        if not session.site_id:
            session.site_id = resolved_gauge_id
            session.site_type = "usgs_gauge"
            session.save()

        from ai_hydro.mcp.streamflow_slot import persist_streamflow_slot, response_meta
        saved = persist_streamflow_slot(
            session_id, d, resolved_gauge_id, tool_name="fetch_streamflow_data")
        files_saved: list[str] = [saved] if saved else []

        # Strip raw arrays from response — saved to disk, not needed in context
        data = d["data"]
        q_vals = data.get("q_cms", [])
        compact = {k: v for k, v in data.items()
                   if k not in ("dates", "q_cms") and not k.startswith("_")}
        if q_vals:
            valid = [v for v in q_vals if v is not None and isinstance(v, (int, float))]
            if valid:
                compact["q_mean_cms"] = round(sum(valid) / len(valid), 4)
                compact["q_max_cms"] = round(max(valid), 4)
                compact["q_min_cms"] = round(min(valid), 4)
                compact["n_missing"] = len(q_vals) - len(valid)
        if saved:
            compact["_data_file"] = saved

        # Hydrograph PNG
        ws = session.workspace_dir
        if ws and data.get("dates") and q_vals:
            from ai_hydro.analysis.plots import plot_hydrograph
            png = plot_hydrograph(
                dates=data["dates"],
                q_cms=q_vals,
                gauge_name=data.get("gauge_name", ""),
                gauge_id=resolved_gauge_id,
                output_dir=ws,
            )
            if png:
                files_saved.append(png)

        resp: dict = {
            "data": compact,
            "meta": response_meta(d.get("meta", {})),
            "_files_saved": files_saved,
            "_note": (
                f"Full time series ({compact.get('n_days', '?')} records) saved to "
                f"{saved or 'session'}. Raw dates/q_cms arrays are NOT in the session JSON "
                "or this response — load from _data_file when needed."
            ),
            "_deprecated": (
                "DEPRECATED: Use data_fetch(variable='streamflow', geometry=gauge_id, "
                "start=start_date, end=end_date) for global coverage and richer provenance. "
                "See data_help(topic='deprecations')."
            ),
        }
        reminder = _sync_reminder(session_id)
        if reminder:
            resp["_sync_required"] = reminder
        resp = _post_run(
            "fetch_streamflow_data",
            session_id,
            resp,
            inputs={
                "gauge_id": resolved_gauge_id,
                "start_date": start_date,
                "end_date": end_date,
                "interval": interval,
            },
        )
        return resp
    except Exception as e:
        log.error("fetch_streamflow_data failed: %s", e)
        return _tool_error_to_dict(e)


# ============================================================================
# Tool: Hydrological Signatures
# ============================================================================

def _resolve_session_geometry(
    session_id: str,
    geometry_geojson_override: str | None,
) -> dict:
    """
    Return a watershed GeoJSON dict.

    Priority
    --------
    1. ``geometry_geojson_override`` — explicit JSON string passed by caller
    2. Geometry stored in HydroSession (path reference or inline)

    Used by all analysis tools so they accept geometry directly when the
    session_id → geometry mapping is wrong or unavailable.
    """
    if geometry_geojson_override:
        try:
            raw = geometry_geojson_override
            return json.loads(raw) if isinstance(raw, str) else raw
        except Exception as _jex:
            raise ValueError(
                f"geometry_geojson parameter is not valid JSON: {_jex}"
            ) from _jex
    return _get_session_geometry(session_id)


import threading as _threading

_WARNINGS_LOCK = _threading.Lock()


def _env_seconds(name: str, default: float) -> float:
    try:
        v = float(os.environ.get(name, default))
        return v if v > 0 else default
    except (TypeError, ValueError):
        return default


@mcp.tool()
def extract_hydrological_signatures(
    session_id: str | None = None,
    start_date: str = "1989-10-01",
    end_date: str = "2009-09-30",
    feature: "str | list | None" = None,
    geometry_geojson: str | None = None,
    precipitation: str = "auto",
) -> dict:
    """
    Extract 17 CAMELS-style hydrological signatures (flow stats, BFI,
    runoff ratio, elasticity, high/low flow events, FDC slope, timing).
    `q5` / `q95` are the 5% / 95% flow quantiles (low / high flow, CAMELS), not
    exceedance flows; `flow_quantile_convention` marks results that follow this.
    Requires delineate_watershed first. Defaults to CAMELS analysis period
    1989-10-01 to 2009-09-30.

    Parameters
    ----------
    session_id : str | None (optional from Wave 3)
        Research session identifier. Auto-resolved from chat context when omitted.
    start_date, end_date : str
        Analysis period in YYYY-MM-DD format.
    feature : str | None, optional
        Feature id or name to extract signatures for. Omit to use the active
        feature or session watershed geometry.
    geometry_geojson : str, optional
        Override geometry (GeoJSON string); accepted only for the session's own
        basin. For another basin: register_feature(geojson, name, gauge_id), then
        feature=<id> (a raw geometry has no gauge, area or streamflow).
    precipitation : "auto" | "skip"
        "auto" (default) fetches precipitation and computes runoff_ratio /
        stream_elas only if the series is physically valid. "skip" makes no
        precipitation request (offline / network-guarded runs; some backends
        read through the netCDF C library that Python-level guards cannot
        see): runoff_ratio and stream_elas are then None and the run record
        declares the precipitation acquisition as status "not_attempted".
    """
    # C3: batch fan-out (sync tool — simple sequential loop)
    if isinstance(feature, list):
        results: dict = {}
        errors: dict = {}
        for ref in feature:
            r = extract_hydrological_signatures(
                session_id=session_id, start_date=start_date,
                end_date=end_date, feature=ref, precipitation=precipitation,
            )
            fid = r.get("feature_id") or str(ref)
            (errors if r.get("error") else results)[fid] = r
        return {
            "batch": True, "product": "signatures",
            "n_features": len(feature), "n_success": len(results),
            "n_error": len(errors), "results": results,
            **({"errors": errors} if errors else {}),
        }
    try:
        if precipitation not in ("auto", "skip"):
            return {
                "error": True, "code": "INVALID_PARAMETER",
                "message": f"precipitation must be 'auto' or 'skip', got {precipitation!r}.",
                "recovery": "Pass precipitation='auto' (default) or 'skip'.",
            }
        session_id = _resolve_session(session_id, None)
        from ai_hydro.session import HydroSession
        session = HydroSession.load(session_id)

        # An explicitly named feature is its own basin: its gauge and its area come
        # from the feature, never from the session. An id that is not registered is an
        # error (never answered with the session's basin), and a registered feature that
        # does not say which gauge observes it cannot be given a streamflow series.
        _scoped = None
        _eff_gauge: str | None = session.site_id
        _eff_area: float | None = None
        if feature is not None and not geometry_geojson:
            _scoped, _ferr = _resolve_registered_feature(session, feature)
            if _ferr:
                return _ferr
        elif feature is None and not geometry_geojson:
            # No feature named: the registry's active feature (cache key and result id come
            # from it), so its gauge, area and slot rules apply exactly as for feature=<id>.
            # Filing the session gauge's numbers under the active feature's id would put
            # one basin's numbers under another's name.
            _scoped = _active_registered_feature(session)
        if _scoped is not None:
            _eff_gauge, _eff_area = _feature_scope(_scoped)
            if not _eff_gauge:
                return {
                    "error": True, "code": "FEATURE_GAUGE_UNKNOWN",
                    "message": (
                        f"Feature '{_scoped.feature_id}' has no gauge_id, so there is no streamflow "
                        "series to attribute to it; the session's streamflow belongs to "
                        f"'{session.site_id}' and is not used for another feature."
                    ),
                    "recovery": (
                        "Re-register the feature with its gauge: register_feature(geojson=..., "
                        f"name='{_scoped.name or _scoped.feature_id}', "
                        f"feature_id='{_scoped.feature_id}', gauge_id=<USGS gauge id>)."
                    ),
                }
            if not _eff_area:
                return {
                    "error": True, "code": "FEATURE_AREA_UNKNOWN",
                    "message": f"Feature '{_scoped.feature_id}' has no area and none could be computed from its geometry.",
                    "recovery": "Re-register the feature with area_km2=... or a valid polygon.",
                }

        # A raw geometry override carries no gauge, area or flow of its own. When it is not the
        # session's basin the session's gauge, area and streamflow do not describe it, so the
        # call is refused (it used to run forcing for the override on the session basin's flow).
        if geometry_geojson:
            try:
                from ai_hydro.session.basin_identity import geometry_digest as _gd
                _ov = _gd(json.loads(geometry_geojson) if isinstance(geometry_geojson, str)
                          else geometry_geojson)
            except Exception:
                _ov = None      # unreadable JSON: the geometry resolver below reports it
            _sess_d = session.basin_identity().get("geometry_digest")
            if _ov and _sess_d and _ov != _sess_d:      # no known session geometry: nothing to contradict
                return {
                    "error": True, "code": "GEOMETRY_OVERRIDE_NOT_SESSION_BASIN",
                    "message": (
                        "geometry_geojson is not the session's basin, and a raw geometry carries no gauge, "
                        "area or streamflow of its own; the session's gauge, area and streamflow belong to "
                        "its own basin and were not used for it."),
                    "recovery": (
                        "Register the basin with its gauge, then name it: register_feature(geojson=<basin>, "
                        "name=<id>, gauge_id=<USGS gauge id>), then extract_hydrological_signatures(feature=<id>)."),
                }

        # Without a registered feature the area comes from the session watershed. None yet (an override
        # geometry in a study that was never delineated) is a refusal with a recovery, not a TypeError below.
        if _scoped is None and not ((session.watershed or {}).get("data") or {}).get("area_km2"):
            return {
                "error": True, "code": "NO_SESSION_BASIN",
                "message": ("This study has no delineated watershed, and a raw geometry carries no area, "
                            "gauge or streamflow of its own, so signatures cannot be computed for it."),
                "recovery": ("Delineate the basin first (delineate_watershed / delineate_watershed_from_point), "
                             "or register it with its gauge: register_feature(geojson=<basin>, name=<id>, "
                             "gauge_id=<USGS gauge id>), then extract_hydrological_signatures(feature=<id>)."),
                "next_tools": ["delineate_watershed", "delineate_watershed_from_point", "register_feature"],
            }
        # Non-default only for the precipitation switch, so a "skip" result is never
        # served for an "auto" request. The gauge (and, for a registered feature, its
        # geometry and area) are part of the key: a cached signature set belongs to one
        # basin, and re-registering a feature with another gauge must not serve the old one.
        _cache_params = {"start_date": start_date, "end_date": end_date, "gauge_id": _eff_gauge}
        if precipitation != "auto":
            _cache_params["precipitation"] = precipitation
        if _scoped is not None:
            _cache_params["feature_geom"] = _feature_geom_key(_scoped)
            _cache_params["area_km2"] = round(float(_eff_area), 6)
        _feature_id, _key, _cached, _geom = _feature_cache_resolve(
            session, "signatures", _cache_params,
            feature, geometry_geojson,
        )
        if _cached is not None:
            return {**_cached, "_cache_hit": True, "feature_id": _feature_id,
                    "source_run_id": _cached.get("_run_id")}
        watershed_geojson = _geom or _resolve_session_geometry(session_id, geometry_geojson)
        area_km2 = _eff_area if _scoped is not None else session.watershed["data"]["area_km2"]

        # ── Streamflow source ─────────────────────────────────────────────
        # For USGS gauges: let signatures.py fetch from NWIS automatically.
        # For global / pour-point watersheds: pass pre-loaded q_cms from the
        # session so the function never attempts a USGS call.
        site_type = getattr(session, "site_type", None) or "unknown"
        _q_cms: list | None = None
        if _scoped is not None:
            _is_usgs = _eff_gauge.isdigit() and len(_eff_gauge) >= 7
        else:
            _is_usgs = (
                site_type == "usgs_gauge"
                or (session.site_id and session.site_id.isdigit() and len(session.site_id) >= 7)
            )

        # --- Which streamflow does this call consume? ---------------------
        # An edge to the fetch run is declared only when ALL hold:
        #   * the slot's recorded params explicitly equal this request
        #     (gauge, start_date, end_date: exact equality; a slot that covers
        #     a superset of the period, or records no params, does NOT match),
        #   * the slot carries the digest of the retained series file, and the
        #     file read now still has that digest.
        # For a USGS gauge a slot that fails these is not consumed at all: the
        # signatures function acquires its own series and the record says so.
        # (Non-USGS sessions have no alternative source, so the series is still
        # consumed, but no edge is declared.)
        from aihydro_core.records import digest_bytes as _dbytes, digest_or_error as _doe, input_ref as _iref
        from ai_hydro.session import run_records as _rr
        _sf_meta = (session.streamflow or {}).get("meta") or {}
        _slot_params = _sf_meta.get("params") or {}
        _unresolved: str | None = None
        _slot_mismatch: str | None = None
        if session.streamflow:
            for _k, _want in (("gauge_id", _eff_gauge), ("start_date", start_date),
                              ("end_date", end_date)):
                _have = _slot_params.get(_k)
                if not _have or not _want or str(_have) != str(_want):
                    _slot_mismatch = f"slot {_k}={_have!r} does not equal requested {_want!r}"
                    break
        _sf_data: dict = (session.streamflow or {}).get("data", {}) if session.streamflow else {}
        _data_file = _sf_data.get("_data_file")
        _retained = _sf_meta.get("retained_series") if isinstance(_sf_meta.get("retained_series"), dict) else {}
        _file_digest: str | None = None
        _digest_problem: str | None = None
        if _data_file and Path(_data_file).exists():
            try:
                _file_digest = _dbytes(Path(_data_file).read_bytes())
            except Exception:
                _digest_problem = "retained_series_unreadable"
            if _file_digest:
                if not _retained.get("digest") or _retained.get("path") != _data_file:
                    _digest_problem = "retained_series_digest_missing"
                elif _retained["digest"] != _file_digest:
                    _digest_problem = "retained_series_digest_mismatch"
        elif session.streamflow:
            _digest_problem = "retained_series_unavailable"

        # A feature-scoped call consumes the session slot only when the slot is that
        # feature's own series (same gauge and period, digest intact), whatever the
        # gauge's network; "no alternative source" does not apply to another basin.
        _consume_slot = bool(session.streamflow) and (
            (not _is_usgs and _scoped is None)
            or (_slot_mismatch is None and _digest_problem is None)
        )
        _q_dates = None
        _q_codes = None
        if _consume_slot:
            _q_cms = _sf_data.get("q_cms")
            _q_dates = _sf_data.get("dates")
            _q_codes = _sf_data.get("qualification_codes") or _sf_meta.get("qualification_codes")
            if _digest_problem != "retained_series_digest_mismatch" and _data_file \
                    and Path(_data_file).exists():
                try:
                    with open(_data_file) as _df:
                        _body = json.load(_df)
                    _q_cms = _body.get("q_cms") or _q_cms
                    _q_dates = _body.get("dates") or _q_dates
                    _q_codes = _body.get("qualification_codes") or _q_codes
                except Exception:
                    pass
            if _digest_problem == "retained_series_digest_mismatch":
                _q_cms = None          # never consume a series that changed after fetch
            _unresolved = _slot_mismatch or _digest_problem
            if _q_cms:
                # Same refusal as the other daily-series tools (D12): a sub-daily slot is not a daily series.
                _not_daily = _daily_streamflow_problem(
                    {"dates": _q_dates, "interval": _sf_data.get("interval")}, session.streamflow,
                    "extract_hydrological_signatures")
                if _not_daily:
                    return _not_daily

        _internal: list[dict] = []
        if _q_cms and not _unresolved:
            _edge = _rr.parent_edge_for_run(session_id, _sf_meta.get("run_id"))
            if _edge:
                _refs = [_edge["input_ref"]]
                _series_digest, _ = _doe(list(_q_cms))
                if _series_digest:
                    _refs.append(_iref(f"{_edge['parent']}#q_cms", _series_digest, role="served_data"))
                if _file_digest:
                    from ai_hydro.session.refs import to_ref as _to_ref
                    _refs.append(_iref(_to_ref(_data_file, getattr(session, "workspace_dir", None)),
                                       _file_digest, role="served_data"))
                _rr.declare_lineage(parents=[_edge["parent"]], input_refs=_refs)
            else:
                _rr.declare_lineage(parent_unresolved="streamflow slot carries no retained run id")
        elif _is_usgs or _unresolved:
            _why = _slot_mismatch or _digest_problem or (
                "no streamflow slot in session" if not session.streamflow else "slot not usable")
            _rr.declare_lineage(parent_unresolved=_unresolved or _why)
            if _is_usgs:
                _internal.append({
                    "role": "streamflow", "mode": "internal_nwis_fetch",
                    "gauge_id": _eff_gauge if _scoped is not None else session.site_id,
                    "start_date": start_date, "end_date": end_date,
                    "session_slot_not_used_because": _why,
                })

        # gauge_id for USGS fetch; None for global basins (uses q_cms_series)
        usgs_gauge_id: str | None = None
        if _is_usgs:
            usgs_gauge_id = (_eff_gauge if _scoped is not None else session.site_id) or session_id

        if not _is_usgs and _q_cms is None:
            return {
                "error": True,
                "code": "STREAMFLOW_REQUIRED_FOR_GLOBAL",
                "message": (
                    f"Session '{session_id}' has site_type='{site_type}' (not a USGS gauge) "
                    "and no streamflow data in session. "
                    "Fetch streamflow first via data_fetch(variable='streamflow', ...) "
                    "then call fetch_streamflow_data to cache it in the session."
                ),
                "recovery": (
                    "1. Call data_fetch(variable='streamflow', geometry=<gauge_or_geom>, "
                    "   start=start_date, end=end_date) to get streamflow.\n"
                    "2. Or call fetch_streamflow_data(session_id, gauge_id, ...) for USGS gauges."
                ),
                "next_tools": ["data_fetch", "fetch_streamflow_data"],
            }

        # The slot drops days with no value, so its q_cms list is NOT consecutive from start_date. A bare list is
        # read by the signatures function as consecutive daily values, which would shift every value after a
        # gap onto the wrong date. When the slot carries its dates, pass the series WITH them.
        _q_arg = _q_cms
        if _q_cms and _q_dates and len(_q_dates) == len(_q_cms):
            try:
                import pandas as _pd
                _q_arg = _pd.Series([float("nan") if v is None else float(v) for v in _q_cms],
                                    index=_pd.to_datetime(_q_dates), dtype=float)
            except Exception as _qe:                        # noqa: BLE001
                log.warning("could not index the streamflow slot by its dates (%s); passing the bare list", _qe)
                _q_arg = _q_cms
        # Never silent: a slot consumed as a bare list is read as consecutive days from start_date, which is only
        # right when the slot has no gaps. The result says so (quality flag streamflow_dates_unavailable).
        _dates_unavailable = None
        if _consume_slot and _q_cms and _q_arg is _q_cms:
            _dates_unavailable = (
                "the streamflow slot carries no dates" if not _q_dates else
                f"the slot's dates ({len(_q_dates)}) and values ({len(_q_cms)}) differ in length"
                if len(_q_dates) != len(_q_cms) else "the slot's dates could not be parsed")

        from ai_hydro.analysis.signatures import extract_hydrological_signatures as _fn
        # The function fetches streamflow (NWIS) and, for precipitation="auto", the basin precipitation
        # through code that has no deadline of its own. Bound the call and let a client cancel stop the wait.
        from ai_hydro.core.cancel import ToolDeadlineExceeded, budget, run_bounded
        _sig_budget = _env_seconds("AIHYDRO_SIGNATURES_BUDGET_S", 480.0)
        try:
            with budget(_sig_budget):
                result = run_bounded(
                    _fn,
                    gauge_id=usgs_gauge_id,
                    watershed_geojson=watershed_geojson,
                    area_km2=area_km2,
                    start_date=start_date,
                    end_date=end_date,
                    q_cms_series=_q_arg,
                    **({"precipitation": precipitation} if precipitation != "auto" else {}),
                    timeout=_sig_budget,
                    label="extract_hydrological_signatures",
                )
        except TimeoutError as _te:
            # Its inner fetch is one call (not chunked), so "call again" would not resume: say what does.
            raise ToolDeadlineExceeded(
                f"extract_hydrological_signatures used its {_sig_budget:g} s budget "
                "(its streamflow / precipitation fetch is not chunked)",
                recovery=("Fetch the inputs first, in chunks that are cached: fetch_forcing_data(...) for the "
                          "period, then call again; or pass precipitation=\"skip\" to compute the "
                          "signatures that need no precipitation."),
            ) from _te
        d = _result_to_dict(result)
        # Acquisitions made inside the signatures function are declared, never
        # silent. aihydro-watershed reports the precipitation it received in
        # ``data["_precipitation"]`` (status, product, digest, reason); that
        # is declared verbatim. A watershed that predates the field is
        # recorded as "not reported" -- never as a product that was used.
        _dd = d.get("data") if isinstance(d.get("data"), dict) else {}
        # The daily series the signatures consumed (dates, m3/s, qualifier / approval codes; ~7,300 entries
        # x 4 lists) is retained as a digest-bound session data file and removed from the result before it is
        # cached, written to the workspace or sealed. meta.retained_series = {path, digest} and data._data_file
        # name it, so the slot-health check reads it as ok and validators can resolve the series by digest.
        _served = _dd.pop("_served_series", None)
        from ai_hydro.validators import series_binding as _sb
        _bound_series = _sb.bound_series_problem(
            _sb.SERIES_NOT_RETAINED, "the signatures served no daily series to retain")
        _retained_files: list[dict] = []
        if isinstance(_served, dict):
            # A series taken from the streamflow slot reaches the signatures function without its USGS codes
            # (only an internal NWIS fetch carries them). The slot has them per value, aligned with its dates:
            # when the served dates ARE the slot's dates, put the codes on the retained series so validators
            # can judge review status on the series the signatures consumed.
            if (_served.get("qualifier_codes") is None and _served.get("approval_codes") is None
                    and _q_codes and _q_dates and _consume_slot and not _unresolved
                    and list(_served.get("dates") or []) == [str(x)[:10] for x in _q_dates]
                    and len(_q_codes) == len(_q_dates)):
                _sb.add_slot_codes(_served, _q_codes)
            if _served.get("qualifier_codes") is None and _served.get("approval_codes") is None:
                _served["codes_reason"] = (
                    "the source served no USGS approval or qualifier codes (modelled or caller-supplied streamflow, "
                    "or the fetch returned none)" if not _consume_slot else
                    "the streamflow slot holds no per-value qualification_codes (fetched before they were retained, "
                    "or a source that serves none)" if not _q_codes else
                    "the slot's dates are not the dates of the series served, so its codes were not attached")
            _ret = _sb.retain_served_series(session_id, _served)
            if _ret:
                _dd["_data_file"] = _ret["path"]
                d.setdefault("meta", {})["retained_series"] = {"path": _ret["path"], "digest": _ret["digest"]}
                _bound_series = _sb.bound_series_from_served(
                    _served, file_digest=_ret["digest"],
                    gauge_id=(_eff_gauge if _scoped is not None else session.site_id) or None,
                    recorded_streamflow_digest=_dd.get("streamflow_digest"))
                try:
                    from ai_hydro.session.refs import to_ref as _to_ref
                    _retained_files.append({"path": _to_ref(_ret["path"], getattr(session, "workspace_dir", None)),
                                            "digest": _ret["digest"], "role": "artifact"})
                except Exception as _re:                       # noqa: BLE001
                    log.warning("could not reference the retained signatures series: %s", _re)
            else:
                _bound_series = _sb.bound_series_problem(
                    _sb.SERIES_NOT_RETAINED, "the served series could not be written to the session data dir")
        if "qualifier_exposure" not in _dd:
            _dd["qualifier_exposure_unavailable"] = {
                "reason": ("the series was taken from the streamflow slot; aihydro-watershed computes "
                           "qualifier_exposure only when it fetches the series itself (it needs the flags frame)"
                           if _consume_slot else
                           "the series carries no USGS approval/qualifier codes (modelled or caller-supplied "
                           "streamflow, or none served)"),
                "affects": "low-flow signatures (q5, low_q_*) and baseflow_index cannot be qualified by the share "
                           "of estimated or ice-affected days that determine them",
            }
        _src = _dd.get("_streamflow_source")
        from ai_hydro.mcp.streamflow_slot import mirror_streamflow_source as _mirror_src
        _mirror_src(_dd, _src)
        from ai_hydro.mcp.streamflow_slot import mirror_gauge_area_check as _mirror_area
        _area_flag = _mirror_area(_dd)
        if _area_flag:
            d.setdefault("quality_flags", []).append(_area_flag)
        for _e in _internal:
            if isinstance(_src, dict):
                _e["observed_source"] = _src
        _meta_sources = [x.get("name") if isinstance(x, dict) else str(x)
                         for x in ((d.get("meta") or {}).get("sources") or [])]
        _prec = _dd.get("_precipitation")
        _prec_entry = {
            "role": "precipitation", "mode": "internal_aihydro_data_fetch",
            "start_date": start_date, "end_date": end_date,
            "sources_cited_by_result": _meta_sources,
        }
        if isinstance(_prec, dict):
            _prec_entry.update({
                "status": _prec.get("status"),
                "product": _prec.get("product"),
                "data_digest": _prec.get("digest"),
                "digest_scheme": _prec.get("digest_scheme"),
                "n_days": _prec.get("n_days"),
                "reason": _prec.get("reason"),
                "dependent_signatures": _prec.get("dependent_signatures"),
            })
        else:
            _prec_entry.update({
                "status": "not_reported", "product": None, "data_digest": None,
                "limits": "aihydro-watershed did not report the precipitation "
                          "it received; request period and cited sources only",
            })
        _internal.append(_prec_entry)
        _rr.declare_lineage(internal_acquisitions=_internal,
                            **({"retained_files": _retained_files} if _retained_files else {}))
        # CAMELS-US reference: packaged CAMELS attributes v2.0 tables, overridden by the session `camels` slot (fetch_camels_us).
        # `reference_comparison` is the table the claim gate reads (run row: key_outputs.reference_comparison);
        # `camels_reference` is the summary (source + hash, period, area, forcing, climate context).
        if isinstance(_dd, dict) and _dd:
            # A watershed that predates the `units` map still gets one: q_mean/q5/q95 are mm/day, not m3/s.
            from ai_hydro.science.signature_units import with_units as _with_units
            _dd.update(_with_units(_dd))
            from ai_hydro.science.camels_reference import build_camels_reference as _bcr
            _cref, _rcmp = _bcr(_dd, usgs_gauge_id, area_km2, start_date, end_date, session)
            _dd["camels_reference"] = _cref
            if _rcmp is not None:
                from ai_hydro.science.signature_units import annotate_comparison as _ann_cmp
                _dd["reference_comparison"] = _ann_cmp(_rcmp)
        if _scoped is not None and isinstance(d.get("data"), dict):
            # Sealed with the result: which gauge and area these numbers describe.
            d["data"]["basin_gauge_id"] = _eff_gauge
            d["data"]["basin_area_km2"] = round(float(_eff_area), 6)
        _feature_cache_store(session, "signatures", _feature_id, _key, d,
                             citations=["usgs_nwis"])
        d["feature_id"] = _feature_id
        files_saved: list[str] = []
        _sig_fname = _canonical_fname(session_id, "signatures", "json")
        if _scoped is not None:
            # One file per feature: a shared name would let the last feature overwrite the rest.
            _sig_fname = _sig_fname[: -len(".json")] + "_" + re.sub(r"[^A-Za-z0-9_.-]+", "_", str(_feature_id)) + ".json"
        # The workspace copy travels with the project (capsules, git): its `_data_file` is a location-independent
        # ref (`session-data:<name>`), never the absolute path of this machine's session dir.
        _ws_data = dict(d["data"])
        if _ws_data.get("_data_file"):
            from ai_hydro.session.refs import to_ref as _ws_to_ref
            _ws_data["_data_file"] = _ws_to_ref(_ws_data["_data_file"], getattr(session, "workspace_dir", None))
        saved = _workspace_write(session_id, _sig_fname, _ws_data)
        if saved:
            files_saved.append(saved)
        # FDC + signature summary PNG
        # q_cms may have been stripped from the session JSON (lean storage);
        # try reloading from the on-disk data file recorded during streamflow fetch.
        ws = session.workspace_dir
        # The session's streamflow is not a feature's series: no FDC plot for a feature.
        if ws and session.streamflow and _scoped is None:
            q_vals = session.streamflow.get("data", {}).get("q_cms")
            if not q_vals:
                data_file = session.streamflow.get("data", {}).get("_data_file")
                if data_file and Path(data_file).exists():
                    try:
                        import json as _json
                        with open(data_file) as _f:
                            q_vals = _json.load(_f).get("q_cms")
                    except Exception:
                        q_vals = None
            if q_vals:
                from ai_hydro.analysis.plots import plot_flow_duration_curve
                png = plot_flow_duration_curve(
                    q_cms=q_vals,
                    signatures=d["data"],
                    gauge_id=session_id,
                    output_dir=ws,
                )
                if png:
                    files_saved.append(png)
        d["_files_saved"] = files_saved
        reminder = _sync_reminder(session_id)
        if reminder:
            d["_sync_required"] = reminder
        if _dates_unavailable:
            d.setdefault("quality_flags", []).append({
                "validator": "streamflow_dates_unavailable", "status": "warning", "severity": "high",
                "message": ("The signatures consumed the streamflow slot as a bare list of values, read as "
                            f"consecutive days from {start_date}: {_dates_unavailable}. If the slot has missing days, "
                            "every value after a gap sits on the wrong date, so runoff_ratio, stream_elas, hfd_mean, "
                            "half_flow_date_std, the water-year grouping, streamflow_end and streamflow_digest are "
                            "not trustworthy."),
                "recommendation": "Re-fetch the streamflow (fetch_streamflow_data) so the slot carries its dates, "
                                  "then clear_session(['signatures']) and re-run.",
                "affected_slots": ["signatures"],
                "metadata": {"quality_flag": "streamflow_dates_unavailable", "reason": _dates_unavailable},
            })
        # Validators of the series THIS call consumed (bound by digest, not the streamflow slot's), appended to
        # quality_flags: record_length, usgs_qualification_codes, stationarity, regulated_basin.
        from ai_hydro.mcp.tools_validators import run_signature_validators as _rsv
        d.setdefault("quality_flags", []).extend(
            _rsv(session_id, _bound_series, _eff_gauge if _scoped is not None else session.site_id))
        d = _post_run(
            "extract_hydrological_signatures",
            session_id,
            d,
            inputs={
                "start_date": start_date,
                "end_date": end_date,
                "feature": feature,
                "geometry_geojson": geometry_geojson,
                **({"precipitation": precipitation} if precipitation != "auto" else {}),
                **({"gauge_id": _eff_gauge, "area_km2": round(float(_eff_area), 6)}
                   if _scoped is not None else {}),
            },
        )
        if d.get("_run_id"):
            # The cached entry is the object just stamped with this run's id; persist it
            # so a later cache hit can say which run produced the numbers it serves.
            session.save()
        return d
    except Exception as e:
        log.error("extract_hydrological_signatures failed: %s", e)
        return _tool_error_to_dict(e)


# ============================================================================
# Tool: Geomorphic Parameters
# ============================================================================

@mcp.tool()
def extract_geomorphic_parameters(
    session_id: str | None = None,
    dem_resolution: int = 30,
    feature: "str | list | None" = None,
    geometry_geojson: str | None = None,
) -> dict:
    """
    Extract 28 geomorphic parameters (morphometry, relief, stream network,
    shape indices) from a 30m DEM and the MERIT-Basins river network. Works
    globally: uses USGS 3DEP inside CONUS and Copernicus GLO-30 via aihydro-data
    everywhere else. Requires delineate_watershed or delineate_watershed_from_point
    first. Returns DA_km2, Lp_km, Lb_km, shape indices, relief, and the stream keys
    D_km_per_km2, Cf_per_km2, MCh_km, Cs_m_per_m, Slope_10_85_m_per_m (MERIT reaches
    start at ~25 km2 upstream area, so densities are low; NaN, with a reason in
    quality_flags, when the network or flow path is unavailable).

    Parameters
    ----------
    session_id : str | None (optional from Wave 3)
        Research session identifier. Auto-resolved from chat context when omitted.
    dem_resolution : int
        DEM resolution in metres (default 30).
    feature : str | None, optional
        Feature id or name to compute geomorphic parameters for. Omit to use
        the active feature or session watershed geometry.
    geometry_geojson : str, optional
        Override watershed geometry as a GeoJSON string. Useful when the
        session_id geometry is wrong (e.g. "map" session mismatch) or for
        globally-delineated pour-point basins.
    """
    # C3: batch fan-out (sync tool — simple sequential loop)
    if isinstance(feature, list):
        results: dict = {}
        errors: dict = {}
        for ref in feature:
            r = extract_geomorphic_parameters(
                session_id=session_id, dem_resolution=dem_resolution, feature=ref,
            )
            fid = r.get("feature_id") or str(ref)
            (errors if r.get("error") else results)[fid] = r
        return {
            "batch": True, "product": "geomorphic",
            "n_features": len(feature), "n_success": len(results),
            "n_error": len(errors), "results": results,
            **({"errors": errors} if errors else {}),
        }
    try:
        session_id = _resolve_session(session_id, None)
        from ai_hydro.session import HydroSession
        session = HydroSession.load(session_id)

        # An explicitly named feature is its own basin (see extract_hydrological_signatures):
        # unregistered ids are an error, and its outlet is its own, never the session's.
        _scoped = None
        if feature is not None and not geometry_geojson:
            _scoped, _ferr = _resolve_registered_feature(session, feature)
            if _ferr:
                return _ferr
        elif feature is None and not geometry_geojson:
            _scoped = _active_registered_feature(session)     # see extract_hydrological_signatures
        # "stream_network" is a schema key: slots written before 2.13 hold the old estimated stream values and must miss.
        _cache_params = {"dem_resolution": dem_resolution, "stream_network": "merit-v1"}
        if _scoped is not None:
            _cache_params["feature_geom"] = _feature_geom_key(_scoped)
            _fmeta = _scoped.metadata or {}
            _cache_params["outlet"] = [_fmeta.get("outlet_lat"), _fmeta.get("outlet_lon")]
        _feature_id, _key, _cached, _geom = _feature_cache_resolve(
            session, "geomorphic", _cache_params,
            feature, geometry_geojson,
        )
        if _cached is not None:
            return {**_cached, "_cache_hit": True, "feature_id": _feature_id,
                    "source_run_id": _cached.get("_run_id")}
        watershed_geojson = _geom or _resolve_session_geometry(session_id, geometry_geojson)
        ws_data = {} if _scoped is not None else (session.watershed["data"] if session.watershed else {})
        if _scoped is not None:
            ws_data = {"outlet_lat": (_scoped.metadata or {}).get("outlet_lat"),
                       "outlet_lon": (_scoped.metadata or {}).get("outlet_lon")}

        # Flexible outlet coordinate resolution:
        #   gauge_lat/gauge_lon  → USGS delineations
        #   outlet_lat/outlet_lon or lat/lon → pour-point (global) delineations
        #   centroid fallback    → when no coordinate stored in session
        outlet_lat = (
            ws_data.get("gauge_lat")
            or ws_data.get("outlet_lat")
            or ws_data.get("lat")
        )
        outlet_lon = (
            ws_data.get("gauge_lon")
            or ws_data.get("outlet_lon")
            or ws_data.get("lon")
        )
        if outlet_lat is None or outlet_lon is None:
            try:
                from shapely.geometry import shape as _sh
                _c = _sh(watershed_geojson).centroid
                if outlet_lat is None:
                    outlet_lat = float(_c.y)
                if outlet_lon is None:
                    outlet_lon = float(_c.x)
            except Exception:
                outlet_lat = outlet_lat or 0.0
                outlet_lon = outlet_lon or 0.0

        # The stream-network keys use the MERIT-Basins network whatever delineated the basin. The method
        # that did (the delineation result's ``method_used``) is recorded and compared with the network's
        # tier; a basin whose method is not stored (``geometry_geojson`` override) is flagged unknown.
        if _scoped is not None:
            _method = (_scoped.metadata or {}).get("method_used") or (_scoped.metadata or {}).get("delineation_method")
        elif geometry_geojson:
            _method = None
        else:
            _method = ws_data.get("method_used")
        from ai_hydro.analysis.geomorphic import extract_geomorphic_parameters_result as _fn
        result = _fn(
            watershed_geojson=watershed_geojson,
            outlet_lat=outlet_lat,
            outlet_lon=outlet_lon,
            dem_resolution=dem_resolution,
            delineation_method=_method,
        )
        d = _result_to_dict(result)
        # ``relief_flag`` is the one string-valued key in the parameter dict ("relief_unavailable:<reason>"):
        # it is never coerced to a number, and it is surfaced as a quality flag so a consumer cannot read the
        # absent relief metrics as "not computed" or as zero.
        _rf = (d.get("data") or {}).get("relief_flag")
        if isinstance(_rf, str) and _rf:
            _qf = d["data"].setdefault("quality_flags", [])
            if "RELIEF_UNAVAILABLE" not in _qf:
                _qf.append("RELIEF_UNAVAILABLE")
        _feature_cache_store(session, "geomorphic", _feature_id, _key, d,
                             citations=["usgs_3dep", "copernicus_glo30"])
        d["feature_id"] = _feature_id
        _geo_fname = _canonical_fname(session_id, "geomorphic", "json")
        if _scoped is not None:
            # One file per feature: a shared name would let the last feature overwrite the rest.
            _geo_fname = (_geo_fname[: -len(".json")] + "_"
                          + re.sub(r"[^A-Za-z0-9_.-]+", "_", str(_feature_id)) + ".json")
        saved = _workspace_write(session_id, _geo_fname, d["data"])
        if saved:
            d["_file_saved"] = saved
        reminder = _sync_reminder(session_id)
        if reminder:
            d["_sync_required"] = reminder
        d = _post_run(
            "extract_geomorphic_parameters", session_id, d,
            inputs={"dem_resolution": dem_resolution, "feature": feature,
                    "geometry_geojson": geometry_geojson},
        )
        if d.get("_run_id"):
            session.save()         # persist the run id on the cached entry (see signatures)
        return d
    except Exception as e:
        log.error("extract_geomorphic_parameters failed: %s", e)
        return _tool_error_to_dict(e)


# ============================================================================
# Tool: Topographic Wetness Index
# ============================================================================

def _dem_citation_keys(dem_product: "str | None") -> list[str]:
    """Citation keys for the DEM product that actually served a TWI run.

    Derived from ``dem_product`` (what aihydro-watershed reports it fetched), never assumed: 3DEP products cite
    ``usgs_3dep``, Copernicus GLO-30 products ``copernicus_glo30``. An unknown or unreported product adds no
    DEM citation rather than naming a source that may not have been used.
    """
    p = str(dem_product or "").upper()
    if p.startswith(("DEM3DEP", "3DEP")):
        return ["usgs_3dep"]
    if p.startswith("GLO30"):
        return ["copernicus_glo30"]
    return []


def _dem_map_source(dem_product: "str | None") -> str:
    """Map-layer ``source`` caption derived from ``dem_product`` (not a fixed 'py3dep')."""
    return f"pysheds + {dem_product}" if dem_product else "pysheds (DEM product not reported)"


@mcp.tool()
async def compute_twi(
    session_id: str | None = None,
    resolution: int = 30,
    create_map: bool = True,
    feature: "str | list | None" = None,
    geometry_geojson: str | None = None,
    ctx: Context | None = None,
) -> dict:
    """
    Topographic Wetness Index TWI = ln(a / tan(beta)). Used for soil
    moisture mapping, saturated zone ID, runoff generation. Works globally:
    USGS 3DEP inside CONUS, Copernicus GLO-30 everywhere else.
    Requires delineate_watershed or delineate_watershed_from_point first.
    Saves GeoTIFF + PNG + HTML map when workspace_dir is set and create_map=True.

    Parameters
    ----------
    session_id : str | None (optional from Wave 3)
        Research session identifier (e.g. the slug returned by
        delineate_watershed_from_point such as 'basin_26p949_78p108').
        Auto-resolved from chat context when omitted.
    resolution : int
        DEM resolution in metres (10 / 30 / 60, default 30).
    create_map : bool
        Generate PNG + HTML visualisations (default True).
    feature : str | None, optional
        Feature id or name to compute TWI for. Use this when working with
        multiple geometries (e.g. map annotations). If omitted, falls back to
        the active feature or the session watershed geometry.
    geometry_geojson : str, optional
        Override watershed geometry as a GeoJSON string. Use this when the
        session_id does not correctly resolve to the intended watershed — for
        example after aihydro_rebind_chat() when switching to a prior study.
        Pass the GeoJSON string from delineate_watershed_from_point's response
        or from a workspace .geojson file.
    """
    # C3: batch fan-out — feature is a list of refs
    if isinstance(feature, list):
        return await _batch_feature_run(
            compute_twi, feature, _resolve_session(session_id, None),
            ctx=ctx, resolution=resolution, create_map=create_map,
        )
    try:
        session_id = _resolve_session(session_id, None)
        from ai_hydro.session import HydroSession
        session = HydroSession.load(session_id)

        # ── Feature-keyed cache check (one resolver for every feature-aware tool) ─
        # feature= must name a registered feature; none given means the active feature,
        # else the session basin. A cached TWI is served only for the basin it was
        # computed for (the session checks the stamp in get_result).
        _twi_params = {"resolution": resolution}
        _feature_id, _params_key, _cached, _geom = _feature_cache_resolve(
            session, "twi", _twi_params, feature, geometry_geojson,
        )
        if _cached is not None:
            return {**_cached, "_cache_hit": True, "feature_id": _feature_id}

        # ── Resolve the actual geometry to compute with ────────────────────
        # Priority: registry feature → geometry_geojson override → session watershed
        watershed_geojson = _geom or _resolve_session_geometry(session_id, geometry_geojson)
        workspace = session.workspace_dir
        _used_fallback_workspace = False
        # Design A safety net: if still unset (session predates workspace
        # injection, or no VS Code folder open), fall back to a stable
        # per-session outputs directory so the TIF always lands somewhere.
        if not workspace:
            from ai_hydro.mcp.helpers import _maybe_set_workspace
            _maybe_set_workspace(session)
            workspace = session.workspace_dir
        if not workspace:
            _fallback_ws = aihydro_home() / "sessions" / session_id / "outputs"
            _fallback_ws.mkdir(parents=True, exist_ok=True)
            workspace = str(_fallback_ws)
            _used_fallback_workspace = True
            log.info(
                "No workspace_dir on session %s; saving TWI outputs to %s",
                session_id, workspace,
            )
        viz_failed: str | None = None

        if ctx:
            await ctx.report_progress(progress=0, total=10)

        # Try full visualization path if workspace is known and create_map requested
        if create_map and workspace:
            try:
                from shapely.geometry import shape as _shape
                watershed_shapely = _shape(watershed_geojson)
                from ai_hydro.analysis.twi import compute_twi as _fn_full

                twi_prefix = _canonical_prefix(session_id, "twi")
                result = await run_off_loop(
                    _fn_full,
                    watershed_shapely,
                    resolution=resolution,
                    save_outputs=True,
                    output_dir=workspace,
                    output_prefix=twi_prefix,
                    create_visualizations=True,
                )

                if ctx:
                    await ctx.report_progress(progress=10, total=10)

                files = result.get("files_saved", [])
                _EXCLUDE = {"twi_array", "well_drained_mask", "moderate_mask", "saturated_mask"}
                stats = {k: v for k, v in result.items() if k not in _EXCLUDE}
                d = {
                    "data": {**stats, "files_saved": files},
                    "meta": {
                        "tool": "ai_hydro.analysis.twi.compute_twi",
                        "params": {"resolution": resolution, "create_map": create_map},
                        "feature_id": _feature_id,
                        "computed_at": _now_iso(),
                    },
                }
                # C2: store under feature-keyed three-level slot
                d["meta"]["dem_product"] = stats.get("dem_product")
                d["meta"]["dem_source"] = stats.get("dem_source")
                session.put_result("twi", _feature_id, _params_key, d)
                session.add_citations(_dem_citation_keys(stats.get("dem_product")))
                await run_off_loop(session.commit)
                d["_files_saved"] = files
                d["feature_id"] = _feature_id

                # Push raster tile to map panel if TWI array + bounds are available
                try:
                    from ai_hydro.mcp.map_events import push_raster_layer
                    from ai_hydro.analysis.plots import plot_raster_tile
                    twi_arr = result.get("twi_array")
                    raw_bounds = result.get("bounds")  # native CRS bounds from rioxarray
                    # Convert bounds to WGS84 if needed
                    raw_crs = result.get("crs", "")
                    if twi_arr is not None and raw_bounds is not None:
                        bounds_wgs84 = _bounds_to_wgs84(raw_bounds, raw_crs)
                        tile_result = plot_raster_tile(
                            array=twi_arr,
                            bounds_wgs84=bounds_wgs84,
                            output_dir=workspace,
                            name=twi_prefix,
                            colormap="viridis_r",
                        )
                        if tile_result:
                            tile_path, tile_bounds = tile_result
                            twi_raster_path = result.get("twi_raster_path")
                            push_raster_layer(
                                layer_id=twi_prefix,
                                name=f"TWI: {session_id}",
                                png_path=tile_path,
                                bounds_wgs84=tile_bounds,
                                colormap="viridis_r",
                                opacity=0.70,
                                auto_zoom=False,
                                metadata={
                                    "session_id": session_id,
                                    "source": _dem_map_source(result.get("dem_product")),
                                    **({"raster_source_path": str(twi_raster_path), "twi_raster_path": str(twi_raster_path)}
                                       if twi_raster_path else {}),
                                },
                            )
                except Exception as _map_err:
                    log.debug("TWI map push failed (non-fatal): %s", _map_err)

                if _used_fallback_workspace:
                    d["_workspace_note"] = (
                        f"No VS Code workspace folder is open — files saved to fallback "
                        f"path: {workspace}. Open a project folder in VS Code (File → "
                        "Open Folder) so future outputs go to your project directory."
                    )
                reminder = _sync_reminder(session_id)
                if reminder:
                    d["_sync_required"] = reminder
                return d
            except Exception as viz_err:
                # No metric slope is not a visualisation problem: the stats-only path needs the same slope.
                from ai_hydro.analysis._dem import SlopeUnavailableError
                if isinstance(viz_err, SlopeUnavailableError):
                    raise
                log.warning(
                    "TWI full computation failed, falling back to stats only: %s", viz_err
                )
                viz_failed = f"{type(viz_err).__name__}: {viz_err}"

        # Fallback: statistics only (workspace missing, create_map=False,
        # or full computation raised a fatal error)
        from ai_hydro.analysis.twi import compute_twi_result as _fn
        result = await run_off_loop(
            _fn, watershed_geojson=watershed_geojson, resolution=resolution
        )
        d = _result_to_dict(result)
        # Inject computed_at + feature_id into meta
        d.setdefault("meta", {})["feature_id"] = _feature_id
        d.setdefault("meta", {})["computed_at"] = _now_iso()
        _data = d.get("data")
        if isinstance(_data, dict):
            d["meta"]["dem_product"] = _data.get("dem_product")
            d["meta"]["dem_source"] = _data.get("dem_source")
            if viz_failed is not None:
                # The full path (rasters + map) failed and this is the statistics-only path: say so in the data
                # itself, where a consumer reads ``twi_method``. "fallback" here means "no rasters or map"; it is
                # not a different numeric method. aihydro-watershed's own value (it reports "full"
                # for its stats computation) is kept as ``package_twi_method``; the package's reason, mask basis
                # and valid-cell count pass through unchanged.
                _data["package_twi_method"] = _data.get("twi_method")
                _data["twi_method"] = "fallback"
                _data["twi_method_reason"] = f"full TWI computation failed: {viz_failed[:300]}"
        # C2: store under feature-keyed three-level slot
        session.put_result("twi", _feature_id, _params_key, d)
        session.add_citations(_dem_citation_keys((_data or {}).get("dem_product") if isinstance(_data, dict) else None))
        await run_off_loop(session.commit)
        d["feature_id"] = _feature_id
        saved = _workspace_write(session_id, _canonical_fname(session_id, "twi", "json"), d["data"])
        if saved:
            d["_file_saved"] = saved
        if not workspace:
            d["_note"] = (
                "No workspace directory set — statistics only, no map files saved. "
                "Call delineate_watershed(session_id, workspace_dir=<path>) to enable file output."
            )
        elif viz_failed is not None:
            d["_visualization_warning"] = (
                f"Full TWI computation failed ({viz_failed[:200]}); "
                "statistics computed via fallback. No map files generated."
            )

        reminder = _sync_reminder(session_id)
        if reminder:
            d["_sync_required"] = reminder

        if ctx:
            await ctx.report_progress(progress=10, total=10)

        return d
    except Exception as e:
        log.error("compute_twi failed: %s", e)
        return _tool_error_to_dict(e)


# ============================================================================
# Tool: Flood inundation mapping (HAND + SRC)
# ============================================================================

@mcp.tool()
async def map_flood_inundation(
    session_id: str | None = None,
    discharge_m3s: float | None = None,
    return_period: int | None = None,
    use_design_peak: bool = False,
    use_session_peak: bool = False,
    hindcast_date: str | None = None,
    validate_gfm: bool = True,
    use_worldpop: bool = False,
    manning_n: float = 0.035,
    resolution: int = 30,
    create_map: bool = True,
    reference_extent_geojson: str | None = None,
    feature: "str | list | None" = None,
    geometry_geojson: str | None = None,
    ctx: Context | None = None,
) -> dict:
    """Map fluvial flood inundation (HAND + synthetic Manning rating curve).

    Produces a depth raster and low/likely/high extent bands with scope metadata and a
    plain-language caveat chip. Requires delineated watershed geometry.

    Parameters
    ----------
    session_id : str | None
        Auto-resolved from the chat when omitted.
    discharge_m3s : float | None
        Peak discharge in m3/s. Give this OR return_period.
    return_period : int | None
        Years (e.g. 100); uses session.flood_frequency (run compute_flood_frequency first).
    use_design_peak : bool
        With no discharge, use peak_discharge_cms from session.design_hydrograph.
    use_session_peak : bool
        With no discharge, use the peak of session.streamflow.
    hindcast_date : str | None
        YYYY-MM-DD event for GFM hindcast validation (fixture if live GFM is unavailable);
        reports CSI/POD/FAR. validate_gfm (default True) switches that validation off.
    use_worldpop : bool
        Add a WorldPop population sum inside the likely extent (needs GEE auth).
    manning_n : float
        Likely Manning's n (default 0.035); the low/high bands sweep around it.
    reference_extent_geojson : str | None
        Observed extent (GeoJSON string) for CSI/POD/FAR against the likely band.
    resolution : int
        DEM resolution in metres (10 / 30 / 60).
    create_map : bool
        Push depth raster and extents to the map panel.
    feature : str | None
        Feature id for multi-geometry sessions.
    geometry_geojson : str | None
        GeoJSON override when the session watershed is wrong.
    """
    try:
        session_id = _resolve_session(session_id, None)
        from ai_hydro.session import HydroSession

        session = HydroSession.load(session_id)

        from ai_hydro.analysis.inundation_drivers import resolve_inundation_discharge

        # An explicitly named feature is its own basin: it must be registered (an unknown id
        # is a refusal, never the session's basin), its geometry is the one mapped, and the
        # session's own flow slots (flood frequency, design peak, streamflow) belong to the
        # session basin, so they are not used for a different one.
        _inund_fid = "__legacy__"
        if geometry_geojson:
            watershed_geojson = _resolve_session_geometry(session_id, geometry_geojson)
        elif isinstance(feature, str) and feature.strip():
            _scoped, _ferr = _resolve_registered_feature(session, feature)
            if _ferr:
                return _ferr
            watershed_geojson = _scoped.geojson
            _inund_fid = _scoped.feature_id
            from ai_hydro.session.basin_identity import geometry_digest as _gd
            if _gd(_scoped.geojson) != session.basin_identity().get("geometry_digest") \
                    and discharge_m3s is None:
                return {
                    "error": True, "code": "FEATURE_DISCHARGE_REQUIRED",
                    "message": (
                        f"Feature '{_scoped.feature_id}' is not the session's basin; the session's flow "
                        "slots (return period, design peak, streamflow peak) belong to the session basin "
                        "and are not used for it."),
                    "recovery": "Pass discharge_m3s=<peak discharge for this feature>.",
                }
        else:
            watershed_geojson = _resolve_session_geometry(session_id, None)

        q, discharge_source, discharge_err = resolve_inundation_discharge(
            session,
            discharge_m3s=discharge_m3s,
            return_period=return_period,
            use_design_peak=use_design_peak,
            use_session_peak=use_session_peak,
        )
        if discharge_err:
            return discharge_err
        # A return-period discharge is a level of the flood-frequency statistic (daily mean, water
        # year), not necessarily an instantaneous peak: say so wherever the discharge is recorded.
        from ai_hydro.analysis.inundation_drivers import flood_frequency_statistic
        discharge_statistic = (flood_frequency_statistic(session)
                               if str(discharge_source or "").startswith("return_period_") else {})

        from shapely.geometry import shape

        gtype = watershed_geojson.get("type") if isinstance(watershed_geojson, dict) else None
        if gtype == "FeatureCollection":
            watershed_geom = shape(watershed_geojson["features"][0]["geometry"])
        elif gtype == "Feature":
            watershed_geom = shape(watershed_geojson["geometry"])
        else:
            watershed_geom = shape(watershed_geojson)

        workspace = session.workspace_dir
        if not workspace:
            from ai_hydro.mcp.helpers import _maybe_set_workspace
            _maybe_set_workspace(session)
            workspace = session.workspace_dir
        if not workspace:
            workspace = str(aihydro_home() / "sessions" / session_id / "outputs")
            Path(workspace).mkdir(parents=True, exist_ok=True)

        prefix = _canonical_prefix(session_id, "inundation")

        if ctx:
            await ctx.report_progress(progress=0, total=5)

        from ai_hydro.analysis.inundation import (
            compute_inundation_from_stack,
            extent_geojson_from_mask,
            prepare_hand_stack,
        )

        stack = await run_off_loop(
            prepare_hand_stack,
            watershed_geom,
            resolution=resolution,
        )
        result = await run_off_loop(
            compute_inundation_from_stack,
            stack,
            float(q),
            resolution=resolution,
            manning_n=float(manning_n),
        )

        if ctx:
            await ctx.report_progress(progress=3, total=5)

        likely = result.bands["likely"]
        data = result.to_dict()
        data["depth_likely"] = likely.depth  # kept in-process for map push only

        from ai_hydro.analysis.inundation_validation import (
            build_exposure_summary,
            build_summary_card,
            validate_inundation_against_geojson,
        )

        bounds_wgs84 = _bounds_to_wgs84(result.bounds, result.crs)

        summary_card = build_summary_card(data)
        exposure = build_exposure_summary(
            likely.inundated_mask,
            cell_size_m=result.cell_size_m,
            bounds=bounds_wgs84,
        )
        likely_extent_gj = extent_geojson_from_mask(
            likely.inundated_mask,
            transform=_affine_from_bounds(result.bounds, likely.inundated_mask.shape),
            crs=result.crs,
        )
        from ai_hydro.analysis.inundation_exposure import enrich_exposure_summary

        exposure = enrich_exposure_summary(
            exposure,
            likely.inundated_mask,
            extent_geojson_wgs84=likely_extent_gj,
            use_worldpop_gee=use_worldpop,
        )
        data["summary_card"] = summary_card
        data["exposure"] = exposure

        if reference_extent_geojson:
            try:
                ref_gj = (
                    json.loads(reference_extent_geojson)
                    if isinstance(reference_extent_geojson, str)
                    else reference_extent_geojson
                )
                data["validation"] = validate_inundation_against_geojson(
                    likely.inundated_mask,
                    transform=_affine_from_bounds(result.bounds, likely.inundated_mask.shape),
                    reference_geojson=ref_gj,
                    reference_label="reference",
                )
            except Exception as val_err:
                data["validation_error"] = str(val_err)

        gfm_geojson_for_map = None
        if hindcast_date and validate_gfm:
            try:
                from ai_hydro.analysis.inundation_gfm import gfm_validation_readiness, resolve_gfm_reference

                gfm_ref = resolve_gfm_reference(
                    bounds_wgs84,
                    hindcast_date,
                    use_fixture=False,
                )
                gfm_geojson_for_map = gfm_ref.get("geojson")
                data["gfm_reference"] = {
                    k: v for k, v in gfm_ref.items() if k != "geojson"
                }
                data["validation_gfm"] = gfm_validation_readiness(gfm_ref)
                summary_card["validation_gfm"] = data["validation_gfm"]
            except Exception as gfm_err:
                data["gfm_validation_error"] = str(gfm_err)
                if hasattr(gfm_err, "to_dict"):
                    data["gfm_error_details"] = gfm_err.to_dict()
                data["validation_gfm"] = {"status": "unavailable", "reason": str(gfm_err)}
                summary_card["validation_gfm"] = data["validation_gfm"]

        d = {
            "data": {k: v for k, v in data.items() if k != "depth_likely"},
            "meta": {
                "tool": "ai_hydro.analysis.inundation.compute_inundation",
                "params": {
                    "discharge_m3s": float(q),
                    "discharge_source": discharge_source,
                    "discharge_statistic": discharge_statistic,
                    "return_period": return_period,
                    "use_design_peak": use_design_peak,
                    "use_session_peak": use_session_peak,
                    "hindcast_date": hindcast_date,
                    "use_worldpop": use_worldpop,
                    "manning_n": manning_n,
                    "resolution": resolution,
                },
                "computed_at": _now_iso(),
            },
        }
        session.put_result("inundation", _inund_fid, str(float(q)), d)
        await run_off_loop(session.commit)

        if create_map:
            try:
                import numpy as np
                from ai_hydro.mcp.map_events import push_layer, push_raster_layer
                from ai_hydro.analysis.plots import export_map_raster_bundle

                depth_arr = likely.depth
                depth_arr = np.where(np.isfinite(depth_arr) & (depth_arr > 0), depth_arr, np.nan)

                scope_json = json.dumps(result.scope)
                caveat = data.get("caveat", "")
                meta_base = {
                    "session_id": session_id,
                    "source": "HAND+SRC",
                    "scope": scope_json,
                    "caveat": caveat,
                    "discharge_m3s": str(float(q)),
                    "discharge_source": discharge_source or "explicit",
                    "discharge_statistic_json": json.dumps(discharge_statistic),
                    "stage_m": str(likely.stage_m),
                    "stage_lookup_json": json.dumps(result.stage_lookup),
                    "summary_card_json": json.dumps(summary_card),
                    "exposure_json": json.dumps(exposure),
                    "hindcast_date": hindcast_date or "",
                    "tool": "map_flood_inundation",
                    "units": "m",
                }
                files_saved: list[str] = []

                bundle = export_map_raster_bundle(
                    array=depth_arr,
                    bounds=result.bounds,
                    crs=result.crs,
                    output_dir=workspace,
                    name=f"{prefix}_depth",
                    colormap="Blues",
                )
                if bundle:
                    tile_path, geotiff_path, tile_bounds = bundle
                    files_saved.extend([tile_path, geotiff_path])
                    depth_rel = Path(geotiff_path).name
                    push_raster_layer(
                        layer_id=f"{prefix}_depth",
                        name=f"Flood depth (Q={float(q):.0f} m³/s)",
                        png_path=tile_path,
                        bounds_wgs84=tile_bounds,
                        colormap="Blues",
                        opacity=0.72,
                        metadata={
                            **meta_base,
                            "raster_source_path": geotiff_path,
                            "workspace_path": depth_rel,
                            "raster_native_crs": result.crs,
                        },
                    )

                grid_affine = _affine_from_bounds(result.bounds, likely.inundated_mask.shape)
                for band_key, preset in (
                    ("low", "inundation_low"),
                    ("likely", "inundation_likely"),
                    ("high", "inundation_high"),
                ):
                    band = result.bands[band_key]
                    gj = extent_geojson_from_mask(
                        band.inundated_mask,
                        transform=grid_affine,
                        crs=result.crs,
                    )
                    extent_fname = f"{prefix}_extent_{band_key}.geojson"
                    saved_extent = _workspace_write(session_id, extent_fname, gj)
                    if saved_extent:
                        files_saved.append(saved_extent)
                    push_layer(
                        layer_id=f"{prefix}_extent_{band_key}",
                        name=f"Inundation extent ({band_key}, stage={band.stage_m:.2f} m)",
                        geojson=gj,
                        layer_type="polygon",
                        style_preset=preset,
                        auto_zoom=(band_key == "likely"),
                        metadata={
                            **meta_base,
                            "uncertainty_band": band_key,
                            "manning_n": str(band.manning_n),
                            "area_km2": str(band.area_km2),
                            **({"workspace_path": extent_fname} if saved_extent else {}),
                        },
                    )

                if gfm_geojson_for_map and hindcast_date:
                    push_layer(
                        layer_id=f"{prefix}_gfm_observed",
                        name=f"GFM observed ({hindcast_date})",
                        geojson=gfm_geojson_for_map,
                        layer_type="polygon",
                        style_preset="gfm_observed",
                        auto_zoom=False,
                        metadata={
                            **meta_base,
                            "source": "GFM",
                            "reference_date": hindcast_date,
                            "swipe_suggest": "true",
                        },
                    )

                try:
                    from ai_hydro.analysis.inundation_3d import (
                        INUNDATION_3D_CAVEAT,
                        try_attach_merit_flowline,
                        write_inundation_3d_manifest,
                    )
                    from ai_hydro.mcp.map_events import push_inundation_3d_manifest

                    try_attach_merit_flowline(stack, bounds_wgs84)

                    manifest_path = write_inundation_3d_manifest(
                        workspace,
                        prefix,
                        stack,
                        [{"index": 0, "depth": likely.depth, "discharge_m3s": float(q)}],
                        bounds_wgs84=bounds_wgs84,
                        caveat=INUNDATION_3D_CAVEAT,
                    )
                    push_inundation_3d_manifest(
                        layer_id=f"{prefix}_3d",
                        name=f"Flood 3D (Q={float(q):.0f} m³/s)",
                        manifest_path=str(manifest_path),
                        bounds_wgs84=bounds_wgs84,
                        auto_zoom=False,
                        metadata={
                            **meta_base,
                            "inundation_3d_caveat": INUNDATION_3D_CAVEAT,
                        },
                    )
                except Exception as mesh_err:
                    log.warning("Inundation 3D manifest push failed (non-fatal): %s", mesh_err)
                    d["_3d_warning"] = str(mesh_err)

                if files_saved:
                    d["_files_saved"] = files_saved
                    d["_workspace_dir"] = workspace
            except Exception as map_err:
                log.warning("Inundation map push failed (non-fatal): %s", map_err)
                d["_map_warning"] = str(map_err)

        if ctx:
            await ctx.report_progress(progress=5, total=5)

        reminder = _sync_reminder(session_id)
        if reminder:
            d["_sync_required"] = reminder
        d = _post_run(
            "map_flood_inundation",
            session_id,
            d,
            inputs={
                "discharge_m3s": discharge_m3s,
                "return_period": return_period,
                "use_design_peak": use_design_peak,
                "use_session_peak": use_session_peak,
                "hindcast_date": hindcast_date,
                "validate_gfm": validate_gfm,
                "use_worldpop": use_worldpop,
                "manning_n": manning_n,
                "resolution": resolution,
                "feature": feature,
            },
        )
        return d
    except Exception as e:
        log.error("map_flood_inundation failed: %s", e)
        return _tool_error_to_dict(e)


@mcp.tool()
async def map_flood_inundation_hydrograph(
    session_id: str | None = None,
    event_start_iso: str | None = None,
    max_frames: int = 12,
    push_extent_polygons: bool = True,
    manning_n: float = 0.035,
    resolution: int = 30,
    create_map: bool = True,
    geometry_geojson: str | None = None,
    ctx: Context | None = None,
) -> dict:
    """
    Animate HAND inundation over a design hydrograph (time-slider layers).

    Reads ``session.design_hydrograph`` (from compute_design_hydrograph) and
    pushes one depth raster per subsampled timestep with ``time_start`` /
    ``time_end`` metadata for the map time slider.

    Parameters
    ----------
    event_start_iso : str | None
        ISO datetime for hydrograph t=0 (defaults to today UTC midnight).
    max_frames : int
        Maximum number of animation frames (default 12).
    """
    try:
        session_id = _resolve_session(session_id, None)
        from ai_hydro.session import HydroSession

        session = HydroSession.load(session_id)

        if geometry_geojson:
            watershed_geojson = _resolve_session_geometry(session_id, geometry_geojson)
        else:
            watershed_geojson = _resolve_session_geometry(session_id, None)

        dh = session.get("design_hydrograph") if hasattr(session, "get") else None
        if not isinstance(dh, dict):
            return {
                "error": True,
                "code": "MISSING_HYDROGRAPH",
                "message": "No design_hydrograph in session.",
                "recovery": "compute_design_hydrograph(return_period=100) then retry",
                "next_tools": ["compute_design_hydrograph"],
            }
        dh_data = dh.get("data", dh)
        time_hr = dh_data.get("time_hr") or []
        discharge_cms = dh_data.get("discharge_cms") or []
        if len(time_hr) < 2 or len(discharge_cms) < 2:
            return {
                "error": True,
                "code": "INVALID_HYDROGRAPH",
                "message": "design_hydrograph must contain time_hr and discharge_cms arrays.",
            }

        from shapely.geometry import shape

        gtype = watershed_geojson.get("type") if isinstance(watershed_geojson, dict) else None
        if gtype == "FeatureCollection":
            watershed_geom = shape(watershed_geojson["features"][0]["geometry"])
        elif gtype == "Feature":
            watershed_geom = shape(watershed_geojson["geometry"])
        else:
            watershed_geom = shape(watershed_geojson)

        workspace = session.workspace_dir
        if not workspace:
            from ai_hydro.mcp.helpers import _maybe_set_workspace
            _maybe_set_workspace(session)
            workspace = session.workspace_dir
        if not workspace:
            workspace = str(aihydro_home() / "sessions" / session_id / "outputs")
            Path(workspace).mkdir(parents=True, exist_ok=True)

        prefix = _canonical_prefix(session_id, "inundation_hydro")

        if ctx:
            await ctx.report_progress(progress=0, total=max_frames + 2)

        from ai_hydro.analysis.inundation import INUNDATION_CAVEAT, INUNDATION_SCOPE
        from ai_hydro.analysis.inundation_hydrograph import compute_inundation_hydrograph_frames

        frames, stack = await run_off_loop(
            compute_inundation_hydrograph_frames,
            watershed_geom,
            time_hr,
            discharge_cms,
            event_start_iso=event_start_iso,
            max_frames=max(3, int(max_frames)),
            resolution=resolution,
            manning_n=float(manning_n),
        )

        bounds_wgs84 = _bounds_to_wgs84(stack["bounds"], stack["crs"])
        peak_q = max(float(x) for x in discharge_cms)

        frame_summaries = [
            {
                "index": f.index,
                "time_hr": f.time_hr,
                "discharge_m3s": f.discharge_m3s,
                "stage_m": f.stage_m,
                "area_km2": f.area_km2,
                "time_start": f.time_start,
                "time_end": f.time_end,
            }
            for f in frames
        ]

        d = {
            "data": {
                "n_frames": len(frames),
                "peak_discharge_cms": peak_q,
                "frames": frame_summaries,
                "caveat": INUNDATION_CAVEAT,
            },
            "meta": {
                "tool": "map_flood_inundation_hydrograph",
                "params": {
                    "max_frames": max_frames,
                    "resolution": resolution,
                    "manning_n": manning_n,
                    "event_start_iso": event_start_iso,
                },
                "computed_at": _now_iso(),
            },
        }

        if create_map:
            try:
                import numpy as np
                from ai_hydro.mcp.map_events import push_layer, push_raster_layer
                from ai_hydro.analysis.plots import export_map_raster_bundle
                from ai_hydro.analysis.inundation import extent_geojson_from_mask

                scope_json = json.dumps({**INUNDATION_SCOPE, "dem_resolution_m": resolution})
                grid_affine = _affine_from_bounds(stack["bounds"], frames[0].depth.shape)
                for frame in frames:
                    depth_arr = np.where(
                        np.isfinite(frame.depth) & (frame.depth > 0),
                        frame.depth,
                        np.nan,
                    )
                    frame_name = f"{prefix}_f{frame.index:02d}"
                    bundle = export_map_raster_bundle(
                        array=depth_arr,
                        bounds=stack["bounds"],
                        crs=stack["crs"],
                        output_dir=workspace,
                        name=frame_name,
                        colormap="Blues",
                    )
                    if not bundle:
                        continue
                    tile_path, geotiff_path, tile_bounds = bundle
                    push_raster_layer(
                        layer_id=f"{prefix}_depth_f{frame.index:02d}",
                        name=f"Flood depth t={frame.time_hr:.1f}h (Q={frame.discharge_m3s:.0f})",
                        png_path=tile_path,
                        bounds_wgs84=tile_bounds,
                        colormap="Blues",
                        opacity=0.72,
                        auto_zoom=(frame.index == 0),
                        metadata={
                            "session_id": session_id,
                            "source": "HAND+SRC",
                            "tool": "map_flood_inundation_hydrograph",
                            "scope": scope_json,
                            "caveat": INUNDATION_CAVEAT,
                            "discharge_m3s": str(frame.discharge_m3s),
                            "stage_m": str(frame.stage_m),
                            "time_start": frame.time_start,
                            "time_end": frame.time_end,
                            "hydrograph_frame": str(frame.index),
                            "area_km2": str(frame.area_km2),
                            "units": "m",
                            "raster_source_path": geotiff_path,
                            "workspace_path": Path(geotiff_path).name,
                            "raster_native_crs": stack["crs"],
                        },
                    )
                    if push_extent_polygons and np.any(frame.inundated_mask):
                        gj = extent_geojson_from_mask(
                            frame.inundated_mask,
                            transform=grid_affine,
                            crs=stack["crs"],
                        )
                        push_layer(
                            layer_id=f"{prefix}_extent_f{frame.index:02d}",
                            name=f"Inundation extent t={frame.time_hr:.1f}h",
                            geojson=gj,
                            layer_type="polygon",
                            style_preset="inundation_likely",
                            auto_zoom=False,
                            metadata={
                                "session_id": session_id,
                                "tool": "map_flood_inundation_hydrograph",
                                "time_start": frame.time_start,
                                "time_end": frame.time_end,
                                "hydrograph_frame": str(frame.index),
                                "discharge_m3s": str(frame.discharge_m3s),
                            },
                        )
                    if ctx:
                        await ctx.report_progress(progress=frame.index + 1, total=max_frames + 2)

                try:
                    from ai_hydro.analysis.inundation_3d import (
                        INUNDATION_3D_CAVEAT,
                        try_attach_merit_flowline,
                        write_inundation_3d_manifest,
                    )
                    from ai_hydro.mcp.map_events import push_inundation_3d_manifest

                    frame_payloads = [
                        {
                            "index": f.index,
                            "depth": f.depth,
                            "time_start": f.time_start,
                            "time_end": f.time_end,
                            "time_hr": f.time_hr,
                            "discharge_m3s": f.discharge_m3s,
                            "stage_m": f.stage_m,
                            "hydrograph_frame": f.index,
                        }
                        for f in frames
                    ]
                    try_attach_merit_flowline(stack, bounds_wgs84)
                    manifest_path = write_inundation_3d_manifest(
                        workspace,
                        prefix,
                        stack,
                        frame_payloads,
                        bounds_wgs84=bounds_wgs84,
                        caveat=INUNDATION_3D_CAVEAT,
                    )
                    push_inundation_3d_manifest(
                        layer_id=f"{prefix}_3d",
                        name=f"Flood 3D hydrograph ({len(frames)} frames)",
                        manifest_path=str(manifest_path),
                        bounds_wgs84=bounds_wgs84,
                        auto_zoom=False,
                        metadata={
                            "session_id": session_id,
                            "source": "HAND+SRC",
                            "tool": "map_flood_inundation_hydrograph",
                            "scope": scope_json,
                            "caveat": INUNDATION_CAVEAT,
                            "inundation_3d_caveat": INUNDATION_3D_CAVEAT,
                            "n_frames": str(len(frames)),
                        },
                    )
                except Exception as mesh_err:
                    log.warning("Hydrograph 3D manifest push failed (non-fatal): %s", mesh_err)
                    d["_3d_warning"] = str(mesh_err)
            except Exception as map_err:
                log.warning("Hydrograph map push failed (non-fatal): %s", map_err)
                d["_map_warning"] = str(map_err)

        session.put_result("inundation_hydrograph", "__legacy__", str(max_frames), d)
        await run_off_loop(session.commit)

        if ctx:
            await ctx.report_progress(progress=max_frames + 2, total=max_frames + 2)

        reminder = _sync_reminder(session_id)
        if reminder:
            d["_sync_required"] = reminder
        d = _post_run(
            "map_flood_inundation_hydrograph",
            session_id,
            d,
            inputs={
                "event_start_iso": event_start_iso,
                "max_frames": max_frames,
                "push_extent_polygons": push_extent_polygons,
                "manning_n": manning_n,
                "resolution": resolution,
            },
        )
        return d
    except Exception as e:
        log.error("map_flood_inundation_hydrograph failed: %s", e)
        return _tool_error_to_dict(e)


def _affine_from_bounds(bounds: list, shape: tuple[int, int]):
    """Build rasterio Affine from [west,south,east,north] bounds and array shape."""
    from rasterio.transform import from_bounds

    west, south, east, north = bounds
    rows, cols = shape
    return from_bounds(west, south, east, north, cols, rows)


# ============================================================================
# Tool: Curve Number Grid
# ============================================================================

@mcp.tool()
async def create_cn_grid(
    session_id: str | None = None,
    year: int = 2021,
    resolution: int = 30,
    create_map: bool = True,
    feature: "str | list | None" = None,
    geometry_geojson: str | None = None,
    product: str | None = None,
    soil_product: str | None = None,
    dual_hsg: str = "drained",
    ctx: Context | None = None,
) -> dict:
    """NRCS Curve Number grid: land cover x soil -> distributed CN.

    Region-routed data: land cover NLCD (CONUS) -> ESA WorldCover / Dynamic World (global), remapped
    onto NLCD classes so one TR-55 table applies; soil SSURGO (gNATSGO + Soil Data Access) -> POLARIS
    if SSURGO is unreachable -> ISRIC SoilGrids outside CONUS (group inferred from texture).
    `hsg_method` in the output says whether hydrologic soil groups were recorded or inferred.

    Requires delineate_watershed first. Returns CN stats, zone percentages, LULC and soil
    breakdowns and the served products under `data_provenance`; saves GeoTIFF / NetCDF / PNG / HTML.

    Parameters
    ----------
    session_id : str | None
        Auto-resolved from the chat context when omitted.
    year : int
        Land-cover year (default 2021); NLCD snaps to the nearest epoch.
    resolution : int
        Output resolution in metres (default 30).
    create_map : bool
        PNG + HTML visualisations.
    feature : str | None
        Feature id or name; omit for the active feature or session watershed.
    geometry_geojson : str, optional
        Override watershed geometry (GeoJSON string).
    product : str | None
        Pin land cover ("NLCD", "ESA_WORLDCOVER_STAC", "DYNAMIC_WORLD"); None = auto-route.
    soil_product : str | None
        Pin soil ("SSURGO", "POLARIS", "SOILGRIDS"); None = auto-route.
    dual_hsg : str
        "drained" (default) or "undrained": which condition of a SSURGO dual group (A/D, B/D, C/D)
        to map; the other condition's CN mean is returned too. Ignored for texture-based soil.
    """
    # C3: batch fan-out (async tool → asyncio concurrent gather)
    if isinstance(feature, list):
        return await _batch_feature_run(
            create_cn_grid, feature, _resolve_session(session_id, None),
            ctx=ctx, year=year, resolution=resolution, create_map=create_map,
            product=product, soil_product=soil_product, dual_hsg=dual_hsg,
        )
    try:
        session_id = _resolve_session(session_id, None)
        session = _ensure_session(session_id)

        _feature_id, _key, _cached, _geom = _feature_cache_resolve(
            session, "cn",
            {"year": year, "resolution": resolution,
             "product": product, "soil_product": soil_product,
             "dual_hsg": dual_hsg},
            feature, geometry_geojson,
        )
        if _cached is not None:
            return {**_cached, "_cache_hit": True, "feature_id": _feature_id,
                    "_workspace_dir": session.workspace_dir}

        watershed_geojson = _geom or _resolve_session_geometry(session_id, geometry_geojson)
        workspace = session.workspace_dir or str(aihydro_home() / "cache")

        if ctx:
            await ctx.report_progress(progress=0, total=7)

        from shapely.geometry import shape as _shape
        from ai_hydro.analysis.curve_number import (
            create_curve_number_grid_from_geometry as _fn,
        )

        watershed_shapely = _shape(watershed_geojson)
        cn_prefix = _canonical_prefix(session_id, "cn")
        # Subfolder name mirrors the canonical prefix for tidiness
        cn_folder = cn_prefix.replace("cn_", "cn_grid_", 1)
        output_dir = str(Path(workspace) / cn_folder)

        result = await run_off_loop(
            _fn,
            geometry=watershed_shapely,
            year=year,
            resolution=resolution,
            save_outputs=True,
            output_dir=output_dir,
            create_visualizations=create_map,
            output_prefix=cn_prefix,
            product=product,
            soil_product=soil_product,
            dual_hsg=dual_hsg,
        )

        if ctx:
            await ctx.report_progress(progress=7, total=7)

        stats = result.get("statistics", {})
        zones = result.get("cn_zones", {})
        lulc = result.get("lulc_stats", {})
        soil = result.get("soil_stats", {})
        file_paths = result.get("file_paths", {})
        ws_info = result.get("watershed_info", {})
        prov = result.get("data_provenance", {})
        basin_stats = result.get("basin_statistics") or {}

        # The canonical basis of the headline statistics (aihydro-watershed >= 0.4.5):
        # statistics.stats_basis only. basin_statistics.stats_basis and
        # data_provenance.cn_stats_basis describe the basin block and can differ (0.4.5
        # reports raster_extent here and basin_polygon there). "unknown" when absent.
        stats_basis = stats.get("stats_basis") or "unknown"
        # Basis of every other area-based field. Land-cover class codes and the soil
        # group shares / coverage / erodibility are taken over the raster, which covers
        # the basin's bounding box, so they include cells outside the polygon
        # ("raster_extent"). The class fractions and the CN zone shares are over the
        # polygon when the package says so. Dual-group CN means carry their own basis.
        field_bases = {
            "cn_mean / cn_median / cn_min / cn_max / cn_std / cn_p10..cn_p90 / percent_*_cn": stats_basis,
            "basin_statistics": basin_stats.get("stats_basis") or "unknown",
            "lulc_classes": "raster_extent",
            "lulc_class_fractions / open_water_fraction": lulc.get("fraction_basis")
            or prov.get("lulc_fraction_basis") or "unknown",
            "soil_group_percentages / hsg_coverage / kw_mean / pct_dual_hsg": "raster_extent",
            "cn_mean_drained / cn_mean_undrained": soil.get("cn_mean_basis") or "unknown",
        }

        data = {
            **stats,
            **zones,
            # Sealed alongside the headline fields: the polygon-masked CN statistics
            # (cn_mean_basin, cn_median_basin, cn_min_basin, cn_max_basin,
            # cn_cells_basin) and the one canonical statement of the basis.
            "basin_statistics": basin_stats,
            "stats_basis": stats_basis,
            "field_bases": field_bases,
            "quality_flags": list(result.get("quality_flags") or []),
            "quality_warnings": list(result.get("warnings") or []),
            "lulc_class_fractions": lulc.get("class_fractions"),
            "lulc_fraction_basis": lulc.get("fraction_basis"),
            "open_water_fraction": lulc.get("open_water_fraction"),
            "lulc_classes": lulc.get("classes", []),
            "soil_group_percentages": soil.get("soil_group_percentages", {}),
            # How the hydrologic group was obtained: "ssurgo_recorded" or
            # "texture_thresholds". SSURGO-only fields are None otherwise.
            "hsg_method": soil.get("hsg_method"),
            "dual_hsg_condition": soil.get("dual_hsg_condition"),
            "pct_dual_hsg": soil.get("pct_dual_hsg"),
            "cn_mean_undrained": soil.get("cn_mean_undrained"),
            "cn_mean_drained": soil.get("cn_mean_drained"),
            "hsg_coverage": soil.get("hsg_coverage"),
            "kw_mean": soil.get("kw_mean"),
            "soil_fallback_reason": prov.get("soil_fallback_reason"),
            "lulc_year": prov.get("lulc_year", year),
            "area_km2": ws_info.get("area_km2"),
            "files_saved": list(file_paths.values()),
            # Which products actually served the data (auto-routed or pinned).
            "landcover_product": prov.get("landcover_product"),
            "soil_product": prov.get("soil_product"),
            "region": prov.get("region"),
            "product": prov.get("landcover_product"),
            "source": prov.get("landcover_source"),
        }

        d = {
            "data": data,
            "meta": {
                "tool": "ai_hydro.analysis.curve_number.create_curve_number_grid_from_geometry",
                "params": {"year": year, "resolution": resolution,
                           "create_map": create_map,
                           "product": product, "soil_product": soil_product,
                           "dual_hsg": dual_hsg},
                "data_provenance": prov,
            },
        }
        # Citation keys reflect the served products where known.
        _cn_citations = [
            c for c in [
                (prov.get("landcover_product") or "nlcd").lower(),
                (prov.get("soil_product") or "polaris").lower(),
            ] if c
        ]
        await run_off_loop(_feature_cache_store, session, "cn", _feature_id, _key, d,
                             citations=_cn_citations)
        d["feature_id"] = _feature_id
        d["_files_saved"] = list(file_paths.values())

        # Push CN raster tile to map (non-fatal)
        try:
            cn_array = result.get("cn_array")
            cn_bounds = result.get("bounds")
            cn_crs = result.get("crs", "")
            if cn_array is not None and cn_bounds is not None:
                from ai_hydro.mcp.map_events import push_raster_layer
                from ai_hydro.analysis.plots import plot_raster_tile
                bounds_wgs84 = _bounds_to_wgs84(
                    list(cn_bounds) if not isinstance(cn_bounds, list) else cn_bounds,
                    cn_crs,
                )
                tile_result = plot_raster_tile(
                    array=cn_array,
                    bounds_wgs84=bounds_wgs84,
                    output_dir=output_dir,
                    name=cn_prefix,
                    colormap="YlOrRd",
                )
                if tile_result:
                    tile_path, tile_bounds = tile_result
                    push_raster_layer(
                        layer_id=cn_prefix,
                        name=f"Curve Number: {session.canonical_id if hasattr(session, 'canonical_id') else session_id}",
                        png_path=tile_path,
                        bounds_wgs84=tile_bounds,
                        colormap="YlOrRd",
                        opacity=0.70,
                        auto_zoom=False,
                        metadata={"session_id": session_id,
                                  "source": f"{prov.get('landcover_product') or 'NLCD'} + "
                                            f"{prov.get('soil_product') or 'POLARIS'}"},
                    )
        except Exception as _map_err:
            log.debug("CN grid map push failed (non-fatal): %s", _map_err)

        reminder = _sync_reminder(session_id)
        if reminder:
            d["_sync_required"] = reminder
        return d

    except Exception as e:
        log.error("create_cn_grid failed: %s", e)
        return _tool_error_to_dict(e)


# ============================================================================
# Tool: Forcing Data
# ============================================================================

@mcp.tool()
async def fetch_forcing_data(
    start_date: str,
    end_date: str,
    session_id: str | None = None,
    variables: list[str] | None = None,
    feature: "str | list | None" = None,
    geometry_geojson: str | None = None,
    product: str | None = None,
    ctx: Context | None = None,
) -> dict:
    """Basin-averaged daily forcing; the only tool that fills the session `forcing` slot.

    Routed via aihydro-data: CONUS GridMET (pr, tmmx, tmmn, srad, vs, rmax, rmin, pet, erc);
    North America Daymet / ERA5-Land; global CHIRPS (precipitation) and ERA5-Land (temperature,
    PET). Region routing and fallback are automatic; `product` pins a dataset.

    Requires delineate_watershed or delineate_watershed_from_point first, or geometry_geojson.

    Parameters
    ----------
    start_date, end_date : str (required)
        YYYY-MM-DD.
    session_id : str | None
        Auto-resolved from the chat context when omitted.
    variables : list[str], optional
        Routable (default, global): [pr, tmmx, tmmn, pet]. CONUS-only, added in CONUS: srad, vs,
        sph, rmax, rmin, erc.
    product : str | None
        Family ("GRIDMET", "ERA5L", "DAYMET", "CHIRPS", "IMERG") applies to all variables; a full
        id (e.g. "ERA5L_PRECIP") applies to precipitation only. Default: auto.
    geometry_geojson : str, optional
        Raw GeoJSON string overriding the watershed geometry.
    feature : str | list | None
        Feature id/name, or a list for batch fan-out.

    Returns dict with `data` (per-variable mean arrays), `product`, `source` (what actually served
    the data), `feature_id`, `_data_file` pointer.
    """
    # C3: batch fan-out
    if isinstance(feature, list):
        return await _batch_feature_run(
            fetch_forcing_data, feature, _resolve_session(session_id, None),
            ctx=ctx, start_date=start_date, end_date=end_date,
            variables=variables, product=product,
        )
    try:
        session_id = _resolve_session(session_id, None)
        from ai_hydro.session import HydroSession as _HS2
        session = _HS2.load(session_id)

        # ── Geometry: resolve from feature registry or session ─────────────
        # @feature_tool handles feature resolution + cache internally.
        # If an agent accidentally passes the USGS gauge id as feature= before
        # any feature is registered, treat it as the session watershed. This is
        # the common user intent and avoids a confusing FEATURE_NOT_FOUND.
        _feature_arg = feature
        try:
            _site_id = str(getattr(session, "site_id", "") or getattr(session, "gauge_id", ""))
            _feature_count = len(session.list_features())
            if isinstance(feature, str) and _site_id and feature.strip() == _site_id and _feature_count == 0:
                _feature_arg = None
        except Exception:
            pass
        # A feature that is named must be registered: an unknown id is a refusal on both the
        # kernel and the manual path (never the session's basin under another name).
        if isinstance(_feature_arg, str) and _feature_arg.strip():
            _, _ferr = _resolve_registered_feature(session, _feature_arg)
            if _ferr:
                return _ferr
        from ai_hydro.data.forcing import forcing_kernel as _fk
        _use_kernel = _fk is not None and not geometry_geojson and _feature_arg is not None

        if _use_kernel:
            # Phase B: @feature_tool handles resolve → cache → store → commit
            if ctx:
                await ctx.report_progress(progress=0, total=2)
                set_progress_sink(progress_sink_for(ctx))     # per-chunk progress from the worker

            result_envelope: dict = await run_off_loop(
                _fk,
                store=session,
                feature=_feature_arg,
                start_date=start_date,
                end_date=end_date,
                variables=variables,
                product=product,
            )

            if ctx:
                await ctx.report_progress(progress=2, total=2)

            _feature_id = result_envelope.get("feature_id", "__unknown__")
            _is_cache_hit = result_envelope.get("_cache_hit", False)
            d_data = result_envelope.get("data", {})

            if _is_cache_hit:
                # Cache hit: arrays already on disk from first compute
                compact = _strip_forcing_arrays(d_data)
                return {
                    "data": compact,
                    "meta": result_envelope.get("meta", {}),
                    "_cache_hit": True,
                    "feature_id": _feature_id,
                    "product": d_data.get("product", "unknown"),
                    "source":  d_data.get("source",  "unknown"),
                    "_note": "Forcing data already cached. Full daily arrays on disk.",
                }

            # First compute: write large arrays to disk, update stored result
            saved = _workspace_write(
                session_id, _canonical_fname(session_id, "forcing", "json"), d_data
            )
            if saved:
                d_data["_data_file"] = saved
                # Update the cached envelope to include _data_file pointer
                from aihydro_core.primitives.hashing import param_hash as _ph2
                _params_key = _ph2({
                    "start_date": start_date,
                    "end_date": end_date,
                    "variables": sorted(variables) if variables else None,
                    "product": product,
                })
                _stored = session.get_result("forcing", _feature_id, _params_key) or result_envelope
                if "data" in _stored:
                    _stored["data"]["_data_file"] = saved
                session.put_result("forcing", _feature_id, _params_key, _stored)
                await run_off_loop(session.commit)

        else:
            # Fallback: geometry_geojson override or kernel unavailable
            # Use the manual pattern so geometry_geojson works correctly.
            _forcing_params = {
                "start_date": start_date,
                "end_date": end_date,
                "variables": sorted(variables) if variables else None,
                "product": product,
            }
            _feature_id, _params_key, _cached, _geom = _feature_cache_resolve(
                session, "forcing", _forcing_params, _feature_arg, geometry_geojson,
            )
            if _cached is not None:
                compact = _strip_forcing_arrays(_cached.get("data", {}))
                return {
                    "data": compact,
                    "meta": _cached.get("meta", {}),
                    "_cache_hit": True,
                    "feature_id": _feature_id,
                    "product": _cached.get("data", {}).get("product", "unknown"),
                    "source":  _cached.get("data", {}).get("source",  "unknown"),
                    "_note": "Forcing data already cached. Full daily arrays on disk.",
                }

            watershed_geojson = _geom or _resolve_session_geometry(session_id, geometry_geojson)
            if ctx:
                await ctx.report_progress(progress=0, total=2)

            from ai_hydro.data.forcing import fetch_forcing_data_routed as _fn
            if ctx:
                set_progress_sink(progress_sink_for(ctx))
            result = await run_off_loop(
                _fn, watershed_geojson=watershed_geojson,
                start_date=start_date, end_date=end_date,
                variables=variables, product=product,
            )
            d = _result_to_dict(result)
            if ctx:
                await ctx.report_progress(progress=2, total=2)

            saved = _workspace_write(
                session_id, _canonical_fname(session_id, "forcing", "json"), d["data"]
            )
            if saved:
                d["data"]["_data_file"] = saved
            await run_off_loop(_feature_cache_store, session, "forcing", _feature_id, _params_key, d,
                                 citations=["gridmet", "chirps", "era5"])
            d_data = d["data"]

        # ── Build compact response ─────────────────────────────────────────
        compact = _strip_forcing_arrays(d_data)
        if d_data.get("_data_file"):
            compact["_data_file"] = d_data["_data_file"]

        resp: dict = {
            "data": compact,
            "meta": result_envelope.get("meta", {}) if _use_kernel else d.get("meta", {}),
            "feature_id": _feature_id,
            "product": d_data.get("product", "unknown"),
            "source":  d_data.get("source",  "unknown"),
            "_file_saved": d_data.get("_data_file"),
            "_note": (
                f"Forcing data ({compact.get('n_days', '?')} records, "
                f"{len(compact.get('variables', []))} variables) "
                f"saved to {d_data.get('_data_file') or 'session'}. "
                "Raw daily arrays are NOT in the session JSON or this response "
                "— load from _data_file when needed."
            ),
        }
        # Substitution/failure record at the top of the response (D11): a variable that was asked
        # for and not served, and any provider warning, must not be recoverable only from the file.
        if d_data.get("_warnings"):
            resp["_warnings"] = d_data["_warnings"]
        if d_data.get("variables_failed"):
            resp["variables_failed"] = d_data["variables_failed"]
            resp["forcing_complete"] = False
        elif "forcing_complete" in d_data:
            resp["forcing_complete"] = d_data["forcing_complete"]
        reminder = _sync_reminder(session_id)
        if reminder:
            resp["_sync_required"] = reminder
        return resp
    except Exception as e:
        log.error("fetch_forcing_data failed: %s", e)
        return _tool_error_to_dict(e)


# ============================================================================
# Tool: CAMELS-US Catchment Attributes
# ============================================================================

@mcp.tool()
def fetch_camels_us(
    session_id: str | None = None,
    gauge_id: str | None = None,
    gauge_ids: list[str] | None = None,
) -> dict:
    """
    CAMELS-US static catchment attributes (671 minimally-disturbed CONUS
    gauges). Single gauge via ``gauge_id`` (cached in session) OR bulk via
    ``gauge_ids`` (list, [] = all 671; saved to workspace).
    Returns ~60 attributes in the flat ``attributes`` dict, plus
    ``attribute_group_index`` (topography/climate/hydrology/soil/vegetation/
    geology -> attribute names). Citation: Addor et al. (2017), HESS 21.
    session_id : str | None (optional from Wave 3) — auto-resolved from chat context.
    """
    try:
        import math

        session_id = _resolve_session(session_id, None)
        from ai_hydro.session import HydroSession
        session = HydroSession.load(session_id)

        # ── Cached single-gauge answer: decided BEFORE the dataset is loaded ──
        # (loading all 671 gauges took 29.6 s for a cache hit). A slot is this request's
        # answer only for the same gauge; an explicit gauge_id for another basin recomputes.
        if gauge_ids is None and session.camels is not None:
            _slot = session.camels.get("data", {}) or {}
            _asked = None
            if gauge_id:
                try:
                    _asked = _validate_usgs_gauge_id(gauge_id).zfill(8)
                except Exception:
                    _asked = str(gauge_id).strip().zfill(8)
            if _asked is None or str(_slot.get("gauge_id", "")).zfill(8) == _asked:
                return {
                    "data": _slot,
                    "meta": session.camels.get("meta", {}),
                    "_cached": True,
                }

        try:
            import pygeohydro as gh
        except ImportError:
            return {
                "error": True,
                "code": "DEPENDENCY_ERROR",
                "message": "pygeohydro is required to fetch CAMELS-US attributes.",
                "recovery": "pip install aihydro-tools[data]",
            }

        _META = {
            "tool":     "fetch_camels_us",
            "source":   "CAMELS-US via pygeohydro.get_camels()",
            "citation": (
                "Addor, N., Newman, A. J., Mizukami, N., & Clark, M. P. (2017). "
                "The CAMELS data set: catchment attributes and meteorology for "
                "large-sample studies. Hydrology and Earth System Sciences, 21."
            ),
        }

        GROUPS: dict[str, list[str]] = {
            "topography": ["elev_mean", "slope_mean", "area_gages2", "area_geospa_fabric"],
            "climate":    ["p_mean", "pet_mean", "aridity", "frac_snow", "p_seasonality",
                          "high_prec_freq", "high_prec_dur", "low_prec_freq", "low_prec_dur"],
            "hydrology":  ["q_mean", "runoff_ratio", "stream_elas", "slope_fdc",
                          "baseflow_index", "hfd_mean", "q5", "q95"],
            "soil":       ["soil_depth_pelletier", "soil_depth_statsgo", "soil_porosity",
                          "soil_conductivity", "max_water_content",
                          "sand_frac", "silt_frac", "clay_frac"],
            "vegetation": ["frac_forest", "lai_max", "lai_diff", "gvf_max", "gvf_diff"],
            "geology":    ["geol_1st_class", "glim_1st_class_frac", "geol_2nd_class",
                          "carbonate_rocks_frac", "geol_porostiy", "geol_permeability"],
        }

        def _row_to_attrs(row) -> dict:
            out: dict = {}
            for col, val in row.items():
                if col == "geometry":
                    continue
                try:
                    v = float(val)
                    out[col] = None if math.isnan(v) else round(v, 6)
                except (TypeError, ValueError):
                    out[col] = str(val) if val is not None else None
            return out

        def _group(attrs: dict) -> dict:
            # Names only: the values live once, in the flat ``attributes``. (They used to be
            # returned twice, ~2x the payload, in a result that is also sealed into the run log.)
            return {
                grp: [k for k in keys if k in attrs]
                for grp, keys in GROUPS.items()
            }

        # ── Fetch the full dataset once ────────────────────────────────
        attr_df, _ = gh.get_camels()
        idx_list = [str(i).zfill(8) for i in attr_df.index]

        # ── MULTI-GAUGE MODE ───────────────────────────────────────────
        if gauge_ids is not None:
            targets = (
                idx_list if len(gauge_ids) == 0          # [] → all 671
                else [g.strip().zfill(8) for g in gauge_ids]
            )
            gauges_out: dict = {}
            not_found: list[str] = []
            for gid in targets:
                if gid not in idx_list:
                    not_found.append(gid)
                    gauges_out[gid] = {"in_camels": False, "attributes": {}, "attribute_group_index": {}}
                else:
                    row = attr_df.iloc[idx_list.index(gid)]
                    attrs = _row_to_attrs(row)
                    gauges_out[gid] = {
                        "in_camels":        True,
                        "n_attributes":     len(attrs),
                        "attributes":       attrs,
                        "attribute_group_index": _group(attrs),
                    }

            data = {
                "mode":          "multi",
                "n_requested":   len(targets),
                "n_found":       len(targets) - len(not_found),
                "not_in_camels": not_found,
                "gauges":        gauges_out,
            }
            saved = _workspace_write(session_id, "camels_multi.json", data)
            resp: dict = {
                "data": data,
                "meta": _META,
                "_file_saved": saved,
                "_note": (
                    f"CAMELS-US: {data['n_found']}/{data['n_requested']} gauges found. "
                    f"Attributes saved to workspace as camels_multi.json."
                    + (f" Not in CAMELS: {not_found}" if not_found else "")
                ),
            }
            reminder = _sync_reminder(session_id)
            if reminder:
                resp["_sync_required"] = reminder
            return resp

        # ── SINGLE-GAUGE MODE ──────────────────────────────────────────
        usgs_gauge_id = _resolve_usgs_gauge(session_id, gauge_id, session)
        gauge_norm = usgs_gauge_id.zfill(8)

        if gauge_norm not in idx_list:
            return {
                "data": {
                    "gauge_id":        usgs_gauge_id,
                    "in_camels":       False,
                    "attributes":      {},
                    "n_camels_gauges": len(idx_list),
                },
                "meta": _META,
                "_note": (
                    f"Gauge {usgs_gauge_id} is not in the CAMELS-671 benchmark set. "
                    "Use extract_geomorphic_parameters + extract_hydrological_signatures "
                    "to derive equivalent attributes from DEM and streamflow."
                ),
            }

        row = attr_df.iloc[idx_list.index(gauge_norm)]
        attrs = _row_to_attrs(row)
        data = {
            "gauge_id":         usgs_gauge_id,
            "in_camels":        True,
            "n_attributes":     len(attrs),
            "attributes":       attrs,
            "attribute_group_index": _group(attrs),
        }
        d = {"data": data, "meta": _META}
        _session_store(session_id, "camels", d, tool_name="fetch_camels_us")
        saved = _workspace_write(session_id, f"camels_{usgs_gauge_id}.json", data)
        d["_file_saved"] = saved
        d["_note"] = (
            f"CAMELS-US: {len(attrs)} attributes for gauge {usgs_gauge_id} "
            "(topography, climate, hydrology, soil, vegetation, geology). "
            "Cached in session slot 'camels'. Saved to workspace."
        )
        reminder = _sync_reminder(session_id)
        if reminder:
            d["_sync_required"] = reminder
        return d

    except Exception as e:
        log.error("fetch_camels_us failed: %s", e)
        return _tool_error_to_dict(e)


# ============================================================================
# Tool: Library Reference (gotchas, field mappings, code patterns)
# ============================================================================


def _daily_streamflow_problem(data, slot, tool: str):
    """Refuse a streamflow slot that is not a daily series (tool audit D12).

    The baseflow filter, flow-duration curve, annual maxima and 7Q10 are daily-series statistics:
    run on 15-minute samples they return a number (BFI 0.99) that means nothing. A slot is refused
    when it declares ``interval`` other than "daily", or - whatever it declares - when the median
    spacing of its dates is below one day. Returns an error dict, or None when the series is daily
    (or carries nothing to check).
    """
    declared = None
    for src in (data, slot, slot.get("data") if isinstance(slot, dict) else None):
        if isinstance(src, dict) and src.get("interval") is not None:
            declared = src.get("interval")
            break
    step_s = None
    dates = data.get("dates") if isinstance(data, dict) else None
    if isinstance(dates, (list, tuple)) and len(dates) > 2:
        try:
            import numpy as _np
            import pandas as _pd
            t = _pd.to_datetime(_pd.Series(list(dates[:5000])), errors="coerce").dropna()
            if len(t) > 2:
                step_s = float(_np.median(_np.diff(t.values).astype("timedelta64[s]").astype(float)))
        except Exception:
            step_s = None
    sub_daily = step_s is not None and 0 < step_s < 20 * 3600
    if (declared is not None and declared != "daily") or sub_daily:
        return {
            "error": True,
            "code": "STREAMFLOW_NOT_DAILY",
            "message": (f"{tool} works on a daily series, but the streamflow in this session is "
                        f"interval={declared!r} with a median step of "
                        f"{'unknown' if step_s is None else f'{step_s:.0f} s'}. Running it would apply a "
                        "daily-calibrated method to sub-daily samples and return a number that looks valid."),
            "recovery": "fetch_streamflow_data(..., interval='daily') (USGS daily mean values), "
                        "or aggregate to daily means explicitly before analysis.",
            "next_tools": ["fetch_streamflow_data"],
            "interval": declared,
            "median_step_s": step_s,
        }
    return None


def _load_daily_streamflow(session, tool: str, *, min_len: int = 2, scan_fallback: bool = False):
    """The ONE place a daily-series statistic reads the session's streamflow (tool audit D12).

    Returns ``(q, data, error)``: ``q`` the float array, ``data`` the slot's data dict (arrays reloaded
    from ``_data_file`` when the session shed them), ``error`` a structured refusal dict or None:
    ``MISSING_PREREQUISITES`` (no slot), ``INVALID_STREAMFLOW`` (no usable array) or
    ``STREAMFLOW_NOT_DAILY`` (sub-daily, see :func:`_daily_streamflow_problem`). Used by
    separate_baseflow, compute_flow_duration_curve and compute_flood_frequency;
    extract_hydrological_signatures applies the same guard to the series it consumes.
    """
    import numpy as np
    if not session.streamflow:
        return None, None, {
            "error": True, "code": "MISSING_PREREQUISITES",
            "message": "No streamflow data in session. Run fetch_streamflow_data first.",
            "recovery": "fetch_streamflow_data(session_id, gauge_id)",
            "next_tools": ["fetch_streamflow_data", "data_fetch"],
        }
    sf = session.streamflow
    data = sf.get("data", sf) if isinstance(sf, dict) else sf
    # The session strips arrays >50 elements; the real array lives in the file `_data_file` points at.
    if isinstance(data, dict) and "q_cms" not in data:
        data_file = (data.get("_data_file")
                     or (sf.get("_data_file") if isinstance(sf, dict) else None)
                     or (sf.get("data", {}) if isinstance(sf, dict) else {}).get("_data_file"))
        if data_file:
            try:
                import json as _json
                with open(data_file) as _f:
                    data = _json.load(_f)
            except Exception as _exc:
                log.warning("Failed to reload streamflow from %s: %s", data_file, _exc)
    q = None
    # q_cms FIRST (the canonical key); all are arrays of floats, never a string that masquerades as one.
    FLOW_KEYS = ("q_cms", "discharge_cms", "flow_cms", "streamflow", "q")
    for key in FLOW_KEYS:
        v = data.get(key) if isinstance(data, dict) else None
        if isinstance(v, (list, tuple)) and len(v) > 1:
            try:
                q = np.asarray(v, dtype=float)
                break
            except (TypeError, ValueError):
                continue
    if q is None and scan_fallback:
        for k, v in (data.items() if isinstance(data, dict) else []):
            if isinstance(v, (str, bytes, dict)) or not isinstance(v, (list, tuple)) or len(v) < 10:
                continue
            try:
                q = np.asarray(v, dtype=float)
                log.info("%s: using fallback key %r as flow array", tool, k)
                break
            except (TypeError, ValueError):
                continue
    if q is None or len(q) < min_len:
        return None, data, {
            "error": True, "code": "INVALID_STREAMFLOW",
            "message": (f"Could not extract a usable flow array from session.streamflow. Looked for keys "
                        f"{FLOW_KEYS}; found {sorted(data.keys()) if isinstance(data, dict) else type(data).__name__}."),
            "recovery": "Re-run fetch_streamflow_data and confirm a 'q_cms' array is present.",
            "next_tools": ["fetch_streamflow_data"],
        }
    not_daily = _daily_streamflow_problem(data, sf, tool)
    if not_daily:
        return None, data, not_daily
    return q, data, None


@mcp.tool()
def separate_baseflow(
    session_id: str | None = None,
    method: str = "lyne_hollick",
    alpha: float = 0.925,
    n_passes: int = 3,
) -> dict:
    """
    Separate baseflow from streamflow via digital filter. Writes daily series
    + BFI to session.baseflow. Requires fetch_streamflow_data first.

    'lyne_hollick' is the Ladson et al. (2013) recipe CAMELS used (aihydro-watershed 0.2.0):
    alpha 0.925, forward-backward-forward passes, 30-day reflection, quick flow subtracted only
    where positive. Its BFI differs from earlier versions (01031500: 0.36 before, 0.445 now). A
    series of 30 days or fewer is refused (SERIES_TOO_SHORT_FOR_BASEFLOW); one of 31-364 days is
    computed but biased low by the filter start-up, and the result carries ``warmup_bias``.

    Parameters
    ----------
    session_id : str | None (optional from Wave 3)
        Research session identifier. Auto-resolved from chat context when omitted.
    method : str
        'lyne_hollick' (default, recursive filter) | 'ukih' (UK Institute of
        Hydrology 5-day smoothed-minimum, non-parametric).
    alpha : float
        Lyne-Hollick filter parameter (0.9-0.95, default 0.925). Ignored for ukih.
    n_passes : int
        Number of forward/backward passes (1 or 3, default 3). Ignored for ukih.
    """
    try:
        from ai_hydro.session import HydroSession
        from ai_hydro.analysis.baseflow import lyne_hollick, ukih, compute_bfi
        import numpy as np

        session_id = _resolve_session(session_id, None)
        session = HydroSession.load(session_id)
        q, data, _err = _load_daily_streamflow(session, "separate_baseflow", min_len=10, scan_fallback=True)
        if _err:
            return _err

        method = method.lower()
        warmup_bias = None
        if method == "lyne_hollick":
            from aihydro_watershed.signatures.baseflow import LH_N_REFLECT, warmup_bias_disclosure
            if len(q) <= LH_N_REFLECT:
                return {
                    "error": True,
                    "code": "SERIES_TOO_SHORT_FOR_BASEFLOW",
                    "message": (
                        f"The streamflow series has {len(q)} days; the Lyne-Hollick filter (Ladson et al. 2013 "
                        f"recipe) needs more than {LH_N_REFLECT} days (its reflection length) and refuses "
                        "anything shorter."
                    ),
                    "recovery": "Fetch a longer record, or use method='ukih'. A record under 365 days still "
                                "gives a BFI biased low by the filter start-up; use at least one full year.",
                    "n_days": int(len(q)),
                    "teaching_error": {
                        "rule": "baseflow_filter_needs_a_warmup_record",
                        "explanation": (
                            "The filter starts from an assumed quick flow and reflects the first and last "
                            f"{LH_N_REFLECT} days to absorb that start-up. With {LH_N_REFLECT} days or fewer "
                            "there is nothing left to separate, so no BFI is returned rather than a meaningless one."
                        ),
                        "how_to_fix": (
                            "1. fetch_streamflow_data(...) over a longer period (a full year or more);\n"
                            "2. then call separate_baseflow again."
                        ),
                    },
                }
            warmup_bias = warmup_bias_disclosure(len(q))      # 31-364 days: biased low, say so
            import warnings as _w
            from aihydro_watershed.signatures.baseflow import WarmupBiasWarning
            # catch_warnings swaps the process-global filter list: concurrent users would restore each
            # other's saved state, so every use in this module goes through one lock.
            with _WARNINGS_LOCK, _w.catch_warnings():
                _w.simplefilter("ignore", WarmupBiasWarning)  # disclosed in the result instead
                bf = lyne_hollick(q, alpha=alpha, n_passes=n_passes)
        elif method == "ukih":
            bf = ukih(q)
        else:
            return {
                "error": True,
                "code": "UNKNOWN_METHOD",
                "message": f"Unknown method '{method}'. Choose 'lyne_hollick' or 'ukih'.",
            }

        bfi = compute_bfi(q, bf)
        result = {
            "method": method,
            "alpha": alpha if method == "lyne_hollick" else None,
            "n_passes": n_passes if method == "lyne_hollick" else None,
            "n_days": int(len(q)),
            "bfi": round(float(bfi), 4),
            "baseflow_mean_cms": round(float(np.nanmean(bf)), 4),
            "total_flow_mean_cms": round(float(np.nanmean(q)), 4),
            "baseflow_series_length": len(bf),
            "_note": "Full baseflow series stored in session.baseflow.baseflow_series (not returned inline — context-window protection).",
        }
        if method == "lyne_hollick":
            result["kernel"] = "lyne_hollick_ladson2013"
        if warmup_bias:
            result["warmup_bias"] = warmup_bias
        result.update(session.identity_note())
        session.set("baseflow", {
            "data": {
                "bfi": bfi,
                "method": method,
                "baseflow_series": bf.tolist(),
                "total_flow_series": q.tolist(),
                "n_days": len(q),
            },
            "meta": {
                "tool": "separate_baseflow",
                "method": method,
                "alpha": alpha,
                "n_passes": n_passes,
                **({"kernel": "lyne_hollick_ladson2013"} if method == "lyne_hollick" else {}),
                **({"warmup_bias": warmup_bias} if warmup_bias else {}),
            },
        })
        session.save()

        return result
    except Exception as e:
        log.error("separate_baseflow failed: %s", e)
        return _tool_error_to_dict(e)


@mcp.tool()
def compute_flow_duration_curve(session_id: str | None = None, year_start_month: int | None = None) -> dict:
    """
    Compute the flow-duration curve, standard percentile flows, and the 7Q10
    design low flow from streamflow in the session. Writes session.flow_duration.
    Requires fetch_streamflow_data (or data_fetch streamflow) first.

    Returns percentile flows under the hydrologic convention (Qxx = discharge
    equalled or exceeded xx% of the time, so Q95 is a low flow and Q5 a high
    flow), the FDC mid-section slope (flashiness; the CAMELS attributes v2.0 slope_fdc definition
    since aihydro-watershed 0.2.0), and 7Q10 when ≥10 years
    of daily data are present.

    Parameters
    ----------
    session_id : str | None (optional)
        Research session identifier. Auto-resolved from chat context when omitted.
    year_start_month : int | None
        None (default): the 7Q10 uses the USGS climatic year (1 Apr-31 Mar). 1-12: a year starting that
        month, labelled by the year it begins (Southern Hemisphere, monsoon regimes).
    """
    try:
        from ai_hydro.session import HydroSession
        from ai_hydro.analysis.flow_duration import flow_duration_curve, seven_q10
        import numpy as np

        session_id = _resolve_session(session_id, None)
        session = HydroSession.load(session_id)
        q, data, _err = _load_daily_streamflow(session, "compute_flow_duration_curve")
        if _err:
            return _err

        dates = data.get("dates") if isinstance(data, dict) else None

        fdc = flow_duration_curve(q)
        low = (seven_q10(q, dates=dates, year_type="custom_year", year_start_month=year_start_month)
               if year_start_month is not None else seven_q10(q, dates=dates))

        # Persist full curve + summary to the session; return a compact summary.
        session.set("flow_duration", {
            "data": {
                "percentile_flows": fdc["percentile_flows"],
                "slope_fdc": fdc["slope_fdc"],
                "seven_q10": low["seven_q10"],
                "annual_7day_min": low["annual_7day_min"],
                "exceedance_prob": fdc["exceedance_prob"],
                "sorted_flows": fdc["sorted_flows"],
                "n_days": fdc["n_days"],
            },
            "meta": {"tool": "compute_flow_duration_curve",
                     "low_flow_method": low["method"],
                     "n_years": low["n_years"],
                     "low_flow_year_type": low.get("year_type"),
                     "low_flow_year_convention": low.get("year_convention"),
                     "low_flow_years": low.get("years"),
                     "low_flow_excluded_years": low.get("excluded_years", []),
                     "min_year_fraction": low.get("min_fraction"),
                     "min_window_fraction": low.get("min_window_fraction")},
        })
        session.save()

        result = {
            **session.identity_note(),
            "percentile_flows": fdc["percentile_flows"],
            "slope_fdc": round(fdc["slope_fdc"], 4) if fdc["slope_fdc"] == fdc["slope_fdc"] else None,
            "seven_q10_cms": low["seven_q10"],
            "n_days": fdc["n_days"],
            "n_years_for_7q10": low["n_years"],
            "low_flow_note": low["note"],
            "low_flow_year_type": low.get("year_type"),
            "low_flow_year_convention": low.get("year_convention"),
            "low_flow_years": low.get("years"),
            "low_flow_excluded_years": low.get("excluded_years", []),
            "low_flow_windows_per_year": low.get("windows_per_year"),
            "_note": "Full FDC (exceedance_prob + sorted_flows) stored in session.flow_duration.",
            "next_steps": [
                {"tool": "compute_flood_frequency",
                 "rationale": "Pair the low-flow FDC with high-flow return periods."},
                {"tool": "extract_hydrological_signatures",
                 "rationale": "Place these percentile flows in the full signature set."},
            ],
        }
        return result
    except Exception as e:
        log.error("compute_flow_duration_curve failed: %s", e)
        return _tool_error_to_dict(e)


@mcp.tool()
def compute_flood_frequency(
    session_id: str | None = None,
    distribution: str = "gumbel",
    method: str = "mle",
    year_type: str = "water_year",
    min_year_fraction: float | None = None,
    year_start_month: int | None = None,
) -> dict:
    """
    Estimate design floods (return periods) from streamflow in the session via
    flood frequency analysis. Extracts annual maxima, fits a distribution, and
    returns return levels for 2–500 yr with bootstrap confidence intervals.
    Writes session.flood_frequency. Requires fetch_streamflow_data first and
    ≥10 years of daily data for a meaningful fit.

    The series is the annual maximum of DAILY MEAN discharge, not the instantaneous
    peak of Bulletin 17C, so levels are daily-mean levels. Years are water years
    (1 Oct-30 Sep); a year with under 95% of its days observed (engineering default)
    is excluded and listed in ``excluded_years``.

    Parameters
    ----------
    session_id : str | None (optional)
        Research session identifier. Auto-resolved from chat context when omitted.
    distribution : str
        'gumbel' (default, classic EV1 for annual-max floods) | 'gev'
        (Generalised Extreme Value) | 'lp3' (Log-Pearson III by method of moments on
        the logs; NOT Bulletin 17C: no EMA, regional skew or low-outlier screening).
    method : str
        'mle' (default; maximum likelihood) | 'mom' (method of moments).
        Ignored for lp3 (always method-of-moments on logs).
    year_type : str
        'water_year' (default) | 'calendar_year'.
    min_year_fraction : float | None
        Smallest observed fraction of a year's days for the year to count
        (default 0.95).
    year_start_month : int | None
        1-12: a year starting that month (label = start year); overrides year_type.
    """
    try:
        from ai_hydro.session import HydroSession
        from ai_hydro.analysis.flood_frequency import annual_maxima, flood_frequency
        import numpy as np

        session_id = _resolve_session(session_id, None)
        session = HydroSession.load(session_id)
        q, data, _err = _load_daily_streamflow(session, "compute_flood_frequency")
        if _err:
            return _err

        dates = data.get("dates") if isinstance(data, dict) else None
        if year_start_month is not None:
            year_type = "custom_year"
        am = annual_maxima(q, dates=dates, year_type=year_type, min_fraction=min_year_fraction,
                           year_start_month=year_start_month,
                           window=(data.get("start_date"), data.get("end_date"))
                           if isinstance(data, dict) else None)
        if am["n_years"] < 5:
            return {
                "error": True,
                "code": "INSUFFICIENT_RECORD",
                "message": f"Only {am['n_years']} complete {am['year_type']}s of annual maxima; need ≥5 (≥10 recommended). "
                           f"{len(am['excluded_years'])} year(s) were excluded as incomplete.",
                "excluded_years": am["excluded_years"],
                "recovery": "Fetch a longer streamflow record (≥10 years) before flood frequency analysis"
                            + (", or, if the excluded years are only slightly incomplete, lower min_year_fraction "
                               "(default 0.95; a year with a missing flood season understates its maximum)."
                               if am["excluded_years"] else "."),
                "next_tools": ["fetch_streamflow_data"],
            }

        ffa = flood_frequency(am["annual_max"], dist=distribution, method=method)

        session.set("flood_frequency", {
            "data": {
                "annual_max": am["annual_max"],
                "years": am["years"],
                "return_levels": ffa["return_levels"],
                "params": ffa["params"],
                "plotting_positions": ffa["plotting_positions"],
            },
            "meta": {"tool": "compute_flood_frequency",
                     "dist": ffa["dist"], "method": ffa["method"],
                     "n_years": ffa["n_years"],
                     "year_type": am["year_type"], "year_convention": am["year_convention"],
                     "statistic": am["statistic"], "min_year_fraction": am["min_fraction"],
                     "excluded_years": am["excluded_years"]},
        })
        session.save()

        # Compact summary: headline return levels, full table in session.
        headline = {f"Q{int(r['return_period'])}": r["value"]
                    for r in ffa["return_levels"]
                    if r["return_period"] in (2, 10, 100)}
        return {
            **session.identity_note(),
            "distribution": ffa["dist"],
            "method": ffa["method"],
            "n_years": ffa["n_years"],
            "years": am["years"],
            "year_type": am["year_type"],
            "year_convention": am["year_convention"],
            "statistic": am["statistic"],
            "min_year_fraction": am["min_fraction"],
            "excluded_years": am["excluded_years"],
            "headline_return_levels_cms": headline,
            "params": ffa["params"],
            "return_levels": ffa["return_levels"],
            "ci_level": ffa["ci_level"],
            "_note": ("Annual maxima + full return-level table + plotting positions "
                      "stored in session.flood_frequency."),
            "_caveat": ("Modelled return levels for T ≥ record length are extrapolations "
                        "with wide uncertainty — read the ci_low/ci_high bounds."),
            "next_steps": [
                {"tool": "compute_flow_duration_curve",
                 "rationale": "Pair high-flow return periods with the low-flow FDC / 7Q10."},
            ],
        }
    except Exception as e:
        log.error("compute_flood_frequency failed: %s", e)
        return _tool_error_to_dict(e)


def _product_skips_leap_dec31(name: str) -> bool:
    """True when the registry says product ``name`` never holds 31 Dec of a leap year (HyRiver GridMET/Daymet)."""
    try:
        from aihydro_data.products import get_product
        spec = get_product(name)
        cfg = getattr(spec, "backend_config", None) or {}
        return getattr(spec, "source", "") == "hyriver" and ("pygridmet_variable" in cfg or "pydaymet_variable" in cfg)
    except Exception:
        return False


def _source_calendar(data, columns=("prcp_mm",)) -> str | None:
    """``"no_leap_dec31"`` only when EVERY column the statistic uses comes from a product that never holds
    31 Dec of a leap year (GridMET via pygridmet, Daymet).

    The day is absent from the balance if any input lacks it, but it is a forgivable absence only when
    the product that lacks it is the one that CANNOT hold it: a real CHIRPS gap on that day must stay a gap.
    So the calendar applies only if all of the statistic's columns (precipitation for SPI; precipitation and
    PET for SPEI) share it. The product of each column is read from ``variable_provenance``; the forcing's
    top-level ``product`` is used only if it names a single product. No product, no calendar (the safe direction:
    the day counts as missing).
    """
    if not isinstance(data, dict):
        return None
    prov = data.get("variable_provenance") or {}
    top = [p.strip() for p in str(data.get("product") or "").split("|") if p.strip()]
    names = []
    for col in columns:
        entry = prov.get(col)
        name = entry.get("product") if isinstance(entry, dict) else None
        if not name and len(top) == 1:
            name = top[0]
        if not name:
            return None
        names.append(str(name))
    if not (names and all(_product_skips_leap_dec31(n) for n in names)):
        return None
    # The product name only says the calendar COULD lack 31 Dec of a leap year. The dates decide: the label is
    # given only when the record's span contains a leap-year 31 Dec and none of them is present. A forcing that
    # does hold the day (another source, or injected values) has the standard calendar, and a missing value on
    # such a day is a real gap that must stay one. A forcing that carries no dates cannot be checked here
    # (the kernel is given the dates separately), so the product's calendar stands.
    dates = data.get("dates")
    if dates is None or not hasattr(dates, "__len__") or len(dates) == 0:
        return "no_leap_dec31"
    try:
        return "no_leap_dec31" if _leap_dec31_presence(dates) == "all_absent" else None
    except Exception:  # malformed dates: the calendar cannot be established, so none is claimed
        return None


def _leap_dec31_presence(dates) -> str:
    """How the record holds 31 Dec of leap years inside its own span: ``"all_absent"`` | ``"all_present"`` |
    ``"mixed"`` | ``"none_in_span"``. Read from the dates themselves."""
    import pandas as pd

    idx = pd.DatetimeIndex(pd.to_datetime(list(dates), errors="coerce").dropna())
    if idx.tz is not None:
        idx = idx.tz_localize(None)          # a tz-aware record compares by calendar date, like a naive one
    if idx.size == 0:
        return "none_in_span"
    have = set(idx.normalize())
    expected = [pd.Timestamp(year=y, month=12, day=31) for y in range(idx.min().year, idx.max().year + 1)
                if pd.Timestamp(year=y, month=1, day=1).is_leap_year]
    expected = [t for t in expected if idx.min() <= t <= idx.max()]
    if not expected:
        return "none_in_span"
    n_present = sum(t in have for t in expected)
    return "all_absent" if n_present == 0 else ("all_present" if n_present == len(expected) else "mixed")


@mcp.tool()
def compute_drought_index(
    session_id: str | None = None,
    index: str = "spi",
    scale_months: int = 3,
    min_month_fraction: float | None = None,
) -> dict:
    """
    Compute a standardised drought index (SPI or SPEI) from forcing data in the
    session. Aggregates daily precip (and PET for SPEI) to monthly, accumulates
    over the scale window, and standardises per calendar month to a unit-normal
    scale (negative = drier than normal). Writes session.drought. Requires
    fetch_forcing_data first (with PET for SPEI).

    Parameters
    ----------
    session_id : str | None (optional)
        Research session identifier. Auto-resolved from chat context when omitted.
    index : str
        'spi' (precipitation only, default) | 'spei' (precip − PET; needs PET in
        the forcing data).
    scale_months : int
        Accumulation window in months (1, 3, 6, 12). Default 3.
    min_month_fraction : float | None
        Smallest observed fraction of a month's days for the month to be used.
        Default 1.0 (every day; an engineering choice). A month below it - a
        record that stops mid-month, a gap, a NaN day - is EXCLUDED, listed in
        ``months_excluded``, and any accumulation window containing it is not
        evaluated. Missing precipitation is never treated as 0.
    """
    try:
        from ai_hydro.session import HydroSession
        from ai_hydro.analysis.drought_indices import spi, spei
        import numpy as np

        session_id = _resolve_session(session_id, None)
        session = HydroSession.load(session_id)
        if not session.forcing:
            return {
                "error": True,
                "code": "MISSING_PREREQUISITES",
                "message": "No forcing data in session. Run fetch_forcing_data first.",
                "recovery": "fetch_forcing_data(session_id) or data_fetch('precipitation', ...)",
                "next_tools": ["fetch_forcing_data", "data_fetch"],
            }

        fc = session.forcing
        data = fc.get("data", fc) if isinstance(fc, dict) else fc
        if isinstance(data, dict) and "dates" not in data:
            data_file = (data.get("_data_file")
                         or (fc.get("_data_file") if isinstance(fc, dict) else None))
            if data_file:
                try:
                    import json as _json
                    with open(data_file) as _f:
                        data = _json.load(_f)
                except Exception as _exc:
                    log.warning("Failed to reload forcing from %s: %s", data_file, _exc)

        def _col(d, names):
            for nm in names:
                v = d.get(nm) if isinstance(d, dict) else None
                if isinstance(v, (list, tuple)) and len(v) > 1:
                    return np.asarray([x if x is not None else np.nan for x in v], dtype=float)
            return None

        dates = data.get("dates") if isinstance(data, dict) else None
        precip = _col(data, ("prcp_mm", "pr", "precipitation", "pr_mm", "precip"))
        if dates is None or precip is None:
            return {
                "error": True,
                "code": "MISSING_PRECIP",
                "message": "Could not find a precipitation column + dates in session.forcing.",
                "recovery": "Re-run fetch_forcing_data ensuring precipitation is included.",
                "next_tools": ["fetch_forcing_data"],
            }

        index = index.lower()
        _cal = _source_calendar(data, (("prcp_mm", "pet_mm") if index == "spei" else ("prcp_mm",)))
        if index == "spei":
            pet = _col(data, ("pet_mm", "pet", "pet_hargreaves_mm", "potential_evapotranspiration"))
            if pet is None:
                return {
                    "error": True,
                    "code": "MISSING_PET",
                    "message": "SPEI requires PET, but no PET column is present in session.forcing.",
                    "recovery": "Fetch forcing with PET (fetch_forcing_data includes GRIDMET/ERA5L PET), or use index='spi'.",
                    "next_tools": ["fetch_forcing_data"],
                }
            result = spei(precip, pet, dates, scale_months=scale_months,
                          min_month_fraction=min_month_fraction, calendar=_cal)
        elif index == "spi":
            result = spi(precip, dates, scale_months=scale_months,
                         min_month_fraction=min_month_fraction, calendar=_cal)
        else:
            return {
                "error": True,
                "code": "UNKNOWN_INDEX",
                "message": f"Unknown index '{index}'. Choose 'spi' or 'spei'.",
                "recovery": "Call with index='spi' or index='spei'.",
                "next_tools": [],
            }

        session.set("drought", {
            "data": {
                "index": result["index"],
                "index_months": result["index_months"],
                "index_name": result["index_name"],
                "scale_months": result["scale_months"],
            },
            "meta": {"tool": "compute_drought_index",
                     "index": result["index_name"],
                     "scale_months": result["scale_months"],
                     "mean": result["mean"], "std": result["std"],
                     "months_excluded": result.get("months_excluded", []),
                     "min_month_fraction": result.get("min_month_fraction")},
        })
        session.save()

        # Compact summary: most-recent value + driest/wettest months.
        import numpy as _np
        arr = _np.array([x if x is not None else _np.nan for x in result["index"]], dtype=float)
        months = result["index_months"]
        finite = _np.where(_np.isfinite(arr))[0]
        driest = wettest = latest = None
        if finite.size:
            driest = {"month": months[int(finite[_np.argmin(arr[finite])])],
                      "value": round(float(_np.nanmin(arr)), 2)}
            wettest = {"month": months[int(finite[_np.argmax(arr[finite])])],
                       "value": round(float(_np.nanmax(arr)), 2)}
            latest = {"month": months[int(finite[-1])],
                      "value": round(float(arr[finite[-1]]), 2)}
        return {
            **session.identity_note(),
            "index_name": result["index_name"],
            "scale_months": result["scale_months"],
            "n_months": result["n_months"],
            "n_months_in_span": result.get("n_months_in_span"),
            "n_months_complete": result.get("n_months_complete"),
            "n_per_calendar_month": result.get("n_per_calendar_month"),
            "months_calendar_adjusted": result.get("months_calendar_adjusted", []),
            "months_excluded": result.get("months_excluded", []),
            "min_month_fraction": result.get("min_month_fraction"),
            "source_calendar": _cal,
            "month_convention": result.get("month_convention"),
            "calibration_mean": result["mean"],
            "calibration_std": result["std"],
            "latest": latest,
            "driest_month": driest,
            "wettest_month": wettest,
            "_note": "Full monthly index series stored in session.drought.",
            "_severity_bands": "|index| 1–1.5 moderate, 1.5–2 severe, >2 extreme.",
            "next_steps": [
                {"tool": "extract_hydrological_signatures",
                 "rationale": "Relate drought periods to streamflow response."},
            ],
        }
    except Exception as e:
        log.error("compute_drought_index failed: %s", e)
        return _tool_error_to_dict(e)


@mcp.tool()
async def fetch_soil_attributes_ssurgo(
    session_id: str | None = None,
    feature: str | None = None,
    geometry_geojson: str | None = None,
) -> dict:
    """
    SSURGO soil attributes for a CONUS watershed: recorded hydrologic soil
    group, surface-horizon erodibility Kw, and sand/silt/clay, area-weighted
    over the watershed polygon.

    Source: gNATSGO map-unit raster (10 m, Planetary Computer) joined to USDA
    Soil Data Access tables (component.hydgrp, chorizon.kwfact at the surface
    horizon). SSURGO is the mapped survey of record, so group and Kw are read
    as recorded rather than inferred from texture (POLARIS/SoilGrids).

    Dual groups (A/D, B/D, C/D) are reported both ways: ``hsg_drained_pct``
    uses the first letter, ``hsg_undrained_pct`` uses D. Kw is in US customary
    units; ``kw_si_mean`` = Kw x 0.1317 (t ha h / (ha MJ mm)). Writes the
    session ``soil`` slot, which compute_soil_loss_rusle reads for K.

    Parameters
    ----------
    session_id : str | None (optional)
        Research session identifier. Auto-resolved from chat context when omitted.
    feature : str | None, optional
        Feature id or name. Omit to use the active feature / session watershed.
    geometry_geojson : str, optional
        Override geometry as a GeoJSON string (WGS84).
    """
    try:
        session_id = _resolve_session(session_id, None)
        session = _ensure_session(session_id)
        _feature_id, _key, _cached, _geom = _feature_cache_resolve(
            session, "ssurgo", {}, feature, geometry_geojson,
        )
        if _cached is not None:
            return {**_cached, "_cache_hit": True, "feature_id": _feature_id}
        geojson = _geom or _resolve_session_geometry(session_id, geometry_geojson)

        from shapely.geometry import shape as _shape
        from aihydro_watershed.delineation.nldi_point import is_conus
        from aihydro_watershed.terrain.ssurgo import (
            SSURGO_CITATION, ssurgo_catchment_attributes,
        )

        geom = _shape(geojson)
        c = geom.centroid
        if not is_conus(c.y, c.x):
            return {
                "error": True,
                "code": "OUTSIDE_SSURGO_COVERAGE",
                "message": "SSURGO / gNATSGO covers the conterminous United States only.",
                "recovery": "Use data_fetch(variable='soil') for SoilGrids texture outside CONUS.",
                "next_tools": ["data_fetch"],
            }

        res = await run_off_loop(ssurgo_catchment_attributes, geom)
        summary = res["summary"]
        data = {k: v for k, v in summary.items() if k not in ("product", "source")}
        d = {
            "data": data,
            "meta": {
                "tool": "aihydro_watershed.terrain.ssurgo.ssurgo_catchment_attributes",
                "product": summary.get("product"),
                "source": summary.get("source"),
                "citation": SSURGO_CITATION,
            },
        }
        await run_off_loop(_feature_cache_store, session, "ssurgo", _feature_id, _key, d,
                             citations=["ssurgo_gnatsgo"])
        # Basin-mean values in the shape compute_soil_loss_rusle reads. That slot describes the
        # session's own basin, so another feature's or an override geometry's values never
        # overwrite it (RUSLE would read one basin's K for another).
        from ai_hydro.session.basin_identity import geometry_digest as _gd
        session = _ensure_session(session_id)
        _sess_digest = session.basin_identity().get("geometry_digest")
        _is_session_basin = _sess_digest is None or _gd(geojson) == _sess_digest
        if _is_session_basin:
            session.set("soil", {
                "data": {
                    "sand": summary.get("sand_pct_mean"),
                    "silt": summary.get("silt_pct_mean"),
                    "clay": summary.get("clay_pct_mean"),
                    "kw": summary.get("kw_mean"),
                    "kw_si": summary.get("kw_si_mean"),
                    "hsg_drained_pct": summary.get("hsg_drained_pct"),
                    "hsg_undrained_pct": summary.get("hsg_undrained_pct"),
                },
                "meta": {"tool": "fetch_soil_attributes_ssurgo",
                         "product": summary.get("product")},
            })
        await run_off_loop(session.save)
        d["feature_id"] = _feature_id
        if not _is_session_basin:
            d["soil_slot_written"] = False
            d["_note"] = ("This geometry is not the session's basin, so the session soil slot "
                          "(read by compute_soil_loss_rusle) was left unchanged.")
        d["next_steps"] = [
            {"tool": "create_cn_grid",
             "rationale": "Curve numbers from the same recorded hydrologic groups."},
            {"tool": "compute_soil_loss_rusle",
             "rationale": "Uses the recorded Kw (SI) as the RUSLE K factor."},
        ]
        return d
    except Exception as e:
        log.error("fetch_soil_attributes_ssurgo failed: %s", e)
        return _tool_error_to_dict(e)


@mcp.tool()
def compute_soil_loss_rusle(
    session_id: str | None = None,
    r_factor: float | None = None,
    k_factor: float | None = None,
    ls_factor: float | None = None,
    c_factor: float | None = None,
    p_factor: float = 1.0,
    sand_pct: float | None = None,
    silt_pct: float | None = None,
    clay_pct: float | None = None,
    organic_carbon_pct: float = 1.0,
    slope_pct: float | None = None,
    slope_length_m: float = 50.0,
    land_cover: str | None = None,
) -> dict:
    """
    Estimate basin-average annual soil loss with RUSLE (A = R·K·LS·C·P,
    t·ha⁻¹·yr⁻¹). Each factor is taken from an explicit argument if given,
    otherwise derived from session forcing (R), soil (K: SSURGO recorded Kw
    from fetch_soil_attributes_ssurgo if present, else EPIC from texture),
    geomorphic slope (LS), and land cover (C) using standard documented
    formulas. Writes session.soil_loss.

    All inputs are already fetchable through the platform's data layer, so this
    is compute over data we already retrieve. Factor formulas: Renard-Freimund
    (R), EPIC/Williams (K), Wischmeier-Smith (LS), a documented land-cover C
    table — all overridable, mirroring create_cn_grid's standard lookup tables.

    Parameters
    ----------
    session_id : str | None (optional)
        Research session identifier. Auto-resolved from chat context when omitted.
    r_factor, k_factor, ls_factor, c_factor : float | None
        Explicit RUSLE factor values; override the auto-derivation.
    p_factor : float
        Support-practice factor (default 1.0 = none).
    sand_pct, silt_pct, clay_pct, organic_carbon_pct : float | None / float
        Soil texture for the EPIC K factor (used if k_factor not given).
    slope_pct : float | None
        Mean slope (%) for the LS factor (used if ls_factor not given).
    slope_length_m : float
        Representative slope length for LS (default 50 m).
    land_cover : str | None
        Land-cover class name for the C factor (used if c_factor not given).
    """
    try:
        from ai_hydro.session import HydroSession
        from ai_hydro.analysis.erosion import (
            rusle, r_factor_renard_freimund, k_factor_epic,
            ls_factor_wischmeier, c_factor_from_landcover, soil_loss_severity,
        )
        import numpy as np

        session_id = _resolve_session(session_id, None)
        session = HydroSession.load(session_id)
        notes: list[str] = []

        # ── R: rainfall erosivity ──────────────────────────────────────────
        R = r_factor
        if R is None:
            monthly = _forcing_monthly_precip_climatology(session)
            if monthly is not None:
                R = r_factor_renard_freimund(monthly)
                notes.append("R derived from session forcing (Renard-Freimund).")

        # ── K: soil erodibility ────────────────────────────────────────────
        K = k_factor
        if K is None and None in (sand_pct, silt_pct, clay_pct):
            kw_si = _soil_recorded_kw_si(session)
            if kw_si is not None:
                K = kw_si
                notes.append("K = SSURGO recorded surface Kw (x 0.1317 to SI), "
                             "from fetch_soil_attributes_ssurgo.")
        if K is None and None not in (sand_pct, silt_pct, clay_pct):
            K = k_factor_epic(sand_pct, silt_pct, clay_pct, organic_carbon_pct)
            notes.append("K derived from supplied soil texture (EPIC).")
        elif K is None:
            tex = _soil_mean_texture(session)
            if tex is not None:
                K = k_factor_epic(tex["sand"], tex["silt"], tex["clay"], organic_carbon_pct)
                notes.append("K derived from session soil texture (EPIC).")

        # ── LS: slope length-steepness ─────────────────────────────────────
        LS = ls_factor
        if LS is None:
            sp = slope_pct if slope_pct is not None else _geomorphic_mean_slope_pct(session)
            if sp is not None:
                LS = ls_factor_wischmeier(sp, slope_length_m)
                notes.append(f"LS derived from slope {sp:.1f}% (Wischmeier-Smith).")

        # ── C: cover-management ────────────────────────────────────────────
        C = c_factor
        if C is None:
            lc = land_cover or _dominant_landcover(session)
            if lc is not None:
                C = c_factor_from_landcover(lc)
                notes.append(f"C from land cover '{lc}'.")

        missing = [n for n, v in (("R", R), ("K", K), ("LS", LS), ("C", C)) if v is None]
        if missing:
            return {
                "error": True,
                "code": "MISSING_RUSLE_FACTORS",
                "message": (f"Could not assemble RUSLE factor(s): {missing}. "
                            "Supply them explicitly or fetch the source data first."),
                "recovery": ("Provide the missing factor(s) directly (e.g. r_factor=...), "
                             "or run fetch_forcing_data (R), fetch_soil/data_fetch('soil') (K), "
                             "extract_geomorphic_parameters (LS), and ensure land cover is set (C)."),
                "next_tools": ["fetch_forcing_data", "extract_geomorphic_parameters", "data_fetch"],
            }

        A = float(rusle(R, K, LS, C, p_factor))
        severity = soil_loss_severity(A)

        session.set("soil_loss", {
            "data": {"A_t_ha_yr": round(A, 4),
                     "R": round(float(R), 4), "K": round(float(K), 5),
                     "LS": round(float(LS), 4), "C": round(float(C), 5),
                     "P": round(float(p_factor), 4)},
            "meta": {"tool": "compute_soil_loss_rusle", "severity": severity,
                     "scope": "basin_average", "notes": notes},
        })
        session.save()

        return {
            "soil_loss_t_ha_yr": round(A, 3),
            "severity": severity,
            "factors": {"R": round(float(R), 3), "K": round(float(K), 5),
                        "LS": round(float(LS), 4), "C": round(float(C), 5),
                        "P": round(float(p_factor), 3)},
            "scope": "basin_average",
            "derivation_notes": notes,
            "_severity_bands": "low <2, moderate 2–10, high 10–50, severe >50 t·ha⁻¹·yr⁻¹.",
            "_caveat": ("Basin-average RUSLE with standard factor formulas; for a "
                        "spatial soil-loss grid, cell-wise aligned R/K/LS/C rasters "
                        "are required (future extension). Modelled estimate, not measured."),
            "next_steps": [
                {"tool": "create_cn_grid",
                 "rationale": "Pair erosion risk with runoff potential for land-management context."},
            ],
        }
    except Exception as e:
        log.error("compute_soil_loss_rusle failed: %s", e)
        return _tool_error_to_dict(e)


def _forcing_monthly_precip_climatology(session) -> list | None:
    """Mean monthly precipitation climatology (12 values, mm) from session.forcing."""
    try:
        import numpy as np
        import pandas as pd
        fc = session.forcing
        if not fc:
            return None
        data = fc.get("data", fc) if isinstance(fc, dict) else fc
        dates = data.get("dates") if isinstance(data, dict) else None
        precip = None
        for nm in ("prcp_mm", "pr", "precipitation", "pr_mm", "precip"):
            v = data.get(nm) if isinstance(data, dict) else None
            if isinstance(v, (list, tuple)) and len(v) > 1:
                precip = np.asarray([x if x is not None else np.nan for x in v], dtype=float)
                break
        if dates is None or precip is None:
            return None
        s = pd.Series(precip, index=pd.to_datetime(pd.Series(list(dates)).values)).fillna(0.0)
        # Monthly totals → mean monthly climatology (Jan..Dec).
        monthly_tot = s.resample("ME").sum()
        clim = monthly_tot.groupby(monthly_tot.index.month).mean()
        if clim.size < 12:
            return None
        return [float(clim.get(m, 0.0)) for m in range(1, 13)]
    except Exception as exc:
        log.debug("forcing monthly climatology unavailable: %s", exc)
        return None


def _soil_recorded_kw_si(session) -> float | None:
    """Recorded SSURGO Kw in SI units from the session soil slot, if present."""
    try:
        sl = session.get("soil")
        data = sl.get("data", sl) if isinstance(sl, dict) else None
        v = data.get("kw_si") if isinstance(data, dict) else None
        return float(v) if isinstance(v, (int, float)) else None
    except Exception as exc:
        log.debug("recorded Kw unavailable: %s", exc)
        return None


def _soil_mean_texture(session) -> dict | None:
    """Best-effort basin-mean sand/silt/clay (%) from the session soil slot."""
    try:
        import numpy as np
        sl = session.get("soil")
        if not sl:
            return None
        data = sl.get("data", sl) if isinstance(sl, dict) else sl
        if not isinstance(data, dict):
            return None
        out = {}
        for frac, keys in (("sand", ("sand", "sand_5", "sand_pct")),
                           ("silt", ("silt", "silt_5", "silt_pct")),
                           ("clay", ("clay", "clay_5", "clay_pct"))):
            val = None
            for k in keys:
                v = data.get(k)
                if isinstance(v, (int, float)):
                    val = float(v)
                    break
                if isinstance(v, (list, tuple)) and len(v):
                    arr = np.asarray([x for x in v if isinstance(x, (int, float))], dtype=float)
                    if arr.size:
                        val = float(np.nanmean(arr))
                        break
            if val is None:
                return None
            out[frac] = val
        return out
    except Exception as exc:
        log.debug("soil mean texture unavailable: %s", exc)
        return None


def _geomorphic_mean_slope_pct(session) -> float | None:
    """Basin mean slope (%) from session.geomorphic."""
    try:
        gm = session.geomorphic
        if not gm:
            return None
        data = gm.get("data", gm) if isinstance(gm, dict) else gm
        if not isinstance(data, dict):
            return None
        for k in ("mean_slope_pct", "slope_pct", "mean_slope"):
            v = data.get(k)
            if isinstance(v, (int, float)) and v == v:  # finite
                return float(v)
        return None
    except Exception as exc:
        log.debug("geomorphic mean slope unavailable: %s", exc)
        return None


def _dominant_landcover(session) -> str | None:
    """Dominant land-cover class name from a session land-cover slot, if present."""
    try:
        for slot in ("landcover", "lulc", "cn"):
            lc = getattr(session, slot, None)
            if not lc:
                continue
            data = lc.get("data", lc) if isinstance(lc, dict) else lc
            if isinstance(data, dict):
                v = data.get("dominant_class") or data.get("dominant_landcover")
                if isinstance(v, str):
                    return v
        return None
    except Exception:
        return None


@mcp.tool()
def compute_design_hydrograph(
    session_id: str | None = None,
    rainfall_mm: float | None = None,
    return_period: int = 100,
    curve_number: float | None = None,
    area_km2: float | None = None,
    flow_length_km: float | None = None,
    channel_slope: float | None = None,
    tc_hr: float | None = None,
) -> dict:
    """
    Build a design flood hydrograph via SCS Curve-Number runoff + the SCS
    synthetic (triangular) unit hydrograph. Returns peak discharge, time to peak,
    and the hydrograph series; writes session.design_hydrograph.

    The design rainfall depth is taken from `rainfall_mm` if given, otherwise
    derived from a frequency analysis of the basin's own precipitation record
    (annual-maximum daily precip → Gumbel → depth at `return_period`). Basin area,
    time of concentration (Kirpich), and curve number are taken from explicit
    arguments or from the session watershed/geomorphic/cn slots.

    Parameters
    ----------
    session_id : str | None (optional)
        Research session identifier. Auto-resolved from chat context when omitted.
    rainfall_mm : float | None
        Design rainfall depth (mm). If None, derived from the precip record at
        `return_period`.
    return_period : int
        Return period (years) for the derived design rainfall (default 100).
    curve_number : float | None
        SCS curve number; else taken from session.cn.
    area_km2 : float | None
        Basin area; else from session.watershed.
    flow_length_km, channel_slope : float | None
        Main flow-path length (km) and slope (m/m) for Kirpich Tc; else from
        session.geomorphic. Ignored if tc_hr is given.
    tc_hr : float | None
        Time of concentration (hours); overrides the Kirpich computation.
    """
    try:
        from ai_hydro.session import HydroSession
        from ai_hydro.analysis.event_runoff import (
            design_hydrograph, time_of_concentration_kirpich,
        )
        import numpy as np

        session_id = _resolve_session(session_id, None)
        session = HydroSession.load(session_id)
        notes: list[str] = []

        # ── Area ────────────────────────────────────────────────────────────
        A = area_km2 if area_km2 is not None else _watershed_area_km2(session)

        # ── Curve number ────────────────────────────────────────────────────
        CN = curve_number if curve_number is not None else _session_curve_number(session)

        # ── Time of concentration ───────────────────────────────────────────
        Tc = tc_hr
        if Tc is None:
            L = flow_length_km
            S = channel_slope
            if L is None or S is None:
                gm = _geomorphic_length_slope(session)
                if gm is not None:
                    L = L if L is not None else gm.get("length_km")
                    S = S if S is not None else gm.get("slope")
            if L is not None and S is not None and L > 0 and S > 0:
                Tc = time_of_concentration_kirpich(L, S)
                notes.append(f"Tc={Tc:.2f} h from Kirpich (L={L:.1f} km, S={S:.4f}).")

        # ── Design rainfall ─────────────────────────────────────────────────
        P = rainfall_mm
        if P is None:
            P, _p_basis = _design_rainfall_from_record(session, return_period)
            if P is not None:
                notes.append(f"Design rainfall {P:.1f} mm derived from precip FFA "
                             f"(Gumbel, T={return_period} yr; {_p_basis}).")

        missing = [n for n, v in (("area_km2", A), ("curve_number", CN),
                                  ("tc_hr", Tc), ("rainfall_mm", P)) if v is None]
        if missing:
            return {
                "error": True,
                "code": "MISSING_HYDROGRAPH_INPUTS",
                "message": (f"Could not assemble design-hydrograph input(s): {missing}. "
                            "Supply them explicitly or run the prerequisite tools."),
                "recovery": ("Provide the missing value(s), or run delineate_watershed (area), "
                             "create_cn_grid (curve number), extract_geomorphic_parameters "
                             "(flow length + slope for Tc), and fetch_forcing_data (rainfall)."),
                "next_tools": ["delineate_watershed", "create_cn_grid",
                               "extract_geomorphic_parameters", "fetch_forcing_data"],
            }

        hyd = design_hydrograph(A, Tc, CN, P)

        session.set("design_hydrograph", {
            "data": {
                "peak_discharge_cms": hyd["peak_discharge_cms"],
                "time_to_peak_hr": hyd["time_to_peak_hr"],
                "base_time_hr": hyd["base_time_hr"],
                "runoff_mm": hyd["runoff_mm"],
                "rainfall_mm": hyd["rainfall_mm"],
                "time_hr": hyd["time_hr"],
                "discharge_cms": hyd["discharge_cms"],
            },
            "meta": {"tool": "compute_design_hydrograph", "return_period": return_period,
                     "area_km2": A, "curve_number": CN, "tc_hr": round(float(Tc), 3),
                     "notes": notes},
        })
        session.save()

        return {
            "return_period_yr": return_period,
            "peak_discharge_cms": hyd["peak_discharge_cms"],
            "time_to_peak_hr": hyd["time_to_peak_hr"],
            "base_time_hr": hyd["base_time_hr"],
            "rainfall_mm": hyd["rainfall_mm"],
            "runoff_mm": hyd["runoff_mm"],
            "runoff_coefficient": hyd["runoff_coefficient"],
            "inputs": {"area_km2": round(float(A), 3), "curve_number": round(float(CN), 1),
                       "tc_hr": round(float(Tc), 3)},
            "derivation_notes": notes,
            "_note": "Full hydrograph (time_hr + discharge_cms) stored in session.design_hydrograph.",
            "_caveat": ("SCS synthetic-UH design hydrograph (modelled). Peak scales with "
                        "the curve number, Tc, and design rainfall — all approximate for an "
                        "ungauged basin. For gauged basins, compare against observed floods "
                        "via compute_flood_frequency."),
            "next_steps": [
                {"tool": "compute_flood_frequency",
                 "rationale": "Cross-check the design peak against observed flood frequency."},
            ],
        }
    except Exception as e:
        log.error("compute_design_hydrograph failed: %s", e)
        return _tool_error_to_dict(e)


def _watershed_area_km2(session) -> float | None:
    """Basin area (km²) from session.watershed, trying common keys/units."""
    try:
        ws = session.watershed
        if not ws:
            return None
        data = ws.get("data", ws) if isinstance(ws, dict) else ws
        if not isinstance(data, dict):
            return None
        for k in ("area_km2", "drainage_area_km2", "basin_area_km2"):
            v = data.get(k)
            if isinstance(v, (int, float)) and v > 0:
                return float(v)
        for k in ("area_m2", "drainage_area_m2"):
            v = data.get(k)
            if isinstance(v, (int, float)) and v > 0:
                return float(v) / 1e6
        return None
    except Exception:
        return None


def _session_curve_number(session) -> float | None:
    """Mean curve number from session.cn, if present."""
    try:
        cn = session.cn
        if not cn:
            return None
        data = cn.get("data", cn) if isinstance(cn, dict) else cn
        if not isinstance(data, dict):
            return None
        for k in ("mean_cn", "cn_mean", "curve_number", "weighted_cn"):
            v = data.get(k)
            if isinstance(v, (int, float)) and 0 < v <= 100:
                return float(v)
        return None
    except Exception:
        return None


def _geomorphic_length_slope(session) -> dict | None:
    """Main flow-path length (km) and slope (m/m) from session.geomorphic."""
    try:
        gm = session.geomorphic
        if not gm:
            return None
        data = gm.get("data", gm) if isinstance(gm, dict) else gm
        if not isinstance(data, dict):
            return None
        length = None
        for k in ("flow_length_km", "main_channel_length_km", "basin_length_km", "Lb_km"):
            v = data.get(k)
            if isinstance(v, (int, float)) and v > 0:
                length = float(v)
                break
        slope = None
        for k in ("channel_slope", "main_channel_slope"):
            v = data.get(k)
            if isinstance(v, (int, float)) and v > 0:
                slope = float(v)
                break
        if slope is None:
            v = data.get("mean_slope_pct")
            if isinstance(v, (int, float)) and v > 0:
                slope = float(v) / 100.0   # percent → m/m
        if length is None or slope is None:
            return None
        return {"length_km": length, "slope": slope}
    except Exception:
        return None


def _design_rainfall_from_record(session, return_period: int) -> tuple:
    """``(depth_mm | None, basis)``: design daily-rainfall depth at `return_period` via Gumbel FFA on the
    annual-maximum daily precipitation in session.forcing.

    Since T1-P the maxima are taken over complete WATER years (1 Oct-30 Sep, >= 95% of days; partial
    years are excluded), not calendar years including partial ones; the design depth from a given
    record can therefore differ from earlier releases. ``basis`` names the years used and excluded.
    """
    try:
        import numpy as np
        from ai_hydro.analysis.flood_frequency import annual_maxima, flood_frequency
        fc = session.forcing
        if not fc:
            return None, ""
        data = fc.get("data", fc) if isinstance(fc, dict) else fc
        dates = data.get("dates") if isinstance(data, dict) else None
        precip = None
        for nm in ("prcp_mm", "pr", "precipitation", "pr_mm", "precip"):
            v = data.get(nm) if isinstance(data, dict) else None
            if isinstance(v, (list, tuple)) and len(v) > 1:
                precip = np.asarray([x if x is not None else np.nan for x in v], dtype=float)
                break
        if dates is None or precip is None:
            return None, ""
        am = annual_maxima(precip, dates=dates)
        if am["n_years"] < 5:
            return None, ""
        ffa = flood_frequency(am["annual_max"], dist="gumbel", return_periods=[return_period],
                              n_bootstrap=0)
        basis = (f"{am['n_years']} complete water-year daily maxima"
                 + (f", {len(am['excluded_years'])} incomplete year(s) excluded" if am["excluded_years"] else ""))
        return float(ffa["return_levels"][0]["value"]), basis
    except Exception as exc:
        log.debug("design rainfall from record unavailable: %s", exc)
        return None, ""


@mcp.tool()
def get_library_reference(library: str | None = None) -> dict:
    """
    Look up field-name gotchas, API quirks, and copy-paste patterns for a
    Python library used in hydrological workflows.

    Delegates to the MCP resource layer (aihydro://knowledge/library/{name})
    so responses include version drift warnings when the installed library
    version is outside the card's tested range.

    With no argument, returns a catalog of all available library references.

    M3 façade decision (2.0, §7.6): this tool is retained because MCP client
    resource support (list_resources / read_resource) has not uniformly
    matured across target clients (Claude Code, Cline, Claude Desktop).
    The façade will be re-evaluated in a future minor release once resource
    support is stable.

    Parameters
    ----------
    library : str, optional
        Library name (case-insensitive). Omit to list all available references.

    Returns
    -------
    dict with library card data (gotchas, field_mappings, common_patterns,
    version_compatible, and stale/stale_reason if drift detected),
    or a catalog dict when called with no argument.
    """
    try:
        from ai_hydro.mcp.resources import _load_card, _list_all_library_names
        if library is None:
            names = _list_all_library_names()
            return {
                "available_libraries": names,
                "n_available": len(names),
                "usage": "Call get_library_reference(library='pynhd') to load a specific card.",
                "resource_uri_pattern": "aihydro://knowledge/library/{name}",
            }
        card = _load_card(library.lower())
        if card is None:
            return {
                "error": True,
                "code": "NOT_FOUND",
                "message": f"No reference available for '{library}'.",
                "available_refs": _list_all_library_names(),
            }
        return card
    except Exception as e:
        log.error("get_library_reference failed: %s", e)
        return _tool_error_to_dict(e)


# ============================================================================
# Tool: show_on_map
# ============================================================================

@mcp.tool()
def show_on_map(
    geojson: str,
    name: str = "Layer",
    layer_id: str | None = None,
    layer_type: str = "polygon",
    style_preset: str = "default",
    fill_color: str | None = None,
    stroke_color: str | None = None,
    fill_opacity: float | None = None,
    auto_zoom: bool = True,
) -> dict:
    """Push any GeoJSON geometry onto the AI-Hydro map panel (opens it if hidden).

    Use for custom geometries, study-area boundaries or analysis outputs.

    Parameters
    ----------
    geojson : str
        FeatureCollection, Feature or Geometry as a JSON string, EPSG:4326 lon/lat.
    name : str
        Display name in the Layers panel (default 'Layer').
    layer_id : str, optional
        Unique layer key; re-sending the same id replaces that layer. Auto-generated if omitted.
    layer_type : str
        'polygon' (default), 'line', 'point' or 'raster'; sets the Layers-panel icon.
    style_preset : str
        'watershed' (blue), 'flowlines' (light blue), 'gauge' (orange point) or 'default'.
    fill_color, stroke_color : str, optional
        Hex overrides, e.g. '#FF5733'.
    fill_opacity : float, optional
        0.0-1.0 override.
    auto_zoom : bool
        Fit the map to the layer's bounds (default True).

    Returns {ok (layer event queued), layer_id, message}.

    Example: show_on_map(river_geojson, name='Main Stem', layer_type='line', style_preset='flowlines')
    """
    try:
        import uuid as _uuid
        from ai_hydro.mcp.map_events import push_layer

        # Validate JSON before pushing
        try:
            json.loads(geojson)
        except json.JSONDecodeError as jde:
            return {"ok": False, "error": f"Invalid GeoJSON: {jde}"}

        lid = layer_id or f"layer_{_uuid.uuid4().hex[:8]}"

        style_override: dict = {}
        if fill_color:
            style_override["fillColor"] = fill_color
        if stroke_color:
            style_override.update({"color": stroke_color, "strokeColor": stroke_color})
        if fill_opacity is not None:
            style_override["fillOpacity"] = fill_opacity

        ok = push_layer(
            layer_id=lid,
            name=name,
            geojson=geojson,
            layer_type=layer_type,
            style_preset=style_preset,
            style_override=style_override or None,
            auto_zoom=auto_zoom,
            open_map=True,
        )

        return {
            "ok": ok,
            "layer_id": lid,
            "message": (
                f"Layer '{name}' queued for map display."
                if ok else
                "Map event could not be written — VS Code extension may not be running."
            ),
        }
    except Exception as e:
        log.error("show_on_map failed: %s", e)
        return _tool_error_to_dict(e)
