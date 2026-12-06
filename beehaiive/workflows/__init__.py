"""Archon workflows read from their YAML files, for the console's Workflows page.

Archon's API serves a workflow with its includes already inlined and every
comment gone, so the page could not say which workflow a step came from or why
it is there. This package reads the files themselves: each node with the
comments written around it, what its script or command does, which other
workflows it includes or starts, and where its data comes from and goes.
"""

from .library import WorkflowLibrary

__all__ = ["WorkflowLibrary"]
