"""The geomorphic tool passes the delineation method to watershed and surfaces the stream-network metadata and flags.

The ten stream-network keys are measured from the MERIT-Basins network in aihydro-watershed >= 0.5 (or null with a
reason); there is no stand-in label any more. They are still not default experiment metrics (owner decision D1). Offline.
"""
from __future__ import annotations

import json

KEYS = (
    "D_km_per_km2", "Rn", "C_km2_per_km", "Rf", "Cf_per_km2", "MCh_km",
    "Cs_m_per_m", "Slope_10_85_m_per_m", "HKR", "G_Gray",
)
PB = {"type": "Polygon", "coordinates": [[[-100, 35], [-99, 35], [-99, 36], [-100, 36], [-100, 35]]]}


def _fn(tool):
    return getattr(tool, "fn", tool)


def _session(sid, method="merit_basins_hybrid"):
    from ai_hydro.session import HydroSession
    from ai_hydro.session.store import _SESSIONS_DIR

    s = HydroSession.load(sid)
    _SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
    p = _SESSIONS_DIR / f"{sid}.geojson"
    p.write_text(json.dumps(PB))
    data = {"area_km2": 50.0, "geometry_geojson_path": str(p)}
    if method:
        data["method_used"] = method
    s.set("watershed", {"data": data, "meta": {}})
    s.save()


def _result(**data):
    from ai_hydro.core import HydroMeta, HydroResult
    return HydroResult(data={"DA_km2": 50.0, "_units": {}, **data}, meta=HydroMeta(tool="x", version="0"))


def test_tool_passes_the_session_delineation_method_and_keeps_producer_output(monkeypatch):
    import ai_hydro.analysis.geomorphic as gm
    from ai_hydro.mcp import tools_analysis as ta

    _session("sn-pass-method", "nldi_comid")
    seen = {}

    def fake(**kw):
        seen.update(kw)
        return _result(D_km_per_km2=0.12, quality_flags=["STREAM_NETWORK_TIER_MISMATCH"],
                       stream_network_flags=["STREAM_NETWORK_TIER_MISMATCH"],
                       stream_network={"delineation_method_used": "nldi_comid", "stream_network_threshold_km2": 25.0})

    monkeypatch.setattr(gm, "extract_geomorphic_parameters_result", fake)
    out = _fn(ta.extract_geomorphic_parameters)(session_id="sn-pass-method")
    assert not out.get("error"), out
    assert seen["delineation_method"] == "nldi_comid"
    d = out["data"]
    assert d["quality_flags"] == ["STREAM_NETWORK_TIER_MISMATCH"]
    assert d["stream_network"]["delineation_method_used"] == "nldi_comid"
    assert d["D_km_per_km2"] == 0.12                       # the value is not touched
    assert "approximated_attrs" not in d and "stream_metrics_flag" not in d


def test_tool_does_not_invent_a_method_for_a_geometry_override(monkeypatch):
    import ai_hydro.analysis.geomorphic as gm
    from ai_hydro.mcp import tools_analysis as ta

    _session("sn-override", "merit_basins_hybrid")
    seen = {}
    monkeypatch.setattr(gm, "extract_geomorphic_parameters_result", lambda **kw: (seen.update(kw), _result())[1])
    out = _fn(ta.extract_geomorphic_parameters)(session_id="sn-override", geometry_geojson=json.dumps(PB))
    assert not out.get("error"), out
    assert seen["delineation_method"] is None


def test_tool_has_no_method_when_the_session_stored_none(monkeypatch):
    import ai_hydro.analysis.geomorphic as gm
    from ai_hydro.mcp import tools_analysis as ta

    _session("sn-no-method", None)
    seen = {}
    monkeypatch.setattr(gm, "extract_geomorphic_parameters_result", lambda **kw: (seen.update(kw), _result())[1])
    _fn(ta.extract_geomorphic_parameters)(session_id="sn-no-method")
    assert seen["delineation_method"] is None


def test_relief_flag_still_becomes_a_quality_flag_beside_the_stream_flags(monkeypatch):
    import ai_hydro.analysis.geomorphic as gm
    from ai_hydro.mcp import tools_analysis as ta

    _session("sn-relief")
    monkeypatch.setattr(gm, "extract_geomorphic_parameters_result", lambda **kw: _result(
        H_m=None, relief_flag="relief_unavailable:X", quality_flags=["flowpath_unavailable:elevation_unavailable"]))
    out = _fn(ta.extract_geomorphic_parameters)(session_id="sn-relief")
    assert out["data"]["quality_flags"] == ["flowpath_unavailable:elevation_unavailable", "RELIEF_UNAVAILABLE"]


