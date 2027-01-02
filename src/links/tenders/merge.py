"""Decide which Find a Tender awards a load writes and deletes. No I/O."""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime

from links.contracts.parse import rank


@dataclass(frozen=True)
class Copy:
    """One award as held by one release."""
    key: tuple[str, str]  # (ocid, award_id)
    release_id: str | None
    release_date: datetime | None
    unsuccessful: bool  # always False for a stored copy
    # (frozenset of supplier names, related_lots, award_date, value_amount,
    # value_currency)
    content: tuple


@dataclass(frozen=True)
class Plan:
    delete: frozenset  # keys whose stored rows are removed
    write: frozenset  # keys whose incoming award is inserted
    rows: int
    unsuccessful: int
    republished: int


def plan_load(stored: Iterable[Copy], incoming: Iterable[Copy]) -> Plan:
    """Merge the awards of a result into the stored ones.

    `incoming` has one copy per key, the highest-ranked of the result.
    `stored` has every stored Find a Tender award of the same ocids.
    """
    current = {copy.key: copy for copy in stored}
    received = {copy.key: copy for copy in incoming}
    # REQ-FTS-010, REQ-FTS-011: an equally ranked release replaces the stored one.
    taken = {key for key, copy in received.items()
             if key not in current or _rank(copy) >= _rank(current[key])}
    current.update((key, received[key]) for key in taken)

    # REQ-FTS-015: an unsuccessful award is not kept and republishes nothing.
    republished = _republications(
        copy for copy in current.values() if not copy.unsuccessful)
    unsuccessful = {key for key, copy in received.items() if copy.unsuccessful}
    return Plan(
        delete=frozenset(taken | republished),
        write=frozenset(taken - unsuccessful - republished),
        rows=len(received.keys() - unsuccessful - republished),
        unsuccessful=len(unsuccessful),
        republished=len(republished),
    )


def _rank(copy: Copy) -> tuple:
    return rank(copy.release_date, copy.release_id)


def _republications(copies: Iterable[Copy]) -> set[tuple[str, str]]:
    """Keys of the copies that a higher-ranked release repeats (REQ-FTS-032).

    Equally ranked copies have the same release id, so identical awards of one
    release are never republications of each other (REQ-FTS-033).
    """
    groups = defaultdict(list)
    for copy in copies:
        groups[copy.key[0], copy.content].append(copy)

    found = set()
    for group in groups.values():
        seen: set[str | None] = set()  # release ids ranked at or above this copy
        for copy in sorted(group, key=_rank, reverse=True):
            if seen - {copy.release_id}:
                found.add(copy.key)
            seen.add(copy.release_id)
    return found
