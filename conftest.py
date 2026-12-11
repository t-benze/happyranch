"""Invocation ownership shared by the supported pytest selections."""
from __future__ import annotations

from collections.abc import Iterator

import pytest

from scripts.org_fence_test_support import guardian_test_scope


@pytest.fixture(scope='session', autouse=True)
def owned_test_guardians() -> Iterator[None]:
    with guardian_test_scope():
        yield
