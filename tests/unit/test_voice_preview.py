"""An unbooked take can be auditioned without publishing it to a station."""

from __future__ import annotations

import io
import random
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest
import soundfile as sf
from fastapi import HTTPException
from fastapi.testclient import TestClient

from autodj.breaks import TransitionItem
from autodj.breaks_api import _VoiceFields
from autodj.stereo import SAMPLE_RATE as SR
from autodj.voice_preview import preview_plan, render_transition_preview
from tests.unit.test_breaks_api import LOCAL, Station, wav
from tests.unit.test_voice_tracks_api import book, voice


@pytest.fixture
def station(tmp_path):
    return Station(tmp_path)


def fields_for(station):
    slot = voice(station)["slot"]
    return _VoiceFields(
        slot_id=slot["slot_id"],
        ending_id=slot["ending"]["id"],
        upcoming_id=slot["upcoming"]["id"],
        bed_id="",
        transition_revision=slot["transition_revision"],
        transition_choices="[]",
    )


def test_preview_target_validation_does_not_pin_or_book(station):
    fields = fields_for(station)
    before = station.player._slot_plan
    assert preview_plan(station.player, fields).slot_id == fields.slot_id
    assert station.player._slot_plan is before
    assert not before.pinned
    assert station.desk.listing() == []
    with pytest.raises(HTTPException, match="changed"):
        preview_plan(station.player, fields.model_copy(update={"upcoming_id": "other"}))
    with pytest.raises(HTTPException, match="transition changed"):
        preview_plan(station.player, fields.model_copy(update={"transition_revision": "0" * 64}))
    before.stale = True
    with pytest.raises(HTTPException, match="unavailable"):
        preview_plan(station.player, fields)


def test_live_preview_copies_existing_slot_without_rebuilding_it(station, monkeypatch):
    from tests.unit.test_breaks_api import install_live_pair

    install_live_pair(station)
    fields = fields_for(station)
    track, live_plan = station.player._live_voice_slot
    before = live_plan.transition_revision
    monkeypatch.setattr(
        "autodj.live_voice._plan_for_track",
        lambda *_args, **_kwargs: pytest.fail("preview must copy its existing target"),
    )
    selected = preview_plan(station.player, fields)
    assert selected is not live_plan
    assert selected.slot_id == live_plan.slot_id
    assert station.player._live_voice_slot == (track, live_plan)
    assert live_plan.transition_revision == before


def test_future_preview_does_not_modify_confirmed_target_or_queue(station):
    from autodj.breaks import new_id
    from autodj.live_queue import VoiceTarget

    fields = fields_for(station)
    original = station.player._slot_plan
    identity = new_id()
    target = VoiceTarget(
        identity,
        station.player._voice_run_id,
        original.ending,
        original.upcoming,
        "outgoing",
        "incoming",
        "0" * 64,
        (original.ending, original.upcoming),
        "confirmed",
        None,
    )
    station.player._voice_targets[identity] = target
    queue = list(station.player._state.queue)
    selected = preview_plan(
        station.player,
        fields.model_copy(
            update={
                "slot_id": identity,
                "target_id": identity,
                "run_id": target.run_id,
                "transition_revision": None,
            }
        ),
    )
    assert selected.slot_id == identity
    assert station.player._voice_targets[identity] is target
    assert target.revision == "0" * 64
    assert station.player._slot_plan is original and not original.pinned
    assert station.player._state.queue == queue


def test_booking_freezes_resolved_bed_without_exposing_path(station, monkeypatch):
    monkeypatch.setattr(
        "autodj.beds.resolve_bed",
        lambda _player, identity: "/private/bed.wav" if identity == "chosen" else None,
    )
    reply = book(station, bed_id="chosen")
    assert reply.status_code == 201, reply.text
    assert station.desk.get(reply.json()["break_id"]).bed_path == "/private/bed.wav"
    assert "/private/bed.wav" not in reply.text


