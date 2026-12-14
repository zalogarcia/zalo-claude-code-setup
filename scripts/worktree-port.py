#!/usr/bin/env python3
"""worktree-port.py: one port per git worktree for gate and dev servers.

Why: two agents in two worktrees of one repo pick the same default port. One server never
starts (EADDRINUSE), its health check is answered by the other agent's build, its tests run
against that build, and it may then stop the other agent's process. This tool hands each
worktree its own port and says whose server a port holds.

  worktree-port.py [--dir D]           print this worktree's port (claims one if it has none)
  worktree-port.py --url [--dir D]     print http://localhost:<port>
  worktree-port.py --owner PORT [--dir D]
                                       exit 0 "mine" when every listener on PORT runs in this
                                       worktree, 1 "other" (its pid and directory), 2 "free"
  worktree-port.py --release [--dir D] give this worktree's port back
  worktree-port.py --list              the claims

A worktree is the git top level of D (the current directory by default); outside git it is
D itself. The port is in 3300 to 3999: a
start chosen from the worktree's path, then the next port that no other worktree has
claimed and no process is listening on. The claim is kept in
~/.claude/state/worktree-ports.json under a file lock, so two workers asking at the same
moment get different ports, and the same worktree gets the same port next time. A claim
whose directory is gone is dropped. If another process holds this worktree's claimed port,
a new port is claimed and the reason goes to stderr.

Use: `PORT=$(python3 ~/.claude/scripts/worktree-port.py)`, start the server with
`-p "$PORT"`, point the gates at `$(python3 ~/.claude/scripts/worktree-port.py --url)`, and
before trusting a gate or stopping a server run `--owner "$PORT"` (stop only on exit 0).
The state directory can be moved with WORKTREE_PORT_STATE (tests).
"""
from __future__ import annotations

import argparse
import errno
import fcntl
import hashlib
import json
import os
import socket
import subprocess
import sys
import time

LO, HI = 3300, 3999
RESERVED = {3000, 3077}


def state_dir() -> str:
    return os.environ.get('WORKTREE_PORT_STATE') or os.path.expanduser('~/.claude/state')


def git_env() -> dict:
    """The environment without GIT_* variables: a GIT_DIR or GIT_WORK_TREE set by a hook or a
    wrapper would make git answer for that repo instead of the folder asked about."""
    return {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}


def worktree_root(d: str) -> str:
    d = os.path.realpath(d)
    try:
        r = subprocess.run(
            ['git', '-C', d, 'rev-parse', '--show-toplevel'], capture_output=True, text=True, timeout=10, env=git_env()
        )
        if r.returncode == 0 and r.stdout.strip():
            return os.path.realpath(r.stdout.strip())
    except (OSError, subprocess.TimeoutExpired):
        pass
    return d


