"""Settings, read from the environment.

Credentials come from a .env file that is never committed. See the README.

Nothing here raises on import: the app must still start, and steps 1-4 must
still work, when no credentials are present. Missing credentials are a
condition to report, not a crash at startup.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent

# override=False so a real environment variable beats the .env file, which
# is what you want on a deployed server.
load_dotenv(PROJECT_ROOT / ".env", override=False)


@dataclass(frozen=True)
class FuelFinderSettings:
    client_id: str | None
    client_secret: str | None
    token_url: str | None
    api_base: str | None
    scope: str

    @property
    def is_configured(self) -> bool:
        return bool(self.client_id and self.client_secret and self.token_url)

    def missing(self) -> list[str]:
        """Which settings are absent, for a clear error message."""
        names = {
            "FUEL_FINDER_CLIENT_ID": self.client_id,
            "FUEL_FINDER_CLIENT_SECRET": self.client_secret,
            "FUEL_FINDER_TOKEN_URL": self.token_url,
        }
        return [name for name, value in names.items() if not value]

    def malformed(self) -> list[str]:
        """URL settings that are set but have no http:// or https:// scheme.

        Pasting a URL out of a browser's address bar loses the scheme,
        because browsers hide it. httpx then fails with a message that does
        not say which setting is at fault, so name it here.
        """
        urls = {
            "FUEL_FINDER_TOKEN_URL": self.token_url,
            "FUEL_FINDER_API_BASE": self.api_base,
        }
        return [
            name
            for name, value in urls.items()
            if value and not value.lower().startswith(("http://", "https://"))
        ]

    def problems(self) -> list[str]:
        """Everything wrong with the configuration, in plain words."""
        issues = [f"{name} is not set" for name in self.missing()]
        issues += [
            f"{name} has no http:// or https:// prefix" for name in self.malformed()
        ]
        return issues


def load_settings() -> FuelFinderSettings:
    return FuelFinderSettings(
        client_id=os.getenv("FUEL_FINDER_CLIENT_ID"),
        client_secret=os.getenv("FUEL_FINDER_CLIENT_SECRET"),
        # Not yet known: the portal's example showed "POST:" with no host.
        # Set it in .env once you have it from the developer documentation.
        token_url=os.getenv("FUEL_FINDER_TOKEN_URL"),
        api_base=os.getenv("FUEL_FINDER_API_BASE"),
        scope=os.getenv("FUEL_FINDER_SCOPE", "fuelfinder.read"),
    )
