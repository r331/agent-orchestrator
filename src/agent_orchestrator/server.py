from __future__ import annotations

import argparse
import json
import re
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

from .errors import ConflictError, NotFoundError, ValidationError
from .store import OrchestratorStore


class OrchestratorRequestHandler(BaseHTTPRequestHandler):
    store = OrchestratorStore()

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path

        try:
            if path == "/health":
                self._json_response(HTTPStatus.OK, {"status": "ok"})
                return
            if path == "/agents":
                self._json_response(HTTPStatus.OK, {"agents": self.store.list_agents()})
                return
            if path == "/tasks":
                query = parse_qs(parsed.query)
                state = query.get("state", [None])[0]
                self._json_response(
                    HTTPStatus.OK,
                    {
                        "tasks": self.store.list_tasks(state=state),
                    },
                )
                return
            if path == "/metrics":
                self._json_response(HTTPStatus.OK, self.store.metrics())
                return

            self._json_response(HTTPStatus.NOT_FOUND, {"error": f"unknown path: {path}"})
        except Exception as exc:  # pragma: no cover - safety net
            self._handle_exception(exc)

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path

        try:
            payload = self._json_body()

            if path == "/agents/register":
                agent = self.store.register_agent(
                    agent_id=self._required_str(payload, "agent_id"),
                    role=self._required_str(payload, "role"),
                    capabilities=self._optional_list(payload, "capabilities"),
                    metadata=self._optional_dict(payload, "metadata"),
                )
                self._json_response(HTTPStatus.CREATED, {"agent": agent.to_dict()})
                return

            if path == "/agents/heartbeat":
                agent = self.store.heartbeat_agent(
                    agent_id=self._required_str(payload, "agent_id"),
                )
                self._json_response(HTTPStatus.OK, {"agent": agent.to_dict()})
                return

            if path == "/tasks":
                task = self.store.create_task(
                    title=self._required_str(payload, "title"),
                    created_by=self._required_str(payload, "created_by"),
                    payload=self._optional_dict(payload, "payload"),
                    required_role=self._optional_str(payload, "required_role"),
                    required_capabilities=self._optional_list(
                        payload, "required_capabilities"
                    ),
                    priority=self._optional_int(payload, "priority", 0),
                    dependencies=self._optional_list(payload, "dependencies"),
                    max_attempts=self._optional_int(payload, "max_attempts", 3),
                )
                self._json_response(HTTPStatus.CREATED, {"task": task.to_dict()})
                return

            if path == "/tasks/claim":
                task = self.store.claim_task(
                    agent_id=self._required_str(payload, "agent_id"),
                )
                if not task:
                    self._json_response(HTTPStatus.OK, {"task": None})
                    return
                self._json_response(HTTPStatus.OK, {"task": task.to_dict()})
                return

            heartbeat_match = re.fullmatch(r"/tasks/([0-9a-f]+)/heartbeat", path)
            if heartbeat_match:
                task_id = heartbeat_match.group(1)
                task = self.store.heartbeat_task(
                    task_id=task_id,
                    agent_id=self._required_str(payload, "agent_id"),
                )
                self._json_response(HTTPStatus.OK, {"task": task.to_dict()})
                return

            complete_match = re.fullmatch(r"/tasks/([0-9a-f]+)/complete", path)
            if complete_match:
                task_id = complete_match.group(1)
                task = self.store.complete_task(
                    task_id=task_id,
                    agent_id=self._required_str(payload, "agent_id"),
                    result=self._optional_dict(payload, "result"),
                )
                self._json_response(HTTPStatus.OK, {"task": task.to_dict()})
                return

            fail_match = re.fullmatch(r"/tasks/([0-9a-f]+)/fail", path)
            if fail_match:
                task_id = fail_match.group(1)
                task = self.store.fail_task(
                    task_id=task_id,
                    agent_id=self._required_str(payload, "agent_id"),
                    error=self._required_str(payload, "error"),
                    retryable=bool(payload.get("retryable", True)),
                )
                self._json_response(HTTPStatus.OK, {"task": task.to_dict()})
                return

            self._json_response(HTTPStatus.NOT_FOUND, {"error": f"unknown path: {path}"})
        except Exception as exc:  # pragma: no cover - safety net
            self._handle_exception(exc)

    def log_message(self, format: str, *args: Any) -> None:
        return

    def _json_body(self) -> dict[str, Any]:
        content_length = int(self.headers.get("Content-Length", "0"))
        if content_length <= 0:
            return {}

        raw = self.rfile.read(content_length).decode("utf-8")
        if not raw:
            return {}

        payload = json.loads(raw)
        if not isinstance(payload, dict):
            raise ValidationError("request body must be a JSON object")
        return payload

    def _json_response(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, sort_keys=True).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _required_str(self, payload: dict[str, Any], key: str) -> str:
        value = payload.get(key)
        if not isinstance(value, str) or not value.strip():
            raise ValidationError(f"'{key}' must be a non-empty string")
        return value.strip()

    def _optional_str(self, payload: dict[str, Any], key: str) -> str | None:
        value = payload.get(key)
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValidationError(f"'{key}' must be a string")
        trimmed = value.strip()
        return trimmed or None

    def _optional_list(self, payload: dict[str, Any], key: str) -> list[str] | None:
        value = payload.get(key)
        if value is None:
            return None
        if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
            raise ValidationError(f"'{key}' must be a list of strings")
        return [item.strip() for item in value if item.strip()]

    def _optional_dict(self, payload: dict[str, Any], key: str) -> dict[str, Any] | None:
        value = payload.get(key)
        if value is None:
            return None
        if not isinstance(value, dict):
            raise ValidationError(f"'{key}' must be a JSON object")
        return value

    def _optional_int(self, payload: dict[str, Any], key: str, default: int) -> int:
        value = payload.get(key, default)
        if not isinstance(value, int):
            raise ValidationError(f"'{key}' must be an integer")
        return value

    def _handle_exception(self, exc: Exception) -> None:
        if isinstance(exc, ValidationError):
            self._json_response(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return
        if isinstance(exc, NotFoundError):
            self._json_response(HTTPStatus.NOT_FOUND, {"error": str(exc)})
            return
        if isinstance(exc, ConflictError):
            self._json_response(HTTPStatus.CONFLICT, {"error": str(exc)})
            return
        if isinstance(exc, json.JSONDecodeError):
            self._json_response(HTTPStatus.BAD_REQUEST, {"error": "invalid JSON"})
            return

        self._json_response(
            HTTPStatus.INTERNAL_SERVER_ERROR,
            {"error": "internal server error", "details": str(exc)},
        )


def run_server(host: str, port: int, lease_seconds: int) -> None:
    OrchestratorRequestHandler.store = OrchestratorStore(lease_seconds=lease_seconds)
    server = ThreadingHTTPServer((host, port), OrchestratorRequestHandler)
    print(f"Agent orchestrator listening on http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down orchestrator...")
    finally:
        server.server_close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Run role-based agent orchestration server")
    parser.add_argument("--host", default="127.0.0.1", help="bind host")
    parser.add_argument("--port", type=int, default=8787, help="bind port")
    parser.add_argument(
        "--lease-seconds",
        type=int,
        default=120,
        help="task lease length before requeue",
    )
    args = parser.parse_args()
    run_server(host=args.host, port=args.port, lease_seconds=args.lease_seconds)


if __name__ == "__main__":
    main()
