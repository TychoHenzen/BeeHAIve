"""The Config page: Claude Code's and Archon's configuration files.

Every file the page can open comes from a fixed source (the user's Claude Code
folder, Archon's home, a project Claude Code knows, an installed plugin) and a
rule that names its relative path. The browser never names a file by its
absolute path, so nothing outside those rules can be read or written.
"""
