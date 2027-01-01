"""Exercise lifecycle translation and native cancellation with a local HTTP server."""
import asyncio
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace
import unittest

import aiohttp
from aiohttp import web

spec = importlib.util.spec_from_file_location('feedback', Path(__file__).with_name('hermes_feedback.py'))
feedback = importlib.util.module_from_spec(spec)
spec.loader.exec_module(feedback)

class FeedbackTests(unittest.IsolatedAsyncioTestCase):
    async def test_progress_and_final_answer_remain_separate(self):
        reader = asyncio.StreamReader()
        reader.feed_data(b'event: hermes.tool.progress\ndata: {"tool":"web_search","status":"running"}\n\n')
        reader.feed_data(b'data: {"choices":[{"delta":{"content":"Answer"}}]}\n\ndata: [DONE]\n\n')
        reader.feed_eof()
        response = SimpleNamespace(content=reader, url='http://example.test/v1/chat/completions',
                                   request_info=SimpleNamespace(headers={}))
        chunks = [chunk async for chunk in feedback.stream(response)]
        data = [json.loads(c.decode()[6:]) for c in chunks if not c.startswith(b'data: [DONE]')]
        self.assertTrue(any(d.get('event', {}).get('data', {}).get('description', '').startswith('Searching') for d in data))
        self.assertEqual([d['choices'][0]['delta']['content'] for d in data if 'choices' in d], ['Answer'])
        self.assertTrue(data[-1]['event']['data']['done'])

    async def test_closing_stream_cancels_the_exact_profile_request(self):
        stopped = []
        async def stop(request):
            stopped.append((request.path, request.headers.get('Authorization')))
            return web.json_response({'status': 'cancelled'})
        app = web.Application()
        app.router.add_post('/p/cloyd/v1/runs/{run_id}/stop', stop)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, '127.0.0.1', 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        reader = asyncio.StreamReader()
        response = SimpleNamespace(content=reader,
            url=f'http://127.0.0.1:{port}/p/cloyd/v1/chat/completions',
            request_info=SimpleNamespace(headers={'Authorization': 'Bearer test-only', 'Idempotency-Key': 'owui-test'}))
        stream = feedback.stream(response)
        await anext(stream)
        try:
            await stream.aclose()
            self.assertEqual(len(stopped), 1)
            self.assertIn('/p/cloyd/v1/runs/chat:', stopped[0][0])
            self.assertTrue(stopped[0][0].endswith(':owui-test/stop'))
            self.assertEqual(stopped[0][1], 'Bearer test-only')
        finally:
            await runner.cleanup()

    def test_identity_is_stable_for_retry_and_other_providers_are_untouched(self):
        headers = {'Authorization': 'Bearer test-only'}
        metadata = {'message_id': 'message-123'}
        first = feedback.request_headers('http://100.119.235.114:8650/p/cloyd/v1', headers, metadata)
        second = feedback.request_headers('http://100.119.235.114:8650/p/cloyd/v1', headers, metadata)
        self.assertEqual(first['Idempotency-Key'], second['Idempotency-Key'])
        retry = feedback.request_headers('http://100.119.235.114:8650/p/cloyd/v1', headers, {'message_id': 'message-123'})
        self.assertNotEqual(first['Idempotency-Key'], retry['Idempotency-Key'])
        self.assertIs(feedback.request_headers('https://example.test/v1', headers), headers)

    async def test_adapter_preserves_and_marks_aggregate_billing(self):
        reader = asyncio.StreamReader()
        chunk = {'choices': [{'delta': {'content': 'OK'}}],
                 'usage': {'prompt_tokens': 571218, 'completion_tokens': 8098}}
        reader.feed_data(('data: '+json.dumps(chunk)+'\n\ndata: [DONE]\n\n').encode())
        reader.feed_eof()
        response = SimpleNamespace(content=reader, url='http://example.test/v1/chat/completions',
                                   request_info=SimpleNamespace(headers={}))
        frames = [part async for part in feedback.stream(response)]
        data = [json.loads(part.decode()[6:]) for part in frames if not part.startswith(b'data: [DONE]')]
        usage = next(item['usage'] for item in data if 'usage' in item)
        self.assertEqual(usage['prompt_tokens'], 571218)
        self.assertEqual(usage['completion_tokens'], 8098)
        self.assertTrue(usage['hermes_aggregate'])

    def test_openwebui_compaction_excludes_aggregate_billing(self):
        try:
            from open_webui.utils.context_compaction import _estimate_request_tokens
        except ModuleNotFoundError as error:
            if error.name not in {
                'open_webui', 'open_webui.utils', 'open_webui.utils.context_compaction'
            }:
                raise
            self.skipTest(
                'OpenWebUI compaction integration requires the optional '
                'open_webui.utils.context_compaction module; adapter coverage runs separately.'
            )
        usage = {'prompt_tokens': 571218, 'completion_tokens': 8098,
                 'hermes_aggregate': True}
        messages = [{'role': 'user', 'content': 'Hello'},
                    {'role': 'assistant', 'content': 'OK', 'usage': usage}]
        self.assertLess(_estimate_request_tokens(messages, '', None), 1000)
        ordinary = dict(usage)
        ordinary.pop('hermes_aggregate')
        messages[-1]['usage'] = ordinary
        self.assertGreater(_estimate_request_tokens(messages, '', None), 570000)

if __name__ == '__main__':
    unittest.main()
