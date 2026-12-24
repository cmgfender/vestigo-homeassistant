"""What the server says, in Home Assistant's own words where it has them."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from homeassistant.exceptions import HomeAssistantError, ServiceValidationError

from .api import VestigoAuthError, VestigoConnectionError, VestigoError
from .const import DOMAIN


@contextmanager
def shown() -> Iterator[None]:
    """Turn a refusal into an error that is shown to whoever asked."""
    try:
        yield
    except VestigoAuthError as err:
        raise HomeAssistantError(
            translation_domain=DOMAIN, translation_key="key_ended"
        ) from err
    except VestigoConnectionError as err:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="not_reached",
            translation_placeholders={"error": str(err)},
        ) from err
    except VestigoError as err:
        if err.code == "changes_off":
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="changes_off"
            ) from err
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="refused",
            translation_placeholders={"error": str(err)},
        ) from err
