"""Private audition of an unbooked voice take through the station renderer."""

from __future__ import annotations

import copy
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf
from fastapi import HTTPException

from autodj.breaks import VOICE_TRACK, Break, BreakError, SlotPlan, TransitionItem, new_id
from autodj.stereo import SAMPLE_RATE, audio_workspace


def preview_plan(player: Any, fields: Any) -> SlotPlan:
    """Read an existing target without requesting or reserving a new selection."""
    if fields.target_id is not None:
        from autodj.live_voice import future_plan

        if fields.run_id != player._voice_run_id:
            raise HTTPException(status_code=409, detail="That recording target changed")
        try:
            plan, _target = future_plan(player, fields.target_id)
        except BreakError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.detail) from exc
    elif getattr(player, "live_mixing", False):
        from autodj.live_voice import _plan_for_track

        with player._slot_lock:
            track = player._playing_render
            if track is None or track.next_entry is None:
                raise HTTPException(status_code=409, detail="That song change is unavailable")
            cached = getattr(player, "_live_voice_slot", None)
            plan = (
                replace(cached[1])
                if cached is not None and cached[0] is track
                else _plan_for_track(player, track, cache=False)
            )
    else:
        with player._slot_lock:
            plan = player._slot_plan
            if (
                plan is None
                or plan.serial != player._cursor_serial
                or (plan.stale and not plan.pinned)
            ):
                raise HTTPException(status_code=409, detail="That song change is unavailable")
            plan = replace(plan)
    from autodj.breaks_api import _path_id

    catalog = player._library.catalog
    identities = []
    for entry in (plan.ending, plan.upcoming):
        record = catalog.record_for_path(entry.path)
        identities.append(
            str(record["id"]) if record and record.get("id") else _path_id(entry.path)
        )
    if plan.slot_id != fields.slot_id or identities != [fields.ending_id, fields.upcoming_id]:
        raise HTTPException(status_code=409, detail="The songs around that recording changed")
    plan.transition_revision = player._transition_revision(plan)
    if (
        fields.transition_revision is not None
        and fields.transition_revision != plan.transition_revision
    ):
        raise HTTPException(
            status_code=409, detail="The planned transition changed; preview it again"
        )
    return plan


def render_transition_preview(station: Any, fields: Any, take: Path, folder: Path) -> Path:
    """Render frozen source inputs before final mastering, with bounded scratch storage."""
    from autodj.breaks_api import (
        VOICE_MAX_SECONDS,
        _active_voice_chain,
        _decode_cues,
        _parse_transition_choices,
        _resolve_voice_bed,
    )
    from autodj.hour_preview import IncomingHandoff, Item
    from autodj.review_render import _player
    from autodj.review_source import _source

    deadline = time.monotonic() + 120
    live = station.player
    plan = preview_plan(live, fields)
    if plan.ending.length + plan.upcoming.length > 3600:
        raise HTTPException(
            status_code=422, detail="These songs are too long for a transition preview"
        )
    cues = _decode_cues(take, VOICE_MAX_SECONDS)
    now = time.time()
    proposed = Break(
        new_id(),
        "dj",
        plan.slot_id,
        fields.ending_id,
        fields.upcoming_id,
        fields.placement,
        fields.allow_outro,
        take,
        take.stat().st_size,
        cues,
        "Private voice preview",
        "voice tracker",
        now,
        now + 120,
        source=VOICE_TRACK,
        limit_s=VOICE_MAX_SECONDS,
        bed_path=_resolve_voice_bed(live, fields.bed_id),
    )
    chain = (*copy.deepcopy(_active_voice_chain(station.breaks, plan)), proposed)
    if fields.transition_revision is not None:
        choices = _parse_transition_choices(fields.transition_choices)
        try:
            order, replaced = live._voice_transition_order(plan, proposed.break_id, choices)
        except BreakError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.detail) from exc
    else:
        order, replaced = (), ()
    items = (
        *plan.transition_items,
        TransitionItem(
            f"break:{proposed.break_id}",
            "booked_voice",
            VOICE_TRACK,
            proposed.label,
            committed=True,
            editable=False,
        ),
    )
    retained = tuple(item for item in items if item.item_id not in replaced)
    intro = next((item.intro for item in retained if item.kind == "matched_intro"), None)
    liners = tuple(
        (item.entry, item.source in {"queued", "clockwheel"})
        for item in retained
        if item.kind == "liner"
    )
    handoff = IncomingHandoff(
        liners=liners, intro=intro, breaks=chain, transition_order=order, transition_items=retained
    )
    rows = (
        Item("song", now, plan.ending.length, "fixed", plan.ending),
        Item(
            "song",
            now + plan.ending.length,
            plan.upcoming.length,
            "fixed",
            plan.upcoming,
            incoming_handoff=handoff,
        ),
    )
    with audio_workspace(folder):
        source = _source(station, now)
        player = _player(source, rows, now)
        rendered = player._render_track(
            plan.ending,
            plan.upcoming,
            round(plan.ending_offset_s * SAMPLE_RATE),
            liners=liners,
            breaks=chain,
            intro=intro,
            transition_order=order,
            transition_items=retained,
        )
        if rendered is None or not any(
            event[1] == proposed.break_id for event in rendered.break_events
        ):
            raise HTTPException(status_code=422, detail="This transition could not be previewed")
        if time.monotonic() >= deadline:
            raise HTTPException(status_code=503, detail="Transition preview took too long")
        following = player._render_track(
            plan.upcoming, None, rendered.next_start_offset, glide_in=rendered.next_glide
        )
        if time.monotonic() >= deadline:
            raise HTTPException(status_code=503, detail="Transition preview took too long")
        head = np.asarray(rendered.audio)
        remainder = (
            np.asarray(following.audio) if following is not None else np.empty((0, 2), np.float32)
        )
        incoming_at = len(head) - rendered.overlap_frames
        incoming_points = player.saved_points(plan.upcoming)
        incoming_start = rendered.next_entry_offset / SAMPLE_RATE
        rate = rendered.next_playback_rate
        vocal = incoming_points.get("intro")
        context = max(0.0, float(vocal) - incoming_start) / rate + 5 if vocal is not None else 10.0
        starts = [event[0] for event in rendered.break_events]
        starts += [event[0] for event in rendered.liner_events]
        starts += [event[0] for event in rendered.intro_events]
        first = max(0, min(starts) - 5 * SAMPLE_RATE)
        speech_end = max((event[2] for event in rendered.break_events), default=0)
        # Full take tails and every planned clip are retained even past the vocal context.
        clip_end = max(len(head), speech_end)
        last = min(
            len(head) + len(remainder), max(clip_end, incoming_at + round(context * SAMPLE_RATE))
        )
        result = folder / "transition.wav"
        with sf.SoundFile(
            result, "w", samplerate=SAMPLE_RATE, channels=2, subtype="PCM_16"
        ) as output:
            for segment, origin in ((head, 0), (remainder, len(head))):
                start, stop = max(0, first - origin), min(len(segment), last - origin)
                for offset in range(start, stop, SAMPLE_RATE):
                    output.write(segment[offset : min(stop, offset + SAMPLE_RATE)])
        preview_plan(live, fields)
        return result
