from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import yaml


REPO_ROOT = Path(__file__).resolve().parents[1]
OPEN_WEBUI_COMPOSE = REPO_ROOT / "deploy" / "compose" / "open-webui" / "compose.yaml"
OPEN_WEBUI_ENV_EXAMPLE = REPO_ROOT / "deploy" / "compose" / "open-webui" / ".env.example"


def load_proxy_module():
    path = REPO_ROOT / "deploy/compose/open-webui/model-proxy.py"
    spec = importlib.util.spec_from_file_location("open_webui_model_proxy", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_open_webui_defaults_stay_on_model_proxy_until_freyja5_cutover() -> None:
    compose = yaml.safe_load(OPEN_WEBUI_COMPOSE.read_text(encoding="utf-8"))
    environment = compose["services"]["open-webui"]["environment"]
    proxy_environment = compose["services"]["model-proxy"]["environment"]
    env_example = OPEN_WEBUI_ENV_EXAMPLE.read_text(encoding="utf-8")

    assert environment["OPENAI_API_BASE_URL"] == "${OPENAI_API_BASE_URL:-http://model-proxy:8080/v1}"
    assert environment["DEFAULT_MODELS"] == "${DEFAULT_MODELS:-qwen4:35b-a3b-q4_K_M}"
    assert "OPENAI_API_BASE_URL=http://model-proxy:8080/v1" in env_example
    assert "DEFAULT_MODELS=qwen4:35b-a3b-q4_K_M" in env_example
    assert proxy_environment["PRIMARY_BASE_URL"] == "${OPENAI_PRIMARY_BASE_URL:-http://100.94.80.21:3939/v1}"
    assert proxy_environment["PRIMARY_API_KEY_FILE"] == "${OPENAI_PRIMARY_API_KEY_FILE_CONTAINER:-/run/secrets/nexus-token}"
    assert proxy_environment["CODER_BASE_URL"] == "${OPENAI_CODER_BASE_URL:-http://100.94.80.21:11436/v1}"
    assert proxy_environment["CODER_OLLAMA_BASE_URL"] == "${OPENAI_CODER_OLLAMA_BASE_URL:-http://100.94.80.21:11436}"
    assert proxy_environment["CODER_MODELS"] == "${OPEN_WEBUI_CODER_MODELS:-qwen3-coder-next:q4_K_M}"
    assert "OPENAI_PRIMARY_BASE_URL=http://100.94.80.21:3939/v1" in env_example
    assert "OPENAI_PRIMARY_API_KEY_FILE=/Users/freyja/.local/state/freyja/gateway-remote/msty-nexus-token" in env_example
    assert "OPENAI_CODER_BASE_URL=http://100.94.80.21:11436/v1" in env_example
    assert "OPEN_WEBUI_CODER_MODELS=qwen3-coder-next:q4_K_M" in env_example
    assert "OPEN_WEBUI_PRIMARY_MODEL_ALIASES=qwen3.8:27b=external-ollama/qwen3.8:27b" in env_example
    assert "OPEN_WEBUI_FREYJA5_BASE_URL=http://100.94.80.21:8512/v1" in env_example
    assert "OPEN_WEBUI_FREYJA5_AGENT_MODELS=agent/freyja,agent/cloyd-gibbler,agent/freyja-coder,agent/benedict,agent/benedict-paralegal,agent/agent-47,agent/jennacide" in env_example
    assert "OPEN_WEBUI_FREYJA_CORE_BASE_URL=http://100.115.228.56:8510/v1" in env_example
    assert "OPEN_WEBUI_FREYJA_CORE_MODELS=freyja-core" in env_example
    assert proxy_environment["FREYJA5_BASE_URL"] == "${OPEN_WEBUI_FREYJA5_BASE_URL:-http://100.94.80.21:8512/v1}"
    assert proxy_environment["FREYJA_CORE_BASE_URL"] == "${OPEN_WEBUI_FREYJA_CORE_BASE_URL:-http://100.115.228.56:8510/v1}"
    assert "DEFAULT_MODELS=freyja-5" not in env_example
    assert "qwen2.5:72b" not in proxy_environment["APPROVED_MODELS"]
    assert "qwen3.5:122b-a10b" not in proxy_environment["APPROVED_MODELS"]
    approved_line = next(line for line in env_example.splitlines() if line.startswith("OPEN_WEBUI_APPROVED_MODELS="))
    assert "qwen2.5:72b" not in approved_line
    assert "qwen3.5:122b-a10b" not in approved_line


def test_proxy_aliases_openwebui_model_ids_to_nexus_model_ids() -> None:
    proxy = load_proxy_module()
    handler = proxy.Handler.__new__(proxy.Handler)
    handler.client_address = ("127.0.0.1", 12345)
    handler.headers = {"content-type": "application/json"}
    sent = {}

    responses = iter(
        (
            (
                200,
                {"content-type": "application/json"},
                json.dumps({"data": [{"id": "external-ollama/qwen3.8:27b", "object": "model"}]}).encode("utf-8"),
            ),
            (
                200,
                {"content-type": "application/json"},
                json.dumps({"choices": [{"message": {"content": "ok"}}]}).encode("utf-8"),
            ),
        )
    )
    calls = []

    def fake_upstream(base_url, api_key, method, path, body, **kwargs):
        calls.append((base_url, api_key, method, path, json.loads(body.decode("utf-8")) if body else None))
        return next(responses)

    body = json.dumps({"model": "qwen3.8:27b", "messages": [{"role": "user", "content": "hi"}]}).encode("utf-8")
    handler.command = "POST"
    handler.path = "/v1/chat/completions"
    handler.rfile = type("Reader", (), {"read": lambda _self, _length: body})()
    handler.headers = {"content-length": str(len(body)), "content-type": "application/json"}
    handler._upstream = fake_upstream
    handler._send = lambda status, headers, body: sent.update({"status": status, "body": json.loads(body.decode("utf-8"))})
    handler._unload_other_primary_models = lambda _model: None

    handler._proxy()

    assert sent["status"] == 200
    assert calls[0][3] == "/models"
    assert calls[1][4]["model"] == "external-ollama/qwen3.8:27b"


def test_open_webui_compose_runs_open_terminal_internally() -> None:
    compose = yaml.safe_load(OPEN_WEBUI_COMPOSE.read_text(encoding="utf-8"))
    services = compose["services"]
    open_webui = services["open-webui"]
    terminals = services["terminals"]
    env_example = OPEN_WEBUI_ENV_EXAMPLE.read_text(encoding="utf-8")

    assert set(open_webui["depends_on"]) == {"model-proxy", "terminals"}
    assert terminals["image"] == "ghcr.io/open-webui/terminals:latest"
    assert terminals["environment"]["TERMINALS_API_KEY"] == "${TERMINALS_API_KEY:-not-configured}"
    assert "/var/run/docker.sock:/var/run/docker.sock" in terminals["volumes"]
    assert "ports" not in terminals
    assert "terminals-data" in compose["volumes"]
    assert "TERMINALS_API_KEY=replace-with-random-secret" in env_example


def test_proxy_model_listing_skips_invalid_upstream_json() -> None:
    proxy = load_proxy_module()
    handler = proxy.Handler.__new__(proxy.Handler)
    handler.client_address = ("127.0.0.1", 12345)
    sent = {}

    responses = iter(
        (
            (599, {}, b"{}"),
            (200, {"content-type": "application/json"}, b"not-json"),
            (599, {"content-type": "application/json"}, b"{}"),
            (
                200,
                {"content-type": "application/json"},
                json.dumps({"data": [{"id": "qwen2.5:7b"}]}).encode("utf-8"),
            ),
            (599, {"content-type": "application/json"}, b"{}"),
            (599, {"content-type": "application/json"}, b"{}"),
        )
    )
    handler._upstream = lambda *args, **kwargs: next(responses)
    handler._send = lambda status, headers, body: sent.update(
        {"status": status, "headers": headers, "body": json.loads(body.decode("utf-8"))}
    )

    handler._proxy_models()

    assert sent["status"] == 200
    assert sent["body"]["data"] == [{"id": "qwen2.5:7b"}]


def test_proxy_model_listing_uses_bounded_upstream_timeout() -> None:
    proxy = load_proxy_module()
    handler = proxy.Handler.__new__(proxy.Handler)
    handler.client_address = ("127.0.0.1", 12345)
    calls = []
    sent = {}

    def fake_upstream(*args, **kwargs):
        calls.append((*args, kwargs))
        return 599, {}, b""

    handler._upstream = fake_upstream
    handler._send = lambda status, headers, body: sent.update({"status": status})

    handler._proxy_models()

    assert sent["status"] == 503
    assert len(calls) == 6
    assert all(call[-1]["timeout"] == proxy.MODEL_LIST_TIMEOUT_SECONDS for call in calls)


def test_proxy_model_listing_includes_reachable_freyja5_agent_models() -> None:
    proxy = load_proxy_module()
    handler = proxy.Handler.__new__(proxy.Handler)
    handler.client_address = ("127.0.0.1", 12345)
    sent = {}

    responses = iter(
        (
            (200, {}, json.dumps({"data": [{"id": proxy.QWEN4_MODEL}]}).encode()),
            (200, {"content-type": "application/json"}, json.dumps({"data": [{"id": "qwen3.8:27b"}]}).encode("utf-8")),
            (200, {"content-type": "application/json"}, json.dumps({"data": [{"id": "qwen3-coder-next:q4_K_M"}]}).encode("utf-8")),
            (200, {"content-type": "application/json"}, json.dumps({"data": [{"id": "qwen2.5:7b"}]}).encode("utf-8")),
            (
                200,
                {"content-type": "application/json"},
                json.dumps(
                    {
                        "data": [
                            {"id": "agent/freyja", "owned_by": "freyja-os"},
                            {"id": "agent/not-approved", "owned_by": "freyja-os"},
                        ]
                    }
                ).encode("utf-8"),
            ),
            (
                200,
                {"content-type": "application/json"},
                json.dumps({"data": [{"id": "freyja-core", "owned_by": "freyja-os"}]}).encode("utf-8"),
            ),
        )
    )
    handler._upstream = lambda *args, **kwargs: next(responses)
    handler._send = lambda status, headers, body: sent.update(
        {"status": status, "headers": headers, "body": json.loads(body.decode("utf-8"))}
    )

    handler._proxy_models()

    model_ids = {model["id"] for model in sent["body"]["data"]}
    assert sent["status"] == 200
    assert proxy.QWEN4_MODEL in model_ids
    assert "qwen3.8:27b" in model_ids
    assert "qwen3-coder-next:q4_K_M" in model_ids
    assert "qwen2.5:7b" in model_ids
    assert "agent/freyja" in model_ids
    assert "freyja-core" in model_ids
    assert "agent/not-approved" not in model_ids


def test_proxy_forwards_freyja5_agent_chat_without_unloading_vulcan() -> None:
    proxy = load_proxy_module()
    handler = proxy.Handler.__new__(proxy.Handler)
    handler.client_address = ("127.0.0.1", 12345)
    handler.command = "POST"
    handler.path = "/v1/chat/completions"
    body = json.dumps({"model": "agent/freyja", "messages": [{"role": "user", "content": "hello"}]}).encode("utf-8")
    handler.headers = {"content-type": "application/json", "content-length": str(len(body))}
    handler.rfile = type("Reader", (), {"read": lambda self, length: body})()
    sent = {}
    upstream_calls = []

    def fake_upstream(base_url, api_key, method, path, request_body, timeout=120):
        upstream_calls.append((base_url, api_key, method, path, json.loads(request_body.decode("utf-8"))))
        return 200, {"content-type": "application/json"}, json.dumps({"choices": [{"message": {"content": "ok"}}]}).encode("utf-8")

    handler._upstream = fake_upstream
    handler._unload_other_primary_models = lambda requested_model: (_ for _ in ()).throw(AssertionError("should not unload"))
    handler._send = lambda status, headers, response_body: sent.update(
        {"status": status, "headers": headers, "body": json.loads(response_body.decode("utf-8"))}
    )

    handler._proxy()

    assert sent["status"] == 200
    assert upstream_calls == [(proxy.FREYJA5_BASE_URL, proxy.FREYJA5_API_KEY, "POST", "/chat/completions", {"model": "agent/freyja", "messages": [{"role": "user", "content": "hello"}]})]


def test_proxy_routes_tool_enabled_household_agent_chat_to_tool_model() -> None:
    proxy = load_proxy_module()
    handler = proxy.Handler.__new__(proxy.Handler)
    handler.client_address = ("127.0.0.1", 12345)
    handler.command = "POST"
    handler.path = "/v1/chat/completions"
    payload = {
        "model": "agent/cloyd-gibbler",
        "messages": [{"role": "user", "content": "Search memory."}],
        "tools": [{"type": "function", "function": {"name": "search"}}],
    }
    body = json.dumps(payload).encode("utf-8")
    handler.headers = {"content-type": "application/json", "content-length": str(len(body))}
    handler.rfile = type("Reader", (), {"read": lambda self, length: body})()
    sent = {}
    upstream_calls = []

    def fake_upstream(base_url, api_key, method, path, request_body, timeout=120):
        upstream_calls.append((base_url, api_key, method, path, json.loads(request_body.decode("utf-8"))))
        return 200, {"content-type": "application/json"}, json.dumps({"choices": [{"message": {"content": "ok"}}]}).encode("utf-8")

    handler._upstream = fake_upstream
    handler._model_available = lambda base_url, api_key, model: model == proxy.PRIMARY_MODEL_ALIASES[proxy.TOOL_MODEL]
    handler._unload_other_primary_models = lambda requested_model: None
    handler._send = lambda status, headers, response_body: sent.update(
        {"status": status, "headers": headers, "body": json.loads(response_body.decode("utf-8"))}
    )

    handler._proxy()

    assert sent["status"] == 200
    assert upstream_calls == [
        (
            proxy.PRIMARY_BASE_URL,
            proxy.PRIMARY_API_KEY,
            "POST",
            "/chat/completions",
            {**payload, "model": proxy.PRIMARY_MODEL_ALIASES[proxy.TOOL_MODEL]},
        )
    ]


def test_proxy_routes_coder_model_to_dedicated_runtime_without_primary_unload() -> None:
    proxy = load_proxy_module()
    handler = proxy.Handler.__new__(proxy.Handler)
    handler.client_address = ("127.0.0.1", 12345)
    handler.command = "POST"
    handler.path = "/v1/chat/completions"
    payload = {"model": "qwen3-coder-next:q4_K_M", "messages": [{"role": "user", "content": "code"}]}
    body = json.dumps(payload).encode("utf-8")
    handler.headers = {"content-type": "application/json", "content-length": str(len(body))}
    handler.rfile = type("Reader", (), {"read": lambda self, length: body})()
    sent = {}
    upstream_calls = []

    def fake_upstream(base_url, api_key, method, path, request_body, timeout=120):
        upstream_calls.append((base_url, api_key, method, path, json.loads(request_body.decode("utf-8"))))
        return 200, {"content-type": "application/json"}, json.dumps({"choices": [{"message": {"content": "ok"}}]}).encode("utf-8")

    handler._upstream = fake_upstream
    handler._unload_other_primary_models = lambda requested_model: (_ for _ in ()).throw(AssertionError("coder must not unload primary qwen"))
    handler._send = lambda status, headers, response_body: sent.update(
        {"status": status, "headers": headers, "body": json.loads(response_body.decode("utf-8"))}
    )

    handler._proxy()

    assert sent["status"] == 200
    assert upstream_calls == [
        (
            proxy.CODER_BASE_URL,
            proxy.CODER_API_KEY,
            "POST",
            "/chat/completions",
            payload,
        )
    ]


def test_proxy_forwards_freyja_core_chat_without_unloading_vulcan() -> None:
    proxy = load_proxy_module()
    handler = proxy.Handler.__new__(proxy.Handler)
    handler.client_address = ("127.0.0.1", 12345)
    handler.command = "POST"
    handler.path = "/v1/chat/completions"
    body = json.dumps({"model": "freyja-core", "messages": [{"role": "user", "content": "How is Vulcan doing?"}]}).encode("utf-8")
    handler.headers = {"content-type": "application/json", "content-length": str(len(body))}
    handler.rfile = type("Reader", (), {"read": lambda self, length: body})()
    sent = {}
    upstream_calls = []

    def fake_upstream(base_url, api_key, method, path, request_body, timeout=120):
        upstream_calls.append((base_url, api_key, method, path, json.loads(request_body.decode("utf-8"))))
        return 200, {"content-type": "application/json"}, json.dumps({"choices": [{"message": {"content": "ok"}}]}).encode("utf-8")

    handler._upstream = fake_upstream
    handler._unload_other_primary_models = lambda requested_model: (_ for _ in ()).throw(AssertionError("should not unload"))
    handler._send = lambda status, headers, response_body: sent.update(
        {"status": status, "headers": headers, "body": json.loads(response_body.decode("utf-8"))}
    )

    handler._proxy()

    assert sent["status"] == 200
    assert upstream_calls == [
        (
            proxy.FREYJA_CORE_BASE_URL,
            proxy.FREYJA_CORE_API_KEY,
            "POST",
            "/chat/completions",
            {"model": "freyja-core", "messages": [{"role": "user", "content": "How is Vulcan doing?"}]},
        )
    ]


def test_probe_failure_unloads_loaded_primary_model() -> None:
    proxy = load_proxy_module()
    calls: list[tuple[str, str, dict, float]] = []

    def fake_ollama(method: str, path: str, body: bytes, timeout: float = 30):
        payload = json.loads(body.decode("utf-8")) if body else {}
        calls.append((method, path, payload, timeout))
        if path == "/api/ps":
            return 200, {}, json.dumps({"models": [{"name": "gpt-oss:120b"}]}).encode("utf-8")
        if path == "/api/generate" and payload.get("keep_alive") == 0:
            return 200, {}, json.dumps({"done": True, "done_reason": "unload"}).encode("utf-8")
        return 599, {}, b""

    handler = proxy.Handler.__new__(proxy.Handler)
    handler.client_address = ("127.0.0.1", 12345)
    handler._ollama = fake_ollama

    assert handler._primary_model_loaded("gpt-oss:120b") is True
    assert handler._probe_primary_model("gpt-oss:120b") is False
    handler._unload_primary_model("gpt-oss:120b")

    assert ("POST", "/api/generate", {"model": "gpt-oss:120b", "prompt": "", "stream": False, "keep_alive": 0}, 30) in calls


def test_unload_preserves_compatible_chat_and_coder_residents() -> None:
    proxy = load_proxy_module()
    calls = []

    def fake_ollama(method: str, path: str, body: bytes, timeout: float = 30):
        calls.append((method, path, json.loads(body.decode("utf-8")) if body else {}, timeout))
        if path == "/api/ps":
            return 200, {}, json.dumps(
                {
                    "models": [
                        {"name": "qwen3.8:27b"},
                        {"name": "qwen3-coder-next:q4_K_M"},
                    ]
                }
            ).encode("utf-8")
        return 200, {}, json.dumps({"done": True}).encode("utf-8")

    handler = proxy.Handler.__new__(proxy.Handler)
    handler.client_address = ("127.0.0.1", 12345)
    handler._ollama = fake_ollama

    handler._unload_other_primary_models("qwen3.8:27b")

    assert all(call[2].get("keep_alive") != 0 for call in calls)


def test_unload_still_removes_noncompatible_primary_residents() -> None:
    proxy = load_proxy_module()
    calls = []

    def fake_ollama(method: str, path: str, body: bytes, timeout: float = 30):
        payload = json.loads(body.decode("utf-8")) if body else {}
        calls.append((method, path, payload, timeout))
        if path == "/api/ps":
            return 200, {}, json.dumps(
                {
                    "models": [
                        {"name": "qwen3.8:27b"},
                        {"name": "qwen2.5vl:72b"},
                        {"name": "gpt-oss:20b"},
                    ]
                }
            ).encode("utf-8")
        return 200, {}, json.dumps({"done": True}).encode("utf-8")

    handler = proxy.Handler.__new__(proxy.Handler)
    handler.client_address = ("127.0.0.1", 12345)
    handler._ollama = fake_ollama

    handler._unload_other_primary_models("qwen2.5vl:72b")

    unloaded = {call[2]["model"] for call in calls if call[2].get("keep_alive") == 0}
    assert unloaded == {"qwen3.8:27b", "gpt-oss:20b"}


def test_probe_success_accepts_completed_generation() -> None:
    proxy = load_proxy_module()

    def fake_ollama(method: str, path: str, body: bytes, timeout: float = 30):
        assert method == "POST"
        assert path == "/api/generate"
        assert timeout == proxy.PROBE_TIMEOUT_SECONDS
        return 200, {}, json.dumps({"done": True, "response": "ok"}).encode("utf-8")

    handler = proxy.Handler.__new__(proxy.Handler)
    handler.client_address = ("127.0.0.1", 12345)
    handler._ollama = fake_ollama

    assert handler._probe_primary_model("gpt-oss:120b") is True


def test_guarded_large_models_reject_streaming_requests() -> None:
    proxy = load_proxy_module()
    handler = proxy.Handler.__new__(proxy.Handler)
    handler.client_address = ("127.0.0.1", 12345)
    payload = {
        "model": "gpt-oss:120b",
        "messages": [{"role": "user", "content": "Write a short answer."}],
        "stream": True,
    }

    assert handler._large_model_guard_error(payload, "gpt-oss:120b") == (
        "streaming is disabled for guarded large model: gpt-oss:120b"
    )


def test_guarded_large_models_reject_tiny_output_budgets() -> None:
    proxy = load_proxy_module()
    handler = proxy.Handler.__new__(proxy.Handler)
    handler.client_address = ("127.0.0.1", 12345)
    payload = {
        "model": "gpt-oss:120b",
        "messages": [{"role": "user", "content": "Write a short answer."}],
        "stream": False,
        "max_tokens": 32,
    }

    assert handler._large_model_guard_error(payload, "gpt-oss:120b") == (
        "max_tokens for guarded large model gpt-oss:120b must be at least 512"
    )


def test_guarded_large_models_allow_plain_non_streaming_requests_without_tiny_budget() -> None:
    proxy = load_proxy_module()
    handler = proxy.Handler.__new__(proxy.Handler)
    handler.client_address = ("127.0.0.1", 12345)
    payload = {
        "model": "gpt-oss:120b",
        "messages": [{"role": "user", "content": "Write a short answer."}],
        "stream": False,
        "max_tokens": 512,
    }

    assert handler._large_model_guard_error(payload, "gpt-oss:120b") is None


def test_routes_tool_payload_away_from_vision_model() -> None:
    proxy = load_proxy_module()
    handler = proxy.Handler.__new__(proxy.Handler)
    handler.client_address = ("127.0.0.1", 12345)
    payload = {
        "model": "qwen2.5vl:72b",
        "messages": [{"role": "user", "content": "What time is it?"}],
        "tools": [{"type": "function", "function": {"name": "current_time"}}],
    }

    assert handler._routed_chat_model(payload) == "qwen3.8:27b"


def test_routes_plain_text_payload_to_hot_text_model() -> None:
    proxy = load_proxy_module()
    handler = proxy.Handler.__new__(proxy.Handler)
    handler.client_address = ("127.0.0.1", 12345)
    payload = {
        "model": "qwen2.5vl:72b",
        "messages": [{"role": "user", "content": "Write a short greeting."}],
    }

    assert handler._routed_chat_model(payload) == "qwen3.8:27b"


def test_routes_image_payload_to_vision_model() -> None:
    proxy = load_proxy_module()
    handler = proxy.Handler.__new__(proxy.Handler)
    handler.client_address = ("127.0.0.1", 12345)
    payload = {
        "model": "qwen3.8:27b",
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "Describe this image."},
                    {"type": "image_url", "image_url": {"url": "data:image/png;base64,abc"}},
                ],
            }
        ],
    }

    assert handler._routed_chat_model(payload) == "qwen2.5vl:72b"


