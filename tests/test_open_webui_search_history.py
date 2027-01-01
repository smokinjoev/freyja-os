import copy
import importlib.util
import io
import json
from pathlib import Path


def module():
    path = Path(__file__).resolve().parents[1] / "deploy/compose/open-webui/model-proxy.py"
    spec = importlib.util.spec_from_file_location("proxy_history", path)
    proxy = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(proxy)
    return proxy


def test_saved_search_history_is_bounded_without_removing_tools_or_mutating_history():
    proxy = module()
    results = [{"title": "Blog", "link": "https://example.com", "snippet": "x" * 88937},
               {"title": "Docs", "link": "https://example.com/docs", "snippet": "short"}]
    content = json.dumps(results)
    for value in [content, [{"type": "text", "text": content}],
                  json.dumps([{"type": "input_text", "text": content}])]:
        payload = {"model": "qwen3.8:27b", "tools": [{"type": "function", "function": {"name": "fetch_url"}}],
                   "messages": [{"role": "user", "content": content},
                                {"role": "assistant", "tool_calls": [
                                    {"id": "search1", "function": {"name": "search_web"}},
                                    {"id": "fetch1", "function": {"name": "fetch_url"}}]},
                                {"role": "tool", "tool_call_id": "search1", "content": value},
                                {"role": "tool", "tool_call_id": "fetch1", "content": content}]}
        original = copy.deepcopy(payload)
        bounded = proxy.bounded_search_history(payload)
        assert payload == original
        assert bounded["tools"] == original["tools"]
        assert len(bounded["messages"]) == len(payload["messages"])
        assert bounded["messages"][:2] == payload["messages"][:2]
        assert bounded["messages"][3] == payload["messages"][3]
        result = bounded["messages"][2]["content"]
        if isinstance(result, str):
            result = json.loads(result)
        if "text" in result[0]:
            result = json.loads(result[0]["text"])
        assert result[0]["title"] == results[0]["title"]
        assert result[0]["link"] == results[0]["link"]
        assert len(result[0]["snippet"]) < 3100
        assert result[1] == results[1]
        assert proxy.bounded_search_history(bounded) == bounded


def test_invalid_or_non_search_content_is_unchanged():
    proxy = module()
    for content in ["not JSON", "null", "42", "{}", None]:
        payload = {"messages": [{"role": "tool", "name": "search_web", "content": content}]}
        assert proxy.bounded_search_history(payload) is payload


def test_timeout_has_specific_error_and_longer_budget(monkeypatch):
    proxy = module()
    handler = proxy.Handler.__new__(proxy.Handler)
    handler.headers = {}
    timeouts = []
    def timeout(*args, **kwargs):
        timeouts.append(kwargs["timeout"])
        raise TimeoutError()
    monkeypatch.setattr(proxy.urllib.request, "urlopen", timeout)
    status, _, body = handler._upstream("http://localhost/v1", "not-needed", "POST", "/chat/completions", b"{}")
    assert status == 504
    assert timeouts == [300]
    assert "timed out after 300 seconds" in json.loads(body)["error"]


def test_proxy_preserves_real_backend_error():
    proxy = module()
    handler = proxy.Handler.__new__(proxy.Handler)
    body = json.dumps({"model": "qwen3.8:27b", "messages": [{"role": "user", "content": "hello"}]}).encode()
    handler.client_address = ("127.0.0.1", 12345)
    handler.command = "POST"
    handler.path = "/v1/chat/completions"
    handler.headers = {"content-length": str(len(body))}
    handler.rfile = io.BytesIO(body)
    handler._model_available = lambda *args: True
    handler._unload_other_primary_models = lambda *args: None
    handler._upstream = lambda *args, **kwargs: (504, {"content-type": "application/json"}, b'{"error":"model server timed out"}')
    sent = []
    handler._send = lambda *args: sent.append(args)
    handler._proxy()
    assert sent[0][0] == 504
    assert json.loads(sent[0][2])["error"] == "model server timed out"
