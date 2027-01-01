"""Publication relay must preserve live checkouts and reject history rewrites."""
import importlib.util
from pathlib import Path
from types import SimpleNamespace
import sys

import pytest

spec = importlib.util.spec_from_file_location('publication', Path(__file__).parents[1] / 'scripts/publish-development.py')
publication = importlib.util.module_from_spec(spec)
spec.loader.exec_module(publication)


def test_relay_fetches_exact_commit_and_pushes_without_force(monkeypatch):
    calls = []
    def output(args, **kwargs):
        calls.append(args)
        return 'abc123' if args[3] == 'rev-parse' else ''
    monkeypatch.setitem(sys.modules, 'subprocess', SimpleNamespace(
        check_output=output, run=lambda args, **kwargs: calls.append(args)))
    exec(publication.publication_script('codex/example', 'abc123'), {})
    fetch = next(call for call in calls if 'fetch' in call)
    assert 'IdentitiesOnly=yes' in fetch[4]
    assert 'vulcan_to_iris_ed25519' in fetch[4]
    assert calls[-1] == ['git', '-C', '/home/joe/freyja-dev', 'push', 'origin', 'abc123:refs/heads/codex/example']
    assert not any(arg in ('--force', 'reset', 'checkout', 'clean') for call in calls for arg in call)


def test_relay_refuses_source_changed_during_fetch(monkeypatch):
    pushes = []
    monkeypatch.setitem(sys.modules, 'subprocess', SimpleNamespace(
        check_output=lambda args, **kwargs: 'different' if args[3] == 'rev-parse' else '',
        run=lambda *args, **kwargs: pushes.append(args)))
    with pytest.raises(SystemExit, match='changed during publication'):
        exec(publication.publication_script('codex/example', 'abc123'), {})
    assert not pushes


@pytest.mark.parametrize('status,branch,message', [(' M file', 'codex/example', 'dirty'), ('', '', 'development branches only')])
def test_local_gate_rejects_dirty_or_detached_checkout(monkeypatch, status, branch, message):
    monkeypatch.setattr(publication, 'REPO', publication.IRIS_REPO)
    def output(args, **kwargs):
        return status if args[3] == 'status' else branch
    monkeypatch.setattr(publication.subprocess, 'check_output', output)
    with pytest.raises(SystemExit, match=message):
        publication.main()
