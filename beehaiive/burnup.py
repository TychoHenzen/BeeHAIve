"""The Burn-up page: when each Archon project's issues were opened and closed."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from .archon.cli import ArchonCli, ArchonCliError, Runner, run_process
from .records import Record, as_dict, as_list, get_str
from .repos import Repository, parse_remote

# GitHub is read again once an answer is this old.
REFRESH_SECONDS = 300.0
# A repository with thousands of issues and pull requests takes many pages.
_GH_TIMEOUT = 120.0
_PARALLEL = 6
# One line per issue: its number, and when it was opened and closed. The issues
# list also holds pull requests, which are not work items.
_JQ = (
    '.[] | select(has("pull_request") | not)'
    ' | "\\(.number) \\(.created_at) \\(.closed_at)"'
)
# A later read asks only for the issues changed since the one before, from this
# long before that read began, so a change GitHub was still writing is not lost.
_OVERLAP = timedelta(minutes=2)

# An issue's opening day and its closing day, or None while it is open.
_Days = tuple[str, str | None]


@dataclass(frozen=True)
class _Issues:
    read_at: float
    # When the read began, by the calendar: what the next read asks from.
    asked_at: datetime
    by_number: dict[int, _Days]

    @property
    def opened(self) -> list[str]:
        return [days[0] for _, days in sorted(self.by_number.items())]

    @property
    def closed(self) -> list[str]:
        ended = [days[1] for _, days in sorted(self.by_number.items())]
        return [day for day in ended if day is not None]


def _parse(output: str) -> dict[int, _Days]:
    found: dict[int, _Days] = {}
    for line in output.splitlines():
        number, _, rest = line.strip().partition(" ")
        created, _, ended = rest.partition(" ")
        if not number.isdigit() or not created:
            continue
        closed = ended[:10] if ended and ended != "null" else None
        found[int(number)] = (created[:10], closed)
    return found


def _now() -> datetime:
    return datetime.now(UTC)


class BurnupReader:
    """Read every Archon repository project's issues from GitHub over REST."""

    def __init__(
        self,
        cli: ArchonCli,
        run: Runner = run_process,
        clock: Callable[[], float] = time.monotonic,
        now: Callable[[], datetime] = _now,
    ) -> None:
        self._cli = cli
        self._run = run
        self._clock = clock
        self._now = now
        # One reading at a time, so two open tabs do not ask GitHub twice.
        self._lock = threading.Lock()
        self._kept: dict[str, _Issues] = {}

    def read(self) -> Record:
        """Raises ArchonCliError when Archon cannot list its projects."""
        with self._lock:
            repos = self._repositories()
            with ThreadPoolExecutor(max_workers=_PARALLEL) as pool:
                rows = list(pool.map(self._one, repos))
        return {"repositories": rows}

    def _repositories(self) -> list[Repository]:
        document = as_dict(self._cli.json(["project", "list"]))
        found: dict[str, Repository] = {}
        for item in as_list(document.get("projects") if document else None):
            project = as_dict(item)
            if get_str(project, "kind") != "repo":
                continue
            key = get_str(project, "key")
            if key is None:
                # Skipping it would show an empty page that looks like an answer.
                raise ArchonCliError(
                    "archon project list did not name a project's repository."
                )
            # A repository without a remote has the key _local/<name>.
            if key.startswith("_"):
                continue
            # ASSUMPTION: the repository is on GitHub, because the key is only
            # owner/name and does not say which host it came from.
            # parse_remote refuses a key of any other shape, so nothing else
            # becomes part of gh's arguments.
            repo = parse_remote(f"https://github.com/{key}")
            if repo is not None:
                found[repo.full_name] = repo
        return [found[name] for name in sorted(found, key=str.lower)]

    def _one(self, repo: Repository) -> Record:
        kept = self._kept.get(repo.full_name)
        error: str | None = None
        if kept is None or self._clock() - kept.read_at >= REFRESH_SECONDS:
            try:
                kept = self._fetch(repo, kept)
                self._kept[repo.full_name] = kept
            except ArchonCliError as failure:
                # The last good answer stays, and the page says it is old.
                error = failure.message
        return {
            "name": repo.full_name,
            "url": repo.url,
            "opened": kept.opened if kept else None,
            "closed": kept.closed if kept else None,
            "error": error,
        }

    def _fetch(self, repo: Repository, kept: _Issues | None) -> _Issues:
        """The first read takes every issue, which is many pages for a large
        repository. A later one takes only the issues changed since, and lays
        them over what the reader holds.

        ASSUMPTION: an issue GitHub no longer lists (deleted, or moved to
        another repository) stays counted until BeeHAIve restarts, because a
        read of the changed issues cannot say that one is gone.
        """
        asked_at = self._now()
        path = f"repos/{repo.full_name}/issues?state=all&per_page=100"
        if kept is not None:
            since = (kept.asked_at - _OVERLAP).strftime("%Y-%m-%dT%H:%M:%SZ")
            path += f"&since={since}"
        result = self._run(
            ["gh", "api", "--paginate", path, "--jq", _JQ], None, _GH_TIMEOUT
        )
        if not result.ok:
            said = result.stderr.strip().splitlines()
            raise ArchonCliError(said[0] if said else "gh could not read the issues.")
        held = kept.by_number if kept is not None else {}
        return _Issues(self._clock(), asked_at, {**held, **_parse(result.stdout)})
