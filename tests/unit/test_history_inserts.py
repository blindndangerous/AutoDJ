"""Liners, ads, matched intros and other inserted audio in the play history (#601).

Each inserted item that airs is a ``play_history`` row with its own kind.
The repeat rules, the music History view, the now-playing history and the
royalty reports keep counting songs only, unless asked for everything.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import numpy as np
import pytest

from autodj._bridge import PlayerBridge
from autodj.catalog import LibraryCatalog, normalize_path
from autodj.history_kinds import INSERT_KINDS, history_kind
from autodj.playlog import plays_between, soundexchange_report
from autodj.station_ledger import StationLedger
from autodj.station_store import StationStore
from tests.unit.test_library import make_entry

T0 = datetime(2026, 10, 1, 12, tzinfo=UTC)


def _at(seconds: float) -> str:
    return (T0 + timedelta(seconds=seconds)).isoformat()


def _song(event_id: str, path: str, seconds: float, duration: float = 180.0) -> dict:
    return {
        "event_id": event_id,
        "path": path,
        "title": f"Song {event_id}",
        "artist": "Artist",
        "duration": duration,
        "played_at": _at(seconds),
        "performances": 3,
    }


def _insert(event_id: str, kind: str, seconds: float, path: str | None = None) -> dict:
    return {
        "event_id": event_id,
        "path": path,
        "title": f"{kind} {event_id}",
        "artist": "",
        "duration": 8.0,
        "played_at": _at(seconds),
        "kind": kind,
    }


@pytest.fixture
def store(tmp_path: Path):
    opened = StationStore(tmp_path / "station.db", "default")
    try:
        yield opened
    finally:
        opened.close()


def _mixed(store: StationStore, music: str) -> None:
    store.write_history(
        [
            _song("a", music, 0),
            # A liner over the handoff, 170 s into the first song.
            _insert("liner", "liner", 170, path=str(Path(music).with_name("id.wav"))),
            _insert("intro", "matched_intro", 175),
            _song("b", music, 178),
            _insert("check", "time_check", 200),
            _insert("spot", "ad", 210),
        ],
        [],
    )


def test_the_kinds_are_the_documented_vocabulary() -> None:
    assert {"liner", "ad", "matched_intro", "time_check", "cart", "voice_track"} <= INSERT_KINDS
    assert not {"song", "live"} & INSERT_KINDS
    assert history_kind({"kind": "song", "track_kind": "liner"}) == "liner"
    assert history_kind({"kind": "song", "track_kind": "music"}) == "song"
    assert history_kind({}) == "song"
    assert history_kind({"kind": "matched_intro"}) == "matched_intro"
    assert history_kind({"kind": "live"}) == "live"


def test_inserted_items_are_stored_with_their_kind_and_no_path(store, tmp_path) -> None:
    _mixed(store, str(tmp_path / "song.flac"))
    rows = store.recent_history(10, inserts=10)
    assert [(row["event_id"], row["kind"]) for row in rows] == [
        ("a", "song"),
        ("liner", "liner"),
        ("intro", "matched_intro"),
        ("b", "song"),
        ("check", "time_check"),
        ("spot", "ad"),
    ]
    assert rows[2]["path"] is None
    assert rows[0]["track_kind"] == ""


def test_an_unknown_kind_is_still_a_song(store, tmp_path) -> None:
    store.write_history([{**_song("x", str(tmp_path / "x.flac"), 0), "kind": "mystery"}], [])
    assert store.recent_history(1)[0]["kind"] == "song"


def test_an_inserted_item_without_a_title_or_time_is_refused(store) -> None:
    bad = _insert("bad", "liner", 0)
    del bad["played_at"]
    store.write_history([bad, {**_insert("untitled", "ad", 0), "title": None}], [])
    assert store.recent_history(10, inserts=10) == []


def test_repeat_rules_count_songs_only(store, tmp_path) -> None:
    """ADR-0006-07."""
    _mixed(store, str(tmp_path / "song.flac"))
    assert [row["title"] for row in store.recent_plays(10)] == ["Song a", "Song b"]


def test_the_play_log_leaves_inserted_items_out_and_keeps_song_lengths(store, tmp_path) -> None:
    """ADR-0006-07."""
    _mixed(store, str(tmp_path / "song.flac"))
    rows = store.play_log(T0 - timedelta(hours=1), T0 + timedelta(hours=1))
    assert [(row["title"], row["kind"]) for row in rows] == [
        ("Song a", "song"),
        ("Song b", "song"),
    ]
    # The next song, not the liner over the handoff, ends the first one.
    assert rows[0]["following_at"] == _at(178)
    assert rows[1]["following_at"] is None
    assert [row["title"] for row in store.play_log()] == ["Song a", "Song b"]


def test_a_standalone_speech_segment_ends_the_song_before_it(store, tmp_path) -> None:
    """ADR-0006-07."""
    music = str(tmp_path / "song.flac")
    store.write_history(
        [
            _song("skipped", music, 0),
            # A liner over the skip still leaves the song playing under it.
            _insert("liner", "liner", 20),
            # A show's segment airs on its own: the song stopped when it began.
            {
                **_insert("segment", "speech", 30, path=str(tmp_path / "segment.wav")),
                "duration": 60.0,
            },
            _song("next", music, 90),
        ],
        [],
    )
    window = (T0 - timedelta(hours=1), T0 + timedelta(hours=1))
    songs = store.play_log(*window)
    assert [(row["title"], row["following_at"]) for row in songs] == [
        ("Song skipped", _at(30)),
        ("Song next", None),
    ]
    everything = store.play_log(*window, include_inserts=True)
    assert [(row["kind"], row["following_at"]) for row in everything] == [
        ("song", _at(30)),
        ("liner", None),
        ("speech", _at(90)),
        ("song", None),
    ]


def test_an_aired_item_before_the_saved_history_loads_is_kept(store, tmp_path) -> None:
    store.write_history([_song("old", str(tmp_path / "old.flac"), 0)], [])
    bridge = _bridge(ledger=StationLedger(store), library=SimpleNamespace())
    bridge.player.restore_repeat_history = MagicMock()
    bridge.record_aired("time_check", title="Time check", duration=3)
    bridge.load_persistent_state()
    assert [row["title"] for row in bridge.history_page(1, 50, liners=True)["items"]] == [
        "Time check"
    ]


def test_the_play_log_can_include_inserted_items(store, tmp_path) -> None:
    _mixed(store, str(tmp_path / "song.flac"))
    rows = store.play_log(T0 - timedelta(hours=1), T0 + timedelta(hours=1), include_inserts=True)
    assert [row["kind"] for row in rows] == [
        "song",
        "liner",
        "matched_intro",
        "song",
        "time_check",
        "ad",
    ]
    assert rows[0]["following_at"] == _at(178)
    # An inserted item keeps its own length: nothing cuts it short.
    assert rows[1]["following_at"] is None


def test_a_database_written_before_inserted_items_keeps_working(tmp_path: Path) -> None:
    """ADR-0006-07."""
    path = tmp_path / "station.db"
    with closing(sqlite3.connect(path)) as db:
        db.executescript(
            "CREATE TABLE play_history (event_id TEXT PRIMARY KEY NOT NULL, entry_id TEXT, "
            "path TEXT, title TEXT NOT NULL, artist TEXT NOT NULL, duration REAL NOT NULL, "
            "played_at TEXT NOT NULL, interrupted INTEGER NOT NULL DEFAULT 0, "
            "performances INTEGER, station TEXT NOT NULL DEFAULT 'default', "
            "kind TEXT NOT NULL DEFAULT 'song', ended_at TEXT, "
            "album TEXT NOT NULL DEFAULT '', track_kind TEXT NOT NULL DEFAULT '');"
            "INSERT INTO play_history (event_id,path,title,artist,duration,played_at,"
            "track_kind) VALUES ('old','/m/old.flac','Old','A',100,'2026-09-01T12:00:00+00:00',"
            "'music'), ('clip','/l/id.wav','ID','',5,'2026-09-01T12:01:40+00:00','liner');"
        )
        db.commit()
    opened = StationStore(path, "default")
    try:
        opened.write_history([_insert("new", "matched_intro", 0)], [])
        assert [row["kind"] for row in opened.recent_history(10, inserts=10)] == [
            "song",
            "song",
            "matched_intro",
        ]
        assert [history_kind(row) for row in opened.recent_history(10, inserts=10)] == [
            "song",
            "liner",
            "matched_intro",
        ]
        assert [row["title"] for row in opened.recent_plays(10)] == ["Old"]
        start = datetime(2026, 9, 1, tzinfo=UTC)
        assert [row["title"] for row in opened.play_log(start, start + timedelta(days=1))] == [
            "Old",
            "ID",
        ]
    finally:
        opened.close()


def test_pending_rows_for_the_repeat_rules_leave_inserted_items_out(store, tmp_path) -> None:
    """ADR-0006-07."""
    ledger = StationLedger(store)
    ledger.remember_history(_song("a", str(tmp_path / "a.flac"), 0))
    ledger.remember_history(_insert("liner", "liner", 5, path=str(tmp_path / "id.wav")))
    assert [row["event_id"] for row in ledger.pending_history()] == ["a"]
    ledger.flush()
    assert [row["kind"] for row in ledger.recent_history(10, inserts=10)] == ["song", "liner"]


@pytest.fixture
def catalog(tmp_path: Path):
    music = tmp_path / "Music"
    music.mkdir()
    song = music / "song.flac"
    song.write_bytes(b"audio")
    with LibraryCatalog(tmp_path / "library.db") as opened:
        opened.add_source(music)
        opened.put_entry(make_entry(song))
        yield opened, str(song)


def test_the_export_counts_songs_unless_asked_for_everything(catalog, store) -> None:
    """ADR-0006-07."""
    library, song = catalog
    _mixed(store, song)
    start, end = T0 - timedelta(hours=1), T0 + timedelta(hours=1)

    def read(_path: str) -> tuple[str, str]:
        return "", ""

    songs = plays_between(library, start, end, read_tags=read, station_store=store)
    assert [play.kind for play in songs] == ["song", "song"]
    assert songs[0].duration == 178
    everything = plays_between(
        library, start, end, read_tags=read, station_store=store, include_inserts=True
    )
    assert [play.kind for play in everything] == [
        "song",
        "liner",
        "matched_intro",
        "song",
        "time_check",
        "ad",
    ]
    assert everything[0].duration == 178
    assert everything[1].duration == 8
    # SoundExchange reports songs only, whatever it is given.
    report = soundexchange_report(everything, "Example", "A")
    assert "liner liner" not in report
    assert "matched_intro intro" not in report
    assert report.count("Song b") == 1


# ---------------------------------------------------------------------------
# Recording: the bridge, the player's handoff events and the liner scheduler
# ---------------------------------------------------------------------------


def _bridge(ledger=None, library=None) -> PlayerBridge:
    return PlayerBridge(player=MagicMock(), sim=MagicMock(), ledger=ledger, library=library)


def test_the_bridge_records_an_inserted_item_without_disturbing_song_history() -> None:
    """ADR-0006-08."""
    ledger = MagicMock()
    bridge = _bridge(ledger=ledger, library=MagicMock())
    bridge.library.kind_for_path.return_value = "music"
    bridge.on_track_started(
        SimpleNamespace(path="/music/song.flac", title="Song", artist="Artist", length=60)
    )
    bridge.record_aired("matched_intro", title="Intro for Song", duration=4.5)
    bridge.record_aired("liner", title="Station ID", path="/liners/id.wav", duration=6)

    # Now playing and other song readers see the songs only, as before.
    assert [row["title"] for row in bridge.history_snapshot()] == ["Song"]
    everything = bridge.history_page(1, 50, liners=True)["items"]
    assert [(row["title"], row["kind"]) for row in everything] == [
        ("Station ID", "liner"),
        ("Intro for Song", "matched_intro"),
        ("Song", "song"),
    ]
    assert everything[1]["path"] is None
    assert everything[1]["duration"] == 4.5
    written = [call.args[0] for call in ledger.remember_history.call_args_list]
    assert [row.get("kind") for row in written] == [None, "matched_intro", "liner"]
    assert all(row["performances"] is None for row in written[1:])
    # An inserted item is not a song play: last-played times stay as they were.
    assert [call.args[0] for call in ledger.remember_play.call_args_list] == ["/music/song.flac"]


def test_a_liner_file_played_as_a_track_stays_in_the_songs_view() -> None:
    bridge = _bridge(ledger=MagicMock(), library=MagicMock())
    # The player's cached liner paths, not a library lookup per song.
    bridge.player._is_liner = lambda entry: entry.path.startswith("/liners")
    bridge.on_track_started(SimpleNamespace(path="/liners/id.wav", title="ID", artist="", length=5))
    bridge.on_track_started(SimpleNamespace(path="/music/a.flac", title="A", artist="", length=5))
    bridge.library.kind_for_path.assert_not_called()
    # As before #601, History and now playing list it with the songs.
    assert [row["title"] for row in bridge.history_snapshot()] == ["ID", "A"]
    page = bridge.history_page(1, 50)
    assert [(row["title"], row["kind"]) for row in page["items"]] == [
        ("A", "song"),
        ("ID", "liner"),
    ]


def test_aired_bed_keeps_its_kind_and_album_in_pending_and_saved_history(
    catalog, store, tmp_path, monkeypatch
) -> None:
    """ADR-0006-11."""
    library, song_path = catalog
    ledger = StationLedger(store, lambda _: SimpleNamespace(album="Retagged"), lambda _: "music")
    bridge = _bridge(ledger=ledger, library=SimpleNamespace(catalog=library))
    path = str(tmp_path / "bed.wav")
    bed = SimpleNamespace(
        path=path, title="Underscore", artist="Studio", album="Bed album", length=60
    )
    song = SimpleNamespace(path=song_path, title="Song", artist="Artist", length=120)
    bridge.player._is_bed = lambda entry: entry is bed
    clock = MagicMock()
    clock.now.side_effect = [T0, T0 + timedelta(seconds=30), T0 + timedelta(seconds=60)]
    monkeypatch.setattr("autodj._bridge.datetime", clock)

    bridge.on_track_started(song)
    bridge.on_track_started(bed)
    bridge.on_track_started(song)
    assert [row["title"] for row in bridge.history_snapshot()] == ["Song", "Song"]
    items = bridge.history_page(1, 50, liners=True)["items"]
    assert [(row["title"], row["kind"]) for row in items] == [
        ("Song", "song"),
        ("Underscore", "bed"),
        ("Song", "song"),
    ]
    assert items[1]["album"] == "Bed album"
    assert set(ledger.last_played()) == {normalize_path(song_path)}
    assert [row["title"] for row in ledger.pending_history()] == ["Song", "Song"]
    start, end = T0 - timedelta(seconds=1), T0 + timedelta(minutes=3)
    options = {"read_tags": lambda _: ("", ""), "station_store": store}
    pending, interrupted = ledger.history_overlay()

    def verify_exports(**overlay) -> None:
        songs = plays_between(library, start, end, **options, **overlay)
        assert [(play.kind, play.duration) for play in songs] == [("song", 30), ("song", 120)]
        aired = plays_between(library, start, end, include_inserts=True, **options, **overlay)
        assert [(play.kind, play.duration) for play in aired] == [
            ("song", 30),
            ("bed", 30),
            ("song", 120),
        ]
        assert (aired[1].title, aired[1].artist, aired[1].album) == (
            "Underscore",
            "Studio",
            "Bed album",
        )
        assert "Underscore" not in soundexchange_report(aired, "Example", "A")

    verify_exports(pending_rows=pending, interrupted_ids=interrupted)
    ledger.flush()
    verify_exports()
    assert [row["title"] for row in store.recent_plays(10)] == ["Song", "Song"]
    assert store.filtered_history(start, end, nonmusic=False, query="Bed album") == []
    [filtered] = store.filtered_history(start, end, nonmusic=True, query="Bed album")
    assert (filtered["kind"], filtered["track_kind"]) == ("bed", "bed")
    assert store.recent_history(10, inserts=10)[1]["album"] == "Bed album"


def test_a_show_speech_segment_is_speech_not_a_song(store, tmp_path) -> None:
    """ADR-0006-07."""
    library = SimpleNamespace(catalog=MagicMock())
    library.catalog.sources.return_value = []
    ledger = StationLedger(store)
    bridge = _bridge(ledger=ledger, library=library)
    segment = SimpleNamespace(
        path=str(tmp_path / "segment.wav"), title="Weather", artist="", length=30.0
    )
    segment._prepared_clip = True
    song = SimpleNamespace(path=str(tmp_path / "song.flac"), title="Song", artist="A", length=60.0)
    bridge.on_track_started(song)
    bridge.on_track_started(segment)

    assert [row["title"] for row in bridge.history_snapshot()] == ["Song"]
    assert [row["kind"] for row in bridge.history_page(1, 50, liners=True)["items"]] == [
        "speech",
        "song",
    ]
    assert segment.path not in ledger.last_played()
    assert [row["title"] for row in ledger.pending_history()] == ["Song"]
    ledger.flush()
    assert [row["title"] for row in store.recent_plays(10)] == ["Song"]
    assert [row["kind"] for row in store.recent_history(10, inserts=10)] == ["song", "speech"]
    start, end = T0 - timedelta(days=1), datetime.now(UTC) + timedelta(days=1)

    def read(_path: str) -> tuple[str, str]:
        return "", ""

    plays = plays_between(library.catalog, start, end, read_tags=read, station_store=store)
    assert [play.title for play in plays] == ["Song"]
    assert "Weather" not in soundexchange_report(
        plays_between(
            library.catalog,
            start,
            end,
            read_tags=read,
            station_store=store,
            include_inserts=True,
        ),
        "Example",
        "A",
    )


def test_the_bridge_refuses_a_kind_it_does_not_know() -> None:
    bridge = _bridge()
    with pytest.raises(ValueError, match="kind"):
        bridge.record_aired("song", title="Not an insert")
    assert bridge.history_page(1, 50, liners=True)["items"] == []


def test_inserted_items_never_push_songs_out_of_history(store, tmp_path) -> None:
    """ADR-0006-07."""
    from autodj._bridge import HISTORY_AIRED_ROWS, HISTORY_VIEW_ROWS

    ledger = StationLedger(store)
    bridge = _bridge(ledger=ledger, library=SimpleNamespace())
    for index in range(HISTORY_VIEW_ROWS + 20):
        bridge.on_track_started(
            SimpleNamespace(
                path=str(tmp_path / f"{index}.flac"), title=f"S{index}", artist="", length=1
            )
        )
        for _ in range(4):
            bridge.record_aired("liner", title="ID", duration=1)
    music = bridge.history_page(1, 500)
    assert music["total"] == HISTORY_VIEW_ROWS
    assert music["items"][-1]["title"] == "S20"
    assert len(bridge._aired_history) == HISTORY_AIRED_ROWS
    everything = bridge.history_page(1, 500, liners=True)
    assert everything["total"] == HISTORY_VIEW_ROWS
    assert [row["kind"] for row in everything["items"][:5]] == ["liner"] * 4 + ["song"]

    # After a restart the songs view is as full, whatever aired between.
    ledger.flush()
    restored = _bridge(ledger=StationLedger(store), library=SimpleNamespace())
    restored.player.restore_repeat_history = MagicMock()
    restored.load_persistent_state()
    assert restored.history_page(1, 500)["total"] == HISTORY_VIEW_ROWS
    assert len(restored._aired_history) == HISTORY_AIRED_ROWS
    assert (
        restored.history_page(1, 500, liners=True)["items"][4]["title"]
        == f"S{HISTORY_VIEW_ROWS + 19}"
    )


def _player():
    from autodj.player import Player
    from tests.unit._fakes import make_cfg_mock, make_sim_index

    player = Player(make_cfg_mock(), make_sim_index(4))
    player.load_lyrics_in_background = MagicMock()  # type: ignore[method-assign]
    return player


def test_the_player_reports_each_handoff_item_once_as_it_airs() -> None:
    """ADR-0006-08."""
    from autodj.breaks import AD_SCHEDULE, VOICE_TRACK
    from autodj.mixbus import RenderedTrack

    player = _player()
    song, following, liner = player._sim.entries[:3]
    breaks = {
        "spot": SimpleNamespace(kind="ad", source=AD_SCHEDULE, label="Example Motors, Sale"),
        "voice": SimpleNamespace(kind="dj", source=VOICE_TRACK, label="Back-announce"),
        "news": SimpleNamespace(kind="news", source="announcer", label="Headlines"),
    }
    desk = MagicMock()
    desk.get.side_effect = breaks.get
    player.break_desk = desk
    player.matched_intros = MagicMock()
    aired: list[tuple[str, dict]] = []
    player.on_item_aired = lambda kind, **fields: aired.append((kind, fields))
    render = RenderedTrack(
        song,
        np.zeros((44100, 2), np.float32),
        following,
        0,
        "",
        liner_events=((100, liner, False),),
        break_events=((200, "spot", 300), (400, "voice", 500), (600, "news", 700)),
        intro_events=((800, "intro-1", 44100 // 2 + 800, "Intro for the next song"),),
    )
    player._on_track_start(render)
    player._on_position(1000)
    player._on_position(2000)  # heard already: nothing more

    assert [kind for kind, _fields in aired] == [
        "liner",
        "ad",
        "voice_track",
        "news",
        "matched_intro",
    ]
    fields = dict(aired)
    assert fields["liner"]["path"] == liner.path
    assert fields["liner"]["title"] == liner.title
    assert fields["ad"]["title"] == "Example Motors, Sale"
    assert fields["ad"]["duration"] == pytest.approx(100 / 44100)
    assert fields["matched_intro"] == {
        "title": "Intro for the next song",
        "duration": pytest.approx(0.5),
    }


def test_the_player_reports_nothing_without_a_listener() -> None:
    from autodj.mixbus import RenderedTrack

    player = _player()
    song, following, liner = player._sim.entries[:3]
    render = RenderedTrack(
        song,
        np.zeros((4410, 2), np.float32),
        following,
        0,
        "",
        liner_events=((100, liner, False),),
    )
    player._on_track_start(render)
    player._on_position(1000)  # no on_item_aired: nothing breaks


class _Bus:
    """A mix bus that starts liners at once, or holds them while a live DJ is on."""

    def __init__(self, live: bool = False) -> None:
        self.live = live
        self.deferred = None

    def play_liner(self, audio, duck_db, at=None, *, after_live=False, on_start=None):
        if not self.live:
            if on_start is not None:
                on_start()
        elif after_live:
            self.deferred = on_start

    def hand_back(self) -> None:
        self.live = False
        if self.deferred is not None:
            self.deferred()
            self.deferred = None


def _scheduler(tmp_path: Path, bus=None):
    from autodj.liner_scheduler import LinerScheduler

    cfg = SimpleNamespace(
        liners_enabled=True,
        liners_every_n_songs=0,
        liners_every_minutes=0,
        liners_random_min_minutes=0,
        liners_random_max_minutes=0,
        liners_duck_db=-8.0,
        liners_talk_up=False,
        transition_mode="full_intro_outro",
        pick_mode="similarity",
    )
    folder = tmp_path / "liners"
    folder.mkdir()
    (folder / "Station ID.wav").write_bytes(b"x")
    return LinerScheduler(
        cfg,
        folder,
        bus or _Bus(),
        decoder=lambda _root, _name: np.zeros((44100 * 2, 2), np.float32),
    )


def test_the_scheduler_reports_liners_time_checks_and_carts_that_play(tmp_path) -> None:
    scheduler = _scheduler(tmp_path)
    aired: list[tuple[str, dict]] = []
    scheduler.on_aired = lambda kind, **fields: aired.append((kind, fields))

    assert scheduler.fire("Station ID.wav") == "Station ID.wav"
    scheduler.play_audio(np.zeros((44100, 2), np.float32))
    scheduler.play_audio(np.zeros((22050, 2), np.float32), kind="liner", title="Scheduled ID")
    scheduler.play_cart(np.zeros((44100 * 3, 2), np.float32), -6.0, title="Jingle")

    assert aired == [
        (
            "liner",
            {
                "title": "Station ID",
                "path": str(tmp_path / "liners" / "Station ID.wav"),
                "duration": 2.0,
            },
        ),
        ("time_check", {"title": "Time check", "path": None, "duration": 1.0}),
        ("liner", {"title": "Scheduled ID", "path": None, "duration": 0.5}),
        ("cart", {"title": "Jingle", "path": None, "duration": 3.0}),
    ]


def test_a_liner_held_for_a_live_dj_is_recorded_when_it_airs(tmp_path) -> None:
    """ADR-0006-08."""
    bus = _Bus(live=True)
    scheduler = _scheduler(tmp_path, bus=bus)
    aired: list[str] = []
    scheduler.on_aired = lambda kind, **_fields: aired.append(kind)
    scheduler.fire("Station ID.wav")  # waits for the DJ to hand back
    scheduler.play_audio(np.zeros((44100, 2), np.float32))  # a time check: dropped
    scheduler.play_cart(np.zeros((4410, 2), np.float32), -6.0)  # dropped too
    assert aired == []
    bus.hand_back()
    assert aired == ["liner"]


def test_a_scheduler_snapshot_never_reports(tmp_path) -> None:
    """ADR-0006-08."""
    scheduler = _scheduler(tmp_path)
    scheduler.on_aired = MagicMock()
    assert scheduler.snapshot().on_aired is None


def _mix_bus(frames: int = 44100):
    from autodj.indexer import IndexEntry
    from autodj.mixbus import BusEvents, MixBus, RenderedTrack

    entry = IndexEntry("/m/a.flac", "A", "", "", "", 120, 2000, 1.0, 0.1, -1, -1, 0.0)
    track = RenderedTrack(entry, np.full((frames, 2), 0.1, np.float32), None, 0, "")
    tracks = [track]
    bus = MixBus(
        BusEvents(
            on_track_start=lambda _track: None,
            on_position=lambda _pos: None,
            on_need_track=lambda: tracks.pop(0) if tracks else None,
        ),
        eq_gains=lambda: (1.0, 1.0, 1.0),
    )
    bus.start_set()
    return bus, track


def test_the_bus_says_when_a_cued_liner_really_starts() -> None:
    """ADR-0006-08."""
    from autodj.mixbus import LinerCue

    bus, track = _mix_bus()
    bus.render_block()
    started: list[int] = []
    cue = LinerCue(track, MixBusBlock * 5)
    bus.play_liner(
        np.zeros((882, 2), np.float32), -6.0, at=cue, on_start=lambda: started.append(bus._pos)
    )
    for _ in range(3):
        bus.render_block()
    assert started == []  # cued, not yet on the air
    for _ in range(3):
        bus.render_block()
    assert started == [MixBusBlock * 5]  # once, as its block played
    now: list[bool] = []
    bus.play_liner(np.zeros((882, 2), np.float32), -6.0, on_start=lambda: now.append(True))
    assert now == [True]
    # A cue whose track ends first never starts, so it is never listed.
    dropped: list[bool] = []
    bus.play_liner(
        np.zeros((882, 2), np.float32),
        -6.0,
        at=LinerCue(track, 10**9),
        on_start=lambda: dropped.append(True),
    )
    for _ in range(60):
        bus.render_block()
    assert dropped == []


MixBusBlock = 882