def test_routes_pdf_payload_to_vision_model() -> None:
    proxy = load_proxy_module()
    handler = proxy.Handler.__new__(proxy.Handler)
    handler.client_address = ("127.0.0.1", 12345)
    payload = {
        "model": "qwen3.8:27b",
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "Summarize this PDF."},
                    {"type": "file", "mime_type": "application/pdf", "file": {"file_id": "file-1"}},
                ],
            }
        ],
    }

    assert handler._routed_chat_model(payload) == "qwen2.5vl:72b"


def test_promotes_reasoning_to_content_when_upstream_content_is_empty() -> None:
    proxy = load_proxy_module()
    handler = proxy.Handler.__new__(proxy.Handler)
    handler.client_address = ("127.0.0.1", 12345)
    body = json.dumps(
        {
            "choices": [
                {
                    "message": {
                        "role": "assistant",
                        "content": "",
                        "reasoning": "Visible answer ended up in the reasoning field.",
                    }
                }
            ]
        }
    ).encode("utf-8")

    adapted = json.loads(handler._adapt_chat_completion_response(body).decode("utf-8"))

    assert adapted["choices"][0]["message"]["content"] == "Visible answer ended up in the reasoning field."
    assert adapted["choices"][0]["message"]["reasoning"] == "Visible answer ended up in the reasoning field."
    assert adapted["freyja_adapter"]["reasoning_promoted_to_content"] is True


