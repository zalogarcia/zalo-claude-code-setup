#!/usr/bin/env python3
"""Behaviour suite for worktree-port.py. Run: python3 ~/.claude/scripts/worktree-port.test.py

Real git worktrees, real listening sockets and real parallel processes, all in temp dirs;
the claims live in a temp WORKTREE_PORT_STATE, never ~/.claude/state. Every listener here
is a child this suite started and stops itself.

Sections
  A  the worktree: a subfolder maps to its git top level, a non git folder to itself
  B  claims: the same worktree gets the same port, two worktrees get two ports, all in
     3300 to 3999 and never 3077
  C  a port another process listens on is skipped (the bg199 clash: a server already on
     the port answered someone else's health check)
  D  this worktree's claimed port taken by another process: a new port, and why on stderr
  E  --owner: mine (exit 0), other (exit 1, its directory named), free (exit 2)
  F  eight workers at once: eight worktrees get eight ports; one worktree asked eight
     times at once gets one port
  G  a claim whose folder is gone is dropped; --release; a torn state file; --url; usage
  H  more edge cases: a worktree nested in the checkout, a symlinked path, a
     loopback listener lsof cannot see
  I  more edge cases: a removed nested worktree whose server still runs; a caller's
     GIT_DIR
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, 'worktree-port.py')
spec = importlib.util.spec_from_file_location('worktree_port', SCRIPT)
wp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wp)

LISTENER = (
    'import socket,sys,time\n'
    's=socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)\n'
    's.bind(("127.0.0.1", int(sys.argv[1]))); s.listen(1)\n'
    'print("ready", flush=True); time.sleep(120)\n'
)


def git(*args, cwd=None):
    subprocess.run(['git', *args], cwd=cwd, check=True, capture_output=True, text=True)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix='wtport-test-'))
        self.state = os.path.join(self.tmp, 'state')
        self.env = dict(os.environ, WORKTREE_PORT_STATE=self.state)
        self.repo = os.path.join(self.tmp, 'repo')
        os.makedirs(os.path.join(self.repo, 'sub', 'deeper'))
        git('init', '-q', '-b', 'main', cwd=self.repo)
        git('-c', 'user.email=t@t.invalid', '-c', 'user.name=t', 'commit', '-q', '--allow-empty', '-m', 'x', cwd=self.repo)
        self.wt = os.path.join(self.tmp, 'repo-wt')
        git('worktree', 'add', '-q', self.wt, '-b', 'side', cwd=self.repo)
        self.kids: list[subprocess.Popen] = []

    def tearDown(self):
        for k in self.kids:
            if k.poll() is None:
                k.kill()
            k.wait(timeout=10)
            k.stdout.close()
            k.stderr.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_cli(self, *args, cwd=None):
        r = subprocess.run(
            [sys.executable, SCRIPT, *args], cwd=cwd or self.tmp, env=self.env, capture_output=True, text=True, timeout=60
        )
        return r.returncode, r.stdout.strip(), r.stderr.strip()

    def listen(self, port: int, cwd: str) -> subprocess.Popen:
        k = subprocess.Popen(
            [sys.executable, '-c', LISTENER, str(port)], cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
        )
        self.kids.append(k)
        line = k.stdout.readline()
        self.assertEqual(line.strip(), 'ready', k.stderr.read() if k.poll() is not None else 'no ready line')
        return k

    def claims(self) -> dict:
        with open(os.path.join(self.state, 'worktree-ports.json')) as f:
            return json.load(f)


class A_Root(Base):
    def test_subfolder_maps_to_top_level(self):
        self.assertEqual(wp.worktree_root(os.path.join(self.repo, 'sub', 'deeper')), self.repo)
        self.assertEqual(wp.worktree_root(self.wt), self.wt)

    def test_non_git_folder_is_itself(self):
        plain = os.path.join(self.tmp, 'plain')
        os.makedirs(plain)
        self.assertEqual(wp.worktree_root(plain), plain)


class B_Claims(Base):
    def test_same_worktree_same_port_two_worktrees_two_ports(self):
        rc1, p1, _ = self.run_cli('--dir', self.repo)
        rc2, p2, _ = self.run_cli(cwd=os.path.join(self.repo, 'sub'))
        rc3, p3, _ = self.run_cli('--dir', self.wt)
        self.assertEqual((rc1, rc2, rc3), (0, 0, 0))
        self.assertEqual(p1, p2)
        self.assertNotEqual(p1, p3)
        for p in (int(p1), int(p3)):
            self.assertTrue(3300 <= p <= 3999)
            self.assertNotIn(p, (3000, 3077))
        self.assertEqual(sorted(self.claims()), sorted([self.repo, self.wt]))


class C_ListenerSkipped(Base):
    def test_a_port_someone_listens_on_is_skipped(self):
        start = wp.start_for(self.wt)
        other = os.path.join(self.tmp, 'someone-else')
        os.makedirs(other)
        self.listen(start, other)
        rc, p, _ = self.run_cli('--dir', self.wt)
        self.assertEqual(rc, 0)
        self.assertNotEqual(int(p), start)


class D_ClaimTakenOver(Base):
    def test_claimed_port_held_by_another_process_moves(self):
        rc, p, _ = self.run_cli('--dir', self.wt)
        self.assertEqual(rc, 0)
        other = os.path.join(self.tmp, 'intruder')
        os.makedirs(other)
        self.listen(int(p), other)
        rc2, p2, err = self.run_cli('--dir', self.wt)
        self.assertEqual(rc2, 0)
        self.assertNotEqual(p2, p)
        self.assertIn(f'port {p} is held by another process', err)

    def test_own_server_on_the_claimed_port_keeps_it(self):
        rc, p, _ = self.run_cli('--dir', self.wt)
        self.listen(int(p), os.path.join(self.wt))
        rc2, p2, err = self.run_cli('--dir', self.wt)
        self.assertEqual((rc2, p2, err), (0, p, ''))


class E_Owner(Base):
    def test_mine_other_free(self):
        rc, p, _ = self.run_cli('--dir', self.wt)
        port = int(p)
        self.assertEqual(self.run_cli('--owner', p, '--dir', self.wt)[0], 2)
        k = self.listen(port, self.wt)
        rc_m, out_m, _ = self.run_cli('--owner', p, '--dir', self.wt)
        self.assertEqual(rc_m, 0, out_m)
        self.assertTrue(out_m.startswith('mine:'))
        # the same listener seen from the main checkout is someone else's
        rc_o, out_o, _ = self.run_cli('--owner', p, '--dir', self.repo)
        self.assertEqual(rc_o, 1, out_o)
        self.assertIn(self.wt, out_o)
        k.kill()
        k.wait(timeout=10)

    def test_listener_in_a_subfolder_is_mine(self):
        rc, p, _ = self.run_cli('--dir', self.repo)
        self.listen(int(p), os.path.join(self.repo, 'sub', 'deeper'))
        self.assertEqual(self.run_cli('--owner', p, '--dir', self.repo)[0], 0)


class F_Parallel(Base):
    def test_eight_worktrees_at_once_get_eight_ports(self):
        dirs = []
        for i in range(8):
            d = os.path.join(self.tmp, f'repo-w{i}')
            git('worktree', 'add', '-q', d, '-b', f'w{i}', cwd=self.repo)
            dirs.append(d)
        # all eight start their search at one port, so only the file lock keeps them apart
        self.env['WORKTREE_PORT_START'] = str(wp.LO + 500)
        with ThreadPoolExecutor(8) as ex:
            res = list(ex.map(lambda d: self.run_cli('--dir', d), dirs))
        self.assertTrue(all(r[0] == 0 for r in res), res)
        ports = [r[1] for r in res]
        self.assertEqual(len(set(ports)), 8, ports)

    def test_one_worktree_asked_eight_times_at_once(self):
        with ThreadPoolExecutor(8) as ex:
            res = list(ex.map(lambda _i: self.run_cli('--dir', self.wt), range(8)))
        self.assertEqual({r[1] for r in res}, {res[0][1]}, res)


class G_Upkeep(Base):
    def test_gone_folder_dropped_release_and_url(self):
        gone = os.path.join(self.tmp, 'gone')
        os.makedirs(gone)
        rc, pg, _ = self.run_cli('--dir', gone)
        shutil.rmtree(gone)
        self.run_cli('--dir', self.wt)
        self.assertNotIn(gone, self.claims())
        rc, url, _ = self.run_cli('--url', '--dir', self.wt)
        self.assertRegex(url, r'^http://localhost:3[3-9]\d\d$')
        self.assertEqual(self.run_cli('--release', '--dir', self.wt)[1].split()[0], 'released')
        self.assertNotIn(self.wt, self.claims())
        self.assertEqual(self.run_cli('--release', '--dir', self.wt)[1], 'nothing claimed')

    def test_torn_state_file_is_survived(self):
        os.makedirs(self.state, exist_ok=True)
        with open(os.path.join(self.state, 'worktree-ports.json'), 'w') as f:
            f.write('{"half": ')
        rc, p, _ = self.run_cli('--dir', self.wt)
        self.assertEqual(rc, 0)
        self.assertIn(self.wt, self.claims())

    def test_usage(self):
        self.assertEqual(self.run_cli('--dir', os.path.join(self.tmp, 'nope'))[0], 2)
        self.assertEqual(self.run_cli('--owner', '0')[0], 2)
        self.assertEqual(self.run_cli('--owner', 'x')[0], 2)
        self.assertEqual(self.run_cli('--url', '--release')[0], 2)


class H_RoundOneFindings(Base):
    """Edge cases found in review."""

    def test_a_worktree_nested_in_the_checkout_is_not_mine(self):
        nested = os.path.join(self.repo, '.claude', 'worktrees', 'agent-a')
        git('worktree', 'add', '-q', nested, '-b', 'nested', cwd=self.repo)
        rc_m, p_main, _ = self.run_cli('--dir', self.repo)
        rc_n, p_nested, _ = self.run_cli('--dir', nested)
        self.assertNotEqual(p_main, p_nested)
        self.listen(int(p_nested), nested)
        rc, out, _ = self.run_cli('--owner', p_nested, '--dir', self.repo)
        self.assertEqual(rc, 1, out)
        self.assertEqual(self.run_cli('--owner', p_nested, '--dir', nested)[0], 0)
        # the nested server sitting on the main checkout's port moves the main claim
        self.listen(int(p_main), nested)
        rc2, p_main2, err = self.run_cli('--dir', self.repo)
        self.assertNotEqual(p_main2, p_main)
        self.assertIn('held by another process', err)

    def test_a_symlinked_path_is_the_same_worktree(self):
        link = os.path.join(self.tmp, 'link-to-wt')
        os.symlink(self.wt, link)
        rc1, p1, _ = self.run_cli('--dir', self.wt)
        rc2, p2, _ = self.run_cli('--dir', link)
        self.assertEqual((rc1, rc2, p1), (0, 0, p2))
        self.listen(int(p1), link)
        self.assertEqual(self.run_cli('--owner', p1, '--dir', link)[0], 0)

    def test_a_loopback_listener_lsof_cannot_see_is_busy_and_never_mine(self):
        port = wp.start_for(self.wt)
        self.listen(port, self.wt)
        real = wp.listeners
        wp.listeners = lambda _p: []
        try:
            self.assertTrue(wp.busy(port))
            self.assertEqual(wp.owner(port, self.wt), 1)
        finally:
            wp.listeners = real


class I_RoundTwoFindings(Base):
    """a removed nested worktree whose server still runs, and a
    caller's GIT_DIR, must not make another worktree's server read as mine."""

    def test_a_removed_nested_worktree_is_not_mine(self):
        nested = os.path.join(self.repo, '.claude', 'worktrees', 'agent-b')
        git('worktree', 'add', '-q', nested, '-b', 'gone', cwd=self.repo)
        rc, p, _ = self.run_cli('--dir', self.repo)
        self.listen(int(p), nested)
        git('worktree', 'remove', '--force', nested, cwd=self.repo)
        self.assertFalse(os.path.exists(nested))
        rc, out, _ = self.run_cli('--owner', p, '--dir', self.repo)
        self.assertEqual(rc, 1, out)

    def test_a_callers_git_dir_is_ignored(self):
        rc, p, _ = self.run_cli('--dir', self.wt)
        self.listen(int(p), os.path.join(self.repo, 'sub'))
        # what a git hook in the linked worktree sees: its absolute git dir
        gd = subprocess.run(['git', '-C', self.wt, 'rev-parse', '--absolute-git-dir'], capture_output=True, text=True, check=True)
        self.env['GIT_DIR'] = gd.stdout.strip()
        rc, out, _ = self.run_cli('--owner', p, '--dir', self.repo)
        self.assertEqual(rc, 0, out)
        rc2, out2, _ = self.run_cli('--owner', p, '--dir', self.wt)
        self.assertEqual(rc2, 1, out2)


if __name__ == '__main__':
    unittest.main(verbosity=1)
