"""GPU box search: the result must not depend on chunk size, and running out of GPU memory
must shrink the chunks instead of failing the target."""

import numpy as np
import pytest

from planet_agent import bls

torch = pytest.importorskip("torch")
pytestmark = pytest.mark.skipif(not torch.cuda.is_available(), reason="needs a CUDA GPU")


def _lc(seed=0):
    rng = np.random.default_rng(seed)
    t = np.sort(rng.uniform(0, 60, 20000))
    f = 1 + 3e-4 * rng.standard_normal(len(t))
    f[np.abs(((t - 1.3) % 4.2) - 2.1) > 2.1 - 0.05] -= 1e-3
    return t, f, np.full(len(t), 3e-4)


def test_chunk_size_does_not_change_result():
    t, f, e = _lc()
    periods = np.linspace(1, 10, 3000)
    a = bls.bls_binned(t, f, e, periods, [0.05, 0.1], backend="gpu")
    b = bls.bls_binned(t, f, e, periods, [0.05, 0.1], backend="gpu", chunk=97)
    for k in ("power", "depth", "duration", "t0"):
        np.testing.assert_allclose(a[k], b[k], rtol=1e-9, atol=1e-12)
    assert abs(periods[np.argmax(a["power"])] - 4.2) < 0.01


def test_out_of_memory_shrinks_chunks(monkeypatch):
    t, f, e = _lc(1)
    periods = np.linspace(1, 10, 800)
    ref = bls.bls_binned(t, f, e, periods, [0.05, 0.1], backend="gpu", chunk=800)
    real, calls = bls._chunk_gpu, []

    def flaky(xp, T, Y, Wt, P, *a):
        calls.append(len(P))
        if len(P) > 200:
            raise torch.cuda.OutOfMemoryError("simulated")
        return real(xp, T, Y, Wt, P, *a)

    monkeypatch.setattr(bls, "_chunk_gpu", flaky)
    out = bls.bls_binned(t, f, e, periods, [0.05, 0.1], backend="gpu", chunk=800)
    assert calls[:3] == [800, 400, 200]
    np.testing.assert_allclose(out["power"], ref["power"], rtol=1e-9)
