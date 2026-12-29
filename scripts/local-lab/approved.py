"""Local reviewer boundary. Only trusted launch code supplies the repository, key and project."""
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

KC = 'd79386923d6ada7de9c1deb3a5ae93e5a688bd59'

ZERO = '0' * 40
REF = 'refs/heads/reviewed'
NAME = r'[a-z][a-z0-9-]{0,47}'
KINDS = {'port': (1, 65535), 'retention-days': (1, 3650), 'release': (0, 999999)}
ENV = dict(PATH=os.defpath, GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull,
           GIT_NO_REPLACE_OBJECTS='1', GIT_TERMINAL_PROMPT='0', LC_ALL='C')


def require(ok, message):
    if not ok:
        raise ValueError(message)


def run(cmd, data=b'', **env):
    return subprocess.run(cmd, input=data, capture_output=True, check=True, timeout=30,
                          env={**ENV, **env}).stdout


def git(repo, *args, data=b'', **env):
    return run(['git', '-c', 'core.hooksPath=/dev/null', '-c', 'commit.gpgSign=false',
                '-C', repo, *args], data, **env)


def directory(path):
    require(path.is_absolute() and path.resolve(strict=True) == path and path.is_dir(),
            'explicit canonical directory required')


def canonical(data):
    return json.dumps(data, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def render(project, cards, day):
    """Closed fact grammar. Free text never becomes a note or agent instruction."""
    require(type(project) is str and re.fullmatch(NAME, project) and type(cards) is list and 0 < len(cards) <= 128,
            'invalid project or batch')
    files = {}
    for card in cards:
        require(type(card) is dict and set(card) == {'name', 'kind', 'value', 'source', 'expires'},
                'unexpected fact fields')
        name, kind, value, source, expires = (card[k] for k in
                                             ('name', 'kind', 'value', 'source', 'expires'))
        require(all(type(v) is str for v in (name, kind, source, expires)), 'invalid fields')
        require(re.fullmatch(NAME, name) and name not in ('index', 'log', 'purpose')
                and kind in KINDS and type(value) is int and KINDS[kind][0] <= value <= KINDS[kind][1],
                'invalid fact')
        require(re.fullmatch(r'[0-9a-f]{64}', source), 'expected source SHA-256')
        require(re.fullmatch(r'\d{4}-\d{2}-\d{2}', expires) and dt.date.fromisoformat(expires) > day,
                'expired or invalid date')
        path = f'wiki/{name}.md'
        require(path not in files, 'duplicate fact')
        files[path] = (f'---\ntitle: "{name}"\ntype: concept\nstatus: stable\n'
                       f'description: "{project} {kind}"\nsources:\n  - id: evidence\n'
                       f'    resource: "urn:sha256:{source}"\nstale_after: "{expires}"\n'
                       f'x-kc-project: "{project}"\n---\n# {name}\n\n{kind} = {value}\n').encode()
    links = ''.join(f'- [{Path(p).stem}]({p})\n' for p in sorted(files))
    files['index.md'] = (f'---\nokf_version: "0.3"\ntitle: "{project}"\n'
                         f'description: "Reviewed local facts"\n---\n# {project}\n\n'
                         '[Wiki](wiki/index.md)  [History](log.md)\n\n' + links).encode()
    files['wiki/index.md'] = ('# Wiki\n\n' + links.replace('](wiki/', '](')).encode()
    files['log.md'] = f'## {day}\n\nReviewed snapshot for {project}.\n'.encode()
    return files


def validate_snapshot(project, files, today):
    # Reconstruct the closed grammar even for an externally signed Git object.
    require("log.md" in files, "missing history")
    stamp = re.match(rb"## ([0-9-]+)\n", files["log.md"])
    require(stamp, "missing approval date")
    date = dt.date.fromisoformat(stamp[1].decode())
    require(date <= today, "future revision")
    cards = []
    for path, data in files.items():
        if not path.startswith('wiki/') or path == 'wiki/index.md':
            continue
        source = re.search(rb'resource: "urn:sha256:([0-9a-f]{64})"', data)
        expiry = re.search(rb'^stale_after: "([0-9-]+)"$', data, re.M)
        fact = re.search(rb'^([a-z-]+) = ([0-9]+)$', data, re.M)
        require(source and expiry and fact, 'invalid signed note')
        require(dt.date.fromisoformat(expiry[1].decode()) > today, 'expired snapshot')
        cards.append(dict(name=Path(path).stem, source=source[1].decode(), expires=expiry[1].decode(),
                          kind=fact[1].decode(), value=int(fact[2])))
    require(render(project, cards, date) == files, 'noncanonical or injected content')


def approval(project, parent, files):
    require(re.fullmatch('[0-9a-f]{40}', parent), 'invalid parent')
    return canonical(dict(project=project, parent=parent, format='t3-okf-1',
                          files={k: hashlib.sha256(v).hexdigest() for k, v in files.items()}))


def compile_kc(kc, files, term):
    directory(kc)
    require(git(kc, 'rev-parse', 'HEAD').decode().strip() == KC, 'unexpected compiler')
    require(re.fullmatch(NAME, term), 'invalid query')
    require({'index.md', 'log.md', 'wiki/index.md'} < files.keys() and
            all(p in ('index.md', 'log.md') or re.fullmatch('wiki/' + NAME + r'\.md', p)
                for p in files), 'unexpected path')
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp).resolve()
        root = home / 'bundle'
        (root / 'wiki').mkdir(parents=True)
        for path, content in files.items():
            (root / path).write_bytes(content)
        # Read tracked Python modules from the pinned object, never from a mutable checkout.
        code = home / 'scripts'
        code.mkdir()
        for path in git(kc, 'ls-tree', '--name-only', KC + ':scripts').decode().splitlines():
            if re.fullmatch(r'[a-z_]+\.py', path):
                (code / path).write_bytes(git(kc, 'show', KC + ':scripts/' + path))

        def invoke(tool, *args):
            cmd = [sys.executable, '-BEs', code / (tool + '.py'), '--json', *args]
            try:
                output = run(cmd, HOME=tmp, OKF_PATTERNS_PATH=str(home / 'absent'))
            except subprocess.CalledProcessError as exc:
                raise ValueError((tool, exc.stdout[:1200], exc.stderr[:300])) from exc
            return json.loads(output)

        lint = invoke('vault_lint', '--strict', '--strict-drift', root)
        require(lint['vault_path'] == str(root) and lint['bundle_okf_version'] == '0.3'
                and lint['strict_drift_passed'] and lint['total_wiki_notes'] == len(files)-3,
                'OKF validation failed')
        graph = invoke('vault_graph', root)
        ids = {node['id'] for node in graph['nodes']}
        require(ids <= files.keys() and files.keys() - {'index.md', 'wiki/index.md', 'log.md'} <= ids,
                'unexpected graph scope')
        hits = invoke('vault_query', '--vault', root, term)
        require(hits['vault'] == str(root) and hits['include_raw'] is False, 'unexpected scope')
        names = [item['id'] for item in hits['results']]
        require(set(names) <= files.keys(), 'out-of-scope hit')
        return {'nodes': sorted(ids), 'hits': [n for n in names if n != 'wiki/index.md']}


