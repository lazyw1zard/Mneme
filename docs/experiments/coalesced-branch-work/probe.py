"""Explicit neutral API/process proof; never discovers a live memory store."""
from __future__ import annotations

import argparse
from dataclasses import asdict
import json
from pathlib import Path
import platform
import statistics
import time

from mnion.branch_collection import IndexedLinkSource, write_checkpoint
from mnion.branch_work import CoalescingCollector, DirectoryCandidateSink, IncrementalLinkIndex
from mnion.connections import MnionConnection


def route(n):
    return f'review_{n:032x}:mnion:1'


def edge(n, a=None, b=None):
    return MnionConnection(
        id=f'connection_{n:032x}', source_review_id=route(n if a is None else a),
        target_review_id=route(n+1 if b is None else b), relation_kind='continues',
        relation_summary=f'Neutral retained ground {n}.',
        created_at='2026-01-01T00:00:00+00:00', created_by='agent')


def build_case(output, number):
    directory = output / f'case-{number}'
    directory.mkdir(mode=0o700)
    work = CoalescingCollector(IncrementalLinkIndex(identity=f'{number:032x}'))
    return work, DirectoryCandidateSink(directory), directory


def pump(work, sink, budget=3):
    outcomes = []
    for _ in range(100):
        if work.status()['pending_links'] == 0:
            return outcomes
        outcome = work.step(sink, budget=budget)
        assert outcome['work_used'] <= budget
        assert outcome['status'] != 'failed', outcome
        outcomes.append(outcome)
    raise RuntimeError('Fixture did not finish in its explicit work ceiling')


def packets(directory):
    return [json.loads(p.read_text()) for p in sorted(directory.glob('candidate_*.json'))]


def covered(values):
    result = [identity for p in values for identity in p['covered_changes']]
    assert len(result) == len(set(result))
    return set(result)


def execute(output):
    initial = [edge(i) for i in range(1, 11)]
    late = edge(100, 1, 11)
    write_checkpoint(output / 'input.json', {
        'fixture': 'neutral-coalesced-1', 'item_routes': [route(i) for i in range(1, 12)],
        'connections': [asdict(e) for e in initial], 'late_connection': asdict(late)})

    work, sink, burst_dir = build_case(output, 1)
    for i, record in enumerate(initial, 1):
        work.accept([route(1)], item_routes=[route(i), route(i+1)], connections=[record])
    assert work.status()['pending_scopes'] == 1
    burst_steps = pump(work, sink, budget=32)
    burst = packets(burst_dir)
    assert len(burst) == 1

    work, sink, immediate_dir = build_case(output, 2)
    immediate_steps = []
    for i, record in enumerate(initial, 1):
        work.accept([route(1)], item_routes=[route(i), route(i+1)], connections=[record])
        immediate_steps.extend(pump(work, sink, budget=32))
    immediate = packets(immediate_dir)
    assert len(immediate) == len(initial)
    assert covered(burst) == covered(immediate) == {e.id for e in initial}

    work, sink, interleaved_dir = build_case(output, 3)
    work.accept([route(1)], item_routes=[route(i) for i in range(1, 12)], connections=initial)
    first = work.step(sink, budget=3)
    assert first['status'] == 'pending'
    work.accept([route(1)], connections=[late])
    interleaved_steps = [first, *pump(work, sink, budget=3)]
    interleaved = packets(interleaved_dir)
    assert len(interleaved) == 2
    assert covered(interleaved) == {e.id for e in [*initial, late]}
    assert any(late.id in p['covered_changes'] and
               any(r['id'] == late.id for r in p['candidate']['links']) for p in interleaved)

    work, sink, retry_dir = build_case(output, 4)
    work.accept([route(1)], item_routes=[route(i) for i in range(1, 12)], connections=initial)
    def interrupted_ack(key, packet):
        sink(key, packet)
        raise OSError('fixture: durable output accepted, acknowledgement interrupted')
    failed = work.step(interrupted_ack, budget=32)
    assert failed['status'] == 'failed' and work.status()['pending_links'] == len(initial)
    files = list(retry_dir.glob('candidate_*.json'))
    assert len(files) == 1
    before = files[0].read_bytes(), files[0].stat().st_ino
    retried = work.step(sink, budget=32)
    assert retried['status'] == 'delivered'
    assert (files[0].read_bytes(), files[0].stat().st_ino) == before
    assert len(list(retry_dir.glob('candidate_*.json'))) == 1

    return {
        'burst': {'signals': len(initial), 'packets': len(burst), 'steps': len(burst_steps)},
        'immediate': {'signals': len(initial), 'packets': len(immediate), 'steps': len(immediate_steps)},
        'same_covered_input': True,
        'late_change_preserved': True,
        'interleaved': {'packets': len(interleaved), 'steps': len(interleaved_steps),
                        'max_work_used': max(x['work_used'] for x in interleaved_steps)},
        'post_publish_retry': {'files': 1, 'same_bytes': True, 'same_inode': True,
                               'retry_graph_work': retried['work_used']},
        'scope': 'explicit neutral fixture/API/file-delivery proof; not live branch persistence or queue crash recovery',
    }


def profile_index():
    results = []
    for count in (1000, 10000):
        nodes = [route(i) for i in range(1, count+2)]
        links = [edge(i) for i in range(1, count+1)]
        index = IncrementalLinkIndex(identity=f'{count:032x}')
        for start in range(0, len(nodes), 2048):
            index.apply_batch(nodes[start:start+2048], [])
        for start in range(0, len(links), 2048):
            index.apply_batch([], links[start:start+2048])
        rebuild, delta = [], []
        cold = None
        for i in range(count+1, count+6):
            fresh = edge(i)
            nodes.append(route(i+1))
            links.append(fresh)
            begin = time.perf_counter_ns()
            cold = IndexedLinkSource(nodes, links)
            rebuild.append((time.perf_counter_ns()-begin)/1e6)
            begin = time.perf_counter_ns()
            accepted = index.apply_batch([route(i+1)], [fresh])
            delta.append((time.perf_counter_ns()-begin)/1e6)
            assert accepted == (fresh,)
        assert index.stats()['records'] == len(links)
        assert cold is not None
        assert cold.incident_page(nodes[-2], 0, 3).links == index.snapshot().incident_page(nodes[-2], 0, 3).links
        results.append({
            'base_links': count, 'samples': len(delta),
            'rebuild_median_ms': round(statistics.median(rebuild), 6),
            'incremental_delta_median_ms': round(statistics.median(delta), 6),
            'limitations': 'Index component only; excludes canonical persistence, coalescer, output fsync, host/read latency and concurrent load.',
        })
    return results


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', required=True, type=Path, help='New directory below an explicit existing scratch parent')
    parser.add_argument('--profile', action='store_true', help='Also measure warm delta versus full in-memory reindex, never live state')
    args = parser.parse_args(argv)
    try:
        args.output_dir.mkdir(mode=0o700, exist_ok=False)
        results = execute(args.output_dir)
        results['python'] = platform.python_version()
        if args.profile:
            results['index_profile'] = profile_index()
        write_checkpoint(args.output_dir / 'results.json', results)
    except (OSError, ValueError, RuntimeError) as exc:
        parser.exit(2, f'neutral probe stopped ({type(exc).__name__}); existing output not replaced\n')
    print(json.dumps({'output': str(args.output_dir), **results}, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
