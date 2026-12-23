"""Loopback-only authenticated FastAPI server for project inspection and binary waveform slicing."""

from __future__ import annotations

import hmac
import secrets
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any

import uvicorn
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response, status
from fastapi.responses import JSONResponse

from rpc_native.errors import PyramidError, RpcNativeError, ServerConfigError
from rpc_native.project import ProjectStore
from rpc_native.pyramids import (
    PyramidCache,
    build_wire_response_headers,
    encode_waveform_frame,
)

LOOPBACK_HOST = "127.0.0.1"
_MIN_TOKEN_LEN = 16


def validate_loopback_host(host: str) -> str:
    """Enforce strict 127.0.0.1 loopback binding; reject wildcards, hostnames, and LAN IPs."""
    if host != LOOPBACK_HOST:
        raise ServerConfigError(
            "NON_LOOPBACK_HOST_FORBIDDEN",
            (
                f"Local slice server must bind exclusively to {LOOPBACK_HOST!r}; "
                f"refusing host {host!r}."
            ),
            evidence={"host": host, "allowed_host": LOOPBACK_HOST},
        )
    return LOOPBACK_HOST


def generate_bearer_token() -> str:
    """Generate a process-scoped high-entropy random Bearer token."""
    return secrets.token_urlsafe(32)


def _parse_channels_param(raw: str | None) -> tuple[int, ...] | None:
    if raw is None or not raw.strip():
        return None
    parts = [p.strip() for p in raw.split(",")]
    parsed: list[int] = []
    for part in parts:
        if not part:
            raise PyramidError(
                "INVALID_CHANNEL_SELECTION",
                f"Malformed channels query parameter: {raw!r}.",
                evidence={"channels": raw},
            )
        try:
            val = int(part)
        except ValueError as exc:
            raise PyramidError(
                "INVALID_CHANNEL_SELECTION",
                f"Channel index must be an integer, got {part!r}.",
                evidence={"channels": raw, "invalid_token": part},
            ) from exc
        parsed.append(val)
    return tuple(parsed)


def _http_status_for_error(err: RpcNativeError) -> int:
    code = err.code
    if code.endswith("_NOT_FOUND"):
        return status.HTTP_404_NOT_FOUND
    if code == "SOURCE_HASH_MISMATCH":
        return status.HTTP_409_CONFLICT
    if code in ("PROJECT_READ_ONLY", "WRITER_LOCK_HELD"):
        return status.HTTP_423_LOCKED
    return status.HTTP_400_BAD_REQUEST


