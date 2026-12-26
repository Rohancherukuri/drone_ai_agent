"""A stand-in for Ollama that speaks the OpenAI wire format.

It checks that our requests are well formed and lets tests script the replies. It says nothing about
how good a real model is.
"""

import json
import threading
import time

import uvicorn
from fastapi import FastAPI, Request

FRAME = {"caption": "A blue pickup stops by the gate while a person waits.", "objects": [
    {"kind": "pickup truck", "color": "blue", "make_model": "Ford F-150", "activity": "parked", "box": [300, 400, 420, 520], "confidence": 0.9},
    {"kind": "person", "clothing": "red jacket", "activity": "standing", "box": [600, 500, 630, 560], "confidence": 0.8}]}


class FakeModels:
    def __init__(self):
        self.requests: list[dict] = []
        self.dispatcher = {"verdict": "confirmed", "assessment": "Someone waited at the gate.", "action": "Send the guard.", "concerns": ""}
        self.summary = "A person loitered at the main gate at 00:01 and a blue Ford F150 entered twice."
        self.answer = "The blue Ford F150 entered twice, at 08:05 and 15:20."
        self.dashboard = 'root = Dashboard("Alerts", [t])\na = Query("alerts", {}, {rows: []})\nt = Table("Alerts", a.rows, ["time", "alert"])'
        app = FastAPI()

        @app.get("/v1/models")
        async def models():
            return {"object": "list", "data": [{"id": "fake", "object": "model"}]}

        @app.post("/v1/chat/completions")
        async def chat(request: Request):
            body = await request.json()
            self.requests.append(body)
            message = {"role": "assistant", "content": self.reply(body)}
            if body.get("tools") and body["messages"][-1]["role"] != "tool":
                message = {"role": "assistant", "content": None, "tool_calls": [
                    {"id": "call_1", "type": "function", "function": {"name": "list_objects", "arguments": "{}"}}]}
            return {"id": "x", "object": "chat.completion", "created": 0, "model": "fake", "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
                    "choices": [{"index": 0, "message": message, "finish_reason": "tool_calls" if message.get("tool_calls") else "stop"}]}

        self.server = uvicorn.Server(uvicorn.Config(app, port=0, log_level="error"))

    def reply(self, body: dict) -> str:
        text = json.dumps(body["messages"])
        if body.get("response_format"):
            return json.dumps(FRAME)
        if body.get("tools"):
            return self.answer
        if "You are the dispatcher" in text:
            return "Here is my view: " + json.dumps(self.dispatcher)
        if "You are the analyst" in text or "You are the sceptic" in text:
            return "The person waited there."
        if "OpenUI" in text or "openui" in text or "root = Dashboard" in text:
            return f"```\n{self.dashboard}\n```"
        return self.summary

    def __enter__(self):
        threading.Thread(target=self.server.run, daemon=True).start()
        while not self.server.started:
            time.sleep(0.02)
        self.url = f"http://127.0.0.1:{self.server.servers[0].sockets[0].getsockname()[1]}/v1"
        return self

    def __exit__(self, *_):
        self.server.should_exit = True
