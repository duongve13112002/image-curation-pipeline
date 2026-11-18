import numpy as np
import pytest

pytest.importorskip("torch")  # fit_head trains with torch, absent from the CPU CI profile

from experiments.aesthetic.head import HeadSettings, fit_head, score_head


def test_cpu_training_loop_and_seed() -> None:
    x = np.array([[-2.0], [-1.0], [0.0], [1.0], [2.0]], dtype=np.float32)
    y = 2 * x[:, 0] + 1
    settings = HeadSettings(seed=17, epochs=80, learning_rate=0.05, batch_size=2, device="cpu")
    result = fit_head(x, y, x, y, settings)
    repeated = fit_head(x, y, x, y, settings)
    assert result.tune_mse < 0.001
    assert result.best_epoch > 0
    assert np.array_equal(result.weights, repeated.weights)
    assert result.settings.seed == 17
    assert np.allclose(score_head(x, result), y, atol=0.1)
    with pytest.raises(ValueError):
        score_head(np.ones((2, 2)), result)
    with pytest.raises(ValueError):
        HeadSettings(seed=17, epochs=0, learning_rate=0.05, batch_size=2, device="cpu")
    with pytest.raises(ValueError):
        fit_head(x, y[:-1], x, y, settings)
