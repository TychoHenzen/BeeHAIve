"""The Hooks, Plugins and MCP tabs: what is in effect, and the file behind each.

Hooks and MCP servers are declared in several files (your settings, each
project's settings, each enabled plugin), so these tabs read them all and list
one entry per hook or server, each opening the file that declares it. Each tab
has a module named for it; this class gives the routes one place to ask.
"""

from __future__ import annotations

from ..records import Record
from .catalog import Catalog
from .hooks_tab import hooks
from .mcp_tab import mcp
from .plugins_tab import plugins


class Effective:
    def __init__(self, catalog: Catalog) -> None:
        self.catalog = catalog
        self.files = catalog.files

    def hooks(self) -> Record:
        return hooks(self.files)

    def plugins(self) -> Record:
        return plugins(self.files)

    def mcp(self) -> Record:
        return mcp(self.files)
