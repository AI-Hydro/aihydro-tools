"""
Skills registry — unified discovery from ~/.aihydro/skills/.

All skills live on disk at ~/.aihydro/skills/ in three sub-directories:
  - marketplace/   installed from the GitHub-backed marketplace UI
  - agent-created/ saved by the agent via save_skill() MCP tool
  - manual/        added by the user via the "Add Skill" panel form

Optional workspace override:
  - <workspace>/.aihydrorules/skills/  (researcher-local, highest priority)

The VS Code extension marketplace is the distribution channel.  The Python
MCP server (list_skills / load_skill / save_skill) is the single discovery
and authoring engine.
"""
from __future__ import annotations

import logging
import re
from pathlib import Path

from ai_hydro.registry.paths import home_path

log = logging.getLogger("ai_hydro.skills")

_USER_SKILLS_DIR = home_path("skills")
_SOURCES = ("marketplace", "agent-created", "manual")


# ---------------------------------------------------------------------------
# Frontmatter parsing
# ---------------------------------------------------------------------------

def _parse_frontmatter_checked(content: str) -> tuple[dict, str, str | None]:
    """Parse frontmatter; return (meta, body, error).  ``error`` says why parsing failed."""
    match = re.match(r"^---\s*\n(.*?)\n---\s*\n", content, re.DOTALL)
    if not match:
        return {}, content, "No YAML frontmatter found (file must start with '---' at column 0)"
    body = content[match.end():]
    try:
        import yaml
        meta = yaml.safe_load(match.group(1)) or {}
    except Exception as exc:
        first = str(exc).strip().splitlines()[0] if str(exc).strip() else type(exc).__name__
        return {}, body, f"Invalid YAML frontmatter: {first}"
    if not isinstance(meta, dict):
        return {}, body, "Frontmatter is not a YAML mapping"
    return meta, body, None


def _parse_frontmatter(content: str) -> tuple[dict, str]:
    """Parse YAML frontmatter from a SKILL.md file.  Returns (meta, body)."""
    meta, body, _ = _parse_frontmatter_checked(content)
    return meta, body


def _lint_skill(meta: dict) -> list[str]:
    """Validate skill metadata.  Returns list of error messages (empty = OK)."""
    errors: list[str] = []
    if not meta.get("name"):
        errors.append("Missing 'name' in frontmatter")
    for field in ("description", "when_to_use"):
        value = meta.get(field)
        if not value:
            errors.append(f"Empty or missing '{field}'")
        elif not isinstance(value, str):
            errors.append(f"'{field}' must be a string")
        elif not value.strip():
            errors.append(f"Empty or missing '{field}'")
    if not meta.get("domain"):
        errors.append("Missing 'domain'")
    return errors


# ---------------------------------------------------------------------------
# Directory scanner
# ---------------------------------------------------------------------------

# Caps so a directory of broken skills cannot bloat list_skills output.
_MAX_SKIPPED = 50
_MAX_REASON_CHARS = 300


def _load_skills_from_dir(
    directory: Path,
    source: str = "unknown",
    skipped: list[dict] | None = None,
) -> list[dict]:
    """Load all SKILL.md files from *directory* tree.  Skips invalid ones.

    Skipped files are logged and, when *skipped* is given, appended to it as
    ``{"path", "reason"}`` so callers can report them.
    """
    skills: list[dict] = []
    if not directory.is_dir():
        return skills

    def _skip(path: Path, reason: str) -> None:
        log.warning("Skill at %s skipped: %s", path, reason)
        if skipped is not None:
            skipped.append({"path": str(path), "reason": reason[:_MAX_REASON_CHARS]})

    for md_path in sorted(directory.rglob("SKILL.md")):
        try:
            content = md_path.read_text(encoding="utf-8")
            meta, _, parse_error = _parse_frontmatter_checked(content)
            errors = [parse_error] if parse_error else _lint_skill(meta)
            if errors:
                _skip(md_path, "; ".join(errors))
                continue
            skills.append({
                "name": meta["name"],
                "description": meta.get("description", "").strip(),
                "domain": meta.get("domain", "general"),
                "when_to_use": meta.get("when_to_use", "").strip(),
                "tools_used": meta.get("tools_used", []),
                "tags": meta.get("tags", []),
                "citations": meta.get("citations", []),
                "source": source,
                "path": str(md_path),
                "_meta": meta,
            })
        except Exception as exc:
            _skip(md_path, f"Failed to load: {exc}")
    return skills


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def list_skills_report(
    domain: str | None = None,
    workspace_dir: str | None = None,
) -> tuple[list[dict], list[dict]]:
    """Like :func:`list_skills` but also returns the skipped SKILL.md files.

    Returns ``(skills, skipped)``; each skipped entry is ``{"path", "reason"}``.
    """
    by_name: dict[str, dict] = {}
    skipped: list[dict] = []

    for src in _SOURCES:
        for skill in _load_skills_from_dir(_USER_SKILLS_DIR / src, source=src, skipped=skipped):
            by_name[skill["name"]] = skill

    if workspace_dir:
        ws_dir = Path(workspace_dir) / ".aihydrorules" / "skills"
        for skill in _load_skills_from_dir(ws_dir, source="workspace", skipped=skipped):
            by_name[skill["name"]] = skill

    skills = list(by_name.values())
    if domain:
        skills = [s for s in skills if s.get("domain") == domain]
    return sorted(skills, key=lambda s: (s.get("domain", ""), s["name"])), skipped


