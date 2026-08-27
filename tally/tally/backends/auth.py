"""Microsoft identity sign-in.

Uses MSAL's public-client flow with a token cache on disk, so you sign in once
and silent refresh handles the rest. Device code is the default: it needs no
redirect URI, so the Azure registration stays trivial, and it works even when
the app has no browser of its own.
"""

from __future__ import annotations

import atexit
from pathlib import Path
from typing import Callable

import msal

from ..config import Config, data_dir


class AuthError(RuntimeError):
    pass


class TokenProvider:
    def __init__(self, config: Config, cache_path: Path | None = None):
        self.config = config
        self.cache_path = cache_path or (data_dir() / "msal_cache.bin")
        self._cache = msal.SerializableTokenCache()
        if self.cache_path.exists():
            self._cache.deserialize(self.cache_path.read_text(encoding="utf-8"))
        atexit.register(self._persist)

        if not config.graph.client_id:
            raise AuthError(
                "No Azure client_id configured. Run 'tally setup' or see docs/SETUP.md - "
                "you need a free app registration, or switch backend to 'outlook_com'."
            )

        self._app = msal.PublicClientApplication(
            client_id=config.graph.client_id,
            authority=f"https://login.microsoftonline.com/{config.graph.tenant_id}",
            token_cache=self._cache,
        )

    def _persist(self) -> None:
        if self._cache.has_state_changed:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            self.cache_path.write_text(self._cache.serialize(), encoding="utf-8")
            try:
                # Best effort on Windows; the file already sits in the
                # per-user AppData directory.
                self.cache_path.chmod(0o600)
            except OSError:
                pass

    def acquire(self, prompt: Callable[[str], None] | None = None) -> str:
        """Return an access token, signing in interactively only if needed."""
        scopes = list(self.config.graph.scopes)

        accounts = self._app.get_accounts()
        if accounts:
            result = self._app.acquire_token_silent(scopes, account=accounts[0])
            if result and "access_token" in result:
                self._persist()
                return result["access_token"]

        if self.config.graph.auth_flow == "interactive":
            result = self._app.acquire_token_interactive(scopes)
        else:
            flow = self._app.initiate_device_flow(scopes=scopes)
            if "user_code" not in flow:
                raise AuthError(
                    f"Could not start device sign-in: {flow.get('error_description', flow)}"
                )
            message = flow["message"]
            (prompt or print)(message)
            result = self._app.acquire_token_by_device_flow(flow)

        if not result or "access_token" not in result:
            raise AuthError(
                f"Sign-in failed: {(result or {}).get('error_description', 'unknown error')}"
            )
        self._persist()
        return result["access_token"]

    def signed_in_account(self) -> str | None:
        accounts = self._app.get_accounts()
        return accounts[0].get("username") if accounts else None

    def sign_out(self) -> None:
        for account in self._app.get_accounts():
            self._app.remove_account(account)
        self._persist()
