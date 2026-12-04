"""Local fake OpenAI-compatible upstream. The ONLY upstream used by Prompt 27A tests (never a hosted LLM)."""

import asyncio
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from replaysmith.engine.budget.serving import ThreadedServer


class MockUpstream:
    """Scripted behaviours, consumed in order; the last one repeats. Records every request it receives.

    behaviour dict keys: ``content`` (str), ``usage`` (dict|None|"omit"), ``status`` (int), ``delay`` (seconds)
    """

    def __init__(self, script: Optional[List[Dict[str, Any]]] = None) -> None:
        self.script: List[Dict[str, Any]] = script or [{"content": "ok"}]
        self.requests: List[Dict[str, Any]] = []
        self.app = FastAPI()
        self._server: Optional[ThreadedServer] = None

        @self.app.post("/v1/chat/completions")
        async def chat(request: Request) -> JSONResponse:
            body = await request.json()
            self.requests.append({"body": body, "headers": dict(request.headers)})
            idx = min(len(self.requests) - 1, len(self.script) - 1)
            b = self.script[idx]
            if b.get("delay"):
                await asyncio.sleep(float(b["delay"]))
            status = int(b.get("status", 200))
            if status != 200:
                return JSONResponse({"error": {"message": f"mock upstream error {status}", "type": "mock"}}, status_code=status)
            content = b.get("content", "ok")
            data: Dict[str, Any] = {
                "id": "mock-1",
                "object": "chat.completion",
                "model": body.get("model", "mock"),
                "choices": [{"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}],
            }
            usage = b.get("usage", {"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18})
            if usage != "omit":
                data["usage"] = usage
            return JSONResponse(data)

        @self.app.get("/v1/models")
        async def models() -> Dict[str, Any]:
            return {"object": "list", "data": [{"id": "mock-model", "object": "model"}]}

    @property
    def url(self) -> str:
        assert self._server is not None
        return self._server.url

    def start(self) -> "MockUpstream":
        self._server = ThreadedServer(self.app).start()
        return self

    def stop(self) -> None:
        if self._server:
            self._server.stop()

    def __enter__(self) -> "MockUpstream":
        return self.start()

    def __exit__(self, *exc: Any) -> None:
        self.stop()
