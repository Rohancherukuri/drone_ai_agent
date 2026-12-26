"""An OpenAI-compatible chat API over one AirLLM model.

AirLLM keeps a model on disk and loads one layer at a time, so a model far larger than the GPU can
still run. Every token re-reads the whole model, which makes it slow. The drone analyst therefore
uses it only for alert reviews, which are written after the alert has already gone out.

Text only, one request at a time, no streaming and no tool calls.
"""

from __future__ import annotations

import logging
import os
import threading
import time
import uuid
from typing import Any, Literal, Protocol

import uvicorn
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from .logs import set_up

log = logging.getLogger(__name__)


class Message(BaseModel):
    """One turn of the conversation."""

    role: Literal["system", "user", "assistant"]
    content: str


class ChatRequest(BaseModel):
    """The parts of OpenAI's request that this server honours. Other fields are ignored."""

    model: str = ""
    messages: list[Message] = Field(min_length=1)
    max_tokens: int | None = Field(None, ge=1)
    max_completion_tokens: int | None = Field(None, ge=1)
    stream: bool = False


class Engine(Protocol):
    """Anything that can answer a conversation."""

    name: str

    def complete(self, messages: list[dict[str, str]], limit: int) -> tuple[str, int, int]:
        """Return the reply, the prompt length and the reply length in tokens."""
        ...


class AirLLMEngine:
    """Loads a checkpoint with AirLLM and generates one reply at a time."""

    def __init__(self, model_id: str, context: int = 4096, compression: str | None = None) -> None:
        """Split the checkpoint into layers on first use, then keep only its outline in memory.

        Args:
            model_id: A Hugging Face repository or a local folder. AirLLM runs any code that comes
                with the checkpoint, so use only publishers you trust.
            context: Longest prompt plus reply, in tokens.
            compression: "4bit" or "8bit" to shrink layers on disk. Needs bitsandbytes and a GPU.
        """
        import torch
        from airllm import AutoModel

        self.name, self.context, self._torch = model_id, context, torch
        device = "cuda:0" if torch.cuda.is_available() else "cpu"
        log.info("Loading %s on %s", model_id, device)
        self._model = AutoModel.from_pretrained(model_id, device=device, max_seq_len=context, compression=compression)
        self._device = device

    def complete(self, messages: list[dict[str, str]], limit: int) -> tuple[str, int, int]:
        """Generate greedily, so the same alert always gets the same review."""
        tokenizer = self._model.tokenizer
        # enable_thinking is read by Qwen's chat template. Templates without it ignore the argument.
        encoded = tokenizer.apply_chat_template(messages, add_generation_prompt=True, return_tensors="pt",
                                                return_dict=True, enable_thinking=False)
        ids = encoded["input_ids"].to(self._device)
        prompt = int(ids.shape[1])
        if prompt + limit > self.context:
            raise ValueError(f"the prompt is {prompt} tokens, which leaves no room for a {limit}-token reply")
        with self._torch.inference_mode():
            output = self._model.generate(ids, max_new_tokens=limit, do_sample=False, use_cache=True, return_dict_in_generate=True)
        reply = output.sequences[0][prompt:]
        return tokenizer.decode(reply, skip_special_tokens=True), prompt, len(reply)


def create_app(engine: Engine, default_limit: int = 300) -> FastAPI:
    """Build the API around an engine, so tests can supply their own."""
    app = FastAPI(title="AirLLM server")
    one_at_a_time = threading.Lock()  # the layers are loaded into shared memory

    @app.get("/v1/models")
    def models() -> dict[str, Any]:
        """List the one model. The analyst uses this as its reachability check."""
        return {"object": "list", "data": [{"id": engine.name, "object": "model", "owned_by": "airllm"}]}

    # A plain function, not async: FastAPI runs it in a thread, so /v1/models keeps answering.
    @app.post("/v1/chat/completions")
    def chat(body: ChatRequest) -> dict[str, Any]:
        """Answer a conversation. Expect minutes, not seconds."""
        if body.stream:
            raise HTTPException(400, "Streaming is not supported")
        limit = min(body.max_completion_tokens or body.max_tokens or default_limit, default_limit)
        started = time.monotonic()
        with one_at_a_time:
            try:
                text, prompt, reply = engine.complete([m.model_dump() for m in body.messages], limit)
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc
        log.info("Model answered", extra={"model": engine.name, "tokens_in": prompt, "tokens_out": reply, "seconds": round(time.monotonic() - started, 1)})
        return {"id": f"chatcmpl-{uuid.uuid4().hex}", "object": "chat.completion", "created": int(time.time()), "model": engine.name,
                "choices": [{"index": 0, "message": {"role": "assistant", "content": text}, "finish_reason": "length" if reply >= limit else "stop"}],
                "usage": {"prompt_tokens": prompt, "completion_tokens": reply, "total_tokens": prompt + reply}}

    return app


def main() -> None:
    """Load the model named by AIRLLM_MODEL and serve it."""
    set_up(os.environ.get("LOG_DIR"))
    engine = AirLLMEngine(os.environ.get("AIRLLM_MODEL") or "Qwen/Qwen3.8-27B", int(os.environ.get("AIRLLM_CONTEXT") or 4096),
                          os.environ.get("AIRLLM_COMPRESSION") or None)
    app = create_app(engine, int(os.environ.get("AIRLLM_MAX_TOKENS") or 300))
    uvicorn.run(app, host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", "8100")), log_config=None)


if __name__ == "__main__":
    main()