def list_skills(
    domain: str | None = None,
    workspace_dir: str | None = None,
) -> list[dict]:
    """
    Return all installed skills from ~/.aihydro/skills/ (+ workspace).

    Later sources override earlier on name collision:
      marketplace → agent-created → manual → workspace
    """
    return list_skills_report(domain=domain, workspace_dir=workspace_dir)[0]


def load_skill(name: str, workspace_dir: str | None = None) -> dict | None:
    """Load the full SKILL.md content for a skill by name."""
    for skill in list_skills(workspace_dir=workspace_dir):
        if skill["name"] == name:
            try:
                body = Path(skill["path"]).read_text(encoding="utf-8")
                return {**skill, "body": body}
            except Exception as exc:
                log.error("Failed to read skill %s: %s", name, exc)
                return None
    return None


_SKILL_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")


def save_skill(
    skill_id: str,
    name: str,
    description: str,
    content: str,
    domain: str = "general",
    when_to_use: str = "",
    tags: list[str] | None = None,
    tools_used: list[str] | None = None,
) -> dict:
    """
    Save a skill to ~/.aihydro/skills/agent-created/<skill_id>/SKILL.md.

    Builds YAML frontmatter with ``yaml.safe_dump`` (so lists, ``: ``, quotes,
    unicode and multi-line text are quoted correctly), writes it to a temp
    file, re-reads it through the registry's own parser and linter, and only
    then moves it into place.  If the registry would skip the skill, nothing
    is left behind and ``{"success": False, "error": <linter reason>}`` is
    returned.  Returns ``{"success": True, "path": ..., "skill_id": ...}`` on
    success.
    """
    import os
    import yaml

    if not isinstance(skill_id, str) or not _SKILL_ID_RE.fullmatch(skill_id) or ".." in skill_id:
        return {
            "success": False,
            "skill_id": skill_id,
            "error": (
                f"Invalid skill_id {skill_id!r}: must match "
                f"{_SKILL_ID_RE.pattern} (letters, digits, '.', '_', '-'; "
                "no '..', separators or whitespace)"
            ),
        }

    skill_dir = _USER_SKILLS_DIR / "agent-created" / skill_id
    skill_path = skill_dir / "SKILL.md"
    tmp_path = skill_dir / ".SKILL.md.tmp"

    meta = {
        "name": skill_id,
        "description": description,
        "when_to_use": when_to_use or description,
        "domain": domain,
        "tools_used": list(tools_used or []),
        "tags": list(tags or []),
    }
    frontmatter = yaml.safe_dump(
        meta, sort_keys=False, allow_unicode=True, default_flow_style=False, width=10**6,
    )
    full_content = "---\n" + frontmatter + "---\n\n" + content

    created_dir = not skill_dir.exists()
    skill_dir.mkdir(parents=True, exist_ok=True)
    try:
        tmp_path.write_text(full_content, encoding="utf-8")
        parsed, _, parse_error = _parse_frontmatter_checked(tmp_path.read_text(encoding="utf-8"))
        errors = [parse_error] if parse_error else _lint_skill(parsed)
        if errors:
            reason = "; ".join(errors)
            log.warning("save_skill %s rejected by linter: %s", skill_id, reason)
            return {
                "success": False,
                "skill_id": skill_id,
                "error": f"Skill would be skipped by the registry linter: {reason}",
            }
        os.replace(tmp_path, skill_path)
    finally:
        tmp_path.unlink(missing_ok=True)
        if created_dir and not skill_path.exists():
            try:
                skill_dir.rmdir()
            except OSError:
                pass
    log.info("Saved agent-created skill %s to %s", skill_id, skill_path)

    return {
        "success": True,
        "skill_id": skill_id,
        "path": str(skill_path),
        "source": "agent-created",
    }
