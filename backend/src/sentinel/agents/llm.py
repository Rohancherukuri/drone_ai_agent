"""One place that knows how to reach the open models, for LangChain and for CAMEL."""

from __future__ import annotations

import asyncio
import re
import time
from collections.abc import Iterable
from typing import TYPE_CHECKING, Any
from uuid import UUID

import httpx
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import BaseMessage
from langchain_core.outputs import LLMResult
from langchain_openai import ChatOpenAI
from pydantic import SecretStr

from ..core.config import Settings
from ..logs import get_logger
from ..logs.writer import describe

if TYPE_CHECKING:  # CAMEL is slow to import, so it is loaded only when a review runs
    from camel.models import BaseModelBackend


log = get_logger(__name__)


class CallLog(BaseCallbackHandler):
    """Logs each LangChain model call with its time and size. The text itself is not logged."""

    def __init__(self) -> None:
        self._started: dict[UUID, float] = {}

    def on_chat_model_start(self, serialized: dict[str, Any], messages: list[list[BaseMessage]], *, run_id: UUID, **kwargs: Any) -> None:
        """Note when the call began."""
        self._started[run_id] = time.perf_counter()

    def on_llm_end(self, response: LLMResult, *, run_id: UUID, **kwargs: Any) -> None:
        """Log a finished call."""
        output = response.llm_output or {}
        usage = output.get("token_usage") or {}
        log.info("Model answered", model=output.get("model_name"), ms=self._ms(run_id),
                 tokens_in=usage.get("prompt_tokens"), tokens_out=usage.get("completion_tokens"))

    def on_llm_error(self, error: BaseException, *, run_id: UUID, **kwargs: Any) -> None:
        """Log a failed call."""
        log.warning("Model call failed", ms=self._ms(run_id), error=describe(error))

    def _ms(self, run_id: UUID) -> int:
        """How long the call took."""
        return round((time.perf_counter() - self._started.pop(run_id, time.perf_counter())) * 1000)


class Models:
    """Connects to an OpenAI-compatible server and reports whether it can be reached."""

    def __init__(self, settings: Settings) -> None:
        self.s = settings
        self._checked: float | None = None
        self._checking = asyncio.Lock()
        self._ok = False
        self.problem: str | None = None if settings.llm_base_url else "LLM_BASE_URL is not set"

    @property
    def configured(self) -> bool:
        """Whether a server address is set at all."""
        return bool(self.s.llm_base_url)

    async def available(self) -> bool:
        """Cheap reachability check, cached for 30 seconds."""
        if not self.configured:
            return False
        # One check at a time. Without the lock, a second caller would be told "no" while the first asks.
        async with self._checking:
            if self._checked is None or time.monotonic() - self._checked > 30:
                await self._check()
        return self._ok

    async def _check(self) -> None:
        """Ask the server for its model list and remember the outcome."""
        try:
            async with httpx.AsyncClient(timeout=4) as client:
                r = await client.get(f"{self.s.llm_base_url.rstrip('/')}/models",
                                     headers={"Authorization": f"Bearer {self.s.llm_api_key}"})
                r.raise_for_status()
            self._ok, self.problem = True, None
        except httpx.HTTPError as exc:
            if self._ok or not self.problem:  # say it once, not every 30 seconds
                log.warning("Model server not reachable", url=self.s.llm_base_url, error=describe(exc))
            self._ok, self.problem = False, f"model server not reachable: {type(exc).__name__}"
        self._checked = time.monotonic()

    def chat(self, vision: bool = False, temperature: float = 0) -> ChatOpenAI:
        """A LangChain chat model. `vision` picks the model that accepts images."""
        return ChatOpenAI(model=self.s.vlm_model if vision else self.s.llm_model, base_url=self.s.llm_base_url,
                          api_key=SecretStr(self.s.llm_api_key), temperature=temperature, timeout=self.s.llm_timeout_s,
                          max_retries=1, extra_body=self.s.llm_extra_body or None, callbacks=[CallLog()])

    def camel(self) -> BaseModelBackend:
        """A CAMEL model backend for the same server."""
        from camel.models import ModelFactory
        from camel.types import ModelPlatformType
        from camel.utils import BaseTokenCounter

        class RoughCounter(BaseTokenCounter):
            """CAMEL's default counter downloads OpenAI's tokenizer. This keeps the crew offline."""

            def count_tokens_from_messages(self, messages: list[Any]) -> int:
                """Estimate four characters to a token."""
                return sum(len(str(m.get("content") or "")) // 4 + 4 for m in messages)

            def encode(self, text: str) -> list[int]:
                """Bytes stand in for tokens."""
                return list(text.encode())

            def decode(self, token_ids: list[int]) -> str:
                """Reverse of encode."""
                return bytes(token_ids).decode(errors="ignore")

        config = {"temperature": 0, **({"extra_body": self.s.llm_extra_body} if self.s.llm_extra_body else {})}
        return ModelFactory.create(model_platform=ModelPlatformType.OPENAI_COMPATIBLE_MODEL, model_type=self.s.llm_model,
                                   url=self.s.llm_base_url, api_key=self.s.llm_api_key, model_config_dict=config,
                                   token_counter=RoughCounter(),
                                   timeout=self.s.llm_timeout_s, max_retries=1)


WORDS = {"two": "2", "three": "3", "four": "4", "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9",
         "ten": "10", "twice": "2", "thrice": "3"}


def invented_numbers(text: str, facts: Iterable[str]) -> set[str]:
    """Numbers in a model's text that appear nowhere in the facts it was given.

    A cheap check that catches the most damaging kind of made-up detail: times and counts.
    """
    def numbers(s: str) -> set[str]:
        s = re.sub(r"[A-Za-z]+", lambda m: WORDS.get(m.group().lower(), m.group()), s)
        return {n.lstrip("0") or "0" for n in re.findall(r"\d+", s)}

    known = numbers(" ".join(facts))
    return numbers(text) - known - {"0", "1"}


def strip_thinking(text: str) -> str:
    """Remove a reasoning model's private notes from its reply."""
    return re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()
