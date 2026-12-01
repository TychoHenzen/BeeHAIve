"""The places a tab reads from besides the user folder: projects and plugins."""

from __future__ import annotations

from .project import Project
from .sources import Source
from .workspace import ConfigFiles, InstalledPlugin


def project_sources(files: ConfigFiles) -> list[tuple[Project, Source]]:
    return [(p, files.project(p)) for p in files.projects.projects()]


def plugin_sources(files: ConfigFiles) -> list[tuple[InstalledPlugin, Source]]:
    """The enabled plugins, each with its read-only source."""
    enabled = files.enabled_plugins()
    return [
        (p, files.plugin(p)) for p in files.installed_plugins() if enabled.get(p.id)
    ]