def test_no_stand_in_labelling_is_left_in_the_tool():
    import inspect

    from ai_hydro.mcp import tools_analysis as ta

    src = inspect.getsource(ta.extract_geomorphic_parameters)
    assert "APPROXIMATED" not in src and "stand-in" not in src.lower() and "approximated_attrs" not in src


def test_stream_keys_are_not_default_experiment_metrics_but_stay_selectable():
    from ai_hydro.mcp.tools_experiments import _TOOL_METRICS, _TOOL_OUTPUT_KEYS
    defaults = _TOOL_METRICS["extract_geomorphic_parameters"]
    assert "D_km_per_km2" not in defaults and "Slope_10_85_m_per_m" not in defaults
    assert not set(defaults) & set(KEYS), "no stream-network key is a default metric"
    assert set(defaults) <= set(_TOOL_OUTPUT_KEYS["extract_geomorphic_parameters"])
    assert {"D_km_per_km2", "Slope_10_85_m_per_m"} <= set(_TOOL_OUTPUT_KEYS["extract_geomorphic_parameters"])


def test_end_to_end_with_the_real_producer_and_no_staged_network(monkeypatch):
    """Through the real watershed producer: unstaged MERIT data gives null keys and the reasons, never numbers."""
    import aihydro_watershed.characterize.geomorphic as wsg
    import aihydro_watershed.characterize.stream_network as sn
    from ai_hydro.mcp import tools_analysis as ta

    _session("sn-real-producer", "nldi_comid")
    monkeypatch.setattr(sn, "resolve_merit_assets", lambda lat, lon, **k: sn.MeritAssets(
        "73", None, None, "rivers_not_staged", "flowdir_not_staged"))
    monkeypatch.setattr(wsg, "_compute_relief_metrics", lambda *a, **k: {
        "H_m": 500.0, "Rh": 0.1, "Rp": 0.1, "mean_slope_pct": 5.0})
    out = _fn(ta.extract_geomorphic_parameters)(session_id="sn-real-producer")
    assert not out.get("error"), out
    d = out["data"]
    assert all(d[k] is None for k in KEYS), {k: d[k] for k in KEYS}
    assert d["quality_flags"] == ["STREAM_NETWORK_TIER_MISMATCH", "stream_network_unavailable:rivers_not_staged",
                                  "flowpath_unavailable:flowdir_not_staged"]
    assert d["stream_network"]["delineation_method_used"] == "nldi_comid"
    assert d["stream_network"]["stream_network_threshold_km2"] == 25.0


def test_pre_2_13_cached_slot_is_not_served(monkeypatch):
    """A slot written before 2.13 (params without the schema key) holds stand-in values and must miss."""
    import ai_hydro.analysis.geomorphic as gm
    from aihydro_core.primitives.hashing import param_hash
    from ai_hydro.mcp import tools_analysis as ta
    from ai_hydro.session import HydroSession

    _session("sn-stale-cache")
    s = HydroSession.load("sn-stale-cache")
    old_key = param_hash({"dem_resolution": 30})
    s.put_result("geomorphic", "__legacy__", old_key, {"data": {"D_km_per_km2": 1.5, "STALE": True}, "meta": {}})
    s.save()
    calls = []
    monkeypatch.setattr(gm, "extract_geomorphic_parameters_result",
                        lambda **kw: (calls.append(1), _result(D_km_per_km2=0.2))[1])
    out = _fn(ta.extract_geomorphic_parameters)(session_id="sn-stale-cache")
    assert calls == [1] and "_cache_hit" not in out and out["data"]["D_km_per_km2"] == 0.2
    again = _fn(ta.extract_geomorphic_parameters)(session_id="sn-stale-cache")
    assert calls == [1] and again.get("_cache_hit") is True       # the new slot is served


def test_merit_citations_are_registered_for_the_tool():
    from ai_hydro.citations import BIBTEX_ENTRIES as CITATIONS, TOOL_CITATIONS
    keys = TOOL_CITATIONS["extract_geomorphic_parameters"]
    assert {"merit_basins", "merit_hydro"} <= set(keys) and "nhd_nhdplus" not in keys
    assert all(k in CITATIONS for k in keys)
