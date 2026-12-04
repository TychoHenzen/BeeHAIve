"""Index Claude Code sessions on disk and project them for the dashboard.

Layout that Claude Code writes, which this module reads and never changes:

    <projects>/<project-slug>/<session-id>.jsonl                 main thread
    <projects>/<project-slug>/<session-id>/subagents/agent-<id>.jsonl
    <projects>/<project-slug>/<session-id>/subagents/agent-<id>.meta.json
"""

from __future__ import annotations

import re
import threading
from collections import OrderedDict
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

from .repos import RepoResolver
from .session_tracker import SessionTracker
from .view import GOAL_SDLC, Json, SessionView

Clock = Callable[[], datetime]

# A session id as Claude Code names its transcript. Only an id of this shape
# becomes part of a path when a session outside the lookback is read.
_SESSION_ID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
# How many sessions outside the lookback stay parsed after someone opened them.
ARCHIVE_KEEP = 8


def utc_now() -> datetime:
    return datetime.now(UTC)


class SessionIndex:
    """Keep every recently active session parsed, reading only new bytes.

    A background thread does the parsing (start/stop), so a request never
    waits for a first read of a large transcript; it sees what is indexed so far.
    """

    def __init__(
        self,
        projects_dir: Path,
        lookback: timedelta,
        resolver: RepoResolver | None = None,
        clock: Clock = utc_now,
        interval_seconds: float = 2.0,
    ) -> None:
        self.projects_dir = projects_dir
        self.lookback = lookback
        self.resolver = resolver or RepoResolver()
        self.clock = clock
        self.interval_seconds = interval_seconds
        self.indexed_once = False
        self._lock = threading.Lock()
        self._sessions: dict[str, SessionTracker] = {}
        self._archive_lock = threading.Lock()
        self._archived: OrderedDict[str, SessionTracker] = OrderedDict()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run, name="beehaiive-index", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=10)
            self._thread = None

    def _run(self) -> None:
        while not self._stop.is_set():
            self.refresh()
            self._stop.wait(self.interval_seconds)

    def _recent_transcripts(self) -> list[Path]:
        cutoff = (self.clock() - self.lookback).timestamp()
        found: list[tuple[float, Path]] = []
        for path in self.projects_dir.glob("*/*.jsonl"):
            try:
                modified = path.stat().st_mtime
            except OSError:
                continue
            if modified >= cutoff:
                found.append((modified, path))
        # Newest first, so the session in use appears before old long runs.
        found.sort(reverse=True)
        return [path for _, path in found]

    def refresh(self) -> None:
        paths = self._recent_transcripts()
        seen = {path.stem for path in paths}
        for path in paths:
            if self._stop.is_set():
                return
            with self._lock:
                tracker = self._sessions.get(path.stem)
                if tracker is None:
                    tracker = SessionTracker(path.stem, path)
                    self._sessions[path.stem] = tracker
            tracker.refresh(self._lock)
            self._resolve_links(tracker)
        with self._lock:
            for session_id in list(self._sessions):
                if session_id not in seen:
                    del self._sessions[session_id]
            self.indexed_once = True

    def _resolve_links(self, tracker: SessionTracker) -> None:
        # Runs git and gh outside the index lock; views read only the cache.
        # Only this thread changes the agents, so reading them unlocked is safe.
        root = tracker.main.agent
        repository = self.resolver.repository(root.cwd)
        if repository is not None and GOAL_SDLC in root.skills_used:
            self.resolver.repo_state(repository)

    def list_sessions(self) -> dict[str, object]:
        with self._lock:
            now = self.clock()
            views = [self._make_view(t, now) for t in self._sessions.values()]
            views.sort(key=lambda view: view.sort_key(), reverse=True)
            return {
                "indexing": not self.indexed_once,
                "sessions": [view.summary() for view in views],
            }

    def _make_view(self, tracker: SessionTracker, now: datetime) -> SessionView:
        agents = tracker.agents()
        return SessionView(
            agents[0], agents[1:], self.resolver, now, tracker.unreadable()
        )

    def _view(self, session_id: str) -> SessionView | None:
        tracker = self._sessions.get(session_id)
        return self._make_view(tracker, self.clock()) if tracker else None

    def _read_archived(
        self, session_id: str, read: Callable[[SessionView], Json | None]
    ) -> Json | None:
        """Read a session outside the lookback from disk when someone opens it.

        An Archon run's agent step names its session, and the run may be older
        than the lookback. The list of sessions still shows only recent ones.
        `read` runs under the archive lock, because a second request refreshes
        the same tracker and would change it while the first one reads it.
        The index lock is never taken here, so a slow read does not hold up
        the index.
        """
        if not _SESSION_ID.fullmatch(session_id):
            return None
        with self._archive_lock:
            tracker = self._archived.pop(session_id, None)
            if tracker is None:
                found = sorted(self.projects_dir.glob(f"*/{session_id}.jsonl"))
                if not found:
                    return None
                tracker = SessionTracker(session_id, found[0])
            self._archived[session_id] = tracker
            while len(self._archived) > ARCHIVE_KEEP:
                self._archived.popitem(last=False)
            tracker.refresh(threading.Lock())
            return read(self._make_view(tracker, self.clock()))

    def session_detail(self, session_id: str) -> Json | None:
        with self._lock:
            view = self._view(session_id)
            if view is not None:
                return view.detail()
        return self._read_archived(session_id, lambda view: view.detail())

    def agent_detail(self, session_id: str, agent_id: str) -> Json | None:
        with self._lock:
            view = self._view(session_id)
            if view is not None:
                return view.agent_detail(agent_id)
        return self._read_archived(session_id, lambda view: view.agent_detail(agent_id))
