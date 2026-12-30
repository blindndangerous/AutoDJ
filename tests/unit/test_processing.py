from __future__ import annotations

import io
import re
import shutil
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock

import numpy as np
import pytest
import soundfile as sf

from autodj import processing

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="FFmpeg is unavailable")


def _source(path: Path, *, silence: bool = False) -> Path:
    rate = 44_100
    t = np.arange(rate * 3, dtype=np.float32) / rate
    signal = np.zeros_like(t) if silence else 0.12 * np.sin(2 * np.pi * 440 * t)
    sf.write(path, np.column_stack((signal, signal)), rate, subtype="PCM_16")
    return path


@pytest.mark.parametrize("kind", ["music", "liner", "voice"])
def test_quiet_break_accepted_for_upload_can_be_processed_for_air(
    tmp_path: Path, kind: str
) -> None:
    from autodj.breaks_api import _decode_cues
    from autodj.stereo import SAMPLE_RATE

    t = np.arange(4 * SAMPLE_RATE, dtype=np.float32) / SAMPLE_RATE
    voice = 0.002 * np.sin(2 * np.pi * 220 * t) * (0.5 + 0.5 * np.sin(2 * np.pi * 3 * t))
    source = tmp_path / "quiet.wav"
    sf.write(source, np.column_stack((voice, voice)), SAMPLE_RATE)
    assert _decode_cues(source, 300.0)
    audio, measurement = processing.load_and_measure_audio(source, kind, 301.0, input_format="wav")
    assert len(audio) > 0
    assert processing.TARGET_LUFS[kind] - measurement["lufs"] > 24.0
    assert measurement["gain_db"] == 24.0
    assert measurement["gain_db"] == processing.MAX_GAIN_DB
    assert processing.loudness_matches(measurement, source, kind)
    assert not processing.loudness_matches(dict(measurement, gain_db=18.0), source, kind)
    separate = processing.analyze_loudness(source, kind)
    assert separate["gain_db"] == processing.MAX_GAIN_DB
    assert processing.loudness_matches(separate, source, kind)
    decoded = processing.load_processed_audio(source, separate, kind)
    assert np.isfinite(decoded).all() and np.any(decoded)


def _mono_48k_source(path: Path) -> Path:
    rate = 48_000
    t = np.arange(rate * 2, dtype=np.float32) / rate
    sf.write(path, 0.12 * np.sin(2 * np.pi * 440 * t), rate, subtype="PCM_16")
    return path


def test_loudness_measurement_and_original_music_playout(tmp_path: Path) -> None:
    source = _source(tmp_path / "song.wav")
    before = source.stat()
    measurement = processing.analyze_loudness(source)
    audio = processing.load_processed_audio(source, measurement)

    assert measurement["lufs"] == pytest.approx(-19.1, abs=1.0)
    assert measurement["gain_db"] == pytest.approx(-8.9, abs=1.0)
    assert audio.shape == (3 * processing.SAMPLE_RATE, 2)
    assert np.isfinite(audio).all()
    assert source.stat().st_mtime_ns == before.st_mtime_ns
    assert processing.loudness_matches(measurement, source)
    assert list(tmp_path.iterdir()) == [source]


def test_liner_filter_preserves_duration_and_relative_level(tmp_path: Path) -> None:
    source = _source(tmp_path / "liner.wav")
    music = processing.analyze_loudness(source)
    liner_measurement = processing.analyze_loudness(source, "liner")
    music_audio = processing.load_processed_audio(source, music)
    liner_audio = processing.load_processed_audio(source, liner_measurement, "liner")

    assert liner_audio.shape == music_audio.shape
    assert np.isfinite(liner_audio).all()
    assert liner_measurement["lufs"] == pytest.approx(music["lufs"], abs=0.2)
    # IDs and music have the same loudness target.
    assert (
        liner_measurement["lufs"] + liner_measurement["gain_db"] - music["lufs"] - music["gain_db"]
    ) == pytest.approx(0.0)


def test_loudness_validation_rejects_silence_stale_and_bad_gain(tmp_path: Path) -> None:
    silence = _source(tmp_path / "silence.wav", silence=True)
    with pytest.raises(ValueError, match="silent"):
        processing.analyze_loudness(silence)

    source = _source(tmp_path / "song.wav")
    measurement = processing.analyze_loudness(source)
    altered = dict(measurement, gain_db=99)
    assert not processing.loudness_matches(altered, source)
    with pytest.raises(ValueError, match="stale"):
        processing.load_processed_audio(source, altered)
    source.write_bytes(source.read_bytes() + b"x")
    assert not processing.loudness_matches(measurement, source)


