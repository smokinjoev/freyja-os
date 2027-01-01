#!/usr/bin/env python3
from __future__ import annotations

from pathlib import Path


MIDDLEWARE_PATH = Path("/app/backend/open_webui/utils/middleware.py")
BUILTIN_TOOLS_PATH = Path("/app/backend/open_webui/tools/builtin.py")

# Search providers may return entire pages in the snippet field. Keep search
# discovery bounded; fetch_url remains available for deliberate page reads.
SEARCH_RESULT_OLD = "{'title': r.title, 'link': r.link, 'snippet': r.snippet}"
SEARCH_RESULT_NEW = (
    "{'title': r.title, 'link': r.link, 'snippet': "
    "(r.snippet[:3000] + '\\n[Search excerpt truncated; use fetch_url on the link for more.]' "
    "if r.snippet and len(r.snippet) > 3000 else r.snippet)}"
)


OLD = "    tool_ids = form_data.pop('tool_ids', None)\n"
NEW = (
    "    tool_ids = form_data.pop('tool_ids', None)\n"
    "    if tool_ids is None:\n"
    "        model_meta = (\n"
    "            ((model.get('info') or {}).get('meta') or {})\n"
    "            or (model.get('meta') or {})\n"
    "        )\n"
    "        tool_ids = model_meta.get('tool_ids') or model_meta.get('toolIds')\n"
)


def patch(path: Path = MIDDLEWARE_PATH) -> bool:
    text = path.read_text(encoding="utf-8")
    if NEW in text:
        return False
    if OLD not in text:
        raise RuntimeError("OpenWebUI middleware tool_ids target line not found")
    path.write_text(text.replace(OLD, NEW, 1), encoding="utf-8")
    return True


def main() -> int:
    changed = patch()
    search_changed = patch_search_snippets()
    print({"ok": True, "changed": changed, "path": str(MIDDLEWARE_PATH),
           "search_snippets_changed": search_changed})
    return 0


def patch_search_snippets(path: Path = BUILTIN_TOOLS_PATH) -> bool:
    text = path.read_text(encoding="utf-8")
    if SEARCH_RESULT_NEW in text:
        return False
    if text.count(SEARCH_RESULT_OLD) != 1:
        raise RuntimeError("OpenWebUI search result target must match exactly once")
    updated = text.replace(SEARCH_RESULT_OLD, SEARCH_RESULT_NEW, 1)
    compile(updated, str(path), "exec")
    path.write_text(updated, encoding="utf-8")
    return True


if __name__ == "__main__":
    raise SystemExit(main())
