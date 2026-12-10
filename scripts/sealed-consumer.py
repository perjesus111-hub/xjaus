#!/usr/bin/python3
"""Consume exactly the frozen app stage as inert bytes; never package or install."""
import argparse
import ctypes
import errno
import importlib.util
import json
import os
from pathlib import Path
import platform
import shutil
import socket
import stat
import sys
import tarfile

spec = importlib.util.spec_from_file_location('offline_stage', Path(__file__).with_name('offline-stage.py'))
stage = importlib.util.module_from_spec(spec)
sys.dont_write_bytecode = True
spec.loader.exec_module(stage)
require = stage.require

# Native Linux x86_64 only. Unknown syscalls fail with EPERM. No exec,
# process creation, socket operations, io_uring, namespace changes or fd passing.
ALLOW = """read write readv writev close fstat newfstatat statx lseek pread64
openat getdents64 readlink readlinkat getcwd fcntl ioctl dup dup2 dup3
mkdir mkdirat unlink unlinkat rmdir umask getuid geteuid getgid getegid
getpid gettid brk mmap mprotect munmap mremap madvise futex getrandom
clock_gettime rt_sigaction rt_sigprocmask rt_sigreturn sigaltstack exit exit_group""".split()


def seal():
    require(sys.platform == 'linux' and platform.machine() == 'x86_64', 'unsupported sandbox host')
    proc = Path('/proc/self')
    status = dict(line.split(':', 1) for line in (proc / 'status').read_text().splitlines() if ':' in line)
    require(os.getuid() == os.geteuid() != 0 and status['NoNewPrivs'].strip() == '1', 'unprivileged no-new-privileges execution required')
    require(all(int(status[k], 16) == 0 for k in ('CapInh', 'CapPrm', 'CapEff', 'CapAmb')), 'unexpected capabilities')
    require(not (proc / 'net/route').read_text().strip() and
            [line.split(':')[0].strip() for line in (proc / 'net/dev').read_text().splitlines()[2:]] == ['lo'], 'expected isolated network')
    for name in os.listdir(proc / 'fd'):
        fd = int(name)
        if fd > 2:
            try:
                os.close(fd)
            except OSError as exc:
                if exc.errno != errno.EBADF:  # transient directory fd from listdir
                    raise
        else:
            require(not stat.S_ISSOCK(os.fstat(fd).st_mode), 'socket on standard descriptor')
    lib = ctypes.CDLL('libseccomp.so.2')
    lib.seccomp_init.argtypes = [ctypes.c_uint32]
    lib.seccomp_init.restype = ctypes.c_void_p
    lib.seccomp_syscall_resolve_name.argtypes = [ctypes.c_char_p]
    lib.seccomp_rule_add.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int, ctypes.c_uint]
    lib.seccomp_load.argtypes = [ctypes.c_void_p]
    lib.seccomp_release.argtypes = [ctypes.c_void_p]
    lib.seccomp_release.restype = None
    ctx = lib.seccomp_init(0x00050000 | errno.EPERM)  # SCMP_ACT_ERRNO
    require(ctx, 'seccomp_init failed')
    try:
        for name in ALLOW:
            nr = lib.seccomp_syscall_resolve_name(name.encode())
            require(nr >= 0 and lib.seccomp_rule_add(ctx, 0x7fff0000, nr, 0) == 0, f'seccomp rule failed: {name}')
        require(lib.seccomp_load(ctx) == 0, 'seccomp_load failed')
    finally:
        lib.seccomp_release(ctx)
    after = dict(line.split(':', 1) for line in (proc / 'status').read_text().splitlines() if ':' in line)
    require(after['Seccomp'].strip() == '2' and int(after['Seccomp_filters']) == int(status['Seccomp_filters']) + 1, 'filter not active')
    return {'netns': os.readlink(proc / 'ns/net'), 'uid': os.geteuid(), 'no_new_privs': 1,
            'seccomp_filters': int(after['Seccomp_filters']), 'capability_masks_zero': True}