def listeners(port: int) -> list[int]:
    """pids listening on TCP port (any address)."""
    try:
        r = subprocess.run(
            ['lsof', '-nP', f'-iTCP:{port}', '-sTCP:LISTEN', '-t'], capture_output=True, text=True, timeout=10
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    return sorted({int(x) for x in r.stdout.split() if x.strip().isdigit()})


def pid_cwd(pid: int) -> str | None:
    try:
        r = subprocess.run(
            ['lsof', '-a', '-p', str(pid), '-d', 'cwd', '-Fn'], capture_output=True, text=True, timeout=10
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    for line in r.stdout.splitlines():
        if line.startswith('n') and len(line) > 1:
            return os.path.realpath(line[1:])
    return None


def inside(path: str | None, root: str) -> bool:
    if not path:
        return False
    return path == root or path.startswith(root.rstrip('/') + '/')


def git_top(d: str) -> str | None:
    """The git top level of d, or None outside git."""
    try:
        r = subprocess.run(
            ['git', '-C', d, 'rev-parse', '--show-toplevel'], capture_output=True, text=True, timeout=10, env=git_env()
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    out = r.stdout.strip()
    return os.path.realpath(out) if r.returncode == 0 and out else None


def owned(cwd: str | None, root: str) -> bool:
    """True when a process running in cwd belongs to this worktree. Being under root is not
    enough: a worktree nested inside the checkout (repo/.claude/worktrees/x) is another
    worktree, so a cwd inside git must have root as its own top level. Outside git, being under
    root is the rule."""
    if not inside(cwd, root) or not os.path.isdir(cwd):
        # a deleted folder cannot be asked which worktree it was (a removed nested worktree
        # whose server still runs), so it is never mine
        return False
    top = git_top(cwd)
    return top is None or top == root


def answers(port: int) -> bool:
    """True when something accepts a connection on the loopback addresses (a listener lsof
    cannot see, such as another user's, and one bound to 127.0.0.1 or ::1 only, which a
    wildcard bind with SO_REUSEADDR does not detect)."""
    for fam, addr in ((socket.AF_INET, '127.0.0.1'), (socket.AF_INET6, '::1')):
        try:
            s = socket.socket(fam, socket.SOCK_STREAM)
        except OSError:
            continue
        try:
            s.settimeout(0.5)
            rc = s.connect_ex((addr, port))
        except OSError:
            rc = errno.ECONNREFUSED
        finally:
            s.close()
        # refused or unreachable means nothing is there; a connect, or a timeout (a listener
        # whose queue is full), means something is
        if rc not in (errno.ECONNREFUSED, errno.ENETUNREACH, errno.EHOSTUNREACH, errno.EADDRNOTAVAIL, errno.EAFNOSUPPORT):
            return True
    return False


def can_bind(port: int) -> bool:
    """True when the port can be bound on every address family the Mac has and nothing
    answers on loopback. SO_REUSEADDR so a socket left in TIME_WAIT by a server that just
    stopped does not count as busy (lsof is what finds a live listener and its pid)."""
    for fam, addr in ((socket.AF_INET, '0.0.0.0'), (socket.AF_INET6, '::')):
        try:
            s = socket.socket(fam, socket.SOCK_STREAM)
        except OSError:
            continue  # no IPv6 on this machine
        try:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind((addr, port))
        except OSError:
            return False
        finally:
            s.close()
    return not answers(port)


def busy(port: int) -> bool:
    return bool(listeners(port)) or not can_bind(port)


def start_for(root: str) -> int:
    # WORKTREE_PORT_START (tests only): every worktree starts its search at that port, which
    # is what makes the file lock provable (eight workers racing for one port)
    forced = os.environ.get('WORKTREE_PORT_START', '')
    if forced.isdigit() and LO <= int(forced) <= HI:
        return int(forced)
    h = int(hashlib.sha1(root.encode()).hexdigest(), 16)
    return LO + h % (HI - LO + 1)


class Claims:
    def __init__(self):
        d = state_dir()
        os.makedirs(d, exist_ok=True)
        self.path = os.path.join(d, 'worktree-ports.json')
        self.lock = open(os.path.join(d, 'worktree-ports.lock'), 'a+')

    def __enter__(self):
        fcntl.flock(self.lock, fcntl.LOCK_EX)
        try:
            with open(self.path) as f:
                data = json.load(f)
            self.data = data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            self.data = {}
        # a claim whose worktree is gone, or that is not a sane entry, is dropped
        self.data = {
            k: v
            for k, v in self.data.items()
            if isinstance(v, dict) and isinstance(v.get('port'), int) and os.path.isdir(k)
        }
        return self

    def save(self):
        tmp = self.path + f'.{os.getpid()}.tmp'
        with open(tmp, 'w') as f:
            json.dump(self.data, f, indent=1, sort_keys=True)
        os.replace(tmp, self.path)

    def __exit__(self, *exc):
        fcntl.flock(self.lock, fcntl.LOCK_UN)
        self.lock.close()


def mine_or_free(port: int, root: str) -> bool:
    pids = listeners(port)
    if pids:
        return all(owned(pid_cwd(p), root) for p in pids)
    return can_bind(port)


def claim(root: str) -> int:
    with Claims() as c:
        held = c.data.get(root)
        if held and LO <= held['port'] <= HI and held['port'] not in RESERVED:
            if mine_or_free(held['port'], root):
                return held['port']
            sys.stderr.write(f'worktree-port: port {held["port"]} is held by another process; claiming a new one\n')
        taken = {v['port'] for k, v in c.data.items() if k != root}
        n = HI - LO + 1
        s = start_for(root)
        for i in range(n):
            p = LO + (s - LO + i) % n
            if p in RESERVED or p in taken or busy(p):
                continue
            c.data[root] = {'port': p, 'claimed_at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}
            c.save()
            return p
    raise SystemExit('worktree-port: no free port in 3300 to 3999')


def owner(port: int, root: str) -> int:
    pids = listeners(port)
    if not pids:
        if can_bind(port):
            print(f'free: nothing listens on {port}')
            return 2
        print(f'other: {port} is bound by a process lsof cannot see')
        return 1
    others = [(p, cwd) for p, cwd in ((p, pid_cwd(p)) for p in pids) if not owned(cwd, root)]
    if not others:
        print(f'mine: pid {",".join(map(str, pids))} on {port} runs in {root}')
        return 0
    for p, cwd in others:
        print(f'other: pid {p} on {port} runs in {cwd or "an unknown directory"}')
    return 1


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog='worktree-port.py', description=__doc__.split('\n')[0])
    ap.add_argument('--dir', default='.')
    g = ap.add_mutually_exclusive_group()
    g.add_argument('--url', action='store_true')
    g.add_argument('--owner', type=int, metavar='PORT')
    g.add_argument('--release', action='store_true')
    g.add_argument('--list', action='store_true')
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return 2 if e.code else 0
    if not os.path.isdir(a.dir):
        sys.stderr.write(f'worktree-port: no directory {a.dir}\n')
        return 2
    root = worktree_root(a.dir)
    if a.owner is not None:
        if not 1 <= a.owner <= 65535:
            sys.stderr.write('worktree-port: --owner takes a port number\n')
            return 2
        return owner(a.owner, root)
    if a.list:
        with Claims() as c:
            for k, v in sorted(c.data.items(), key=lambda kv: kv[1]['port']):
                print(f'{v["port"]}  {k}')
        return 0
    if a.release:
        with Claims() as c:
            gone = c.data.pop(root, None)
            c.save()
        print(f'released {gone["port"]}' if gone else 'nothing claimed')
        return 0
    port = claim(root)
    print(f'http://localhost:{port}' if a.url else port)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