def test_does_not_promote_truncated_reasoning_to_content() -> None:
    proxy = load_proxy_module()
    handler = proxy.Handler.__new__(proxy.Handler)
    handler.client_address = ("127.0.0.1", 12345)
    body = json.dumps(
        {
            "choices": [
                {
                    "finish_reason": "length",
                    "message": {
                        "role": "assistant",
                        "content": "",
                        "reasoning": "Truncated reasoning should not become the answer.",
                    },
                }
            ]
        }
    ).encode("utf-8")

    adapted = json.loads(handler._adapt_chat_completion_response(body).decode("utf-8"))

    assert adapted["choices"][0]["message"]["content"] == ""
    assert "freyja_adapter" not in adapted


def test_keeps_existing_content_when_reasoning_is_also_present() -> None:
    proxy = load_proxy_module()
    handler = proxy.Handler.__new__(proxy.Handler)
    handler.client_address = ("127.0.0.1", 12345)
    body = json.dumps(
        {
            "choices": [
                {
                    "message": {
                        "role": "assistant",
                        "content": "Final answer.",
                        "reasoning": "Internal reasoning.",
                    }
                }
            ]
        }
    ).encode("utf-8")

    adapted = json.loads(handler._adapt_chat_completion_response(body).decode("utf-8"))

    assert adapted["choices"][0]["message"]["content"] == "Final answer."
    assert "freyja_adapter" not in adapted


