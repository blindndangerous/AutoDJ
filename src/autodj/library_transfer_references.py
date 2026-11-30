"""Read-only station references affected by removing a folder registration."""

from __future__ import annotations

from collections.abc import Collection
from pathlib import Path
from typing import Any

from autodj.shows import ShowStore


def folder_transfer_warnings(
    stations: Any, source_library_id: str, removed_paths: Collection[str | Path]
) -> list[str]:
    """Name references that lose catalog access after a folder moves.

    Callers pass only paths that will become unavailable after source removal,
    accounting for any remaining overlapping registrations. A changed saved
    binding affects the next start, while the active binding owns the live queue.
    An unreadable relevant station prevents a complete preview.
    """
    removed = {Path(path).resolve() for path in removed_paths}
    if not removed:
        return []
    warnings: list[str] = []
    for paths in sorted(stations.paths(), key=lambda item: item.slug):
        slug = paths.slug
        try:
            saved_id = stations.configuration(slug).station.library_id
            current = stations.get(slug)
        except KeyError as exc:
            raise ValueError("Stations changed. Preview the transfer again.") from exc
        active_id = None if current.stopped else current.cfg.index.library_id
        if source_library_id not in (saved_id, active_id):
            continue
        if current.stopped and current.state in {"stopping", "stuck stopping"}:
            raise ValueError(f"Station {slug} is stopping. Preview the transfer after it stops.")
        if active_id == source_library_id:
            view = current.bridge._queue_view()
            queue = ([view.queued_next] if view.queued_next is not None else []) + list(view.queue)
            for entry in queue:
                if Path(entry.path).resolve() in removed:
                    warnings.append(f"Station {slug}, queued item: {entry.path}")
        shows = ShowStore(paths.shows)
        try:
            saved_shows = shows.all(repair_invalid=False)
        except (OSError, ValueError) as exc:
            raise ValueError(f"Could not inspect saved shows for station {slug}.") from exc
        if shows.problem():
            raise ValueError(
                f"Correct invalid saved shows for station {slug} before moving the folder."
            )
        for show in saved_shows.values():
            for path in show.songs:
                if Path(path).resolve() in removed:
                    warnings.append(f"Station {slug}, saved show {show.name}: {path}")
    return warnings
