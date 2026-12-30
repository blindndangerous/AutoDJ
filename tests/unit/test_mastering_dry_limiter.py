"""Signal-level contracts for the dry mastering fallback."""

import numpy as np

from autodj.mastering import ContinuousMaster


def test_dry_fallback_rounds_hot_peaks_and_preserves_makeup() -> None:
    amplitudes = np.array([0, 0.01, 0.1, 0.2, 0.3, 0.4, 0.6, 0.8, 1, 2], dtype=np.float32)
    stereo = np.column_stack((amplitudes, -amplitudes))
    out = ContinuousMaster._fallback(stereo)

    assert out.dtype == np.float32
    np.testing.assert_array_equal(out[:, 1], -out[:, 0])
    np.testing.assert_allclose(out[:4, 0], amplitudes[:4] * 10 ** (9.01 / 20))
    assert np.all(np.diff(out[:, 0]) > 0)  # No flat tops across normal programme peaks.
    assert 0.79 < out[-1, 0] <= 10 ** (-1.2 / 20)


def test_dry_fallback_gain_changes_continuously_through_the_knee() -> None:
    ramp = np.linspace(0.15, 0.5, 701, dtype=np.float32)
    output = ContinuousMaster._fallback(ramp)
    slope = np.diff(output) / np.diff(ramp)
    # A hard clip drops from the +9.01 dB slope to zero at a single sample.
    assert np.max(np.abs(np.diff(slope))) < 0.1


def test_dry_fallback_bounds_peaks_that_overflowed_input_trim() -> None:
    samples = np.array([-np.inf, np.inf], dtype=np.float32)
    with np.errstate(invalid="raise"):
        result = ContinuousMaster._fallback(samples)
    np.testing.assert_allclose(result, [-0.87096359, 0.87096359])
