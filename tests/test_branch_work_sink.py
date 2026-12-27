"""Real-file boundary tests for explicit neutral candidate delivery."""
import json

import pytest

from mnion.branch_collection import _digest
from test_branch_work import api, chain, route


def payload():
    return {'format': 1, 'candidate': {'status': 'insufficient', 'neutral': 'example'}}


def target(root, value):
    return root / ('candidate_' + _digest(value) + '.json')


def test_sink_publishes_and_reads_back_real_file(tmp_path):
    mod = api()
    value = payload()
    assert mod.DirectoryCandidateSink(tmp_path)(_digest(value), value) is True
    assert json.loads(target(tmp_path, value).read_text()) == value


def test_exact_retry_keeps_same_file_and_bytes(tmp_path):
    mod = api()
    sink, value = mod.DirectoryCandidateSink(tmp_path), payload()
    key = _digest(value)
    sink(key, value)
    path = target(tmp_path, value)
    before = path.read_bytes(), path.stat().st_ino
    assert sink(key, value) is True
    assert (path.read_bytes(), path.stat().st_ino) == before
    assert len(list(tmp_path.iterdir())) == 1


def test_conflicting_existing_file_is_preserved(tmp_path):
    mod = api()
    value = payload()
    path = target(tmp_path, value)
    path.write_text('Foreign evidence; do not overwrite.\n')
    before = path.read_bytes()
    with pytest.raises(ValueError):
        mod.DirectoryCandidateSink(tmp_path)(_digest(value), value)
    assert path.read_bytes() == before


def test_symlink_is_rejected_even_for_matching_json(tmp_path):
    mod = api()
    value = payload()
    original = tmp_path / 'original.json'
    original.write_text(json.dumps(value))
    path = target(tmp_path, value)
    path.symlink_to(original)
    with pytest.raises((ValueError, OSError)):
        mod.DirectoryCandidateSink(tmp_path)(_digest(value), value)
    assert path.is_symlink()
    assert json.loads(original.read_text()) == value


def test_hardlink_is_rejected_without_changing_original(tmp_path):
    mod = api()
    value = payload()
    original = tmp_path / 'original.json'
    original.write_text(json.dumps(value))
    path = target(tmp_path, value)
    path.hardlink_to(original)
    before = original.read_bytes()
    with pytest.raises(ValueError):
        mod.DirectoryCandidateSink(tmp_path)(_digest(value), value)
    assert original.read_bytes() == before
    assert path.stat().st_nlink == 2


def test_post_publish_failure_retries_without_second_file(tmp_path, monkeypatch):
    mod = api()
    work, sink = mod.CoalescingCollector(), mod.DirectoryCandidateSink(tmp_path)
    r, e = chain(count=2)
    work.accept([route(1)], item_routes=r, connections=e)
    original = mod.write_checkpoint
    def fail_after_publish(destination, result):
        original(destination, result)
        raise OSError('fixture: accepted file but caller missed acknowledgement')
    monkeypatch.setattr(mod, 'write_checkpoint', fail_after_publish)
    assert work.step(sink)['status'] == 'failed'
    files = list(tmp_path.iterdir())
    assert len(files) == 1
    before = files[0].read_bytes()
    assert work.status()['pending_links'] == 2
    monkeypatch.setattr(mod, 'write_checkpoint', original)
    assert work.step(sink)['status'] == 'delivered'
    assert len(list(tmp_path.iterdir())) == 1
    assert files[0].read_bytes() == before


@pytest.mark.parametrize('bad_key', ['../outside', ' a'*32, 'A'*64, '0'*64])
def test_bad_or_wrong_key_is_rejected_before_writing(tmp_path, bad_key):
    mod = api()
    with pytest.raises(ValueError):
        mod.DirectoryCandidateSink(tmp_path)(bad_key, payload())
    assert list(tmp_path.iterdir()) == []


def test_oversized_payload_is_rejected_before_writing(tmp_path, monkeypatch):
    mod = api()
    monkeypatch.setattr(mod, 'MAX_CANDIDATE_BYTES', 2048)
    value = {'neutral': 'x' * 4096}
    with pytest.raises(ValueError):
        mod.DirectoryCandidateSink(tmp_path)(_digest(value), value)
    assert list(tmp_path.iterdir()) == []


def test_nonfinite_json_does_not_create_output(tmp_path):
    mod = api()
    with pytest.raises(ValueError):
        mod.DirectoryCandidateSink(tmp_path)('0'*64, {'bad': float('nan')})
    assert list(tmp_path.iterdir()) == []


def test_directory_symlink_is_not_accepted(tmp_path):
    mod = api()
    original = tmp_path / 'original'
    original.mkdir()
    alias = tmp_path / 'alias'
    alias.symlink_to(original, target_is_directory=True)
    with pytest.raises(ValueError):
        mod.DirectoryCandidateSink(alias)
    assert list(original.iterdir()) == []


def test_nonexistent_root_is_not_created_implicitly(tmp_path):
    mod = api()
    root = tmp_path / 'missing'
    with pytest.raises(ValueError):
        mod.DirectoryCandidateSink(root)
    assert not root.exists()
