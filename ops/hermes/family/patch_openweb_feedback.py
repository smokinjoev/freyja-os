"""Idempotent startup patch for Hermes progress + native cancellation in OpenWebUI."""
from pathlib import Path
import shutil

root = Path('/app/backend/open_webui')
shutil.copy2(Path(__file__).with_name('hermes_feedback.py'), root / 'utils/hermes_feedback.py')
path = root / 'routers/openai.py'
text = path.read_text()
anchor = '    headers, cookies = await get_headers_and_cookies(request, url, key, api_config, metadata, user=user)'
addition = '\n    from open_webui.utils.hermes_feedback import request_headers as hermes_request_headers\n    headers = hermes_request_headers(url, headers, metadata)'
if 'headers = hermes_request_headers(url, headers, metadata)' not in text:
    if text.count(anchor) != 1:
        raise RuntimeError('OpenWebUI header hook changed; refusing an ambiguous patch')
    text = text.replace(anchor, anchor + addition)
    compile(text, str(path), 'exec')
    path.write_text(text)
path = root / 'utils/session_pool.py'
text = path.read_text()
anchor = '    try:\n        if passthrough:\n            stream = response.content.iter_any()'
replacement = '''    try:
        from open_webui.utils.hermes_feedback import is_hermes, stream as hermes_stream
        if not passthrough and is_hermes(response.url):
            async for chunk in hermes_stream(response):
                yield chunk
            return
        if passthrough:
            stream = response.content.iter_any()'''
if 'async for chunk in hermes_stream(response)' not in text:
    if text.count(anchor) != 1:
        raise RuntimeError('OpenWebUI stream hook changed; refusing an ambiguous patch')
    text = text.replace(anchor, replacement)
    compile(text, str(path), 'exec')
    path.write_text(text)
print('Hermes progress/cancellation hooks ready')
path = root / 'utils/context_compaction.py'
text = path.read_text()
anchor = 'def _usage_token_count(usage: dict) -> int:\n'
addition = ("    # Hermes reports aggregate billing across internal tool/model steps.\n"
            "    if usage.get('hermes_aggregate') is True:\n"
            "        return 0  # Fall back to estimating the actual transcript.\n")
if "usage.get('hermes_aggregate') is True" not in text:
    if text.count(anchor) != 1:
        raise RuntimeError('OpenWebUI compaction accounting hook changed')
    text = text.replace(anchor, anchor + addition)
    compile(text, str(path), 'exec')
    path.write_text(text)
print('Hermes aggregate usage excluded from context-window accounting')
anchor = "    params = ((chat.chat or {}).get('params') or {}).copy()\n"
addition = '''    # Keep the displayed budget consistent with the named model's actual override.
    from open_webui.models.models import Models
    selected_model = model_id or messages[-1].get('model') or next(iter(chat_data.get('models') or []), None)
    selected = await Models.get_model_by_id(selected_model) if selected_model else None
    if selected is not None:
        model_params = selected.params.model_dump() if hasattr(selected.params, 'model_dump') else selected.params
        if (model_params or {}).get('compact_token_threshold') is not None:
            params['compact_token_threshold'] = model_params['compact_token_threshold']
'''
text = path.read_text()
if '# Keep the displayed budget consistent' not in text:
    if text.count(anchor) != 1:
        raise RuntimeError('OpenWebUI displayed context-budget hook changed')
    text = text.replace(anchor, anchor + addition)
    compile(text, str(path), 'exec')
    path.write_text(text)
