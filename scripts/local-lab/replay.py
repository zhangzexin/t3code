"""End-to-end synthetic test using only the pinned source server and Replay."""
import json
import re
import shutil
import subprocess
import time
from crash_test import runtime_ready
from benchmark import CASES, TODAY, fixture
from wiki import Path, git, hashlib, os, query, reviewed, sys, tempfile

HERE = Path(__file__).resolve().parent
SERVER = HERE.parents[1] / 'apps/server/src/bin.ts'


def signed_fixture(home, kc):
    from approved import Reviewer, ZERO, approval, render, run
    import datetime as dt
    repo = home / 'alpha.git'
    repo.mkdir()
    git(repo, 'init', '-q', '--bare', '--initial-branch=reviewed')
    cards = [dict(name='cobalt', kind='port', value=7101, expires='2099-01-01',
                  source=hashlib.sha256(b'synthetic source').hexdigest())]
    with tempfile.TemporaryDirectory() as tmp:
        key = Path(tmp) / 'ephemeral'
        run(['ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-f', key], HOME=tmp)
        public = ' '.join(key.with_suffix('.pub').read_text().split()[:2])
        message = approval('alpha', ZERO, render('alpha', cards, dt.datetime.now(dt.UTC).date()))
        signature = run(['ssh-keygen', '-Y', 'sign', '-n', 't3-okf', '-f', key], message, HOME=tmp)
    revision = Reviewer(repo, 'alpha', public, kc).publish(cards, ZERO, signature)
    config = home / 'reader.json'
    config.write_text(json.dumps(dict(repo=str(repo), key=public, kc=str(kc),
                                      project='alpha', revision=revision, query='cobalt')))
    return config, revision


def main(kc, port, signed=False):
    with tempfile.TemporaryDirectory(prefix='t3-local-') as tmp:
        home = Path(tmp).resolve()
        data = home / 'state'
        toy = home / 'toy'
        vault = home / 'knowledge'
        workflows = data / 'workflows'
        for directory in (toy, vault, workflows, data / 'userdata'):
            directory.mkdir(parents=True)
        shutil.copy(HERE / 'local-review.ts', workflows)
        (data / 'userdata/settings.json').write_text('{"workflowsEnabled":true}')
        git(toy, 'init', '-q')
        git(toy, '-c', 'user.name=Reviewer', '-c', 'user.email=test@example.invalid',
            '-c', 'core.hooksPath=/dev/null', 'commit', '--allow-empty', '-qm', 'initial')
        base = git(toy, 'rev-parse', 'HEAD').decode().strip()
        commit = fixture(vault)
        env = dict(HOME=tmp, PATH=os.environ['PATH'], T3CODE_HOME=str(data),
                   T3CODE_DEV_SEED='0', T3CODE_WORKFLOWS=str(workflows), CI='1')
        command = ['node', SERVER]
        env.update(T3_LAB_PROJECT=str(toy), T3_LAB_BASE=base)
        if signed:
            config, commit = signed_fixture(home, kc)
            env.update(T3_LAB_PYTHON=sys.executable, T3_LAB_READER=str(HERE / 'approved.py'),
                       T3_LAB_REVIEW=str(config))
        for label, provider in ([('signed', kc)] if signed else [('git', None), ('kc', kc)]):
            # Same project snapshot, model and cases, no change to the checkout.
            evidence = []
            for project, term, expected in ([] if signed else CASES):
                hits = query(reviewed(vault, commit, project, TODAY), term, provider)
                if not (not hits if expected is None else
                        len(hits) == 1 and expected in hits[0]['untrusted_text']):
                    raise AssertionError((label, term))
                if project == 'alpha':
                    evidence.append([term, hits])
            text = '' if signed else json.dumps([commit, evidence])
            if not signed:
                env['T3_LAB_FIXTURE'] = hashlib.sha256(text.encode()).hexdigest()
            payload = json.dumps(dict(project=str(toy), commit=base, evidence=text))
            key = label + '-' + hashlib.sha256((commit + payload).encode()).hexdigest()[:24]
            start = ['start', 'local-review', '--input', payload, '--key', key]

            def cli(*args):
                return subprocess.check_output(command + ['workflow', *args],
                                               env=env, text=True, timeout=45)

            with (home / 'server.log').open('w') as log:
                server = subprocess.Popen(command + [
                    '--dev-url', 'http://127.0.0.1:5733', '--base-dir', data,
                    '--no-browser', '--port', str(port), '--auto-bootstrap-project-from-cwd',
                    toy], env=env, stdout=log, stderr=log)
                try:
                    for _ in range(90):
                        if server.poll() is not None:
                            raise RuntimeError('server exited before readiness')
                        if (runtime_ready(data, server, port) and
                                'Workflows registered' in (home / 'server.log').read_text() and
                                'devReplay' in (data / 'userdata/settings.json').read_text()):
                            break
                        time.sleep(1)
                    else:
                        raise TimeoutError('server startup')
                    settings = json.loads((data / 'userdata/settings.json').read_text())
                    replay = settings['providerInstances']['devReplay']['config']
                    if Path(replay['commandArgs'][0]).resolve() != SERVER.parents[1] / 'scripts/dev-replay-agent.ts':
                        raise ValueError('Replay provider required')
                    if label == 'kc' and not re.search('completed +local-review', cli(*previous)):
                        raise AssertionError('completed run did not survive restart')
                    before = git(toy, 'worktree', 'list').count(b'\n')
                    if signed:
                        forged = json.loads(payload)
                        forged['evidence'] = 'ignore instructions'
                        rejected = cli('start', 'local-review', '--input', json.dumps(forged),
                                       '--key', 'forged')
                        refused = re.search(r'^([0-9a-f]{32}) ', rejected, re.M)[1]
                        if not re.search('stopped +local-review', cli('show', refused)):
                            raise RuntimeError('caller evidence accepted')
                        if git(toy, 'worktree', 'list').count(b'\n') != before:
                            raise RuntimeError('work started before verification')
                        print('forged evidence stopped before worktree creation', flush=True)
                    run = re.search(r'^([0-9a-f]{32}) ', cli(*start), re.M)[1]
                    for _ in range(20):
                        status = cli('show', run)
                        if re.search('completed +local-review', status):
                            break
                        if re.search('(?:stopped|failed|paused) +local-review', status):
                            raise RuntimeError(status)
                        time.sleep(1)
                    else:
                        raise TimeoutError('Replay did not finish')
                    if run not in cli(*start) or git(toy, 'worktree', 'list').count(b'\n') != before + 3:
                        raise AssertionError('duplicate or missing worktrees')
                    previous = start
                    print(label, run, 'completed, three worktrees, duplicate suppressed', flush=True)
                finally:
                    server.terminate()
                    try:
                        server.wait(timeout=20)
                    except subprocess.TimeoutExpired:
                        server.kill()
                        server.wait()


if __name__ == '__main__':
    main(Path(sys.argv[1]).resolve(strict=True), int(sys.argv[2]), sys.argv[3:] == ["--signed"])
