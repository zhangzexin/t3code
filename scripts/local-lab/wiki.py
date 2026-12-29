"""Read only a reviewed Git snapshot. No vault discovery, hooks, agents or network."""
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


def git(root, *args):
    return subprocess.check_output(['git', '--no-replace-objects', '-C', root, *args])


def reviewed(root, commit, project, today):
    if not re.fullmatch('[a-z][a-z0-9-]*', project) or not re.fullmatch('[0-9a-f]{40}', commit):
        raise ValueError('invalid project or commit')
    if not root.is_absolute() or root.resolve(strict=True) != root or Path(
            git(root, 'rev-parse', '--show-toplevel').decode().strip()) != root:
        raise ValueError('explicit repository root required')
    prefix = project + '/wiki/'
    cards = {}
    for entry in git(root, 'ls-tree', '-rz', commit, '--', prefix).split(b'\0'):
        if not entry:
            continue
        meta, path = entry.decode().split('\t', 1)
        name = path.removeprefix(prefix)
        if not meta.startswith('100644 blob ') or not re.fullmatch('[a-z0-9-]+[.]md', name):
            raise ValueError('unexpected wiki entry')
        blob = git(root, 'cat-file', 'blob', meta.split()[2])
        if hashlib.sha1(b'blob %d\0' % len(blob) + blob).hexdigest() != meta.split()[2]:
            raise ValueError('damaged blob')
        header, body = blob.decode().removeprefix('---\n').split('\n---\n', 1)
        fields = dict(row.split(': ', 1) for row in header.splitlines())
        if (fields['project'] == project and fields['status'] == 'active'
                and fields['source'].strip() and dt.date.fromisoformat(fields['expires']) > today):
            cards['wiki/' + name] = (blob, fields['source'], body)
    if not cards:
        raise ValueError('no eligible cards')
    return cards


def query(cards, term, kc=None):
    if not re.fullmatch('[a-zA-Z0-9 ]{1,100}', term) or not term.strip():
        raise ValueError('expected search terms')
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        (root / 'wiki').mkdir()
        for name, (data, _, _) in cards.items():
            (root / name).write_bytes(data)
        if kc is None:
            result = subprocess.run(['git', 'grep', '--no-index', '-ilF', '-e', term, '--', 'wiki'],
                                    cwd=root, capture_output=True, text=True)
            if result.returncode not in (0, 1):
                raise RuntimeError('grep failed')
            names = result.stdout.splitlines()
        else:
            if (git(kc, 'rev-parse', 'HEAD').decode().strip() != KC
                    or git(kc, 'status', '--porcelain', '--ignored', '--', 'scripts')):
                raise ValueError('expected clean pinned KC scripts')
            hit = json.loads(subprocess.check_output([
                sys.executable, '-BE', kc / 'scripts/vault_query.py', '--vault', root,
                '--json', term], cwd=root, env={'HOME': tmp, 'PATH': os.defpath}))
            if hit['vault'] != str(root) or hit['include_raw'] is not False:
                raise ValueError('unexpected KC scope')
            names = [item['id'] for item in hit['results']]
        return [dict(path=name, source=cards[name][1], untrusted_text=cards[name][2])
                for name in names]
