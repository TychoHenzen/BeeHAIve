"""Read what each Archon run did, and keep the answer for runs that have ended.

The runs list Archon serves does not carry a run's terminal record, so each
outcome costs one run-detail request. A run that has ended never changes, so
its outcome is kept and the next page that lists it costs nothing. A run that
is still going is read again every time.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections import OrderedDict
from collections.abc import Iterable
from urllib.parse import quote

import httpx2

from ..records import Record, as_dict, as_list
from .run_outcome import TERMINAL, run_outcome

logger = logging.getLogger(__name__)
_TIMEOUT = httpx2.Timeout(10.0, read=30.0)


class OutcomeReader:
    def __init__(
        self, http: httpx2.AsyncClient, *, keep: int = 4000, parallel: int = 6
    ) -> None:
        self._http = http
        self._keep = keep
        self._parallel = parallel
        self._kept: OrderedDict[str, Record] = OrderedDict()

    async def outcomes(self, run_ids: Iterable[str]) -> dict[str, Record]:
        """Each run's outcome by id. A run Archon did not answer for is left
        out, so the page shows it without one instead of failing."""
        wanted = list(dict.fromkeys(run_ids))
        unread = [run_id for run_id in wanted if run_id not in self._kept]
        # One gate per call: a gate made once would belong to the first loop.
        gate = asyncio.Semaphore(self._parallel)

        async def read(run_id: str) -> tuple[str, Record | None]:
            async with gate:
                return run_id, await self._read(run_id)

        fresh = dict(await asyncio.gather(*(read(run_id) for run_id in unread)))
        found: dict[str, Record] = {}
        for run_id in wanted:
            outcome = self._kept.get(run_id) or fresh.get(run_id)
            if outcome is None:
                continue
            found[run_id] = outcome
            if outcome.get("status") in TERMINAL:
                self._keep_one(run_id, outcome)
        return found

    def _keep_one(self, run_id: str, outcome: Record) -> None:
        self._kept[run_id] = outcome
        self._kept.move_to_end(run_id)
        while len(self._kept) > self._keep:
            self._kept.popitem(last=False)

    async def _read(self, run_id: str) -> Record | None:
        try:
            response = await self._http.get(
                f"/api/workflows/runs/{quote(run_id, safe='')}", timeout=_TIMEOUT
            )
        except httpx2.HTTPError:
            logger.warning("Archon did not answer for run %s.", run_id, exc_info=True)
            return None
        if response.status_code != 200:
            return None
        try:
            body = as_dict(json.loads(response.content))
        except ValueError:
            return None
        detail = as_dict(body.get("run")) if body is not None else None
        if body is None or detail is None:
            return None
        outcome = run_outcome(detail, as_list(body.get("events"))).to_json()
        outcome["status"] = detail.get("status")
        return outcome
