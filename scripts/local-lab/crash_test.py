"""Kill only the disposable server we spawn. No provider or external writes."""
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

HERE = Path(__file__).resolve().parent
CMD = ['node', HERE.parents[1] / 'apps/server/src/bin.ts']


def until(check, seconds=60):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        value = check()
        if value:
            return value
        time.sleep(.25)
    raise TimeoutError(check.__name__)


def runtime_ready(data, proc, port):
    # The workflow CLI discovers the live server from this atomic state file, not its log.
    try:
        state = json.loads((data / 'userdata/server-runtime.json').read_bytes())
    except FileNotFoundError:
        return False
    if state['pid'] != proc.pid:
        return False
    if state['origin'] != f'http://127.0.0.1:{port}' or state.get('connectTunnel'):
        raise RuntimeError('unexpected runtime endpoint')
    return True


def probe(home, port):
    data = home / 'state'
    workflows = data / 'workflows'
    workflows.mkdir(parents=True)
    shutil.copy(HERE / 'crash-probe.ts', workflows)
    (data / 'userdata').mkdir()
    (data / 'userdata/settings.json').write_text('{"workflowsEnabled":true}')
    env = dict(HOME=str(home), PATH=os.environ['PATH'], CI='1', T3CODE_DEV_SEED='0',
               T3CODE_HOME=str(data), T3CODE_WORKFLOWS=str(workflows))
    db = sqlite3.connect(data / 'probe.sqlite', isolation_level=None)
    db.executescript('''CREATE TABLE checkpoints(id TEXT NOT NULL);
        CREATE TABLE tries(id TEXT PRIMARY KEY,n INTEGER);
        CREATE TABLE effects(id TEXT PRIMARY KEY);
        CREATE TABLE finishes(id TEXT PRIMARY KEY);''')

    @contextmanager
    def launch():
        log = home / 'startup.log'
        with log.open('w') as out:
            proc = subprocess.Popen(CMD + ['--no-browser', '--port', str(port)],
                                    env=env, stdout=out, stderr=out)
            try:
                def ready():
                    if proc.poll() is not None:
                        raise RuntimeError('startup failed')
                    return runtime_ready(data, proc, port) and 'Workflows registered' in log.read_text()
                until(ready)
                yield proc
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=15)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait()

    def cli(*args):
        return subprocess.check_output(CMD + ['workflow', *args], env=env, text=True, timeout=35)

    def start(fail):
        reply = cli('start', 'crash-probe', '--input', json.dumps({'fail': fail}),
                    '--key', 'reject' if fail else 'recover')
        return re.search(r'^([0-9a-f]{32}) ', reply, re.M)[1]

    def stats(key):
        return tuple(db.execute(f'SELECT {expr} FROM {table} WHERE id=?', (key,)).fetchone()[0]
                     for table, expr in [('checkpoints', 'count(*)'), ('tries', 'coalesce(sum(n),0)'),
                                         ('effects', 'count(*)'), ('finishes', 'count(*)')])

    with launch() as proc:
        key = start(False)
        until(lambda: stats(key) == (1, 1, 1, 0))
        proc.kill()
        assert proc.wait(timeout=10) == -9
        print('SIGKILL', key, stats(key), flush=True)
    with launch():
        until(lambda: stats(key)[3] == 1)
        assert start(False) == key
        assert re.search('completed +crash-probe', cli('show', key))
        assert stats(key) == (1, 2, 1, 1)
        print('recovered', key, stats(key), flush=True)
        bad = start(True)
        until(lambda: stats(bad)[1] == 2)
        assert re.search('stopped +crash-probe', cli('show', bad))
        assert start(True) == bad and stats(bad) == (1, 2, 0, 0)
        print('stopped', bad, stats(bad), flush=True)
    db.close()


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('assertions required')
    with tempfile.TemporaryDirectory(prefix='t3-crash-') as tmp:
        probe(Path(tmp).resolve(), int(sys.argv[1]))
