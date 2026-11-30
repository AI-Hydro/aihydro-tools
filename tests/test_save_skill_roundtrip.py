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


@pytest.mark.parametrize("bad", ["a..b", " ", "a\x00b", "/etc/passwd", "a/b", "a\\b", "", "..", "-lead", "a b", "x" * 129])
def test_invalid_ids_rejected_before_mkdir(skills_home, bad):
    res = registry.save_skill(bad, "n", "d", "b")
    assert res["success"] is False and "Invalid skill_id" in res["error"]
    assert not (skills_home / "agent-created").exists()


def test_slugified_ids_pass(skills_home):
    import re
    slug = re.sub(r"[^a-z0-9]+", "-", "Flood Frequency (Bulletin 17C)!".lower()).strip("-")
    assert registry.save_skill(slug, "n", "d", "b")["success"] is True
    assert registry.save_skill("v1.2_x-y", "n", "d", "b")["success"] is True


def test_non_string_fields_skipped_with_reason(skills_home):
    d = skills_home / "manual" / "num"
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text(
        "---\nname: num\ndescription: 123\nwhen_to_use: [a, b]\ndomain: g\n---\nb\n",
        encoding="utf-8")
    skills, skipped = registry.list_skills_report()
    assert skills == []
    assert "'description' must be a string" in skipped[0]["reason"]


def test_skipped_cap_and_reason_truncation(skills_home):
    from ai_hydro.mcp import tools_skills
    n = registry._MAX_SKIPPED + 7
    for i in range(n):
        d = skills_home / "manual" / f"s{i:03d}"
        d.mkdir(parents=True)
        (d / "SKILL.md").write_text(
            "---\nname: " + "x" * 1000 + "\ndescription: ''\n---\n", encoding="utf-8")
    # long reason: invalid YAML with a very long token
    long = skills_home / "manual" / "zlong"
    long.mkdir()
    (long / "SKILL.md").write_text(
        "---\nname: [" + "a" * 1000 + "\n---\nb\n", encoding="utf-8")
    _, skipped = registry.list_skills_report()
    assert len(skipped) == n + 1
    assert all(len(s["reason"]) <= registry._MAX_REASON_CHARS for s in skipped)
    fn = getattr(tools_skills.list_skills, "fn", tools_skills.list_skills)
    out = fn()
    assert len(out["skipped"]) == registry._MAX_SKIPPED
    assert out["n_skipped"] == n + 1
