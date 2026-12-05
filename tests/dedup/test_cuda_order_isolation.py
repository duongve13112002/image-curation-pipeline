"""T-CIFIX-1205B: `CUDA_DEVICE_ORDER` written by production code does not outlive the test that wrote it (CI run
47498144931: 14 FAISS tests depended on an earlier test's leak). The FAISS fixture's own precondition is checked by
running `test_t011b_faiss_gpu.py` with the variable unset."""

from __future__ import annotations

import os
import sys

import process_env
import pytest

from curation.gpu_pass.environment import CUDA_ORDER, set_cuda_device_order

NAME = "CUDA_DEVICE_ORDER"


def test_an_absent_order_written_by_production_code_is_removed_again(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(NAME, raising=False)
    monkeypatch.delitem(sys.modules, "torch", raising=False)
    monkeypatch.delitem(sys.modules, "faiss", raising=False)
    with process_env.rewound(NAME):
        set_cuda_device_order()
        assert os.environ[NAME] == CUDA_ORDER
    assert NAME not in os.environ


def test_a_present_order_is_put_back_after_a_change_or_removal(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(NAME, "FASTEST_FIRST")
    with process_env.rewound(NAME):
        os.environ[NAME] = CUDA_ORDER
    assert os.environ[NAME] == "FASTEST_FIRST"
    with process_env.rewound(NAME):
        del os.environ[NAME]
    assert os.environ[NAME] == "FASTEST_FIRST"


def test_the_order_is_rewound_when_the_body_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(NAME, raising=False)
    with pytest.raises(LookupError), process_env.rewound(NAME):
        os.environ[NAME] = CUDA_ORDER
        raise LookupError("body failed")
    assert NAME not in os.environ
