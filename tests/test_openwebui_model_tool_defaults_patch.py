from __future__ import annotations

import importlib.util
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "ops" / "openwebui" / "patch_model_tool_defaults.py"


def _module():
    spec = importlib.util.spec_from_file_location("patch_model_tool_defaults", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_patch_adds_model_tool_defaults(tmp_path: Path) -> None:
    module = _module()
    middleware = tmp_path / "middleware.py"
    middleware.write_text(
        "    tool_ids = form_data.pop('tool_ids', None)\n"
        "    terminal_id = form_data.pop('terminal_id', None)\n",
        encoding="utf-8",
    )

    assert module.patch(middleware) is True
    text = middleware.read_text(encoding="utf-8")
    assert "((model.get('info') or {}).get('meta') or {})" in text
    assert "or (model.get('meta') or {})" in text
    assert "model_meta.get('tool_ids') or model_meta.get('toolIds')" in text
    assert module.patch(middleware) is False


def test_search_excerpt_limit_preserves_sources_and_short_results(tmp_path: Path) -> None:
    from types import SimpleNamespace

    module = _module()
    path = tmp_path / "builtin.py"
    path.write_text("def results(rows):\n    return [" + module.SEARCH_RESULT_OLD + " for r in rows]\n")
    assert module.patch_search_snippets(path) is True
    assert module.patch_search_snippets(path) is False
    namespace = {}
    exec(compile(path.read_text(), str(path), "exec"), namespace)
    rows = [SimpleNamespace(title="Source", link="https://example.com/page", snippet=s)
            for s in ["x" * 88937, "short", None, "x" * 3000, ""]]
    results = namespace["results"](rows)
    assert len(results) == len(rows)
    assert results[0]["snippet"].startswith("x" * 3000 + "\n[Search excerpt truncated;")
    assert len(results[0]["snippet"]) < 3100
    for row, result in zip(rows, results):
        assert result["title"] == row.title
        assert result["link"] == row.link
    assert [r["snippet"] for r in results[1:]] == [r.snippet for r in rows[1:]]


def test_search_patch_rejects_unrecognized_source_without_writing(tmp_path: Path) -> None:
    import pytest

    module = _module()
    path = tmp_path / "builtin.py"
    path.write_text("# changed upstream\n")
    with pytest.raises(RuntimeError, match="exactly once"):
        module.patch_search_snippets(path)
    assert path.read_text() == "# changed upstream\n"
