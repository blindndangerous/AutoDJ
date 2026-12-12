"""Station bed choices and cue-based backing for recorded speech."""

from __future__ import annotations

import hashlib
import logging
import secrets
from pathlib import Path
from typing import Any

import numpy as np

from autodj.catalog import _under
from autodj.playout import HandoffTiming
from autodj.stereo import SAMPLE_RATE

logger = logging.getLogger(__name__)


def _bed_id(entry: Any) -> str:
    """Match an opaque browser choice against the assigned library only."""
    return hashlib.sha256(f"{entry.path}\0{entry.fingerprint}".encode()).hexdigest()


def _covers(source: dict, path: str) -> bool:
    return _under(path, source["path"], source["recursive"])


def bed_choices(library: Any, source: str) -> dict:
    """Read the catalog sources once, including overlapping bed folders."""
    folders = library.catalog.sources("bed") if library is not None else []
    beds = []
    for entry in library.entries_snapshot("bed") if folders else ():
        label = " - ".join(filter(None, (entry.artist, entry.title))) or Path(entry.path).stem
        beds.append(
            {
                "id": _bed_id(entry),
                "label": label,
                "folders": [f["id"] for f in folders if _covers(f, entry.path)],
            }
        )
    return {
        "bed_source": source,
        "folders": [{"id": f["id"], "label": f["path"]} for f in folders],
        "beds": sorted(beds, key=lambda b: b["label"].casefold()),
    }


def resolve_bed(player: Any, bed_id: str | None) -> str | None:
    """Freeze a choice once. Never use the music picker's RNG or trust an uploaded path."""
    if bed_id == "":
        return None
    library = getattr(player, "_library", None)
    entries = library.entries_snapshot("bed") if library is not None else ()
    if bed_id is not None:
        for entry in entries:
            if _bed_id(entry) == bed_id:
                return entry.path
        raise ValueError("The selected bed is no longer available. Choose another bed.")
    source = getattr(player._cfg.playback, "bed_source", "all")
    if source == "off" or library is None or not entries:
        return None
    if source != "all":
        folder = next((f for f in library.catalog.sources("bed") if f["id"] == source), None)
        if folder is None:
            return None
        entries = tuple(entry for entry in entries if _covers(folder, entry.path))
    return secrets.choice(entries).path if entries else None


def bed_interval(
    plan: HandoffTiming, start: int, end: int, minimum: float, *, standalone: bool
) -> tuple[int, int] | None:
    """Return bed bounds in the voice chain. Test eligibility before adding fade handles."""
    if plan.liner_start is None:
        return None
    if standalone:
        first, last = start, end
    else:
        first = max(start, plan.fade_end - plan.liner_start)
        last = min(end, plan.incoming_frame - plan.liner_start)
    if last <= first or last - first < round(minimum * SAMPLE_RATE):
        return None
    return max(start, first - SAMPLE_RATE), min(end, last + SAMPLE_RATE)


def _overlay(target: np.ndarray, source: np.ndarray, level_db: float) -> None:
    """Mix bounded blocks, overlapping the loop's tail and head by up to 50 ms."""
    if not len(source):
        raise ValueError("The selected bed has no audio between Start and End")
    join = min(SAMPLE_RATE // 20, len(source) // 4)
    stride = len(source) - join
    fade = max(1, min(SAMPLE_RATE, len(target) // 2))
    gain = 10 ** (level_db / 20)
    for offset in range(0, len(target), SAMPLE_RATE):
        block = target[offset : offset + SAMPLE_RATE]
        at = np.arange(offset, offset + len(block))
        pos = at % stride
        samples = source[pos]
        if join:
            seam = (at >= stride) & (pos < join)
            head = pos[seam]
            weight = (head / join).astype(np.float32)[:, None]
            samples[seam] = samples[seam] * weight + source[stride + head] * (1 - weight)
        distance = np.minimum(at, len(target) - 1 - at)
        envelope = np.minimum(distance, fade).astype(np.float32) * (gain / fade)
        block += samples * envelope[:, None]


def mix_bed(player: Any, audio: np.ndarray, path: str, start: int, end: int) -> None:
    """Add music to owned voice samples before routing to live or private output."""
    try:
        library = player._library
        if library is None or library.kind_for_path(path) != "bed":
            raise ValueError("Recording is no longer a bed in this library")
        entry = library.recording_for_path(path)
        if entry is None:
            raise ValueError("Bed is unavailable")
        cues = player.saved_points(entry)
        source = player._load_playout_audio(entry)
        first = max(0, round((cues.get("start") or 0) * SAMPLE_RATE))
        last = round((cues.get("end") or entry.length) * SAMPLE_RATE)
        _overlay(audio[start:end], source[first:last], player._cfg.playback.bed_level_db)
    except (OSError, ValueError, RuntimeError) as exc:
        if getattr(player, "_strict_beds", False):
            raise
        logger.warning("Playing speech without bed %s: %s", path, exc)
