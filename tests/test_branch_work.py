"""Neutral tests: no live store, models or host hooks."""
import copy
import importlib
from dataclasses import replace

import pytest

from mnion.branch_collection import collect_slice
from mnion.connections import MnionConnection


def api():
    try:
        return importlib.import_module('mnion.branch_work')
    except ModuleNotFoundError as exc:
        if exc.name == 'mnion.branch_work':
            pytest.fail('Missing incremental source and coalescing work implementation')
        raise


def route(n):
    return f'review_{n:032x}:mnion:1'


def edge(n, a=None, b=None, summary=None):
    return MnionConnection(
        id=f'connection_{n:032x}', source_review_id=route(n if a is None else a),
        target_review_id=route(n+1 if b is None else b), relation_kind='continues',
        relation_summary=summary or f'Neutral retained ground {n}.',
        created_at='2026-01-01T00:00:00+00:00', created_by='agent')


def chain(start=1, count=10):
    return ([route(i) for i in range(start, start+count+1)],
            [edge(i) for i in range(start, start+count)])


class Sink:
    def __init__(self):
        self.packets = {}
        self.calls = 0

    def __call__(self, key, packet):
        self.calls += 1
        if key in self.packets:
            assert self.packets[key] == packet
        self.packets[key] = copy.deepcopy(packet)
        return True


def drain(work, sink, budget=3, ceiling=100):
    steps = []
    for _ in range(ceiling):
        if not work.status()['pending_links']:
            return steps
        outcome = work.step(sink, budget=budget)
        assert outcome['work_used'] <= budget
        steps.append(outcome)
    raise AssertionError('Bounded work did not finish in the fixture ceiling')


def test_append_index_and_exact_lookup():
    index = api().IncrementalLinkIndex()
    r, e = chain(count=2)
    assert index.apply_batch(r, e) == tuple(e)
    snap = index.snapshot()
    assert snap.has_item(r[0])
    assert snap.connection(e[0].id) == e[0]
    assert snap.incident_page(r[1], 0, 1).links == (e[0],)
    assert index.stats()['grounds'] == 2


def test_old_snapshot_is_stable_after_append():
    index = api().IncrementalLinkIndex()
    index.apply_batch([route(1), route(2)], [edge(1)])
    old = index.snapshot()
    revision = old.revision
    index.apply_batch([route(3)], [edge(2)])
    assert old.revision == revision
    assert not old.has_item(route(3))
    assert old.connection(edge(2).id) is None
    assert old.incident_page(route(2), 0, 10).links == (edge(1),)
    assert old.incident_page(route(2), 0, 10).next_offset is None
    assert index.snapshot().has_item(route(3))


def test_snapshot_cursor_survives_growth_without_restarting():
    index = api().IncrementalLinkIndex()
    r, e = chain(count=12)
    index.apply_batch(r, e)
    old = index.snapshot()
    result = collect_slice(old, route(1), budget=3)
    index.apply_batch([route(14)], [edge(13)])
    before = result['cursor']['inspections']
    result = collect_slice(old, route(1), budget=3, cursor=result['cursor'])
    assert result['cursor']['inspections'] > before
    assert result['cursor']['source_revision'] == old.revision


def test_receipt_alias_preserves_record_without_inflating_ground():
    index = api().IncrementalLinkIndex()
    r, e = chain(count=1)
    index.apply_batch(r, e)
    alias = replace(e[0], id=f'connection_{999:032x}')
    assert index.apply_batch([], [alias]) == ()
    assert index.snapshot().connection(alias.id) == alias
    assert index.stats()['records'] == 2
    assert index.stats()['grounds'] == 1


def test_conflicting_identity_rejected_before_projection_mutation():
    index = api().IncrementalLinkIndex()
    r, e = chain(count=1)
    index.apply_batch(r, e)
    before = index.snapshot().revision
    with pytest.raises(ValueError):
        index.apply_batch([route(3)], [replace(e[0], relation_summary='Different ground')])
    assert index.snapshot().revision == before
    assert not index.snapshot().has_item(route(3))


def test_bad_later_record_does_not_partly_apply_batch():
    index = api().IncrementalLinkIndex()
    r, e = chain(count=2)
    before = index.snapshot().revision
    with pytest.raises(ValueError):
        index.apply_batch(r, [e[0], replace(e[1], target_review_id=route(99))])
    assert index.snapshot().revision == before
    assert index.stats()['records'] == 0


