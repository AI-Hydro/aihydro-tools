"""save_skill round-trip and skipped-skill reporting."""
import pytest

from ai_hydro.skills import registry


@pytest.fixture
def skills_home(tmp_path, monkeypatch):
    monkeypatch.setattr(registry, "_USER_SKILLS_DIR", tmp_path)
    return tmp_path


def test_round_trip_awkward_fields(skills_home):
    desc = 'Drought indices: SPI and SPEI, "quoted" & it\'s café — 干旱\nsecond line # not a comment'
    when = "When asked about: drought\nor aridity"
    tags = ["drought", "spi: spei", "it's", "ünï"]
    tools = ["fetch_forcing_data", "compute_spi", "- dash"]
    body = "# Body\n\nStep 1: do it\n---\nnot frontmatter\n"
    res = registry.save_skill("drought-spi", "Drought SPI", desc, body,
                              domain="interpretation", when_to_use=when,
                              tags=tags, tools_used=tools)
    assert res["success"] is True
    text = open(res["path"], encoding="utf-8").read()
    assert text.startswith("---\n")

    meta, parsed_body, err = registry._parse_frontmatter_checked(text)
    assert err is None and registry._lint_skill(meta) == []
    assert parsed_body.lstrip("\n") == body

    skills, skipped = registry.list_skills_report()
    assert skipped == []
    (s,) = skills
    assert s["name"] == "drought-spi"
    assert s["description"] == desc.strip()
    assert s["when_to_use"] == when.strip()
    assert s["domain"] == "interpretation"
    assert s["tags"] == tags
    assert s["tools_used"] == tools


def test_hydro_skill_creator_example_lists(skills_home):
    res = registry.save_skill("x-skill", "x", "Does a thing", "body",
                              tags=["a", "b", "c", "d"])
    assert res["success"]
    assert [s["name"] for s in registry.list_skills()] == ["x-skill"]


def test_broken_skill_reported_as_skipped(skills_home):
    bad = skills_home / "manual" / "bad"
    bad.mkdir(parents=True)
    (bad / "SKILL.md").write_text("  ---\nname: bad\n---\nbody\n", encoding="utf-8")
    badyaml = skills_home / "manual" / "badyaml"
    badyaml.mkdir()
    (badyaml / "SKILL.md").write_text(
        "---\nname: b\ndescription: Drought: SPI\n---\nbody\n", encoding="utf-8")
    nodomain = skills_home / "marketplace" / "nd"
    nodomain.mkdir(parents=True)
    (nodomain / "SKILL.md").write_text(
        "---\nname: nd\ndescription: d\nwhen_to_use: w\n---\nb\n", encoding="utf-8")

    skills, skipped = registry.list_skills_report()
    assert skills == []
    reasons = {s["path"]: s["reason"] for s in skipped}
    assert "No YAML frontmatter" in reasons[str(bad / "SKILL.md")]
    assert "Invalid YAML" in reasons[str(badyaml / "SKILL.md")]
    assert "Missing 'domain'" in reasons[str(nodomain / "SKILL.md")]


def test_mcp_list_skills_exposes_skipped(skills_home):
    from ai_hydro.mcp import tools_skills
    d = skills_home / "manual" / "bad"
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text("no frontmatter", encoding="utf-8")
    fn = getattr(tools_skills.list_skills, "fn", tools_skills.list_skills)
    out = fn()
    assert out["n_skipped"] == 1
    assert out["skipped"][0]["path"].endswith("SKILL.md")
    assert out["skipped"][0]["reason"]


def test_save_skill_fails_when_linter_rejects(skills_home):
    # empty description + empty when_to_use -> linter rejects
    res = registry.save_skill("empty-one", "e", "", "body")
    assert res["success"] is False
    assert "Empty or missing 'description'" in res["error"]
    assert not (skills_home / "agent-created" / "empty-one").exists()


def test_failed_save_does_not_clobber_existing(skills_home):
    ok = registry.save_skill("keep", "keep", "Original", "body")
    before = open(ok["path"], encoding="utf-8").read()
    bad = registry.save_skill("keep", "keep", "  ", "new body")
    assert bad["success"] is False
    assert open(ok["path"], encoding="utf-8").read() == before
    assert not list((skills_home / "agent-created" / "keep").glob(".SKILL*"))


def test_invalid_skill_id_rejected(skills_home):
    assert registry.save_skill("../evil", "e", "d", "b")["success"] is False