def test_preview_streams_private_wav_and_cleans_scratch_without_booking(station, monkeypatch):
    fields = fields_for(station)
    folders = []

    def render(runtime, submitted, take, folder):
        assert runtime is station.station
        assert submitted.bed_id == ""
        assert take.read_bytes() == wav()
        folders.append(folder)
        output = folder / "transition.wav"
        output.write_bytes(wav())
        return output

    monkeypatch.setattr("autodj.voice_preview.render_transition_preview", render)
    before = list(station.player._state.queue)
    reply = station.client.post(
        "/api/voice-tracks/preview",
        data=fields.model_dump(exclude_none=True),
        files={"file": ("take.wav", wav(), "audio/wav")},
        headers={"Origin": LOCAL["base_url"]},
    )
    assert reply.status_code == 200, reply.text
    assert reply.headers["content-type"] == "audio/wav"
    assert reply.headers["cache-control"] == "no-store"
    assert reply.headers["x-autodj-pre-mastering"] == "true"
    assert reply.content == wav()
    assert station.desk.listing() == []
    assert station.player._state.queue == before
    assert not station.player._slot_plan.pinned
    assert folders and not folders[0].exists()


@pytest.mark.parametrize(
    "changes",
    [
        {"bed_id": "missing-bed"},
        {"upcoming_id": "missing-song"},
        {"transition_choices": "{"},
        {"transition_choices": '[{"id":"unknown","action":"after"}]'},
    ],
)
def test_invalid_preview_input_returns_actionable_error_without_booking(station, changes):
    fields = fields_for(station)
    reply = station.client.post(
        "/api/voice-tracks/preview",
        data={**fields.model_dump(exclude_none=True), **changes},
        files={"file": ("take.wav", wav(), "audio/wav")},
        headers={"Origin": LOCAL["base_url"]},
    )
    assert reply.status_code in {409, 422}, reply.text
    assert station.desk.listing() == []
    assert not station.player._slot_plan.pinned


def test_real_private_transition_render_uses_generated_sources_without_live_writes(tmp_path):
    """ADR-0014-11."""
    from autodj.breaks import SlotPlan, new_id
    from autodj.catalog import LibraryCatalog
    from tests._server import create_app
    from tests.unit._rotation_station import make_station, song

    entries = []
    for number, frequency in enumerate((220, 440)):
        path = tmp_path / f"song-{number}.wav"
        phase = np.arange(20 * SR) / SR
        audio = np.zeros((20 * SR, 2), np.float32)
        audio[:, 0] = 0.1 * np.sin(2 * np.pi * frequency * phase)
        sf.write(path, audio, SR, subtype="FLOAT")
        entries.append(replace(song(number, "Preview artist", length=20), path=str(path)))
    source = make_station(
        tmp_path / "station",
        entries,
        playback={
            "transition_mode": "saved_points",
            "loudness_processing": "off",
            "crossfade_seconds": 1.5,
            "pick_mode": "random",
        },
    )
    with LibraryCatalog(tmp_path / "catalog.db") as catalog:
        catalog.add_source(tmp_path)
        for entry in entries:
            catalog.put_entry(entry)
        catalog.set_points(entries[0].path, {"start": 0, "outro": 8, "segue": 10, "end": 15})
        catalog.set_points(entries[1].path, {"start": 0, "intro": 3, "segue": 18, "end": 20})
        folder = tmp_path / "beds"
        folder.mkdir()
        catalog.add_source(folder, "bed")
        bed = replace(entries[0], title="Short bed", path=str(folder / "bed.wav"), length=2)
        samples = np.zeros((2 * SR, 2), np.float32)
        samples[:, 0] = 0.75
        sf.write(bed.path, samples, SR, subtype="FLOAT")
        catalog.put_entry(bed, "bed", points={"start": 0, "end": 2})
        source.library.entries_snapshot = catalog.entries_snapshot
        source.library.catalog = catalog
        player = source.player
        player._dry_run = False
        player._random = random.Random(17)
        app = create_app(
            SimpleNamespace(
                player=player,
                library=source.library,
                _ledger=lambda: source.ledger,
            )
        )
        runtime = app.state.stations.default
        plan = SlotPlan(
            new_id(),
            player._cursor_serial,
            entries[0],
            0,
            entries[0],
            entries[1],
            "queue",
            (),
            None,
            None,
            None,
            None,
            (),
        )
        player._slot_plan = plan
        player._voice_tracking_requested = True
        client = TestClient(app, **LOCAL)
        [choice] = client.get("/api/beds/choices").json()["beds"]
        assert "Short bed" in choice["label"]
        fields = _VoiceFields(
            slot_id=plan.slot_id,
            ending_id=str(catalog.record_for_path(entries[0].path)["id"]),
            upcoming_id=str(catalog.record_for_path(entries[1].path)["id"]),
            bed_id=choice["id"],
            placement="auto",
            transition_revision=player._transition_revision(plan),
            transition_choices="[]",
        )
        queue = list(player._state.queue)
        history = list(player._state.play_history)
        ledger_writes = source.ledger.writes
        catalog_version = catalog.change_versions()
        rng_state = player._random.getstate()
        reply = client.post(
            "/api/voice-tracks/preview",
            data=fields.model_dump(exclude_none=True),
            files={"file": ("take.wav", wav(seconds=12), "audio/wav")},
            headers={"Origin": LOCAL["base_url"]},
        )
        assert reply.status_code == 200, reply.text
        preview, rate = sf.read(io.BytesIO(reply.content))
        assert rate == SR and preview.shape[1] == 2
        # Both songs peak at 0.1. The middle of the gap contains a looping
        # bed on the left and the uninterrupted recording on the right.
        assert preview[10 * SR, 0] == pytest.approx(0.75 * 10**-0.6, abs=0.0001)
        assert preview[10 * SR, 1] == pytest.approx(0.4, abs=0.0001)
        assert np.max(preview[:, 1]) > 0.2
        assert 8 < len(preview) / rate < 30
        assert runtime.breaks.listing() == []
        assert player._slot_plan is plan and not plan.pinned
        assert player._state.queue == queue and list(player._state.play_history) == history
        assert player._random.getstate() == rng_state
        assert source.ledger.writes == ledger_writes
        assert catalog.change_versions() == catalog_version