def test_guarded_large_models_block_truncated_empty_visible_content() -> None:
    proxy = load_proxy_module()
    handler = proxy.Handler.__new__(proxy.Handler)
    handler.client_address = ("127.0.0.1", 12345)
    body = json.dumps(
        {
            "choices": [
                {
                    "finish_reason": "length",
                    "message": {
                        "role": "assistant",
                        "content": "",
                        "reasoning": "Spent the whole budget in hidden reasoning.",
                    },
                }
            ]
        }
    ).encode("utf-8")

    assert handler._large_model_response_guard_error(body, "gpt-oss:120b") == (
        "guarded large model exhausted output budget before visible content: gpt-oss:120b"
    )


def test_guarded_large_models_block_repetitive_visible_content() -> None:
    proxy = load_proxy_module()
    handler = proxy.Handler.__new__(proxy.Handler)
    handler.client_address = ("127.0.0.1", 12345)
    body = json.dumps(
        {
            "choices": [
                {
                    "finish_reason": "stop",
                    "message": {
                        "role": "assistant",
                        "content": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
                    },
                }
            ]
        }
    ).encode("utf-8")

    assert handler._large_model_response_guard_error(body, "gpt-oss:120b") == (
        "guarded large model returned repetitive or malformed content: gpt-oss:120b"
    )


