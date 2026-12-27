"""Neutral POSIX process-crash proof. Explicit NEW output only; no live discovery."""
from dataclasses import asdict
import argparse
import hashlib
import json
import os
from pathlib import Path
import select
import signal
import subprocess
import sys

from mnion.branch_recovery import DurableBranchWork
from mnion.branch_work import DirectoryCandidateSink
from mnion.connections import MnionConnection


MARKER = {'format': 1, 'kind': 'neutral-branch-recovery-probe'}
PHASES = ('source', 'pending', 'output')


def route(n):
    return f'review_{n:032x}:mnion:1'


def edge(n):
    return MnionConnection(id=f'connection_{n:032x}', source_review_id=route(n),
        target_review_id=route(n+1), relation_kind='continues',
        relation_summary=f'Neutral retained ground {n}. \u2028 \u2029',
        created_at='2026-01-01T00:00:00+00:00', created_by='agent')


def encoded(records):
    return b''.join(json.dumps(asdict(x), ensure_ascii=False).encode()+b'\n' for x in records)


def save(path, data):
    with path.open('x', encoding='utf-8') as stream:
        json.dump(data, stream, ensure_ascii=False, sort_keys=True, indent=2)
        stream.write('\n')
        stream.flush()
        os.fsync(stream.fileno())


def owned_fixture(path):
    if path.is_symlink() or not path.is_dir():
        raise ValueError('Use an existing owned neutral fixture directory')
    if json.loads((path/'fixture.json').read_text()) != MARKER:
        raise ValueError('Unknown fixture marker; preserve existing bytes')
    source = path/'source.jsonl'
    if source.is_symlink() or source.stat().st_nlink != 1:
        raise ValueError('Source must be a standalone neutral fixture')
    return source


def open_work(root, source):
    return DurableBranchWork.open(root, source_path=source, scopes=[route(1)])


def recovered(work):
    for _ in range(1000):
        if work.recover(max_events=2)['ready']:
            return
    raise AssertionError('Explicit replay ceiling exhausted')


def drain(work, sink, budget):
    outcomes = []
    for _ in range(1000):
        if not work.status()['pending_links']:
            return outcomes
        value = work.step(sink, budget=budget)
        assert value['status'] != 'failed', value
        assert value['work_used'] <= budget
        outcomes.append(value)
    raise AssertionError('Explicit local work ceiling exhausted')


def wait_to_be_killed(phase, **data):
    print(json.dumps({'phase': phase, **data}), flush=True)
    sys.stdin.buffer.read(1)  # Parent owns this pipe and kills only this child.
    raise RuntimeError('A crash fixture must not proceed past its boundary')


def worker(path, phase):
    source = owned_fixture(path)
    work = open_work(path/'work', source)
    recovered(work)
    sink = DirectoryCandidateSink(path/'output')
    if phase == 'source':
        assert source.read_bytes() == b''
        with source.open('ab') as stream:
            stream.write(encoded([edge(1)]))
            stream.flush()
            os.fsync(stream.fileno())
        wait_to_be_killed(phase, work_used=0)
    elif phase == 'pending':
        work.reconcile()
        value = work.step(sink, budget=3)
        assert value['status'] == 'pending', value
        wait_to_be_killed(phase, work_used=value['work_used'])
    elif phase == 'output':
        work.reconcile()
        def accepted_before_ack(key, packet):
            assert sink(key, packet) is True
            wait_to_be_killed(phase, work_used=packet['candidate']['work_used'], key=key)
        work.step(accepted_before_ack, budget=32)
    else:
        for _ in range(1000):
            if not work.status()['source_bytes_pending']:
                break
            assert work.reconcile()['ingested_rows'] > 0
        else:
            raise AssertionError('Intake ceiling exhausted')
        outcomes = drain(work, sink, 3)
        save(path/'recovered.json', {'outcomes': outcomes, 'final': work.status()})


def isolated_env(path):
    return {'PATH': os.environ.get('PATH', ''), 'LANG': 'C.UTF-8',
            'PYTHONPATH': str(Path(__file__).resolve().parents[3]/'src'),
            'PYTHONDONTWRITEBYTECODE': '1', 'PYTHONUNBUFFERED': '1',
            'HOME': str(path/'home'), 'XDG_STATE_HOME': str(path/'xdg-state'),
            'XDG_CONFIG_HOME': str(path/'xdg-config'), 'MNEME_STATE_DIR': str(path/'default-state'),
            'MNEME_CONFIG': str(path/'unused-config.toml'), 'TMPDIR': str(path)}


def candidate_bytes(path):
    return {p.name: p.read_bytes() for p in path.glob('candidate_*.json')}


