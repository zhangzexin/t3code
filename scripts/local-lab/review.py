"""Offline reviewer tool. No signing key, daemon, hook, model, or network client."""
import argparse
import datetime as dt
import json
from pathlib import Path
import sys
from approved import Reviewer, approval, compile_kc, render, require


def unique(items):
    out = {}
    for name, value in items:
        require(name not in out, 'duplicate JSON field')
        out[name] = value
    return out


def review(binding, proposal, signature=None):
    writer = Reviewer(Path(binding['repo']), binding['project'], binding['key'], Path(binding['kc']))
    require(set(proposal) == {'project', 'parent', 'cards'} and proposal['project'] == writer.project
            and proposal['parent'] == writer.head(), 'wrong project or stale proposal')
    parent, cards = proposal['parent'], proposal['cards']
    if signature is not None:
        return writer.publish(cards, parent, signature).encode()
    files = render(writer.project, cards, dt.datetime.now(dt.UTC).date())
    compile_kc(writer.kc, files, cards[0]['name'])
    for name in sorted(files):
        print(name, files[name].decode(), sep='\n', file=sys.stderr)
    return approval(writer.project, parent, files)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('binding', type=Path)
    parser.add_argument('proposal', type=Path)
    parser.add_argument('--signature', type=Path, help='Publish after external approval')
    args = parser.parse_args()
    for path in (args.binding, args.proposal, args.signature):
        if path is not None:
            require(path.is_file() and not path.is_symlink() and path.stat().st_size <= 65536,
                    'expected a small regular file')
    sys.stdout.buffer.write(review(json.loads(args.binding.read_bytes(), object_pairs_hook=unique),
                                   json.loads(args.proposal.read_bytes(), object_pairs_hook=unique),
                                   args.signature.read_bytes() if args.signature else None))
