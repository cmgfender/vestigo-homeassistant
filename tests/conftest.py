"""Load the integration from this repository."""

import pytest

import custom_components  # noqa: F401  (this one, before the test tools bring their own)


@pytest.fixture(autouse=True)
def _custom(request):
    """Let Home Assistant find custom_components/."""
    if "recorder_mock" in request.fixturenames:  # it wants to be there first
        request.getfixturevalue("recorder_mock")
    request.getfixturevalue("enable_custom_integrations")
