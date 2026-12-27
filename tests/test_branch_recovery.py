"""Restart recovery on explicit neutral retained-source files."""
from dataclasses import asdict, replace
import importlib
import json
import os

import pytest

from test_branch_work import chain, edge, route, Sink


def api():
    try:
        return importlib.import_module('mnion.branch_recovery')
    except ModuleNotFoundError as exc:
        if exc.name == 'mnion.branch_recovery':
            pytest.fail('Missing durable work receipt/source recovery implementation')
        raise


def append(source, records):
    with source.open('ab') as stream:
        for record in records:
            stream.write(json.dumps(asdict(record), ensure_ascii=False).encode()+b'\n')
        stream.flush()
        os.fsync(stream.fileno())


def fresh(tmp_path, count=0, minimum=10):
    source = tmp_path / 'retained.jsonl'
    source.write_bytes(b'')
    if count:
        append(source, chain(count=count)[1])
    root = tmp_path / 'work'
    work = api().DurableBranchWork.create(root, source_path=source, scopes=[route(1)],
                                          minimum_links=minimum, identity='1'*32)
    return source, root, work


def reopen(root, source):
    return api().DurableBranchWork.open(root, source_path=source, scopes=[route(1)])


def recover(work, max_events=8):
    for _ in range(1000):
        status = work.recover(max_events=max_events)
        if status['ready']:
            return
    raise AssertionError('Fixture recovery exceeded its explicit ceiling')


def drain(work, sink, budget=3):
    outcomes = []
    for _ in range(1000):
        if work.status()['pending_links'] == 0:
            return outcomes
        outcome = work.step(sink, budget=budget)
        assert outcome['status'] != 'failed', outcome
        assert outcome['work_used'] <= budget
        outcomes.append(outcome)
    raise AssertionError('Fixture work exceeded its explicit ceiling')


def test_source_commit_before_signal_is_recovered(tmp_path):
    source, root, work = fresh(tmp_path)
    append(source, [edge(1)])
    restarted = reopen(root, source)
    recover(restarted)
    assert restarted.status()['source_bytes_pending'] is True
    restarted.reconcile()
    sink = Sink()
    drain(restarted, sink)
    assert len(sink.packets) == 1
    assert next(iter(sink.packets.values()))['covered_changes'] == [edge(1).id]


def test_saved_cursor_continues_after_reopen(tmp_path):
    source, root, work = fresh(tmp_path, count=10)
    work.reconcile()
    assert work.step(Sink(), budget=3)['status'] == 'pending'
    restarted = reopen(root, source)
    assert restarted.status()['ready'] is False
    recover(restarted)
    sink = Sink()
    steps = drain(restarted, sink, budget=3)
    packet = next(iter(sink.packets.values()))
    assert packet['candidate']['cursor']['inspections'] > steps[-1]['work_used']
    assert len(sink.packets) == 1


def test_prepared_output_retry_survives_reopen(tmp_path):
    source, root, work = fresh(tmp_path, count=2)
    work.reconcile()
    sink = Sink()
    def interrupted(key, packet):
        sink(key, packet)
        raise OSError('fixture: accepted output before acknowledgement')
    assert work.step(interrupted)['status'] == 'failed'
    before = dict(sink.packets)
    restarted = reopen(root, source)
    recover(restarted)
    result = restarted.step(sink)
    assert result['status'] == 'delivered'
    assert result['work_used'] == 0
    assert sink.packets == before
    again = reopen(root, source)
    recover(again)
    assert again.status()['pending_links'] == 0


def test_repeated_id_and_alias_do_not_repeat_work_after_restart(tmp_path):
    source, root, work = fresh(tmp_path, count=1)
    work.reconcile()
    sink = Sink()
    drain(work, sink)
    append(source, [edge(1), replace(edge(1), id='connection_'+'f'*32)])
    restarted = reopen(root, source)
    recover(restarted)
    restarted.reconcile()
    assert restarted.status()['pending_links'] == 0
    assert restarted.snapshot().connection('connection_'+'f'*32) is not None


