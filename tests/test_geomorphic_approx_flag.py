"""APPROXIMATED_NO_STREAM_NETWORK on the geomorphic tool, and the experiment defaults (owner decision D1).

Ten geomorphic keys are empirical stand-ins in aihydro-watershed (no stream network). The tool labels
them whatever the producer returned, and the stand-ins are not default experiment metrics. Offline.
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


def _session(sid):
    from ai_hydro.session import HydroSession
    from ai_hydro.session.store import _SESSIONS_DIR

    s = HydroSession.load(sid)
    _SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
    p = _SESSIONS_DIR / f"{sid}.geojson"
    p.write_text(json.dumps(PB))
    s.set("watershed", {"data": {"area_km2": 50.0, "geometry_geojson_path": str(p)}, "meta": {}})
    s.save()


def test_tool_appends_the_flag_even_when_the_producer_did_not(monkeypatch):
    import ai_hydro.analysis.geomorphic as gm
    from ai_hydro.core import HydroMeta, HydroResult
    from ai_hydro.mcp import tools_analysis as ta

    _session("approx-flag-old-producer")
    monkeypatch.setattr(gm, "extract_geomorphic_parameters_result", lambda **kw: HydroResult(
        data={"DA_km2": 50.0, "D_km_per_km2": 1.2, "_units": {}}, meta=HydroMeta(tool="x", version="0")))
    out = _fn(ta.extract_geomorphic_parameters)(session_id="approx-flag-old-producer")
    assert not out.get("error"), out
    assert "APPROXIMATED_NO_STREAM_NETWORK" in out["data"]["quality_flags"]
    assert out["data"]["approximated_attrs"] == list(KEYS)
    assert out["data"]["D_km_per_km2"] == 1.2          # the value is not touched


def test_tool_keeps_the_producers_flags_without_duplicating_and_beside_relief(monkeypatch):
    import ai_hydro.analysis.geomorphic as gm
    from ai_hydro.core import HydroMeta, HydroResult
    from ai_hydro.mcp import tools_analysis as ta

    _session("approx-flag-new-producer")
    monkeypatch.setattr(gm, "extract_geomorphic_parameters_result", lambda **kw: HydroResult(
        data={"DA_km2": 50.0, "H_m": None, "relief_flag": "relief_unavailable:X", "_units": {},
              "quality_flags": ["APPROXIMATED_NO_STREAM_NETWORK"],
              "approximated_attrs": ["D_km_per_km2"]},
        meta=HydroMeta(tool="x", version="0")))
    out = _fn(ta.extract_geomorphic_parameters)(session_id="approx-flag-new-producer")
    qf = out["data"]["quality_flags"]
    assert qf.count("APPROXIMATED_NO_STREAM_NETWORK") == 1 and "RELIEF_UNAVAILABLE" in qf
    assert out["data"]["approximated_attrs"] == ["D_km_per_km2"]   # a producer's own list wins


def test_stand_in_keys_are_not_default_experiment_metrics_but_stay_selectable():
    from ai_hydro.mcp.tools_experiments import _TOOL_METRICS, _TOOL_OUTPUT_KEYS
    defaults = _TOOL_METRICS["extract_geomorphic_parameters"]
    assert "D_km_per_km2" not in defaults and "Slope_10_85_m_per_m" not in defaults
    assert not set(defaults) & set(KEYS), "no stand-in key may be a default"
    assert set(defaults) <= set(_TOOL_OUTPUT_KEYS["extract_geomorphic_parameters"])
    assert {"D_km_per_km2", "Slope_10_85_m_per_m"} <= set(_TOOL_OUTPUT_KEYS["extract_geomorphic_parameters"])


def test_tool_labels_even_when_watershed_has_no_constants(monkeypatch):
    """watershed < 0.4.8 has no APPROXIMATED_* attributes: the tool must still flag, not raise."""
    import aihydro_watershed.characterize.geomorphic as wsg

    import ai_hydro.analysis.geomorphic as gm
    from ai_hydro.core import HydroMeta, HydroResult
    from ai_hydro.mcp import tools_analysis as ta

    monkeypatch.delattr(wsg, "APPROXIMATED_NO_STREAM_NETWORK", raising=False)
    monkeypatch.delattr(wsg, "APPROXIMATED_STREAM_ATTRS", raising=False)
    _session("approx-flag-no-consts")
    monkeypatch.setattr(gm, "extract_geomorphic_parameters_result", lambda **kw: HydroResult(
        data={"DA_km2": 50.0, "_units": {}}, meta=HydroMeta(tool="x", version="0")))
    out = _fn(ta.extract_geomorphic_parameters)(session_id="approx-flag-no-consts")
    assert not out.get("error"), out
    assert out["data"]["quality_flags"] == ["APPROXIMATED_NO_STREAM_NETWORK"]
    assert out["data"]["approximated_attrs"] == list(KEYS)