def test_guarded_large_models_allow_clean_visible_content() -> None:
    proxy = load_proxy_module()
    handler = proxy.Handler.__new__(proxy.Handler)
    handler.client_address = ("127.0.0.1", 12345)
    body = json.dumps(
        {
            "choices": [
                {
                    "finish_reason": "stop",
                    "message": {"role": "assistant", "content": "The diagnostic path is clean."},
                }
            ]
        }
    ).encode("utf-8")

    assert handler._large_model_response_guard_error(body, "gpt-oss:120b") is None


def test_keeps_qwen35_out_of_default_approved_catalog() -> None:
    proxy = load_proxy_module()

    assert "qwen3.5:122b-a10b" not in proxy.APPROVED_MODELS


def test_tool_requests_routed_to_qwen4_leave_primary_residents_alone(monkeypatch) -> None:
    monkeypatch.setenv("TOOL_MODEL", "qwen4:35b-a3b-q4_K_M")
    proxy = load_proxy_module()
    handler = proxy.Handler.__new__(proxy.Handler)
    handler.client_address = ("127.0.0.1", 12345)
    handler.command = "POST"
    handler.path = "/v1/chat/completions"
    payload = {
        "model": "agent/cloyd-gibbler",
        "messages": [{"role": "user", "content": "Check the job."}],
        "tools": [{"type": "function", "function": {"name": "cloyd_smith_status"}}],
    }
    body = json.dumps(payload).encode()
    handler.headers = {"content-length": str(len(body))}
    handler.rfile = type("Reader", (), {"read": lambda self, length: body})()
    calls = []
    sent = {}

    def upstream(base_url, api_key, method, path, body, **kwargs):
        calls.append((base_url, path, json.loads(body) if body else None))
        if path == "/models":
            return 200, {}, json.dumps({"data": [{"id": proxy.QWEN4_MODEL}]}).encode()
        return 200, {}, b'{"choices": [{"message": {"content": "ok"}}]}'

    handler._upstream = upstream
    handler._ollama = lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("must not touch primary residents"))
    handler._send = lambda status, headers, body: sent.update(status=status, headers=headers)
    handler._proxy()

    assert sent["status"] == 200
    assert sent["headers"]["content-type"] == "application/json"
    assert all(call[0] == proxy.QWEN4_BASE_URL for call in calls)
    assert calls[-1][2] == {**payload, "model": proxy.QWEN4_MODEL}


def test_smith_orchestrator_keeps_tools_and_primary_residents(monkeypatch) -> None:
    monkeypatch.setenv("APPROVED_MODELS", "smith-orchestrator")
    proxy = load_proxy_module()
    handler = proxy.Handler.__new__(proxy.Handler)
    payload = {"model": "smith-orchestrator", "tools": [{"type": "function"}]}
    assert handler._routed_chat_model(payload) == "smith-orchestrator"
    assert handler._upstream_model_for(proxy.PRIMARY_BASE_URL, "smith-orchestrator") == "cliproxy/gpt-6.2-sol"
    handler._ollama = lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("must not touch primary residents"))
    handler._unload_other_primary_models("smith-orchestrator")
