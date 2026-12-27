"""Owned path, source-integrity and incomplete-record boundaries."""
from dataclasses import replace
import fcntl
import json
import os

import pytest

from test_branch_recovery import api, append, fresh, reopen, recover
from test_branch_work import edge, route, Sink


def files(root):
    return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob('*') if p.is_file()}


def test_create_never_replaces_existing_directory(tmp_path):
    source = tmp_path/'source.jsonl'
    source.write_bytes(b'')
    root = tmp_path/'foreign'
    root.mkdir()
    (root/'evidence').write_bytes(b'preserve')
    before = files(root)
    with pytest.raises((ValueError, FileExistsError)):
        api().DurableBranchWork.create(root, source_path=source, scopes=[route(1)])
    assert files(root) == before


def test_source_replacement_is_not_silently_adopted(tmp_path):
    source, root, work = fresh(tmp_path, count=1)
    work.reconcile()
    original = source.read_bytes()
    source.rename(tmp_path/'preserved-source')
    source.write_bytes(original)
    before = files(root)
    with pytest.raises(ValueError):
        reopen(root, source)
    assert files(root) == before
    assert source.read_bytes() == original


def test_source_truncation_preserves_receipts_and_rejects_recovery(tmp_path):
    source, root, work = fresh(tmp_path, count=2)
    work.reconcile()
    source.write_bytes(b'')
    before = files(root)
    with pytest.raises(ValueError):
        recover(reopen(root, source))
    assert files(root) == before


def test_source_mutation_is_detected_by_receipt_range(tmp_path):
    source, root, work = fresh(tmp_path, count=1)
    work.reconcile()
    source.write_bytes(source.read_bytes().replace(b'Neutral', b'Changed'))
    changed = source.read_bytes()
    before = files(root)
    with pytest.raises(ValueError):
        recover(reopen(root, source))
    assert source.read_bytes() == changed
    assert files(root) == before


def test_unknown_head_is_never_repaired_by_overwrite(tmp_path):
    source, root, work = fresh(tmp_path, count=1)
    (root/'head.json').write_bytes(b'unknown head evidence')
    before = files(root)
    with pytest.raises(ValueError):
        work.reconcile()
    assert files(root) == before


def test_missing_committed_record_is_not_end_of_history(tmp_path):
    source, root, work = fresh(tmp_path, count=2)
    work.reconcile(max_rows=1)
    work.reconcile(max_rows=1)
    first = root/'records'/'00000000000000000001.json'
    first.rename(root/'records'/'preserved-first.json')
    before = files(root)
    with pytest.raises(ValueError):
        recover(reopen(root, source))
    assert files(root) == before


def test_head_gap_after_record_publish_is_recoverable(tmp_path, monkeypatch):
    source, root, work = fresh(tmp_path, count=1)
    def interrupted(*args, **kwargs):
        raise OSError('fixture: accepted record before head pointer update')
    monkeypatch.setattr(work, '_write_head', interrupted)
    with pytest.raises(OSError):
        work.reconcile()
    restarted = reopen(root, source)
    recover(restarted)
    assert restarted.status()['pending_links'] == 1
    assert restarted.status()['source_offset'] == source.stat().st_size


def test_corrupt_work_record_is_preserved_and_blocks_replay(tmp_path):
    source, root, work = fresh(tmp_path, count=10)
    work.reconcile()
    work.step(Sink(), budget=1)
    path = root/'records'/'00000000000000000002.json'
    path.write_bytes(b'{"corrupt":true}')
    before = files(root)
    with pytest.raises(ValueError):
        recover(reopen(root, source))
    assert files(root) == before


def test_source_cannot_be_a_managed_metadata_alias(tmp_path):
    source, root, work = fresh(tmp_path, count=1)
    head = root/'head.json'
    head.rename(root/'head-preserved.json')
    head.hardlink_to(source)
    before = source.read_bytes()
    with pytest.raises(ValueError):
        work.reconcile()
    assert source.read_bytes() == before
    assert head.stat().st_nlink == 2


def test_new_root_cannot_contain_explicit_protected_destination(tmp_path):
    source = tmp_path/'source.jsonl'
    source.write_bytes(b'')
    root = tmp_path/'new'
    with pytest.raises(ValueError):
        api().DurableBranchWork.create(root, source_path=source, scopes=[route(1)],
                                       protected_paths=[root/'head.json'])
    assert not root.exists()


def test_root_symlink_is_not_an_owned_store(tmp_path):
    source, root, work = fresh(tmp_path)
    alias = tmp_path/'alias'
    alias.symlink_to(root, target_is_directory=True)
    before = files(root)
    with pytest.raises(ValueError):
        reopen(alias, source)
    assert files(root) == before


