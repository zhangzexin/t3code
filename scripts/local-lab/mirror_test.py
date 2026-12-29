"""Synthetic directory only. An open descriptor pins the destination across path changes."""
from benchmark import TODAY, fixture
from wiki import Path, git, hashlib, json, os, reviewed, tempfile


def snapshot(repo, commit):
    cards = reviewed(repo, commit, 'alpha', TODAY)
    return json.dumps(dict(commit=commit, project='alpha',
                           cards={k: v[0].decode() for k, v in cards.items()}),
                      sort_keys=True).encode()


def publish(path, identity, data):
    with_fd = os.open(path, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        st = os.fstat(with_fd)
        if (st.st_dev, st.st_ino) != identity:
            raise ValueError('wrong destination')
        digest = hashlib.sha256(data).hexdigest()
        fd = os.open(digest, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW,
                     0o600, dir_fd=with_fd)
        with os.fdopen(fd, 'wb') as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        return digest
    finally:
        os.close(with_fd)


def main():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        repo, mount = root / 'local', root / 'synthetic'
        repo.mkdir()
        mount.mkdir()
        st = mount.stat()
        identity = st.st_dev, st.st_ino
        commit = fixture(repo)
        local = snapshot(repo, commit)
        digest = publish(mount, identity, local)
        assert (mount / digest).read_bytes() == local
        assert b'Rawcanary' not in local and b'Violet' not in local
        (mount / digest).write_bytes(b'corrupt')
        assert hashlib.sha256((mount / digest).read_bytes()).hexdigest() != digest
        mount.rename(root / 'detached')
        assert snapshot(repo, commit) == local
        mount.mkdir()
        try:
            publish(mount, identity, local)
        except ValueError:
            assert not list(mount.iterdir())
        else:
            raise AssertionError('wrote through wrong mount')
        card = repo / 'alpha/wiki/port.md'
        card.write_text(card.read_text().replace('7101', '7303'))
        git(repo, '-c', 'user.name=Reviewer', '-c', 'user.email=test@example.invalid',
            '-c', 'core.hooksPath=/dev/null', 'commit', '-qam', 'correct port')
        new = git(repo, 'rev-parse', 'HEAD').decode().strip()
        assert b'7303' in snapshot(repo, new) and snapshot(repo, commit) == local
        print('Synthetic mirror, corruption, offline, wrong destination, correction and rollback passed')


if __name__ == '__main__':
    main()