def run_case(path, phase, python):
    path.mkdir(mode=0o700)
    save(path/'fixture.json', MARKER)
    source = path/'source.jsonl'
    records = [edge(i) for i in range(1, (1 if phase == 'source' else 10)+1)]
    with source.open('xb') as stream:
        stream.write(b'' if phase == 'source' else encoded(records))
        stream.flush()
        os.fsync(stream.fileno())
    (path/'output').mkdir()
    (path/'baseline-output').mkdir()
    (path/'default-state').mkdir()
    canary = path/'default-state'/'canary'
    canary.write_bytes(b'neutral default-state canary: preserve')
    canary_before = canary.read_bytes()
    DurableBranchWork.create(path/'work', source_path=source, scopes=[route(1)], identity='1'*32)
    command = [python, '-B', str(Path(__file__).resolve()), '--fixture-dir', str(path), '--worker']
    proc = subprocess.Popen([*command, phase], cwd=path, env=isolated_env(path),
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True)
    assert proc.stdin is not None and proc.stdout is not None and proc.stderr is not None
    try:
        assert proc.pid != os.getpid() and proc.poll() is None
        assert select.select([proc.stdout], [], [], 20)[0], 'Child did not reach boundary'
        line = proc.stdout.readline()
        if not line:
            raise AssertionError('Child stopped before boundary: '+proc.stderr.read(8000))
        marker = json.loads(line)
        assert marker['phase'] == phase and proc.poll() is None
        proc.kill()
        code = proc.wait(timeout=10)
        assert code == -signal.SIGKILL, code
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=10)
        for stream in (proc.stdin, proc.stdout, proc.stderr):
            stream.close()
    source_before = source.read_bytes()
    assert source_before == encoded(records)
    before = candidate_bytes(path/'output')
    before_ids = {p.name: (p.stat().st_ino, p.stat().st_mtime_ns)
                  for p in (path/'output').glob('candidate_*.json')}
    result = subprocess.run([*command, 'recover'], cwd=path, env=isolated_env(path),
                            text=True, capture_output=True, timeout=30)
    assert result.returncode == 0, result.stderr
    recovery = json.loads((path/'recovered.json').read_text())
    baseline = DurableBranchWork.create(path/'baseline', source_path=source,
                scopes=[route(1)], identity='1'*32)
    baseline.reconcile()
    baseline_outcomes = drain(baseline, DirectoryCandidateSink(path/'baseline-output'),
                              32 if phase == 'output' else 3)
    current = candidate_bytes(path/'output')
    assert current == candidate_bytes(path/'baseline-output')
    assert len(current) == 1
    packet = json.loads(next(iter(current.values())))
    assert packet['candidate']['links'] == [asdict(x) for x in records]
    recovery_work = sum(x['work_used'] for x in recovery['outcomes'])
    assert marker['work_used']+recovery_work == sum(x['work_used'] for x in baseline_outcomes)
    if phase == 'output':
        assert current == before and recovery_work == 0
        assert before_ids == {p.name: (p.stat().st_ino, p.stat().st_mtime_ns)
                              for p in (path/'output').glob('candidate_*.json')}
    # Independent reopen after ack: no duplicate output or extra idle receipt.
    reopened = open_work(path/'work', source)
    recovered(reopened)
    assert reopened.status()['pending_links'] == 0
    for record in records:
        assert reopened.snapshot().connection(record.id) == record
    log_before = {p.name:p.read_bytes() for p in (path/'work'/'records').iterdir()}
    assert reopened.reconcile()['ingested_rows'] == 0
    assert reopened.step(DirectoryCandidateSink(path/'output'))['status'] == 'idle'
    assert log_before == {p.name:p.read_bytes() for p in (path/'work'/'records').iterdir()}
    assert source.read_bytes() == source_before and canary.read_bytes() == canary_before
    return {'killed_returncode': code, 'candidate_bytes_match_baseline': True,
            'graph_inspection_units_match_baseline': True,
            'source_unchanged_after_recovery': True, 'default_canary_unchanged': True,
            'final_pending_links': recovery['final']['pending_links'],
            'candidate_files': len(current), 'child_graph_work': marker['work_used'],
            'recovery_graph_work': recovery_work,
            'accepted_file_bytes_preserved': current == before if phase == 'output' else None,
            'candidate_sha256': {name:hashlib.sha256(raw).hexdigest() for name,raw in current.items()}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', type=Path)
    parser.add_argument('--case', choices=(*PHASES, 'all'), default='all')
    parser.add_argument('--worker-python', default=sys.executable)
    parser.add_argument('--worker', choices=(*PHASES, 'recover'))
    parser.add_argument('--fixture-dir', type=Path)
    args = parser.parse_args()
    if args.worker:
        if args.fixture_dir is None or args.output_dir is not None:
            parser.error('Worker requires only an explicit owned fixture directory')
        worker(args.fixture_dir.resolve(), args.worker)
    else:
        if args.output_dir is None or args.fixture_dir is not None:
            parser.error('Proof requires an explicit NEW output directory')
        if args.output_dir.exists() or args.output_dir.is_symlink():
            raise FileExistsError('Refuse to replace an existing proof namespace')
        root = args.output_dir.absolute()
        root.mkdir(mode=0o700)
        cases = PHASES if args.case == 'all' else (args.case,)
        result = {'format':1, 'scope':'neutral offline POSIX process-crash proof',
                  'parent_python':sys.version.split()[0], 'cases':{}}
        for phase in cases:
            result['cases'][phase] = run_case(root/phase, phase, args.worker_python)
        save(root/'results.json', result)
        print(json.dumps(result, sort_keys=True))


if __name__ == '__main__':
    main()
