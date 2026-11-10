"""Smoke test: the package and its sub-packages import."""

import importlib

import pytest


@pytest.mark.parametrize(
    "module",
    [
        "triguard",
        "triguard.core",
        "triguard.spotlight",
        "triguard.provenance",
        "triguard.detector",
        "triguard.adapters",
        "attacks",
        "eval",
    ],
)
def test_module_imports(module):
    assert importlib.import_module(module) is not None


def test_version_is_set():
    import triguard

    assert triguard.__version__
