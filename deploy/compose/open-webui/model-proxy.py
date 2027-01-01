#!/usr/bin/env python3
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


PRIMARY_BASE_URL = os.environ.get("PRIMARY_BASE_URL", "http://100.94.80.21:3939/v1").rstrip("/")
PRIMARY_API_KEY = os.environ.get("PRIMARY_API_KEY", "not-needed")
PRIMARY_API_KEY_FILE = os.environ.get("PRIMARY_API_KEY_FILE", "").strip()
PRIMARY_OLLAMA_BASE_URL = os.environ.get("PRIMARY_OLLAMA_BASE_URL", "http://100.94.80.21:11434").rstrip("/")
CODER_BASE_URL = os.environ.get("CODER_BASE_URL", "http://100.94.80.21:11436/v1").rstrip("/")
CODER_API_KEY = os.environ.get("CODER_API_KEY", "not-needed")
CODER_OLLAMA_BASE_URL = os.environ.get("CODER_OLLAMA_BASE_URL", "http://100.94.80.21:11436").rstrip("/")
QWEN4_BASE_URL = os.environ.get("QWEN4_BASE_URL", "http://100.94.80.21:11437/v1").rstrip("/")
QWEN4_API_KEY = os.environ.get("QWEN4_API_KEY", "ollama")
FALLBACK_BASE_URL = os.environ.get("FALLBACK_BASE_URL", "http://100.115.228.56:11434/v1").rstrip("/")
FALLBACK_API_KEY = os.environ.get("FALLBACK_API_KEY", "not-needed")
FREYJA5_BASE_URL = os.environ.get("FREYJA5_BASE_URL", "http://host.docker.internal:8500/v1").rstrip("/")
FREYJA5_API_KEY = os.environ.get("FREYJA5_API_KEY", "not-needed")
FREYJA_CORE_BASE_URL = os.environ.get("FREYJA_CORE_BASE_URL", "http://100.115.228.56:8510/v1").rstrip("/")
FREYJA_CORE_API_KEY = os.environ.get("FREYJA_CORE_API_KEY", "not-needed")
APPROVED_MODELS = {
    model.strip()
    for model in os.environ.get(
        "APPROVED_MODELS",
        "qwen3.8:27b,"
        "qwen2.5vl:72b,"
        "qwen3:30b-a3b,"
        "qwen3-coder-next:q4_K_M,"
        "gpt-oss:20b,"
        "gpt-oss-freyja:20b-analysis-prefill,"
        "gpt-oss:120b",
    ).split(",")
    if model.strip()
}
FALLBACK_MODELS = {
    model.strip()
    for model in os.environ.get("FALLBACK_MODELS", "qwen2.5:7b").split(",")
    if model.strip()
}
CODER_MODELS = {
    model.strip()
    for model in os.environ.get("CODER_MODELS", "qwen3-coder-next:q4_K_M").split(",")
    if model.strip()
}
QWEN4_MODELS = {
    model.strip()
    for model in os.environ.get("QWEN4_MODELS", "qwen4:35b-a3b-q4_K_M").split(",")
    if model.strip()
}
FREYJA5_AGENT_MODELS = {
    model.strip()
    for model in os.environ.get(
        "FREYJA5_AGENT_MODELS",
        "agent/freyja,"
        "agent/cloyd-gibbler,"
        "agent/benedict,"
        "agent/benedict-paralegal,"
        "agent/agent-47,"
        "agent/jennacide",
    ).split(",")
    if model.strip()
}
FREYJA_CORE_MODELS = {
    model.strip()
    for model in os.environ.get("FREYJA_CORE_MODELS", "freyja-core").split(",")
    if model.strip()
}
WORKSPACE_MODEL_IDS = {
    model.strip()
    for model in os.environ.get("WORKSPACE_MODEL_IDS", "").split(",")
    if model.strip()
}
PROBE_MODELS = {
    model.strip()
    for model in os.environ.get("PROBE_MODELS", "gpt-oss:120b").split(",")
    if model.strip()
}
COMPATIBLE_RESIDENT_MODELS = {
    model.strip()
    for model in os.environ.get("COMPATIBLE_RESIDENT_MODELS", "qwen3.8:27b,qwen3-coder-next:q4_K_M").split(",")
    if model.strip()
}
MODEL_LIST_TIMEOUT_SECONDS = float(os.environ.get("MODEL_LIST_TIMEOUT_SECONDS", "5"))
UPSTREAM_TIMEOUT_SECONDS = float(os.environ.get("UPSTREAM_TIMEOUT_SECONDS", "300"))
QWEN4_STREAM_IDLE_TIMEOUT_SECONDS = float(os.environ.get("QWEN4_STREAM_IDLE_TIMEOUT_SECONDS", "120"))
SEARCH_SNIPPET_MAX_CHARS = 3000
PROBE_TIMEOUT_SECONDS = float(os.environ.get("PROBE_TIMEOUT_SECONDS", "45"))
GARBAGE_GUARD_MODELS = {
    model.strip()
    for model in os.environ.get("GARBAGE_GUARD_MODELS", "gpt-oss:120b,gpt-oss-freyja:20b-analysis-prefill").split(",")
    if model.strip()
}
GARBAGE_GUARD_MIN_TOKENS = int(os.environ.get("GARBAGE_GUARD_MIN_TOKENS", "512"))
VISION_MODELS = {
    model.strip()
    for model in os.environ.get("VISION_MODELS", "qwen2.5vl:72b").split(",")
    if model.strip()
}
TEXT_MODEL = os.environ.get("TEXT_MODEL", "qwen3.8:27b").strip()
TOOL_MODEL = os.environ.get("TOOL_MODEL", "qwen3.8:27b").strip()
PRIMARY_TOOL_MODELS = {model.strip() for model in os.environ.get("PRIMARY_TOOL_MODELS", "smith-orchestrator").split(",") if model.strip()}
PRIMARY_NO_UNLOAD_MODELS = {model.strip() for model in os.environ.get("PRIMARY_NO_UNLOAD_MODELS", "smith-orchestrator").split(",") if model.strip()}
PRIMARY_MODEL_ALIASES = {
    source.strip(): target.strip()
    for item in os.environ.get(
        "PRIMARY_MODEL_ALIASES",
        "qwen3.8:27b=external-ollama/qwen3.8:27b,"
        "qwen2.5vl:72b=external-ollama/qwen2.5vl:72b,"
        "qwen3:30b-a3b=external-ollama/qwen3:30b-a3b,"
        "qwen3-coder-next:q4_K_M=external-ollama/qwen3-coder-next:q4_K_M,"
        "gpt-oss:20b=external-ollama/gpt-oss:20b,"
        "gpt-oss:120b=external-ollama/gpt-oss:120b,"
        "smith-orchestrator=cliproxy/gpt-6.2-sol",
    ).split(",")
    if item.strip() and "=" in item
    for source, target in [item.split("=", 1)]
    if source.strip() and target.strip()
}


