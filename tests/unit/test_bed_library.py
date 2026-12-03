from pathlib import Path
from unittest.mock import Mock

import numpy as np
import pytest

from autodj.config import (
    AutoDJConfig,
    HuggingFaceConfig,
    IndexConfig,
    LibraryConfig,
    ModelConfig,
    PlaybackConfig,
)
from autodj.indexer import IndexEntry
from autodj.library import LibraryManager


class Similarity:
    def replace_catalog_faiss(self, entries, index):
        self.entries = tuple(entries)


@pytest.fixture
def library(tmp_path):
    music = tmp_path / "Music"
    bed = tmp_path / "Beds"
    music.mkdir()
    bed.mkdir()
    cfg = AutoDJConfig(
        library=LibraryConfig(music_dir=music, supported_formats=["flac"]),
        index=IndexConfig(index_dir=tmp_path / "index", model_dir=tmp_path / "models"),
        playback=PlaybackConfig(),
        model=ModelConfig(),
        huggingface=HuggingFaceConfig(),
        config_path=tmp_path / "config.toml",
    )
    (cfg.index.stations_dir / "default" / "liners").mkdir(parents=True)
    manager = LibraryManager(cfg, Similarity())
    source = manager.catalog.add_source(bed, "bed", analysis="audio")
    try:
        yield manager, bed, source
    finally:
        manager.close()


def _entry(path: Path) -> IndexEntry:
    return IndexEntry(
        str(path),
        path.stem,
        "Artist",
        "Album",
        "",
        120,
        2001,
        180.0,
        0.25,
        -1,
        -1,
        0.0,
    )


def test_bed_is_a_separate_recording_type_and_not_a_playout_entry(library):
    manager, bed, _source = library
    path = bed / "weather.flac"
    path.write_bytes(b"audio")
    manager.catalog.put_entry(_entry(path), "bed", points={"start": 0.0, "end": 180.0})
    manager.refresh()

    assert [Path(entry.path).name for entry in manager.entries_snapshot("bed")] == ["weather.flac"]
    assert manager.kind_for_path(path) == "bed"
    assert manager.entry_for_path(path) is None
    assert manager.recording_for_path(path).title == "weather"
    assert manager.browse_tracks("bed")["results"][0]["kind"] == "bed"
    assert manager.browse_tracks("music")["total"] == 0
    assert manager.snapshot()["beds_ready"] == 1


def test_bed_scan_runs_local_basic_and_audio_analysis_with_bed_identity(library, monkeypatch):
    manager, bed, source = library
    path = bed / "weather.flac"
    path.write_bytes(b"audio")
    decoded = Mock(return_value=(_entry(path), {"start": 0.0, "end": 180.0}))
    audio_analysis = Mock()
    monkeypatch.setattr("autodj.library.analyze_basic", decoded)
    monkeypatch.setattr("autodj.library.load_for_analysis", lambda _path: np.zeros((2, 2)))
    monkeypatch.setattr(manager, "_dj_analyse", audio_analysis)
    # tests/conftest.py disables optional Audio analysis for the suite by default.
    monkeypatch.setattr(manager, "dj_analysis_enabled", lambda: True)
    assert manager.dj_analysis_enabled()
    assert manager.catalog.analysis_for_path(path) == "audio"

    manager.scan({source["id"]})

    assert decoded.call_args.kwargs["kind"] == "bed"
    assert decoded.call_args.kwargs["audio"] is not None
    assert manager.catalog.record_for_path(path)["kind"] == "bed"
    assert audio_analysis.call_count >= 1
    assert audio_analysis.call_args_list[0].args[1] is not None
    assert manager.recording_for_path(path) is not None
    assert manager.entry_for_path(path) is None
