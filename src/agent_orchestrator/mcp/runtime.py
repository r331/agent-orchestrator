from __future__ import annotations

from dataclasses import dataclass
import json
import sys
from typing import Any, Callable, TextIO

from ..errors import OrchestratorError, ValidationError

JSON_RPC_VERSION = "2.0"
MCP_PROTOCOL_VERSION = "2024-11-05"


@dataclass(slots=True)
class ToolDefinition:
    name: str
    description: str
    input_schema: dict[str, Any]
    handler: Callable[[dict[str, Any]], dict[str, Any] | list[Any] | str | int | float | bool | None]

    def descriptor(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "inputSchema": self.input_schema,
        }


class MCPServer:
    def __init__(self, *, name: str, version: str, tools: list[ToolDefinition]) -> None:
        self._name = name
        self._version = version
        self._tools = {tool.name: tool for tool in tools}

    def call_tool(self, *, name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        tool = self._tools.get(name)
        if tool is None:
            raise ValidationError(f"unknown tool '{name}'")

        args = arguments or {}
        if not isinstance(args, dict):
            raise ValidationError("tool arguments must be a JSON object")

        try:
            output = tool.handler(args)
            text = json.dumps(output, sort_keys=True)
            return {
                "content": [{"type": "text", "text": text}],
            }
        except OrchestratorError as exc:
            return {
                "isError": True,
                "content": [{"type": "text", "text": str(exc)}],
            }

    def dispatch(self, message: dict[str, Any]) -> dict[str, Any] | None:
        jsonrpc = message.get("jsonrpc")
        method = message.get("method")
        request_id = message.get("id")
        params = message.get("params", {})

        if jsonrpc != JSON_RPC_VERSION:
            return self._error_response(
                request_id,
                code=-32600,
                msg="invalid request: jsonrpc must be '2.0'",
            )

        if not isinstance(method, str) or not method:
            return self._error_response(request_id, code=-32600, msg="invalid request: missing method")

        is_notification = request_id is None

        try:
            result = self._handle_method(method=method, params=params)
        except ValidationError as exc:
            if is_notification:
                return None
            return self._error_response(request_id, code=-32602, msg=str(exc))
        except NotImplementedError as exc:
            if is_notification:
                return None
            return self._error_response(request_id, code=-32601, msg=str(exc))
        except Exception as exc:  # pragma: no cover - defensive path
            if is_notification:
                return None
            return self._error_response(request_id, code=-32000, msg=f"internal error: {exc}")

        if is_notification:
            return None

        return {
            "jsonrpc": JSON_RPC_VERSION,
            "id": request_id,
            "result": result,
        }

    def run_stdio(
        self,
        *,
        stdin: TextIO | None = None,
        stdout: TextIO | None = None,
    ) -> None:
        source = stdin or sys.stdin
        sink = stdout or sys.stdout

        while True:
            message = self._read_message(source)
            if message is None:
                return

            response = self.dispatch(message)
            if response is None:
                continue
            self._write_message(sink, response)

    def _handle_method(self, *, method: str, params: Any) -> dict[str, Any]:
        if method == "initialize":
            return {
                "protocolVersion": MCP_PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": self._name, "version": self._version},
            }

        if method == "notifications/initialized":
            return {}

        if method == "ping":
            return {}

        if method == "tools/list":
            return {"tools": [tool.descriptor() for tool in self._tools.values()]}

        if method == "tools/call":
            if not isinstance(params, dict):
                raise ValidationError("tools/call params must be an object")
            name = params.get("name")
            if not isinstance(name, str) or not name:
                raise ValidationError("tools/call requires non-empty 'name'")
            arguments = params.get("arguments", {})
            if arguments is None:
                arguments = {}
            if not isinstance(arguments, dict):
                raise ValidationError("tools/call 'arguments' must be an object")
            return self.call_tool(name=name, arguments=arguments)

        raise NotImplementedError(f"method '{method}' is not supported")

    def _error_response(self, request_id: Any, *, code: int, msg: str) -> dict[str, Any]:
        return {
            "jsonrpc": JSON_RPC_VERSION,
            "id": request_id,
            "error": {
                "code": code,
                "message": msg,
            },
        }

    def _read_message(self, stream: TextIO) -> dict[str, Any] | None:
        content_length: int | None = None

        while True:
            line = stream.buffer.readline()
            if line == b"":
                return None
            if line in {b"\r\n", b"\n"}:
                break

            header = line.decode("utf-8", errors="replace").strip()
            if not header:
                continue
            if ":" not in header:
                continue

            key, value = header.split(":", 1)
            if key.strip().lower() == "content-length":
                content_length = int(value.strip())

        if content_length is None:
            raise ValidationError("missing Content-Length header")

        payload = stream.buffer.read(content_length)
        if len(payload) != content_length:
            raise ValidationError("unexpected EOF while reading payload")

        data = json.loads(payload.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValidationError("JSON-RPC payload must be an object")
        return data

    def _write_message(self, stream: TextIO, payload: dict[str, Any]) -> None:
        encoded = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        header = (
            f"Content-Length: {len(encoded)}\r\n"
            "Content-Type: application/json\r\n"
            "\r\n"
        ).encode("utf-8")

        stream.buffer.write(header)
        stream.buffer.write(encoded)
        stream.buffer.flush()
