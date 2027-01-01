"""The keys of ''sm config'' that are not a plain stored value."""

from __future__ import annotations

import click


def answered_here(cfg, key: str, value: str | None, settable: dict) -> bool:
    """Handle crash_reports and keys that cannot be set. True when nothing is left to do."""
    if key == "crash_reports":
        from smartmemory_app.crash_consent import config_command

        config_command(value)
        return True

    if key not in settable:
        current = getattr(cfg, key, None) if key in cfg.__dataclass_fields__ else None
        if value is None and current is not None:
            click.echo(f"{key} = {current}")
            return True
        problem = "Unknown key" if current is None else "Key cannot be set"
        raise click.ClickException(
            f"{problem}: {key}\nSettable keys: {', '.join([*settable, 'crash_reports'])}"
        )

    return False