def bounded_search_content(content):
    """Bound saved search snippets without changing other tool output or sources."""
    if isinstance(content, str):
        try:
            decoded = json.loads(content)
        except (ValueError, TypeError):
            return content
        bounded = bounded_search_content(decoded)
        return json.dumps(bounded, ensure_ascii=False) if bounded != decoded else content
    if not isinstance(content, list):
        return content
    result = []
    for item in content:
        if isinstance(item, dict):
            snippet = item.get("snippet")
            if "title" in item and "link" in item and isinstance(snippet, str) and len(snippet) > SEARCH_SNIPPET_MAX_CHARS:
                item = {**item, "snippet": snippet[:SEARCH_SNIPPET_MAX_CHARS] + "\n[Search excerpt truncated; use fetch_url on the link for more.]"}
            elif item.get("type") in {"text", "input_text"} and isinstance(item.get("text"), str):
                item = {**item, "text": bounded_search_content(item["text"])}
        result.append(item)
    return result


def bounded_search_history(payload):
    if not isinstance(payload, dict) or not isinstance(payload.get("messages"), list):
        return payload
    messages = payload["messages"]
    search_ids = {
        call.get("id")
        for message in messages if isinstance(message, dict) and message.get("role") == "assistant"
        for call in (message.get("tool_calls") or []) if isinstance(call, dict)
        if isinstance(call.get("function"), dict) and call["function"].get("name") == "search_web"
        and call.get("id")
    }
    bounded = []
    changed = False
    for message in messages:
        if isinstance(message, dict) and message.get("role") == "tool" and (
            message.get("tool_call_id") in search_ids or message.get("name") == "search_web"
        ):
            content = bounded_search_content(message.get("content"))
            if content != message.get("content"):
                message = {**message, "content": content}
                changed = True
        bounded.append(message)
    return {**payload, "messages": bounded} if changed else payload


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self) -> None:
        if self.path.split("?", 1)[0] == "/v1/models":
            self._proxy_models()
            return
        self._proxy()

    def do_POST(self) -> None:
        self._proxy()

    def _proxy_models(self) -> None:
        models: dict[str, dict] = {}
        for base_url, api_key, allowed_models in (
            (PRIMARY_BASE_URL, PRIMARY_API_KEY, APPROVED_MODELS),
            (CODER_BASE_URL, CODER_API_KEY, CODER_MODELS),
            (QWEN4_BASE_URL, QWEN4_API_KEY, QWEN4_MODELS),
            (FALLBACK_BASE_URL, FALLBACK_API_KEY, FALLBACK_MODELS),
            (FREYJA5_BASE_URL, FREYJA5_API_KEY, FREYJA5_AGENT_MODELS),
            (FREYJA_CORE_BASE_URL, FREYJA_CORE_API_KEY, FREYJA_CORE_MODELS),
        ):
            status, headers, body = self._upstream(
                base_url, api_key, "GET", "/models", b"", timeout=MODEL_LIST_TIMEOUT_SECONDS
            )
            if status >= 400:
                continue
            try:
                payload = json.loads(body.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                continue
            for model in payload.get("data", []):
                if not isinstance(model, dict):
                    continue
                model_id = model.get("id")
                if model_id in allowed_models:
                    models.setdefault(model_id, model)
                if base_url == PRIMARY_BASE_URL:
                    for alias, target in PRIMARY_MODEL_ALIASES.items():
                        if alias in allowed_models and model_id == target:
                            aliased = dict(model)
                            aliased["id"] = alias
                            models.setdefault(alias, aliased)
        # A provider ID shadows the matching Open WebUI workspace preset.
        for model_id in WORKSPACE_MODEL_IDS:
            models.pop(model_id, None)
        if models:
            payload = {"object": "list", "data": [models[model_id] for model_id in sorted(models)]}
            self._send(200, {"content-type": "application/json"}, json.dumps(payload).encode("utf-8"))
            return
        self._send(
            503,
            {"content-type": "application/json"},
            json.dumps({"error": "no approved models available"}).encode("utf-8"),
        )

    def _proxy(self) -> None:
        length = int(self.headers.get("content-length", "0") or "0")
        body = self.rfile.read(length) if length else b""
        payload = self._request_payload(body) if self.command == "POST" else None
        requested_model = self._requested_model_from_payload(payload)
        if self.command == "POST":
            self.log_message(
                "incoming model=%s stream=%s tools=%s",
                requested_model,
                payload.get("stream") if payload else None,
                self._has_tools(payload) if payload else False,
            )
        if self.command == "POST" and self.path.split("?", 1)[0] == "/v1/chat/completions":
            bounded_payload = bounded_search_history(payload)
            if bounded_payload is not payload:
                payload = bounded_payload
                body = json.dumps(payload).encode("utf-8")
            if (
                requested_model not in APPROVED_MODELS
                and requested_model not in CODER_MODELS
                and requested_model not in QWEN4_MODELS
                and requested_model not in FALLBACK_MODELS
                and requested_model not in FREYJA5_AGENT_MODELS
                and requested_model not in FREYJA_CORE_MODELS
            ):
                self._send(
                    400,
                    {"content-type": "application/json"},
                    json.dumps({"error": f"model is not approved for Open WebUI: {requested_model}"}).encode("utf-8"),
                )
                return
            if requested_model in FREYJA5_AGENT_MODELS and requested_model != "agent/freyja-coder" and self._has_tools(payload):
                # Preserve tool-call handling for general household agents.
                payload["model"] = TOOL_MODEL
                body = json.dumps(payload).encode("utf-8")
                requested_model = TOOL_MODEL
            elif requested_model in FREYJA5_AGENT_MODELS:
                status, headers, response_body = self._upstream(
                    FREYJA5_BASE_URL,
                    FREYJA5_API_KEY,
                    self.command,
                    self.path.removeprefix("/v1"),
                    body,
                )
                self._send(status, headers, response_body)
                return
            if requested_model in FREYJA_CORE_MODELS:
                status, headers, response_body = self._upstream(
                    FREYJA_CORE_BASE_URL,
                    FREYJA_CORE_API_KEY,
                    self.command,
                    self.path.removeprefix("/v1"),
                    body,
                )
                self._send(status, headers, response_body)
                return
            if requested_model in CODER_MODELS:
                status, headers, response_body = self._upstream(
                    CODER_BASE_URL,
                    CODER_API_KEY,
                    self.command,
                    self.path.removeprefix("/v1"),
                    body,
                )
                if status == 200:
                    response_body = self._adapt_chat_completion_response(response_body)
                self._send(status, headers, response_body)
                return
            if requested_model in QWEN4_MODELS:
                if payload and payload.get("stream") is True:
                    self._stream_upstream(QWEN4_BASE_URL, QWEN4_API_KEY, self.path.removeprefix("/v1"), body)
                    return
                status, headers, response_body = self._upstream(
                    QWEN4_BASE_URL,
                    QWEN4_API_KEY,
                    self.command,
                    self.path.removeprefix("/v1"),
                    body,
                )
                self._send(status, headers, response_body)
                return
            routed_model = self._routed_chat_model(payload)
            if routed_model != requested_model:
                payload["model"] = routed_model
                body = json.dumps(payload).encode("utf-8")
                requested_model = routed_model
            guard_error = self._large_model_guard_error(payload, requested_model)
            if guard_error:
                self._send(
                    400,
                    {"content-type": "application/json"},
                    json.dumps({"error": guard_error}).encode("utf-8"),
                )
                return
            self._unload_other_primary_models(requested_model)
            if requested_model in PROBE_MODELS and self._primary_model_loaded(requested_model):
                if not self._probe_primary_model(requested_model):
                    self._unload_primary_model(requested_model)
                    self._send(
                        503,
                        {"content-type": "application/json"},
                        json.dumps(
                            {
                                "error": (
                                    f"model failed readiness probe and was unloaded: {requested_model}; "
                                    "retry the request to reload it"
                                )
                            }
                        ).encode("utf-8"),
                    )
                    return
        last_failure = None
        for base_url, api_key, allowed_models in (
            (PRIMARY_BASE_URL, PRIMARY_API_KEY, APPROVED_MODELS),
            (CODER_BASE_URL, CODER_API_KEY, CODER_MODELS),
            (FALLBACK_BASE_URL, FALLBACK_API_KEY, FALLBACK_MODELS),
        ):
            if requested_model and requested_model not in allowed_models:
                continue
            upstream_model = self._upstream_model_for(base_url, requested_model)
            if upstream_model and not self._model_available(base_url, api_key, upstream_model):
                continue
            upstream_body = self._body_with_model_alias(body, upstream_model) if upstream_model != requested_model else body
            status, headers, response_body = self._upstream(base_url, api_key, self.command, self.path.removeprefix("/v1"), upstream_body)
            self.log_message(
                "upstream model=%s status=%s content_type=%s",
                upstream_model,
                status,
                headers.get("content-type", ""),
            )
            if (
                status == 200
                and self.path.split("?", 1)[0] == "/v1/chat/completions"
                and not any(key.lower() == "content-type" for key in headers)
            ):
                headers["content-type"] = (
                    "text/event-stream"
                    if payload and payload.get("stream") is True
                    else "application/json"
                )
            if self.command == "POST" and self.path.split("?", 1)[0] == "/v1/chat/completions" and status == 200:
                response_body = self._adapt_chat_completion_response(response_body)
                guard_error = self._large_model_response_guard_error(response_body, requested_model)
                if guard_error:
                    if requested_model in APPROVED_MODELS:
                        self._unload_primary_model(requested_model)
                    self._send(
                        502,
                        {"content-type": "application/json"},
                        json.dumps({"error": guard_error}).encode("utf-8"),
                    )
                    return
            if status < 500:
                self._send(status, headers, response_body)
                return
            last_failure = (502 if status == 599 else status, headers, response_body)
        if last_failure is not None:
            self._send(*last_failure)
            return
        self._send(
            503,
            {"content-type": "application/json"},
            json.dumps({"error": f"no available upstream for model: {requested_model}"}).encode("utf-8"),
        )

    def _request_payload(self, body: bytes) -> dict | None:
        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return None
        return payload if isinstance(payload, dict) else None

    def _requested_model_from_payload(self, payload: dict | None) -> str | None:
        if payload is None:
            return None
        model = payload.get("model")
        return model if isinstance(model, str) else None

    def _upstream_model_for(self, base_url: str, requested_model: str | None) -> str | None:
        if base_url == PRIMARY_BASE_URL and requested_model:
            return PRIMARY_MODEL_ALIASES.get(requested_model, requested_model)
        return requested_model

    def _body_with_model_alias(self, body: bytes, upstream_model: str | None) -> bytes:
        if not upstream_model:
            return body
        payload = self._request_payload(body)
        if payload is None:
            return body
        payload = dict(payload)
        payload["model"] = upstream_model
        return json.dumps(payload).encode("utf-8")

    def _routed_chat_model(self, payload: dict | None) -> str | None:
        requested_model = self._requested_model_from_payload(payload)
        if payload is None:
            return requested_model
        if self._has_tools(payload) and requested_model not in PRIMARY_TOOL_MODELS:
            return TOOL_MODEL
        if self._has_vision_input(payload):
            return next(iter(VISION_MODELS), requested_model)
        return TEXT_MODEL if requested_model in VISION_MODELS else requested_model

    def _large_model_guard_error(self, payload: dict | None, requested_model: str | None) -> str | None:
        if payload is None or requested_model not in GARBAGE_GUARD_MODELS:
            return None
        if payload.get("stream") is True:
            return f"streaming is disabled for guarded large model: {requested_model}"
        max_tokens = payload.get("max_tokens")
        if isinstance(max_tokens, int) and max_tokens < GARBAGE_GUARD_MIN_TOKENS:
            return (
                f"max_tokens for guarded large model {requested_model} must be at least "
                f"{GARBAGE_GUARD_MIN_TOKENS}"
            )
        return None

    def _has_tools(self, payload: dict) -> bool:
        tools = payload.get("tools")
        if isinstance(tools, list) and tools:
            return True
        tool_choice = payload.get("tool_choice")
        return tool_choice not in (None, "none")

    def _has_vision_input(self, payload: dict) -> bool:
        return self._contains_any_key(payload.get("messages", []), {"image_url", "input_image", "file", "file_url", "mime_type"})

    def _contains_any_key(self, value, keys: set[str]) -> bool:
        if isinstance(value, dict):
            if any(key in value for key in keys):
                if value.get("mime_type") not in (None, "application/pdf"):
                    return True
                return True
            return any(self._contains_any_key(item, keys) for item in value.values())
        if isinstance(value, list):
            return any(self._contains_any_key(item, keys) for item in value)
        return False

    def _adapt_chat_completion_response(self, body: bytes) -> bytes:
        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return body
        if not isinstance(payload, dict):
            return body
        changed = False
        choices = payload.get("choices")
        if isinstance(choices, list):
            for choice in choices:
                if not isinstance(choice, dict):
                    continue
                message = choice.get("message")
                if not isinstance(message, dict):
                    continue
                if choice.get("finish_reason") == "length":
                    continue
                content = message.get("content")
                reasoning = message.get("reasoning")
                if (content is None or content == "") and isinstance(reasoning, str) and reasoning.strip():
                    message["content"] = reasoning.strip()
                    changed = True
        if changed:
            metadata = payload.setdefault("freyja_adapter", {})
            if isinstance(metadata, dict):
                metadata["reasoning_promoted_to_content"] = True
            return json.dumps(payload).encode("utf-8")
        return body

    def _large_model_response_guard_error(self, body: bytes, requested_model: str | None) -> str | None:
        if requested_model not in GARBAGE_GUARD_MODELS:
            return None
        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return f"guarded large model returned malformed JSON: {requested_model}"
        choices = payload.get("choices")
        if not isinstance(choices, list):
            return f"guarded large model returned malformed choices: {requested_model}"
        for choice in choices:
            if not isinstance(choice, dict):
                continue
            message = choice.get("message")
            content = message.get("content") if isinstance(message, dict) else None
            if choice.get("finish_reason") == "length" and not content:
                return f"guarded large model exhausted output budget before visible content: {requested_model}"
            if isinstance(content, str) and self._looks_like_garbage(content):
                return f"guarded large model returned repetitive or malformed content: {requested_model}"
        return None

    def _looks_like_garbage(self, content: str) -> bool:
        if not content:
            return False
        if content.count("\ufffd") >= 3:
            return True
        printable = sum(1 for char in content if char.isprintable() or char in "\n\r\t")
        if len(content) >= 100 and printable / len(content) < 0.98:
            return True
        lines = [line.strip() for line in content.splitlines() if line.strip()]
        if len(lines) >= 8 and len(set(lines)) <= 2:
            return True
        return any(char * 80 in content for char in set(content) if not char.isspace())

    def _model_available(self, base_url: str, api_key: str, model_id: str) -> bool:
        status, _, body = self._upstream(base_url, api_key, "GET", "/models", b"", timeout=MODEL_LIST_TIMEOUT_SECONDS)
        if status >= 400:
            return False
        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return False
        return any(isinstance(model, dict) and model.get("id") == model_id for model in payload.get("data", []))

    def _unload_other_primary_models(self, requested_model: str | None) -> None:
        if not requested_model or requested_model in PRIMARY_NO_UNLOAD_MODELS:
            return
        compatible_models = self._expanded_model_names(COMPATIBLE_RESIDENT_MODELS)
        requested_models = self._expanded_model_names({requested_model})
        try:
            payload = self._primary_loaded_models()
        except (OSError, json.JSONDecodeError):
            return
        for model in payload:
            model_name = model.get("name") or model.get("model")
            if not model_name:
                continue
            loaded_models = self._expanded_model_names({model_name})
            if requested_models <= compatible_models and loaded_models & compatible_models:
                continue
            if not (loaded_models & requested_models):
                self._unload_primary_model(model_name)

    def _expanded_model_names(self, model_names: set[str]) -> set[str]:
        expanded = set(model_names)
        for alias, target in PRIMARY_MODEL_ALIASES.items():
            if alias in expanded or target in expanded:
                expanded.add(alias)
                expanded.add(target)
        return expanded

    def _primary_loaded_models(self) -> list[dict]:
        status, _, body = self._ollama("GET", "/api/ps", b"")
        if status >= 400:
            return []
        payload = json.loads(body.decode("utf-8"))
        models = payload.get("models", [])
        return models if isinstance(models, list) else []

    def _primary_model_loaded(self, requested_model: str) -> bool:
        try:
            return any(
                requested_model in {model.get("name"), model.get("model")}
                for model in self._primary_loaded_models()
                if isinstance(model, dict)
            )
        except (OSError, json.JSONDecodeError):
            return False

    def _probe_primary_model(self, requested_model: str) -> bool:
        body = json.dumps(
            {
                "model": requested_model,
                "prompt": "Reply with exactly: ok",
                "stream": False,
                "options": {"num_predict": 4},
            }
        ).encode("utf-8")
        status, _, response_body = self._ollama("POST", "/api/generate", body, timeout=PROBE_TIMEOUT_SECONDS)
        if status >= 400:
            return False
        try:
            payload = json.loads(response_body.decode("utf-8"))
        except json.JSONDecodeError:
            return False
        return payload.get("done") is True

    def _unload_primary_model(self, model_name: str) -> None:
        self._ollama(
            "POST",
            "/api/generate",
            json.dumps({"model": model_name, "prompt": "", "stream": False, "keep_alive": 0}).encode("utf-8"),
        )

    def _ollama(self, method: str, path: str, body: bytes, timeout: float = 30) -> tuple[int, dict[str, str], bytes]:
        request = urllib.request.Request(
            f"{PRIMARY_OLLAMA_BASE_URL}{path}",
            data=body or None,
            method=method,
            headers={"content-type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return response.status, dict(response.headers), response.read()
        except urllib.error.HTTPError as exc:
            return exc.code, dict(exc.headers), exc.read()
        except OSError:
            return 599, {}, b""

    def _upstream(
        self, base_url: str, api_key: str, method: str, path: str, body: bytes, timeout: float = UPSTREAM_TIMEOUT_SECONDS
    ) -> tuple[int, dict[str, str], bytes]:
        headers = self._upstream_headers(api_key)
        request = urllib.request.Request(
            f"{base_url}{path}",
            data=body or None,
            method=method,
            headers=headers,
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return response.status, dict(response.headers), response.read()
        except urllib.error.HTTPError as exc:
            return exc.code, dict(exc.headers), exc.read()
        except TimeoutError:
            return (
                504,
                {"content-type": "application/json"},
                json.dumps({"error": f"model server timed out after {timeout:g} seconds"}).encode("utf-8"),
            )
        except OSError as exc:
            return (
                599,
                {"content-type": "application/json"},
                json.dumps({"error": f"upstream connection failed: {exc}"}).encode("utf-8"),
            )

    def _upstream_headers(self, api_key: str) -> dict[str, str]:
        headers = {
            "authorization": f"Bearer {self._api_key(api_key)}",
            "content-type": self.headers.get("content-type", "application/json"),
        }
        for header in (
            "x-open-webui-user-id",
            "x-open-webui-user-name",
            "x-open-webui-user-email",
            "x-open-webui-user-role",
            "x-openwebui-user-id",
            "x-openwebui-user-name",
            "x-openwebui-user-email",
            "x-openwebui-user-role",
        ):
            value = self.headers.get(header)
            if value:
                headers[header] = value
        return headers

    def _stream_upstream(self, base_url: str, api_key: str, path: str, body: bytes) -> None:
        request = urllib.request.Request(
            f"{base_url}{path}", data=body, method=self.command, headers=self._upstream_headers(api_key)
        )
        started = False
        began = time.monotonic()
        sent = 0
        try:
            with urllib.request.urlopen(request, timeout=QWEN4_STREAM_IDLE_TIMEOUT_SECONDS) as response:
                self.send_response(response.status)
                for key, value in response.headers.items():
                    if key.lower() not in {"content-length", "connection", "transfer-encoding"}:
                        self.send_header(key, value)
                self.send_header("Connection", "close")
                self.end_headers()
                self.close_connection = True
                started = True
                self.log_message("qwen4 stream headers after %.1fs", time.monotonic() - began)
                while chunk := response.read1(16384):
                    self.wfile.write(chunk)
                    self.wfile.flush()
                    sent += len(chunk)
                self.log_message("qwen4 stream finished in %.1fs bytes=%d", time.monotonic() - began, sent)
        except urllib.error.HTTPError as exc:
            if not started:
                self._send(exc.code, dict(exc.headers), exc.read())
        except (OSError, TimeoutError) as exc:
            self.log_message("qwen4 stream failed phase=%s elapsed=%.1fs bytes=%d error=%s",
                             "body" if started else "headers", time.monotonic() - began, sent, type(exc).__name__)
            if not started:
                self._send(504 if isinstance(exc, TimeoutError) else 502,
                           {"content-type": "application/json"},
                           json.dumps({"error": "Qwen 4 stream unavailable or idle too long"}).encode("utf-8"))
            self.close_connection = True

    def _api_key(self, fallback: str) -> str:
        if PRIMARY_API_KEY_FILE and fallback == PRIMARY_API_KEY:
            try:
                secret = open(PRIMARY_API_KEY_FILE, encoding="utf-8").read().strip()
            except OSError:
                secret = ""
            if secret:
                return secret
        return fallback

    def _send(self, status: int, headers: dict[str, str], body: bytes) -> None:
        self.send_response(status)
        self.send_header("content-length", str(len(body)))
        for key, value in headers.items():
            if key.lower() not in {"content-length", "connection", "transfer-encoding"}:
                self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8080), Handler).serve_forever()
