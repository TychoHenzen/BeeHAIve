"""The Skills tab: user, synced, project and plugin skills."""

from __future__ import annotations

from ..records import Record, as_dict
from .entries import create, entry, found, group, listing
from .frontmatter import frontmatter, head
from .scopes import plugin_sources, project_sources
from .sources import Source, Target
from .walking import folders, walk
from .workspace import ConfigFiles

# How many of a skill's own files (scripts, references) its entry lists.
SKILL_FILES = 40
NOT_MINE = ("synced", ".trash")


def skills(files: ConfigFiles) -> Record:
    user = files.user()
    off = _turned_off(files)
    mine: list[Record] = []
    for name in folders(user.root / "skills"):
        if name not in NOT_MINE:
            mine += skill_entries(user, f"skills/{name}", off)
    groups = [
        group(
            "user",
            "Your skills",
            mine,
            detail=str(user.root / "skills"),
            create=create(user, "skills", "skill", "New skill"),
            open_=True,
        ),
        group(
            "user:synced",
            "Synced from claude.ai",
            skill_entries(user, "skills/synced", off),
            detail="Read-only here: the claude.ai skill sync replaces these.",
        ),
    ]
    groups += [
        group(
            source.id,
            project.label,
            skill_entries(source, ".claude/skills", off),
            detail=str(project.root),
        )
        for project, source in project_sources(files)
    ]
    groups += [
        group(
            source.id,
            f"Plugin {plugin.name}",
            # skillOverrides never applies to a plugin's skills, so none shows off.
            skill_entries(source, "skills", set(), prefix=f"{plugin.name}:"),
            detail=f"{plugin.id} {plugin.version}",
        )
        for plugin, source in plugin_sources(files)
    ]
    note = (
        "A skill marked off is turned off by skillOverrides in your settings.json. "
        "That setting does not reach a plugin's skills: turn the plugin off on the "
        "Plugins tab instead."
    )
    return listing("skills", groups, [note])


def _turned_off(files: ConfigFiles) -> set[str]:
    overrides = as_dict(files.user_settings().get("skillOverrides")) or {}
    return {name for name, value in overrides.items() if value == "off"}


def skill_entries(
    source: Source, folder: str, off: set[str], prefix: str = ""
) -> list[Record]:
    """One entry per SKILL.md under folder, with the skill's other files inside.

    Skills are found by name first, so a skill with hundreds of resource files
    cannot push the others off the list.
    """
    skills = sorted(
        (p.rsplit("/", 1)[0] for p in walk(source.root, folder, name="SKILL.md")),
        key=str.lower,
    )
    entries = (_skill_entry(source, skills, s, off, prefix) for s in skills)
    return [e for e in entries if e is not None]


def _skill_entry(
    source: Source, skills: list[str], skill: str, off: set[str], prefix: str
) -> Record | None:
    main = source.find(f"{skill}/SKILL.md")
    if main is None:
        return None
    fields = frontmatter(head(main.absolute))
    name = fields.get("name") or skill.rsplit("/", 1)[-1]
    children = [
        entry(t, t.path.removeprefix(f"{skill}/"))
        for t in _own_files(source, skills, skill)
    ]
    badge = "off" if name in off else ""
    return entry(main, f"{prefix}{name}", fields.get("description"), [badge], children)


def _own_files(source: Source, skills: list[str], skill: str) -> list[Target]:
    """The skill's files besides its SKILL.md, leaving out skills nested in it."""
    nested = tuple(f"{s}/" for s in skills if s != skill and s.startswith(f"{skill}/"))
    main = f"{skill}/SKILL.md"
    paths = walk(source.root, skill, SKILL_FILES + 1)
    kept = (p for p in paths if p != main and not p.startswith(nested))
    return found(source, kept)[:SKILL_FILES]