@pytest.mark.parametrize("kind", ["music", "liner", "voice", "bed"])
def test_mono_48k_processing_uses_only_memory_pipe(tmp_path: Path, monkeypatch, kind: str) -> None:
    source = _mono_48k_source(tmp_path / f"{kind}.wav")
    monkeypatch.setattr(
        "tempfile.SpooledTemporaryFile",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("disk spool used")),
    )
    measurement = processing.analyze_loudness(source, kind)
    audio = processing.load_processed_audio(source, measurement, kind)

    assert audio.shape == (2 * processing.SAMPLE_RATE, 2)
    assert np.isfinite(audio).all() and np.any(audio)
    measured = subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-nostats",
            "-f",
            "f32le",
            "-ar",
            "44100",
            "-ac",
            "2",
            "-i",
            "pipe:0",
            "-af",
            "ebur128=peak=none",
            "-f",
            "null",
            "-",
        ],
        input=audio.astype("<f4").tobytes(),
        capture_output=True,
        check=True,
    )
    lufs = re.findall(rb"I:\s*(-?[\d.]+) LUFS", measured.stderr)
    assert float(lufs[-1]) == pytest.approx(processing.TARGET_LUFS[kind], abs=0.1)


def test_loudness_measurement_reports_ffmpeg_decode_failure(tmp_path: Path) -> None:
    damaged = tmp_path / "damaged.wav"
    damaged.write_bytes(b"not an audio file")
    with pytest.raises(RuntimeError, match="loudness measurement failed"):
        processing.analyze_loudness(damaged)


def _measurement_for(source: Path) -> dict:
    stat = source.stat()
    return {
        "version": processing.PREPARATION_VERSION,
        "kind": "music",
        "size": stat.st_size,
        "mtime_ns": stat.st_mtime_ns,
        "lufs": -20.0,
        "gain_db": -8.0,
    }


class _FinishedDecode:
    """Stands in for an FFmpeg decode child that has already written its output."""

    def __init__(self, stdout: bytes, stderr: bytes = b"", returncode: int = 0) -> None:
        self.stdout = io.BytesIO(stdout)
        self.stderr = io.BytesIO(stderr)
        self.returncode = returncode

    def wait(self, timeout: float | None = None) -> int:
        return self.returncode

    def poll(self) -> int:
        return self.returncode

    def kill(self) -> None:
        pass


def test_ffmpeg_measurement_timeout_is_bounded_and_reported(tmp_path: Path, monkeypatch) -> None:
    source = tmp_path / "song.wav"
    source.write_bytes(b"source")
    calls = []

    def timeout(command, **kwargs):
        calls.append(kwargs)
        raise subprocess.TimeoutExpired(command, kwargs["timeout"])

    monkeypatch.setattr(processing.subprocess, "run", timeout)
    with pytest.raises(RuntimeError, match="ffmpeg timed out"):
        processing.analyze_loudness(source)

    assert len(calls) == 1
    assert calls[0]["timeout"] == 600
    assert calls[0]["creationflags"] == getattr(subprocess, "CREATE_NO_WINDOW", 0)


def test_ffmpeg_decode_timeout_kills_the_child_and_is_reported(tmp_path: Path, monkeypatch) -> None:
    source = tmp_path / "song.wav"
    source.write_bytes(b"source")
    measurement = _measurement_for(source)
    real_popen = subprocess.Popen
    started: list[tuple[dict, subprocess.Popen]] = []

    def hung(command, **kwargs):
        # A child that never writes or exits, like a stuck decode.
        proc = real_popen([sys.executable, "-c", "import time; time.sleep(60)"], **kwargs)
        started.append((kwargs, proc))
        return proc

    monkeypatch.setattr(processing, "_FFMPEG_TIMEOUT_S", 0.3)
    monkeypatch.setattr(processing.subprocess, "Popen", hung)
    with pytest.raises(RuntimeError, match="ffmpeg timed out"):
        processing.load_processed_audio(source, measurement)

    kwargs, proc = started[0]
    assert kwargs["creationflags"] == getattr(subprocess, "CREATE_NO_WINDOW", 0)
    assert proc.poll() is not None


