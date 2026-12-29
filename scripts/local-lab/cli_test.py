"""Negative controls at the native CLI. No real home or credential config."""
from crash_test import CMD, Path, os, subprocess, tempfile


def main(home):
    env = dict(HOME=home, T3CODE_HOME=home + '/empty', PATH=os.environ['PATH'], CI='1',
               T3CODE_DEV_SEED='0', T3CODE_RELAY_URL='https://unused.invalid',
               T3CODE_CLERK_PUBLISHABLE_KEY='synthetic', T3CODE_CLERK_CLI_OAUTH_CLIENT_ID='test')
    for args in ['connect', 'up', 'pair', 'service', 'update', '__service-launcher',
                 '__ssh-helper', 'environment', '--dev-url https://unused.invalid', '--host 0.0.0.0', '--lan', '--tailscale-serve']:
        result = subprocess.run(CMD + args.split(), env=env, timeout=45, text=True,
                                capture_output=True, stdin=subprocess.DEVNULL)
        output = result.stderr + result.stdout
        expected = ('public configuration' if args == 'connect' else 'disabled in this local build'
                    if args == '__service-launcher' else 'loopback URL' if args.startswith('--dev-url') else 'ManagedPolicyRefusedError'
                    if args.startswith('--') else 'Unavailable in the local build')
        if result.returncode == 0 or expected not in output:
            raise RuntimeError((args, result.returncode, output[:280]))
        print(args, 'refused', flush=True)


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as tmp:
        main(str(Path(tmp).resolve()))