def test_append_validates_only_input_delta(monkeypatch):
    mod = api()
    index = mod.IncrementalLinkIndex()
    r, e = chain(count=1000)
    index.apply_batch(r, e)
    original = mod._link
    visited = []
    def checked(value):
        visited.append(value.id)
        return original(value)
    monkeypatch.setattr(mod, '_link', checked)
    index.apply_batch([route(1002)], [edge(1001)])
    assert visited == [edge(1001).id]


def test_no_changes_means_idle():
    work, sink = api().CoalescingCollector(), Sink()
    assert work.step(sink)['status'] == 'idle'
    assert sink.calls == 0


def test_items_alone_do_not_create_build_work():
    work = api().CoalescingCollector()
    work.accept([route(1)], item_routes=[route(1)])
    assert work.index.snapshot().has_item(route(1))
    assert work.status()['pending_links'] == 0


def test_signal_is_immediate_but_not_eager_build(monkeypatch):
    mod = api()
    work = mod.CoalescingCollector()
    def forbidden(*args, **kwargs):
        pytest.fail('Accept/read must not call graph collection')
    monkeypatch.setattr(mod, 'collect_slice', forbidden)
    r, e = chain(count=1)
    result = work.accept([route(1)], item_routes=r, connections=e)
    assert result['new_links'] == 1
    assert work.status()['pending_scopes'] == 1
    assert work.index.snapshot().connection(e[0].id) == e[0]


def test_burst_merges_into_one_pending_scope_and_one_candidate():
    work, sink = api().CoalescingCollector(), Sink()
    for i in range(1, 11):
        work.accept([route(1)], item_routes=[route(i), route(i+1)], connections=[edge(i)])
    assert work.status()['pending_scopes'] == 1
    assert work.status()['pending_links'] == 10
    outcome = work.step(sink, budget=32)
    assert outcome['status'] == 'delivered'
    assert outcome['covered_changes'] == 10
    assert len(sink.packets) == 1
    packet = next(iter(sink.packets.values()))
    assert packet['candidate']['status'] == 'ready'
    assert packet['candidate']['has_uninspected'] is True
    assert work.status()['pending_links'] == 0


def test_one_link_is_processed_without_waiting_for_more():
    work, sink = api().CoalescingCollector(), Sink()
    r, e = chain(count=1)
    work.accept([route(1)], item_routes=r, connections=e)
    outcome = work.step(sink)
    assert outcome['status'] == 'delivered'
    assert outcome['candidate_status'] == 'insufficient'
    assert work.index.snapshot().has_item(route(2))


def test_repeated_record_and_alias_do_not_schedule_again():
    work, sink = api().CoalescingCollector(), Sink()
    r, e = chain(count=1)
    work.accept([route(1)], item_routes=r, connections=e)
    drain(work, sink)
    work.accept([route(1)], item_routes=r, connections=e)
    work.accept([route(1)], connections=[replace(e[0], id=f'connection_{999:032x}')])
    assert work.step(sink)['status'] == 'idle'
    assert len(sink.packets) == 1


def test_link_between_old_nodes_counts_without_new_item():
    work = api().CoalescingCollector()
    work.index.apply_batch([route(1), route(2)], [])
    result = work.accept([route(1)], connections=[edge(1)])
    assert result['new_links'] == 1
    assert work.status()['pending_links'] == 1


def test_small_budget_continues_without_a_new_change():
    work, sink = api().CoalescingCollector(), Sink()
    r, e = chain(count=10)
    work.accept([route(1)], item_routes=r, connections=e)
    first = work.step(sink, budget=3)
    assert first['status'] == 'pending'
    assert sink.calls == 0
    steps = drain(work, sink, budget=3)
    assert any(step['status'] == 'delivered' for step in steps)
    assert len(sink.packets) == 1