class Reviewer:
    def __init__(self, repo, project, public_key, kc):
        directory(repo)
        require(re.fullmatch(NAME, project) and re.fullmatch(r'ssh-ed25519 [A-Za-z0-9+/=]+', public_key),
                'invalid trust config')
        require(git(repo, 'rev-parse', '--is-bare-repository') == b'true\n'
                and Path(git(repo, 'rev-parse', '--absolute-git-dir').decode().strip()) == repo,
                'expected isolated bare repository')
        self.repo, self.project, self.public_key, self.kc = repo, project, public_key, kc

    def head(self):
        directory(self.repo)
        return git(self.repo, 'for-each-ref', '--format=%(objectname)', REF).decode().strip() or ZERO

    def verify(self, files, parent, signature):
        message = approval(self.project, parent, files)
        with tempfile.TemporaryDirectory() as tmp:
            allowed, sig = Path(tmp) / 'allowed', Path(tmp) / 'approval.sig'
            allowed.write_text('reviewer ' + self.public_key + '\n')
            sig.write_bytes(signature)
            run(['ssh-keygen', '-Y', 'verify', '-f', allowed, '-I', 'reviewer',
                 '-n', 't3-okf', '-s', sig], message, HOME=tmp)

    def publish(self, cards, parent, signature):
        require(parent == self.head(), 'stale proposal')
        files = render(self.project, cards, dt.datetime.now(dt.UTC).date())
        self.verify(files, parent, signature)
        validate_snapshot(self.project, files, dt.datetime.now(dt.UTC).date())
        compile_kc(self.kc, files, cards[0]['name'])
        with tempfile.TemporaryDirectory() as tmp:
            index = str(Path(tmp) / 'index')
            for path, data in files.items():
                blob = git(self.repo, 'hash-object', '-w', '--stdin', data=data).decode().strip()
                git(self.repo, 'update-index', '--add', '--cacheinfo', '100644', blob, path,
                    GIT_INDEX_FILE=index)
            tree = git(self.repo, 'write-tree', GIT_INDEX_FILE=index).decode().strip()
            parents = [] if parent == ZERO else ['-p', parent]
            ident = {'GIT_' + role + '_' + field: value for role in ('AUTHOR', 'COMMITTER')
                     for field, value in [('NAME', 'Reviewer'), ('EMAIL', 'local@example.invalid')]}
            commit = git(self.repo, 'commit-tree', tree, *parents, data=signature, **ident).decode().strip()
            git(self.repo, 'update-ref', REF, commit, parent)
            return commit

    def read(self, commit, term):
        require(re.fullmatch('[0-9a-f]{40}', commit) and commit != ZERO and commit == self.head(), 'expected pinned active revision')
        git(self.repo, 'fsck', '--strict', '--no-reflogs', '--no-dangling', commit)
        row = git(self.repo, 'rev-list', '--parents', '-1', commit).decode().split()
        require(len(row) in (1, 2), 'unexpected merge')
        files = {}
        for entry in git(self.repo, 'ls-tree', '-rz', commit).split(b'\0'):
            if not entry:
                continue
            meta, path = entry.decode().split('\t', 1)
            require(meta.startswith('100644 blob '), 'non-regular entry')
            files[path] = git(self.repo, 'cat-file', 'blob', meta.split()[2])
        signature = git(self.repo, 'cat-file', 'commit', commit).split(b'\n\n', 1)[1]
        self.verify(files, row[1] if len(row) == 2 else ZERO, signature)
        validate_snapshot(self.project, files, dt.datetime.now(dt.UTC).date())
        result = compile_kc(self.kc, files, term)
        return dict(commit=commit, nodes=result['nodes'], evidence=[
            dict(path=p, untrusted_markdown=files[p].decode()) for p in result['hits']])


if __name__ == '__main__':
    # Read-only entry. All bindings are inherited from the isolated, trusted launcher.
    config = json.loads(Path(sys.argv[1]).read_bytes())
    reader = Reviewer(Path(config['repo']), config['project'], config['key'], Path(config['kc']))
    result = reader.read(config['revision'], config['query'])
    require(result['evidence'], 'empty result')
    print(canonical(result).decode())