def test_decode_holds_one_full_copy_of_the_samples(tmp_path: Path) -> None:
    import tracemalloc

    rate = 44_100
    t = np.arange(rate * 20, dtype=np.float32) / rate
    signal = 0.12 * np.sin(2 * np.pi * 440 * t)
    source = tmp_path / "long.wav"
    sf.write(source, np.column_stack((signal, signal)), rate, subtype="PCM_16")
    measurement = processing.analyze_loudness(source)

    tracemalloc.start()
    try:
        audio = processing.load_processed_audio(source, measurement)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    assert audio.shape == (20 * processing.SAMPLE_RATE, 2)
    # The samples are a writable view of the read buffer, not a copy of it.
    assert audio.flags.writeable and not audio.flags.owndata
    # Pipe bytes plus a copied array would peak above twice the samples.
    assert peak < 1.6 * audio.nbytes


def test_basic_suggestions_use_audible_end_without_sustained_tail_drop(
    tmp_path: Path,
) -> None:
    source = _source(tmp_path / "song.wav")
    entry, points = processing.analyze_basic(source)

    assert entry.length == pytest.approx(3.0)
    assert points["start"] == pytest.approx(0.0, abs=1 / processing.SAMPLE_RATE)
    assert points["end"] == pytest.approx(3.0, abs=1 / processing.SAMPLE_RATE)
    assert points["segue"] == pytest.approx(points["end"])


def test_wrong_edit_uses_audio_cues_locally_and_on_worker(tmp_path: Path) -> None:
    from autodj.audio_meta import LyricLine
    from autodj.scan_analysis import analyse_scan

    source = _source(tmp_path / "song.wav")
    _, original = processing.analyze_basic(source, lyrics=[])
    lines = [LyricLine(1.25, "A"), LyricLine(3.0, "B")]
    _, points = processing.analyze_basic(source, lyrics=lines)
    assert points == original
    options: dict = {"dj": False, "loudness": False, "music_fade_drop_db": 12.0}
    baseline = analyse_scan(source, options)
    options["lyrics"] = {"intro": 1.25, "outro": 8.0}
    # Older servers only send the suggested cue points.
    assert analyse_scan(source, options)["points"]["intro"] == 1.25
    options["last_sung_start"] = 3.0
    assert analyse_scan(source, options)["points"] == baseline["points"]
    # The inferred end can overrun a short track even when the last line starts in time.
    options["last_sung_start"] = 2.75
    assert analyse_scan(source, options)["points"]["intro"] == 1.25


def test_basic_intro_follows_the_given_lyrics(tmp_path: Path) -> None:
    from autodj.audio_meta import LyricLine

    source = _source(tmp_path / "song.wav")
    lyrics = [LyricLine(0.5, ""), LyricLine(1.25, "First line"), LyricLine(1.75, "Last")]
    _, points = processing.analyze_basic(source, lyrics=lyrics)

    assert points["intro"] == 1.25


