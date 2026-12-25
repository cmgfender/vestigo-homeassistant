"""Home Assistant moved its validation library from voluptuous to probatio; take the one it uses."""

try:
    import probatio as vol
except ImportError:  # Home Assistant before the move
    import voluptuous as vol  # type: ignore[no-redef]

__all__ = ["vol"]