def test_conflicting_native_id_is_rejected_before_receipt(tmp_path):
    source, root, work = fresh(tmp_path, count=1)
    work.reconcile()
    append(source, [replace(edge(1), relation_summary='Different literal ground')])
    before = files(root)
    with pytest.raises(ValueError):
        work.reconcile()
    assert files(root) == before


def test_source_byte_budget_is_not_insufficient_evidence(tmp_path):
    source, root, work = fresh(tmp_path, count=1)
    result = work.reconcile(max_bytes=16)
    assert result['ingested_rows'] == 0
    assert work.status()['source_offset'] == 0
    assert work.status()['source_bytes_pending'] is True
    assert work.reconcile()['ingested_rows'] == 1


def test_recovery_byte_budget_preserves_pending_history(tmp_path):
    source, root, work = fresh(tmp_path, count=1)
    work.reconcile()
    restarted = reopen(root, source)
    result = restarted.recover(max_bytes=1)
    assert result['ready'] is False
    assert result['events'] == 0
    recover(restarted)
    assert restarted.status()['pending_links'] == 1


def test_writer_contention_is_nonblocking_and_reads_do_not_wait(tmp_path):
    source, root, work = fresh(tmp_path)
    fd = os.open(root/'writer.lock', os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with pytest.raises(api().StoreBusy):
            work.reconcile()
        assert work.status()['ready'] is True
        assert work.snapshot().has_item(route(1))
    finally:
        os.close(fd)


def test_unpublished_temporary_record_is_not_a_commit(tmp_path):
    source, root, work = fresh(tmp_path)
    orphan = root/'records'/'.collector-unpublished'
    orphan.write_bytes(b'incomplete temporary evidence')
    restarted = reopen(root, source)
    recover(restarted)
    assert restarted.status()['pending_links'] == 0
    assert orphan.read_bytes() == b'incomplete temporary evidence'


def test_manifest_boolean_is_not_equal_to_original_integer(tmp_path):
    source, root, work = fresh(tmp_path)
    path = root/'manifest.json'
    value = json.loads(path.read_text())
    value['format'] = True
    path.write_text(json.dumps(value))
    before = files(root)
    with pytest.raises(ValueError):
        work.status()
    assert files(root) == before


def test_old_committed_prefix_change_plus_append_is_not_accepted(tmp_path):
    source, root, work = fresh(tmp_path, count=1)
    work.reconcile()
    source.write_bytes(source.read_bytes().replace(b'Neutral', b'Changed'))
    append(source, [edge(2)])
    before = files(root)
    with pytest.raises(ValueError):
        work.reconcile()
    assert files(root) == before


def test_opened_source_identity_is_checked_before_receipt(tmp_path, monkeypatch):
    mod = api()
    source, root, work = fresh(tmp_path, count=1)
    before = files(root)
    original_open = mod.os.open
    source_opens = []
    def swapped(path, flags, *args, **kwargs):
        if str(path) == str(source):
            source_opens.append(path)
            if len(source_opens) == 2:
                raw = source.read_bytes()
                source.rename(tmp_path/'preserved-source')
                source.write_bytes(raw)
        return original_open(path, flags, *args, **kwargs)
    monkeypatch.setattr(mod.os, 'open', swapped)
    with pytest.raises(ValueError):
        work.reconcile()
    assert files(root) == before


def test_internally_consistent_receipt_cannot_claim_false_completion(tmp_path):
    from mnion.branch_collection import _digest, _seal
    source, root, work = fresh(tmp_path, count=10)
    work.reconcile()
    def reject(key, packet):
        raise OSError('fixture: output not accepted')
    assert work.step(reject)['status'] == 'failed'
    path = root/'records'/'00000000000000000002.json'
    value = json.loads(path.read_text())
    packet = value['payload']['packet']
    packet['candidate']['has_uninspected'] = False
    packet['candidate']['inspection_complete'] = True
    value['payload']['key'] = _digest(packet)
    value = _seal({k:v for k,v in value.items() if k != 'checksum'})
    path.write_text(json.dumps(value))
    head = json.loads((root/'head.json').read_text())
    head['digest'] = value['checksum']
    head = _seal({k:v for k,v in head.items() if k != 'checksum'})
    (root/'head.json').write_text(json.dumps(head))
    before = files(root)
    with pytest.raises(ValueError):
        recover(reopen(root, source))
    assert files(root) == before


@pytest.mark.parametrize('which,argument', [('recover', {'max_events': True}),
                                         ('reconcile', {'max_rows': 0}),
                                         ('step', {'budget': 0})])
def test_invalid_counts_do_not_write(which, argument, tmp_path):
    source, root, work = fresh(tmp_path)
    before = files(root)
    with pytest.raises(ValueError):
        if which == 'step':
            work.step(Sink(), **argument)
        else:
            getattr(work, which)(**argument)
    assert files(root) == before