def test_new_edge_during_pending_is_not_lost_or_restart_old_snapshot():
    work, sink = api().CoalescingCollector(), Sink()
    r, e = chain(count=10)
    work.accept([route(1)], item_routes=r, connections=e)
    assert work.step(sink, budget=2)['status'] == 'pending'
    late = edge(100, 1, 11, 'Late internal relation among old mnions.')
    work.accept([route(1)], connections=[late])
    drain(work, sink, budget=2)
    packets = list(sink.packets.values())
    covered = [identity for p in packets for identity in p['covered_changes']]
    assert late.id in covered
    assert len(covered) == len(set(covered))
    assert len(packets) == 2


def test_ready_old_prefix_cannot_hide_new_internal_relation():
    work, sink = api().CoalescingCollector(), Sink()
    r, e = chain(count=20)
    work.index.apply_batch(r, e)
    late = edge(100, 1, 20, 'New chord after an already sufficient prefix.')
    work.accept([route(1)], connections=[late])
    drain(work, sink)
    packet = next(iter(sink.packets.values()))
    assert late.id in packet['covered_changes']
    assert any(record['id'] == late.id for record in packet['candidate']['links'])


def test_failure_after_output_retries_identical_packet_and_key():
    work, sink = api().CoalescingCollector(), Sink()
    r, e = chain(count=2)
    work.accept([route(1)], item_routes=r, connections=e)
    seen = []
    def fail_after_accept(key, packet):
        sink(key, packet)
        seen.append((key, copy.deepcopy(packet)))
        raise OSError('fixture post-accept failure')
    assert work.step(fail_after_accept)['status'] == 'failed'
    assert work.status()['pending_links'] == 2
    assert work.step(sink)['status'] == 'delivered'
    assert len(sink.packets) == 1
    assert seen[0][0] in sink.packets
    assert sink.packets[seen[0][0]] == seen[0][1]


def test_late_arrival_during_delivery_remains_next_work():
    work, sink = api().CoalescingCollector(), Sink()
    r, e = chain(count=1)
    work.accept([route(1)], item_routes=r, connections=e)
    def accept_with_arrival(key, packet):
        work.accept([route(1)], item_routes=[route(3)], connections=[edge(2)])
        return sink(key, packet)
    assert work.step(accept_with_arrival)['status'] == 'delivered'
    assert work.status()['pending_links'] == 1
    drain(work, sink)
    assert len(sink.packets) == 2


def test_multiple_scopes_receive_fair_bounded_turns():
    work, sink = api().CoalescingCollector(), Sink()
    for start in (1, 30):
        r, e = chain(start=start, count=10)
        work.accept([route(start)], item_routes=r, connections=e)
    a, b = work.step(sink, budget=1), work.step(sink, budget=1)
    assert a['scope'] == route(1)
    assert b['scope'] == route(30)
    drain(work, sink)
    assert {p['scope'] for p in sink.packets.values()} == {route(1), route(30)}


def test_nondefault_local_goal_is_not_a_signal_threshold():
    work, sink = api().CoalescingCollector(minimum_links=2), Sink()
    r, e = chain(count=2)
    work.accept([route(1)], item_routes=r, connections=e)
    drain(work, sink)
    assert next(iter(sink.packets.values()))['candidate']['unique_links'] == 2


def test_capacity_rejection_precedes_index_mutation():
    work = api().CoalescingCollector(max_pending_links=1)
    r, e = chain(count=2)
    before = work.index.snapshot().revision
    with pytest.raises(ValueError):
        work.accept([route(1)], item_routes=r, connections=e)
    assert work.index.snapshot().revision == before
    assert work.status()['pending_links'] == 0


def test_sink_mutation_and_false_ack_cannot_change_cached_packet():
    work, sink = api().CoalescingCollector(), Sink()
    r, e = chain(count=1)
    work.accept([route(1)], item_routes=r, connections=e)
    def bad_sink(key, packet):
        packet.clear()
        return False
    assert work.step(bad_sink)['status'] == 'failed'
    assert work.step(sink)['status'] == 'delivered'
    assert next(iter(sink.packets.values()))['candidate']['unique_links'] == 1


def test_nested_step_cannot_start_a_parallel_pass():
    work, sink = api().CoalescingCollector(), Sink()
    r, e = chain(count=1)
    work.accept([route(1)], item_routes=r, connections=e)
    def nested(key, packet):
        with pytest.raises(RuntimeError):
            work.step(sink)
        return sink(key, packet)
    assert work.step(nested)['status'] == 'delivered'
