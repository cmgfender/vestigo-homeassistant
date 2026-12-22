"""Load the integration from this repository."""

import pytest

import custom_components  # noqa: F401  (this one, before the test tools bring their own)


@pytest.fixture(autouse=True)
def _custom(enable_custom_integrations):
    """Let Home Assistant find custom_components/."""
