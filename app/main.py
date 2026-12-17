"""HTTP layer: envelope parsing, one lock, error mapping. No business rules here."""
import os
import threading
from pathlib import Path
from typing import Any

from fastapi import Body, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from .access import Dataset, authenticate
from .errors import ToolError
from .schemas import clean_schema
from .store import Store
from .tools import REGISTRY, Ctx

ROOT = Path(__file__).resolve().parent.parent


def _ok(data: Any) -> dict:
    return {"ok": True, "data": data}


def _err(code: str, message: str) -> dict:
    return {"ok": False, "error": {"code": code, "message": message}}


def _validation_error(e: ValidationError, ds: Dataset, caller) -> ToolError:
    first = e.errors()[0]
    loc = ".".join(str(p) for p in first["loc"])
    if first["type"] == "missing" and loc == "student_id":
        options = ", ".join(sorted(caller.student_ids)) or "none"
        return ToolError("needs_clarification", f"student_id is required. Ask which student is meant. Students you can act for: {options}.")
    if first["type"] == "extra_forbidden":
        return ToolError("invalid_request", f"Unknown argument {loc!r}.")
    if first["type"] == "missing":
        return ToolError("invalid_request", f"Missing required argument {loc!r}.")
    return ToolError("invalid_request", f"Invalid argument {loc!r}: {first['msg']}.")


def create_app(data_dir: Path | None = None, state_dir: Path | None = None) -> FastAPI:
    store = Store(data_dir or os.environ.get("ALCOVIA_DATA_DIR", ROOT / "data"),
                  state_dir or os.environ.get("ALCOVIA_STATE_DIR", ROOT / "state"))
    lock = threading.Lock()  # one request at a time: single process, small data
    app = FastAPI(title="Alcovia tool layer")
    app.state.store = store

    @app.exception_handler(RequestValidationError)
    async def bad_body(_: Request, __: RequestValidationError):
        return JSONResponse(_err("invalid_request", "Request body must be valid JSON."))

    @app.get("/tools")
    def list_tools():
        return {"tools": [{"name": name, "description": desc, "input_schema": clean_schema(model)}
                          for name, (_, model, desc) in REGISTRY.items()]}

    @app.post("/reset")
    def reset():
        with lock:
            store.reset()
        return _ok({"reset": True})

    @app.post("/tools/{tool_name}")
    def call_tool(tool_name: str, payload: Any = Body(default=None)):
        try:
            return _ok(_run(tool_name, payload))
        except ToolError as e:
            return _err(e.code, e.message)

    def _run(tool_name: str, payload: Any) -> dict:
        if tool_name not in REGISTRY:
            raise ToolError("not_found", f"Unknown tool {tool_name!r}. See GET /tools.")
        if not isinstance(payload, dict):
            raise ToolError("invalid_request", "Request body must be a JSON object.")
        caller_id, role, args = payload.get("caller_id"), payload.get("role"), payload.get("args", {})
        if not isinstance(caller_id, str) or not caller_id.strip() or not isinstance(role, str):
            raise ToolError("invalid_request", "caller_id and role must be non-empty strings.")
        if not isinstance(args, dict):
            raise ToolError("invalid_request", "args must be a JSON object.")
        fn, model, _ = REGISTRY[tool_name]
        with lock:
            ds = Dataset(store)
            caller = authenticate(ds, caller_id, role)
            try:
                parsed = model.model_validate(args)
            except ValidationError as e:
                raise _validation_error(e, ds, caller)
            return fn(Ctx(ds, caller, store), parsed)

    return app


app = create_app()
