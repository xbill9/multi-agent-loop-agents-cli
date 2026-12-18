# Copied into the orchestrator by loopgen (app/app_utils/loop_parts.py).
# The parts every generated loop shares: save a remote agent's reply to state,
# end a loop on a state value, and call private Cloud Run services with an ID token.
#
# save_output and StateCheck follow codelab-complete/agents/orchestrator/agent.py in
# xbill9/multi-agent-loop (from GoogleCloudPlatform/devrel-demos, Apache 2.0).

from __future__ import annotations

import json
import logging
import subprocess
import time
from collections.abc import AsyncGenerator
from urllib.parse import urlparse

import httpx
from google.adk.agents import BaseAgent
from google.adk.agents.callback_context import CallbackContext
from google.adk.agents.invocation_context import InvocationContext
from google.adk.events import Event, EventActions

log = logging.getLogger(__name__)


def save_output(key: str):
    """after_agent_callback: copy the agent's last text reply into state[key].

    A reply that parses as a JSON object is stored as a dict, so StateCheck can
    read a field of it.
    """

    def callback(callback_context: CallbackContext, **_) -> None:
        ctx = callback_context
        for event in reversed(ctx.session.events):
            if event.author == ctx.agent_name and event.content and event.content.parts:
                text = "".join(p.text or "" for p in event.content.parts)
                if not text:
                    continue
                value: object = text
                if text.strip().startswith("{"):
                    try:
                        value = json.loads(text)
                    except json.JSONDecodeError:
                        pass
                ctx.state[key] = value
                log.info("[%s] saved output to state[%r]", ctx.agent_name, key)
                return

    return callback


class StateCheck(BaseAgent):
    """Ends the enclosing LoopAgent when state[key][field] == equals."""

    key: str
    field: str
    equals: str

    async def _run_async_impl(self, ctx: InvocationContext) -> AsyncGenerator[Event, None]:
        value = ctx.session.state.get(self.key)
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except json.JSONDecodeError:
                value = None
        hit = isinstance(value, dict) and str(value.get(self.field, "")).lower() == self.equals
        log.info("[%s] %s.%s == %r: %s", self.name, self.key, self.field, self.equals, hit)
        yield Event(author=self.name, actions=EventActions(escalate=True) if hit else EventActions())


class _IdToken(httpx.Auth):
    """Adds a Google ID token for the service's origin; none for loopback URLs.

    On Cloud Run the token comes from the metadata server for the service's own
    identity; on a workstation, from `gcloud auth print-identity-token`.
    """

    def __init__(self, url: str):
        u = urlparse(url)
        self.audience = f"{u.scheme}://{u.netloc}"
        self.local = u.hostname in ("127.0.0.1", "localhost")
        self.token: str | None = None
        self.expires = 0.0

    def _fetch(self) -> str:
        try:
            import google.auth.transport.requests
            from google.oauth2 import id_token

            return id_token.fetch_id_token(google.auth.transport.requests.Request(), self.audience)
        except Exception as e:  # noqa: BLE001 -- not on GCP, or ADC is a user account
            log.debug("metadata ID token unavailable (%s); using gcloud", e)
            return subprocess.check_output(["gcloud", "auth", "print-identity-token", "-q"], text=True).strip()

    def auth_flow(self, request):
        if not self.local:
            if not self.token or time.time() > self.expires:
                self.token, self.expires = self._fetch(), time.time() + 45 * 60
            request.headers["Authorization"] = f"Bearer {self.token}"
        yield request


def id_token_client(card_url: str, timeout: float = 600.0) -> httpx.AsyncClient:
    return httpx.AsyncClient(auth=_IdToken(card_url), follow_redirects=True, timeout=timeout)