def test_new_edge_while_old_cursor_pending_is_not_lost(tmp_path):
    source, root, work = fresh(tmp_path, count=10)
    work.reconcile()
    work.step(Sink(), budget=2)
    late = edge(100, 1, 11, 'Late retained internal relation.')
    append(source, [late])
    restarted = reopen(root, source)
    recover(restarted)
    restarted.reconcile()
    sink = Sink()
    drain(restarted, sink, budget=2)
    packets = list(sink.packets.values())
    assert len(packets) == 2
    assert late.id in {x for p in packets for x in p['covered_changes']}


def test_source_is_never_changed_by_recovery_or_delivery(tmp_path):
    source, root, work = fresh(tmp_path, count=10)
    original = source.read_bytes()
    work.reconcile()
    work.step(Sink(), budget=1)
    restarted = reopen(root, source)
    recover(restarted)
    drain(restarted, Sink())
    assert source.read_bytes() == original


def test_partial_source_tail_waits_for_physical_lf(tmp_path):
    source, root, work = fresh(tmp_path)
    raw = json.dumps(asdict(edge(1)), ensure_ascii=False).encode()
    with source.open('ab') as stream:
        stream.write(raw)
    result = work.reconcile()
    assert result['ingested_rows'] == 0
    assert work.status()['source_offset'] == 0
    with source.open('ab') as stream:
        stream.write(b'\n')
    assert work.reconcile()['ingested_rows'] == 1
    assert work.status()['pending_links'] == 1


def test_unicode_separators_are_content_not_record_boundaries(tmp_path):
    source, root, work = fresh(tmp_path)
    original = edge(1, summary='Не менять: \u2028 и \u2029 внутри основания.\nЕщё строка.')
    append(source, [original])
    work.reconcile()
    restarted = reopen(root, source)
    recover(restarted)
    sink = Sink()
    drain(restarted, sink)
    found = next(iter(sink.packets.values()))['candidate']['links'][0]
    assert found == asdict(original)


def test_reconcile_and_recover_are_explicitly_bounded(tmp_path):
    source, root, work = fresh(tmp_path, count=4)
    assert work.reconcile(max_rows=1)['ingested_rows'] == 1
    assert work.status()['source_bytes_pending'] is True
    assert work.reconcile(max_rows=1)['ingested_rows'] == 1
    restarted = reopen(root, source)
    status = restarted.recover(max_events=1)
    assert status['events'] == 1
    assert status['ready'] is False
    assert restarted.recover(max_events=1)['ready'] is True


def test_reads_do_not_replay_or_reconcile(tmp_path):
    source, root, work = fresh(tmp_path, count=1)
    with pytest.raises(api().RecoveryRequired):
        work.snapshot()
    assert work.status()['source_offset'] == 0
    work.reconcile()
    assert work.snapshot().has_item(route(2))
    append(source, [edge(2)])
    with pytest.raises(api().RecoveryRequired):
        work.snapshot()
    assert work.status()['pending_links'] == 1


def test_accepting_more_source_does_not_repeat_old_acknowledged_links(tmp_path):
    source, root, work = fresh(tmp_path, count=1)
    work.reconcile()
    sink = Sink()
    drain(work, sink)
    append(source, [edge(2)])
    restarted = reopen(root, source)
    recover(restarted)
    restarted.reconcile()
    drain(restarted, sink)
    covered = [x for p in sink.packets.values() for x in p['covered_changes']]
    assert covered == [edge(1).id, edge(2).id]


def test_idle_operations_do_not_append_work_records(tmp_path):
    source, root, work = fresh(tmp_path)
    before = list((root/'records').iterdir())
    assert work.reconcile()['ingested_rows'] == 0
    assert work.step(Sink())['status'] == 'idle'
    assert list((root/'records').iterdir()) == before