def test_music_segue_keeps_a_loud_return_including_the_partial_final_bin() -> None:
    rate = processing.SAMPLE_RATE
    audio = np.full(rate * 12 + rate // 2, 0.2, dtype=np.float32)
    audio[rate * 2 : rate * 5] = 0.0  # Interior breakdown followed by a loud return.
    assert processing._suggest_segue(audio, rate) == pytest.approx(12.5)

    audio[rate * 7 :] = 0.0
    assert processing._suggest_segue(audio, rate) == pytest.approx(7.0)

    audio[-rate // 2 :] = 0.2  # A loud return in the fractional final bin cancels the cue.
    assert processing._suggest_segue(audio, rate) == pytest.approx(12.5)

    assert processing._suggest_segue(np.full(rate * 6 - 1, 0.2), rate) == pytest.approx(
        6.0, abs=1 / rate
    )
    assert processing._suggest_segue(np.full(rate * 8, 0.2), rate) == pytest.approx(8.0)


def test_music_segue_uses_audible_end_after_sparse_final_vocal_and_padding() -> None:
    rate = 1000
    audio = np.zeros(163 * rate + rate // 10, dtype=np.float32)
    audio[: 150 * rate] = 0.2
    for start in range(160 * rate, 163 * rate, rate // 4):
        audio[start : start + rate // 20] = 0.04
    audio[163 * rate - rate // 20 : 163 * rate] = 0.04
    padded = np.pad(audio, (0, 10 * rate))

    assert processing._suggest_segue(audio, rate) == pytest.approx(163.0)
    assert processing._suggest_segue(padded, rate) == pytest.approx(163.0)
    stereo = np.column_stack((padded, -padded))
    assert processing._suggest_segue(stereo, rate) == pytest.approx(163.0)


def test_liner_segue_uses_only_a_sustained_final_drop() -> None:
    rate = processing.SAMPLE_RATE
    audio = np.full(rate * 6, 0.2, dtype=np.float32)
    audio[rate : rate * 2] = 0.0  # Interior pause followed by more content.
    audio[rate * 5 + rate // 2 :] = 0.0  # Final sustained drop begins at 5.5s.

    assert processing._suggest_liner_segue(audio, rate) == pytest.approx(5.5)

    no_final_drop = np.full(rate * 6, 0.2, dtype=np.float32)
    no_final_drop[rate : rate * 2] = 0.0
    assert processing._suggest_liner_segue(no_final_drop, rate) is None


def test_liner_without_a_final_drop_falls_back_to_end(tmp_path: Path) -> None:
    source = _source(tmp_path / "liner.wav")

    _, music_points = processing.analyze_basic(source)
    _, liner_points = processing.analyze_basic(source, kind="liner")

    assert music_points["segue"] == music_points["end"]
    assert liner_points["segue"] == liner_points["end"]


def test_liner_segue_analysis_handles_silence_and_short_buffers() -> None:
    rate = processing.SAMPLE_RATE

    assert processing._suggest_liner_segue(np.zeros(rate * 4), rate) is None
    assert processing._suggest_liner_segue(np.zeros(rate // 10), rate) is None


@pytest.mark.parametrize("detector", [processing._suggest_liner_segue, processing._suggest_segue])
@pytest.mark.parametrize("padding", [20, 90])
def test_segue_reference_ignores_long_quiet_padding(detector, padding):
    rate = 1000
    content = np.full(20 * rate, 0.2, dtype=np.float32)
    content[2 * rate : 3 * rate] = 0  # An interior pause is not the final drop.
    content[14 * rate :] = 0.003  # Audible reverb belongs after Segue.
    padded = np.concatenate((content, np.full(padding * rate, 0.00005, dtype=np.float32)))
    assert detector(content, rate) == pytest.approx(14.0)
    assert detector(padded, rate) == pytest.approx(14.0)


def test_music_padding_keeps_reference_before_the_same_tail():
    rate = 1000
    content = np.full(12 * rate, 0.2, dtype=np.float32)
    content[2 * rate : 3 * rate] = 0
    content[6 * rate :] = 0.003
    padded = np.concatenate((content, np.zeros(90 * rate, dtype=np.float32)))
    assert processing._suggest_segue(content, rate) == pytest.approx(6.0)
    assert processing._suggest_segue(padded, rate) == pytest.approx(6.0)


def test_recovered_decode_reports_diagnostics(tmp_path: Path, monkeypatch, caplog) -> None:
    source = _source(tmp_path / "song.wav")
    measurement = processing.analyze_loudness(source)
    monkeypatch.setattr(
        processing.subprocess,
        "Popen",
        lambda *args, **kwargs: _FinishedDecode(
            np.ones((20, 2), dtype="<f4").tobytes(), b"damaged frame recovered"
        ),
    )
    processing.load_processed_audio(source, measurement)
    assert "damaged frame recovered" in caplog.text
    assert str(source) in caplog.text


@pytest.mark.parametrize("during_measurement", [False, True])
def test_source_replacement_during_processing_is_rejected(
    tmp_path: Path, monkeypatch, during_measurement
) -> None:
    from types import SimpleNamespace

    source = _source(tmp_path / "song.wav")
    measurement = processing.analyze_loudness(source)

    def replaced(*args, **kwargs):
        source.write_bytes(b"replacement")
        return SimpleNamespace(
            returncode=0, stdout=np.ones((20, 2), dtype="<f4").tobytes(), stderr=b"I: -20.0 LUFS"
        )

    def replaced_mid_decode(*args, **kwargs):
        source.write_bytes(b"replacement")
        return _FinishedDecode(np.ones((20, 2), dtype="<f4").tobytes())

    monkeypatch.setattr(processing.subprocess, "run", replaced)
    monkeypatch.setattr(processing.subprocess, "Popen", replaced_mid_decode)
    with pytest.raises(RuntimeError, match="source changed"):
        if during_measurement:
            processing.analyze_loudness(source)
        else:
            processing.load_processed_audio(source, measurement)


@pytest.mark.parametrize("kind", ["music", "liner", "voice"])
@pytest.mark.parametrize("maker", [_source, _mono_48k_source])
def test_one_pass_decode_and_measure_matches_the_two_passes(tmp_path: Path, kind, maker) -> None:
    """A loudness cache miss decodes once and gives the same samples and measurement."""
    source = maker(tmp_path / "song.wav")
    measurement = processing.analyze_loudness(source, kind)
    expected = processing.load_processed_audio(source, measurement, kind)

    audio, measured = processing.load_and_measure_audio(source, kind)

    assert measured == measurement
    np.testing.assert_array_equal(audio, expected)
    assert audio.flags.writeable


def test_one_pass_decode_runs_ffmpeg_once(tmp_path: Path, monkeypatch) -> None:
    source = _source(tmp_path / "song.wav")
    real = processing.subprocess.Popen
    started: list[list[str]] = []

    def counting(command, *args, **kwargs):
        started.append(command)
        return real(command, *args, **kwargs)

    monkeypatch.setattr(processing.subprocess, "Popen", counting)
    monkeypatch.setattr(processing.subprocess, "run", MagicMock(side_effect=AssertionError))
    processing.load_and_measure_audio(source)
    assert len(started) == 1


def test_one_pass_decode_rejects_silence_and_reports_errors(
    tmp_path: Path, monkeypatch, caplog
) -> None:
    with pytest.raises(ValueError, match="silent"):
        processing.load_and_measure_audio(_source(tmp_path / "silence.wav", silence=True))
    source = _source(tmp_path / "song.wav")
    with pytest.raises(processing.TrackTooLongError):
        processing.load_and_measure_audio(source, "voice", max_seconds=1.0)
    log = b"[mp3 @ 0x1] [error] damaged frame recovered\n[info] I: -20.0 LUFS\n"
    monkeypatch.setattr(
        processing.subprocess,
        "Popen",
        lambda *args, **kwargs: _FinishedDecode(np.full((20, 2), 0.1, "<f4").tobytes(), log),
    )
    audio, measurement = processing.load_and_measure_audio(source)
    assert measurement["lufs"] == -20.0
    np.testing.assert_allclose(audio, 0.1 * 10 ** ((-28.0 + 20.0) / 20), rtol=1e-6)
    assert "damaged frame recovered" in caplog.text
    assert "LUFS" not in caplog.text


def test_produced_ids_keep_dynamics_and_spoken_voices_get_lighter_compression(tmp_path):
    rate = processing.SAMPLE_RATE
    t = np.arange(4 * rate, dtype=np.float32) / rate
    tone = np.sin(2 * np.pi * 440 * t)
    tone[: 2 * rate] *= 0.1
    tone[2 * rate :] *= 0.8
    source = tmp_path / "two-levels.wav"
    sf.write(source, np.column_stack((tone, tone)), rate, subtype="FLOAT")
    gaps = {}
    for kind in ("liner", "voice"):
        audio, measurement = processing.load_and_measure_audio(source, kind)
        quiet = np.sqrt(np.mean(audio[rate : 2 * rate] ** 2))
        loud = np.sqrt(np.mean(audio[3 * rate :] ** 2))
        gaps[kind] = 20 * np.log10(loud / quiet)
        assert measurement["lufs"] + measurement["gain_db"] == pytest.approx(-28)
    assert gaps["liner"] == pytest.approx(18.06, abs=0.2)
    assert 7 < gaps["voice"] < 12


def test_new_liner_recipe_invalidates_old_measurements_but_keeps_music_cache(tmp_path):
    source = _source(tmp_path / "source.wav")
    music = processing.analyze_loudness(source, "music")
    liner = processing.analyze_loudness(source, "liner")
    assert music["version"] == "loudness-v1"
    assert processing.loudness_matches(music, source, "music")
    assert not processing.loudness_matches(dict(liner, version="loudness-v1"), source, "liner")
    assert processing.loudness_matches(liner, source, "liner")
    assert not processing.loudness_matches(liner, source, "voice")


def test_music_fade_threshold_moves_the_segue_later_for_a_deeper_drop():
    rate = 1000
    audio = np.full(60 * rate, 0.2, dtype=np.float32)
    audio[40 * rate :] *= np.linspace(1, 0.01, 20 * rate)
    early = processing._suggest_segue(audio, rate, 6)
    default = processing._suggest_segue(audio, rate, 10)
    late = processing._suggest_segue(audio, rate, 20)
    assert early < default < late
    assert 49 <= early <= 51
    assert 53 <= default <= 55
    assert late == pytest.approx(60)


def test_music_segue_prefers_an_early_fade_through_rhythmic_peaks():
    rate = 1000
    audio = np.full(80 * rate, 0.2, dtype=np.float32)
    audio[60 * rate :] = 0.025
    # Percussion stands out within the fade. The music never comes back up.
    for start in range(60 * rate, len(audio), rate):
        audio[start : start + rate // 10] = 0.08

    assert processing._suggest_segue(audio, rate) == pytest.approx(60.0)


def test_music_segue_resumes_fade_search_after_the_chorus_returns():
    rate = 1000
    audio = np.full(70 * rate, 0.2, dtype=np.float32)
    audio[35 * rate : 41 * rate] = 0.001
    audio[51 * rate :] = 0.04
    assert processing._suggest_segue(audio, rate) == pytest.approx(51.0)
    assert processing._suggest_segue(np.zeros(rate), rate) is None


def test_padding_keeps_the_entire_last_minute_available_to_the_detector():
    rate = 1000
    # Short peaks keep the RMS reference up without a sustained return to
    # the body level. The eligible fade sits 59 seconds before audible End.
    beat = np.full(200, 0.02, dtype=np.float32)
    beat[:50] = 0.4
    audio = np.tile(beat, 120 * rate // len(beat))
    audio[61 * rate : 66 * rate] = 0.02
    for padding in (0, 90):
        assert processing._suggest_segue(np.pad(audio, (0, padding * rate)), rate) == 61.0


def test_music_segue_leaves_a_short_release_after_the_returning_word():
    rate = 1000
    audio = np.full(31 * rate, 0.0015, dtype=np.float32)  # Quiet tail above the End floor.
    audio[: 20 * rate] = 0.2
    audio[29 * rate : 30 * rate] = 0.12
    assert processing._suggest_segue(audio, rate, outro=20.0) == pytest.approx(30.075)


def test_quiet_returning_word_below_the_usual_release_floor_plays_in_full():
    rate = 1000
    audio = np.zeros(31 * rate, dtype=np.float32)
    audio[: 20 * rate] = 0.004
    audio[29 * rate : 30 * rate] = 0.002
    assert processing._suggest_segue(audio, rate, outro=20.0) == pytest.approx(30.0)


def test_deeper_music_drop_never_moves_a_cue_earlier_even_with_an_outro():
    rate = 1000
    audio = np.full(70 * rate, 0.2, dtype=np.float32)
    audio[48 * rate :] = 0.06
    audio[56 * rate :] = 0.03
    audio[64 * rate :] = 0.015
    points = [processing._suggest_segue(audio, rate, drop, outro=47.0) for drop in range(1, 31)]
    assert points == sorted(points)
    assert [points[i - 1] for i in (10, 15, 20, 30)] == [48.0, 56.0, 64.0, 70.0]


def test_short_ending_uses_acoustic_outro_in_whole_and_windowed_analysis(tmp_path: Path):
    rate = processing.SAMPLE_RATE
    audio = np.full((24 * rate, 2), 0.2, dtype=np.float32)
    audio[21 * rate :] = 0.02
    # A short peak in each half-second moves the protected Outro to End.
    for start in range(21 * rate, len(audio), rate // 2):
        audio[start : start + rate // 20] = 0.08
    source = tmp_path / "short-fade.wav"
    sf.write(source, audio, rate, subtype="FLOAT")
    windows = processing.TrackWindows(
        head=audio[: 4 * rate],
        tail=audio[8 * rate :],
        frames=len(audio),
        tail_start=8 * rate,
        energy=0.2,
        first_audible=0,
        last_audible=len(audio),
    )
    for decoded in (audio, windows):
        _, points = processing.analyze_basic(source, audio=decoded)
        assert points["segue"] == pytest.approx(21.0)
        assert points["end"] == pytest.approx(24.0)
        assert points["outro"] is None  # Protected Outro reaches the file end.
