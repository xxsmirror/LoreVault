"""Shared pytest configuration for the offline LoreVault test suite.

The suite must run 100% offline with zero warnings (docs/spec.md slice 5
acceptance). trafilatura imports ``urllib3.contrib.socks`` at import time,
which emits a ``DependencyWarning`` when the optional PySocks package is not
installed. That is third-party import noise unrelated to LoreVault code, so
it is filtered here instead of polluting the test report.
"""

from __future__ import annotations


def pytest_configure(config) -> None:
    config.addinivalue_line(
        "filterwarnings",
        "ignore:SOCKS support in urllib3:urllib3.exceptions.DependencyWarning",
    )