def create_app(
    project_root: Path | str,
    *,
    bearer_token: str | None = None,
    read_only: bool = True,
) -> tuple[FastAPI, str]:
    """Create a FastAPI app bound to a single portable project with Bearer token authentication.

    Returns `(app, active_bearer_token)`.
    """
    resolved_root = Path(project_root).resolve()
    if bearer_token is None:
        active_token = generate_bearer_token()
    else:
        if len(bearer_token.strip()) < _MIN_TOKEN_LEN:
            raise ServerConfigError(
                "WEAK_BEARER_TOKEN",
                f"Bearer token must be at least {_MIN_TOKEN_LEN} characters long.",
            )
        active_token = bearer_token

    expected_token_bytes = active_token.encode("utf-8")
    state: dict[str, Any] = {"store": None, "pyramids": None}

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        store = ProjectStore.open(resolved_root, read_only=read_only)
        cache = PyramidCache(store.root)
        state["store"] = store
        state["pyramids"] = cache
        try:
            yield
        finally:
            state["store"] = None
            state["pyramids"] = None
            store.close()

    app = FastAPI(
        title="rpc-native Local Slice API",
        version="0.1.0",
        description="Loopback-only authenticated data kernel and binary waveform slice service.",
        lifespan=lifespan,
    )

    def _get_store() -> ProjectStore:
        store = state.get("store")
        if not isinstance(store, ProjectStore):
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={"code": "STORE_UNAVAILABLE", "message": "ProjectStore is not open."},
            )
        return store

    def _get_pyramids() -> PyramidCache:
        cache = state.get("pyramids")
        if not isinstance(cache, PyramidCache):
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={"code": "CACHE_UNAVAILABLE", "message": "PyramidCache is not initialized."},
            )
        return cache

    def _require_bearer(
        authorization: Annotated[str | None, Header()] = None,
    ) -> None:
        if authorization is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={"code": "UNAUTHORIZED", "message": "Missing Bearer token."},
                headers={"WWW-Authenticate": "Bearer"},
            )
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() != "bearer" or not token:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={"code": "UNAUTHORIZED", "message": "Invalid Authorization header."},
                headers={"WWW-Authenticate": "Bearer"},
            )
        if not hmac.compare_digest(token.encode("utf-8"), expected_token_bytes):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={"code": "UNAUTHORIZED", "message": "Invalid Bearer token."},
                headers={"WWW-Authenticate": "Bearer"},
            )

    @app.exception_handler(RpcNativeError)
    async def _handle_rpc_native_error(
        _request: Request,
        exc: RpcNativeError,
    ) -> JSONResponse:
        return JSONResponse(
            status_code=_http_status_for_error(exc),
            content=exc.to_dict(),
        )

    auth_dep = Depends(_require_bearer)

    @app.get("/api/v1/project", dependencies=[auth_dep])
    def get_project_summary() -> dict[str, Any]:
        store = _get_store()
        m = store.manifest
        return {
            "project_id": m.id,
            "name": m.name,
            "schema_version": m.schema_version,
            "created_at": m.created_at,
            "created_by": m.created_by,
            "mode": store.mode,
            "raw_signal_count": len(store.list_raw_signals()),
            "derived_signal_count": len(store.list_derived_signals()),
            "channel_map_count": len(store.list_channel_maps()),
        }

    @app.get("/api/v1/signals/raw", dependencies=[auth_dep])
    def list_raw_signals() -> list[dict[str, Any]]:
        store = _get_store()
        return [s.model_dump(mode="json") for s in store.list_raw_signals()]

    @app.get("/api/v1/signals/raw/{signal_id}", dependencies=[auth_dep])
    def get_raw_signal(signal_id: str) -> dict[str, Any]:
        store = _get_store()
        return store.get_raw_signal(signal_id).model_dump(mode="json")

    @app.get("/api/v1/signals/raw/{signal_id}/slice", dependencies=[auth_dep])
    def slice_raw_signal(
        signal_id: str,
        start: Annotated[int, Query()],
        stop: Annotated[int, Query()],
        bins: Annotated[int, Query()] = 1024,
        channels: Annotated[str | None, Query()] = None,
    ) -> Response:
        store = _get_store()
        cache = _get_pyramids()
        selected = _parse_channels_param(channels)
        result = cache.slice_raw_signal(
            store,
            signal_id,
            start=start,
            stop=stop,
            bins=bins,
            channels=selected,
        )
        frame = encode_waveform_frame(result)
        return Response(
            content=frame,
            media_type="application/octet-stream",
            headers=build_wire_response_headers(result),
        )

    @app.get("/api/v1/signals/derived", dependencies=[auth_dep])
    def list_derived_signals() -> list[dict[str, Any]]:
        store = _get_store()
        return [s.model_dump(mode="json") for s in store.list_derived_signals()]

    @app.get("/api/v1/signals/derived/{signal_id}", dependencies=[auth_dep])
    def get_derived_signal(signal_id: str) -> dict[str, Any]:
        store = _get_store()
        return store.get_derived_signal(signal_id).model_dump(mode="json")

    @app.get("/api/v1/signals/derived/{signal_id}/slice", dependencies=[auth_dep])
    def slice_derived_signal(
        signal_id: str,
        start: Annotated[int, Query()],
        stop: Annotated[int, Query()],
        bins: Annotated[int, Query()] = 1024,
        channels: Annotated[str | None, Query()] = None,
    ) -> Response:
        store = _get_store()
        cache = _get_pyramids()
        selected = _parse_channels_param(channels)
        result = cache.slice_derived_signal(
            store,
            signal_id,
            start=start,
            stop=stop,
            bins=bins,
            channels=selected,
        )
        frame = encode_waveform_frame(result)
        return Response(
            content=frame,
            media_type="application/octet-stream",
            headers=build_wire_response_headers(result),
        )

    @app.get("/api/v1/channel-maps", dependencies=[auth_dep])
    def list_channel_maps() -> list[dict[str, Any]]:
        store = _get_store()
        return [cm.model_dump(mode="json") for cm in store.list_channel_maps()]

    @app.get("/api/v1/channel-maps/{channel_map_id}", dependencies=[auth_dep])
    def get_channel_map(channel_map_id: str) -> dict[str, Any]:
        store = _get_store()
        cmap = store.get_channel_map(channel_map_id)
        validation = store.validate_channel_map(channel_map_id)
        return {
            "channel_map": cmap.model_dump(mode="json"),
            "validation": validation.model_dump(mode="json"),
        }

    @app.get("/api/v1/readiness", dependencies=[auth_dep])
    def get_readiness(
        drive_signal_id: Annotated[str | None, Query()] = None,
        response_signal_id: Annotated[str | None, Query()] = None,
        channel_map_id: Annotated[str | None, Query()] = None,
        control_objective_id: Annotated[str | None, Query()] = None,
    ) -> dict[str, Any]:
        store = _get_store()
        report = store.evaluate_readiness(
            drive_signal_id=drive_signal_id,
            response_signal_id=response_signal_id,
            channel_map_id=channel_map_id,
            control_objective_id=control_objective_id,
        )
        return report.model_dump(mode="json")

    return app, active_token


def run_server(
    project_root: Path | str,
    *,
    host: str = LOOPBACK_HOST,
    port: int = 8765,
    read_only: bool = True,
    bearer_token: str | None = None,
) -> tuple[str, int]:
    """Validate strict 127.0.0.1 loopback binding and start the local uvicorn server."""
    bound_host = validate_loopback_host(host)
    if port < 1 or port > 65535:
        raise ServerConfigError(
            "INVALID_PORT",
            f"Server port must be in 1..65535, got {port}.",
            evidence={"port": port},
        )
    app, _token = create_app(
        project_root,
        bearer_token=bearer_token,
        read_only=read_only,
    )
    uvicorn.run(app, host=bound_host, port=port, log_level="warning")
    return bound_host, port


__all__ = [
    "LOOPBACK_HOST",
    "create_app",
    "generate_bearer_token",
    "run_server",
    "validate_loopback_host",
]