def package_policy(files):
    manifest = json.loads(files['package.json'])
    scripts = manifest.get('scripts', {})
    dirs = manifest.get('directories', {})
    require(isinstance(scripts, dict) and not stage.LIFECYCLE.intersection(scripts), 'forbidden lifecycle metadata')
    require('bin' not in manifest and isinstance(dirs, dict) and 'bin' not in dirs, 'forbidden bin declaration')
    require(not any('.bin' in Path(p).parts for p in files), 'forbidden bin link path')
    require(not any('node_modules' in Path(p).parts for p in files), 'forbidden embedded node_modules')
    require('gypfile' not in manifest and not any(Path(p).name == 'binding.gyp' or p.endswith('.node') for p in files), 'forbidden native rebuild input')


def blocked(operation, name):
    try:
        operation()
    except OSError as exc:
        require(exc.errno == errno.EPERM, f'{name}: expected EPERM, got {exc.errno}')
    else:
        raise ValueError(f'{name}: unexpectedly permitted')


def verified_snapshot(a):
    receipt, _ = stage.inputs(a.lock, a.cache)
    raw = stage.read(a.receipt)
    require(stage.digest(raw) == a.anchor and raw == stage.encode(receipt), 'receipt does not match SRI-derived manifest and anchor')
    stage.verify(a.stage, receipt)
    snapshot = {}
    for path, sha in receipt['files'].items():
        data = stage.read(a.stage / path)
        require(stage.digest(data) == sha, f'consumed byte mismatch: {path}')
        snapshot[path] = data
    for loc in receipt['packages']:
        prefix = loc + '/'
        package_policy({p[len(prefix):]: b for p, b in snapshot.items() if p.startswith(prefix)})
    return receipt, snapshot


def consume(a, isolation):
    dest = a.output
    require(dest.is_absolute() and dest.resolve() == dest and dest.name == 'lab-payload.tree', 'expected canonical absolute path to lab-payload.tree')
    parent = dest.parent.stat()
    require(parent.st_uid == os.geteuid() and stat.S_IMODE(parent.st_mode) == 0o700, 'output parent must be private and owned')
    receipt, snapshot = verified_snapshot(a)
    os.umask(0o077)
    dest.mkdir(mode=0o700)
    try:
        for path in receipt['directories']:
            (dest / path).mkdir(mode=0o700)
        for path, data in snapshot.items():
            with (dest / path).open('xb') as out:
                out.write(data)
        stage.verify(dest, receipt)
    except BaseException:
        shutil.rmtree(dest)
        raise
    return {'schema': 'sealed-lab-byte-tree-v1', 'receipt_sha256': a.anchor,
            'packages': receipt['packages'], 'edges': receipt['edges'],
            'files': receipt['files'], 'directories': receipt['directories'], 'isolation': isolation}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest='mode', required=True)
    materialize = modes.add_parser('consume')
    for name in ('lock', 'cache', 'stage', 'receipt'):
        materialize.add_argument(name, type=Path)
    materialize.add_argument('anchor')
    materialize.add_argument('output', type=Path)
    modes.add_parser('probe-npm')
    modes.add_parser('probe-isolation')
    a = parser.parse_args()
    isolation = seal()
    if a.mode == 'probe-npm':
        # Impossible path even without the filter; no npm or sentinel can run.
        blocked(lambda: os.execve('/dev/null/npm', ['npm', 'list'], {}), 'npm fallback')
        raise ValueError('forbidden npm fallback: execve blocked (EPERM)')
    if a.mode == 'probe-isolation':
        def fork():
            pid = os.fork()
            if pid == 0:
                os._exit(0)
            os.waitpid(pid, 0)
        blocked(fork, 'fork')
        blocked(lambda: socket.socket(socket.AF_INET, socket.SOCK_STREAM).close(), 'socket')
        print('fork=EPERM socket=EPERM')
    else:
        sys.stdout.buffer.write(stage.encode(consume(a, isolation)))


if __name__ == '__main__':
    try:
        main()
    except (KeyError, ValueError, OSError, tarfile.TarError) as exc:
        print(exc, file=sys.stderr)
        sys.exit(2)