@pytest.mark.parametrize("vocal,expected_seconds", [(12.0, 22.0), (None, 15.0)])
def test_preview_retains_outgoing_context_voice_and_incoming_vocal_context(
    station,
    tmp_path,
    monkeypatch,
    vocal,
    expected_seconds,
):
    fields = fields_for(station)
    # The same recording can occur twice. Replace only the first occurrence.
    plan = station.player._slot_plan
    liner = plan.ending
    plan.liners = ((liner, True), (liner, True))
    plan.transition_items = (
        TransitionItem("first", "liner", "queued", "First", entry=liner),
        TransitionItem("second", "liner", "queued", "Second", entry=liner),
    )
    fields.transition_revision = station.player._transition_revision(plan)
    fields.transition_choices = (
        '[{"id":"first","action":"replace"},{"id":"second","action":"after"}]'
    )
    take = tmp_path / "take.wav"
    take.write_bytes(wav())
    calls = []

    def render(current, upcoming, offset, **kwargs):
        calls.append((current, upcoming, kwargs))
        if upcoming is not None:
            proposed = kwargs["breaks"][-1]
            return SimpleNamespace(
                audio=np.ones((12 * SR, 2), np.float32) * 0.1,
                next_start_offset=2 * SR,
                next_glide=None,
                overlap_frames=2 * SR,
                next_entry_offset=0,
                next_playback_rate=1,
                break_events=((10 * SR, proposed.break_id, 12 * SR),),
                liner_events=(),
                intro_events=(),
            )
        return SimpleNamespace(audio=np.ones((20 * SR, 2), np.float32) * 0.2)

    private = SimpleNamespace(_render_track=render, saved_points=lambda _entry: {"intro": vocal})
    monkeypatch.setattr("autodj.review_source._source", lambda *_args: object())
    monkeypatch.setattr("autodj.review_render._player", lambda *_args: private)
    monkeypatch.setattr("autodj.beds.resolve_bed", lambda *_args: None)
    output = render_transition_preview(station.station, fields, take, tmp_path)
    audio, rate = sf.read(output)
    assert rate == SR
    assert len(audio) / rate == expected_seconds
    assert calls[0][0] is plan.ending and calls[0][1] is plan.upcoming
    assert calls[0][2]["breaks"][-1].path == take
    assert calls[0][2]["liners"] == ((liner, True),)
    assert calls[0][2]["transition_order"][0] == "second"
    assert calls[0][2]["transition_order"][-1].startswith("break:")
    assert station.desk.listing() == []
    assert not station.player._slot_plan.pinned
