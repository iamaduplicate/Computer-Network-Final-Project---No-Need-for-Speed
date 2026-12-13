"""Launch independent, visible Wayland Chrome instances in the requested lanes."""
import argparse
import json
import os
from pathlib import Path
import pwd
import subprocess
import sys
import time
from datetime import datetime


def endpoint(lane):
    result = subprocess.run([
        'sudo', '-n', 'ip', 'netns', 'exec', f'ytv{lane}',
        'curl', '-fsS', '--max-time', '2',
        f'http://127.0.0.1:{9221+lane}/json/version',
    ], capture_output=True, text=True)
    if result.returncode:
        return False
    try:
        return bool(json.loads(result.stdout).get('webSocketDebuggerUrl'))
    except ValueError:
        return False


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--lanes', type=int, choices=(1, 2, 3), default=3)
    lanes = range(1, parser.parse_args().lanes + 1)
    if os.getuid() == 0:
        raise SystemExit('Run this script as your normal Ubuntu desktop user, without sudo.')
    runtime = os.environ.get('XDG_RUNTIME_DIR')
    wayland = os.environ.get('WAYLAND_DISPLAY')
    if not runtime or not wayland:
        raise SystemExit('Run from a terminal in the Ubuntu Wayland desktop session.')
    user = pwd.getpwuid(os.getuid()).pw_name
    subprocess.run(['sudo', '-v'], check=True)
    for lane in lanes:
        subprocess.run(['sudo', '-n', 'ip', 'netns', 'exec', f'ytv{lane}', 'true'], check=True)
    folder = Path('runs/cdp-browsers') / datetime.now().strftime('%Y%m%d_%H%M%S_%f')
    folder.mkdir(parents=True)
    for lane in lanes:
        if endpoint(lane):
            print(f'lane {lane}: existing CDP endpoint responds; reusing it.', flush=True)
            continue
        profile = (folder / f'lane{lane}-profile').resolve()
        profile.mkdir()
        landing = (folder / f'lane{lane}.html').resolve()
        landing.write_text(f'<title>ytlive lane {lane}</title><h1>Lane {lane}</h1>'
                           f'<p>Namespace ytv{lane}, CDP port {9221+lane}</p>')
        cmd = [
            'sudo', '-n', 'ip', 'netns', 'exec', f'ytv{lane}',
            'sudo', '-n', '-u', user, '-H', 'env',
            f'XDG_RUNTIME_DIR={runtime}', f'WAYLAND_DISPLAY={wayland}',
            f'DBUS_SESSION_BUS_ADDRESS=unix:path={runtime}/bus',
            'google-chrome', '--ozone-platform=wayland',
            f'--user-data-dir={profile}', '--remote-debugging-address=127.0.0.1',
            f'--remote-debugging-port={9221+lane}', '--no-first-run',
            '--disable-background-timer-throttling', '--disable-renderer-backgrounding',
            '--disable-backgrounding-occluded-windows', landing.as_uri(),
        ]
        logpath = folder / f'lane{lane}-chrome.log'
        with logpath.open('w') as log:
            # Authenticate in the terminal session, then detach as root before
            # ip netns exec drops privileges back to the desktop user.
            worker = (
                'import json,subprocess,sys; '
                'p=subprocess.Popen(json.loads(sys.argv[1]), '
                'stdin=subprocess.DEVNULL,start_new_session=True); '
                'print("Chrome supervisor PID:",p.pid,flush=True)'
            )
            result = subprocess.run(
                ['sudo', '-n', sys.executable, '-c', worker, json.dumps(cmd[2:])],
                stdin=subprocess.DEVNULL, stdout=log, stderr=log,
            )
        if result.returncode:
            raise SystemExit(f'Privileged launcher failed; inspect {logpath}')
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            if endpoint(lane):
                print(f'lane {lane}: CDP ready on {9221+lane}; log={logpath}', flush=True)
                break
            time.sleep(1)
        else:
            raise SystemExit(f'lane {lane}: CDP timeout; inspect {logpath}. No pilot started.')
    print('Keep each live video tab visible while collecting frames.')
    print('Background flags are only a mitigation; verify frame sampling for every lane.')


if __name__ == '__main__':
    main()
