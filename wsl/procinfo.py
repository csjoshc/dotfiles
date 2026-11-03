"""The one reader of process facts (owner, tty, start, argv, cwd, exe, environment).

Linux reads /proc; macOS (the WezTerm tmux backend) uses libproc and sysctl.
A missing process raises FileNotFoundError on both, as /proc does.
"""
import ctypes
import ctypes.util
import errno
import os
import sys
from collections import namedtuple
from pathlib import Path

# tty is a comparable string, '0' when the process has no controlling terminal.
# start is an opaque token: stable for a live process, different for a reused pid.
Stat = namedtuple('Stat', 'uid ppid tty tpgid start')

if sys.platform == 'darwin':
    _libc = ctypes.CDLL(ctypes.util.find_library('c'), use_errno=True)
    _PROC_PIDTBSDINFO, _PROC_PIDVNODEPATHINFO = 3, 9
    _BSDINFO_SIZE, _VNODEPATH_SIZE, _VNODE_INFO_SIZE = 136, 2352, 152
    _NODEV = 0xFFFFFFFF

    def _failure(pid):
        code = ctypes.get_errno()
        # KERN_PROCARGS2 reports a missing pid as EINVAL, so ask the kernel directly.
        try:
            os.kill(int(pid), 0)
        except ProcessLookupError:
            return FileNotFoundError(errno.ENOENT, 'no such process', str(pid))
        except PermissionError:
            pass
        return OSError(code, os.strerror(code), str(pid))

    def _pidinfo(pid, flavor, size):
        buf = ctypes.create_string_buffer(size)
        if _libc.proc_pidinfo(int(pid), flavor, 0, buf, size) != size:
            raise _failure(pid)
        return buf.raw

    def stat(pid):
        # struct proc_bsdinfo from <sys/proc_info.h>; field offsets are part of the public ABI.
        raw = _pidinfo(pid, _PROC_PIDTBSDINFO, _BSDINFO_SIZE)
        ppid = int.from_bytes(raw[16:20], sys.byteorder)
        uid = int.from_bytes(raw[20:24], sys.byteorder)
        tdev = int.from_bytes(raw[108:112], sys.byteorder)
        tpgid = int.from_bytes(raw[112:116], sys.byteorder)
        seconds = int.from_bytes(raw[120:128], sys.byteorder)
        micros = int.from_bytes(raw[128:136], sys.byteorder)
        return Stat(uid, ppid, '0' if tdev in (0, _NODEV) else str(tdev), tpgid, f'{seconds}.{micros:06d}')

    def _procargs(pid):
        # sysctl KERN_PROCARGS2: int argc, exec path, NUL padding, argv, environment.
        # Layout parser copied from iterm2/lib/agent.py parse_procargs2, kept bytes-exact.
        mib = (ctypes.c_int * 3)(1, 49, int(pid))  # CTL_KERN, KERN_PROCARGS2
        size = ctypes.c_size_t(0)
        if _libc.sysctl(mib, 3, None, ctypes.byref(size), None, 0) != 0:
            raise _failure(pid)
        buf = ctypes.create_string_buffer(size.value)
        if _libc.sysctl(mib, 3, buf, ctypes.byref(size), None, 0) != 0:
            raise _failure(pid)
        raw = buf.raw[:size.value]
        argc = int.from_bytes(raw[:4], sys.byteorder, signed=True)
        end = raw.find(b'\0', 4)
        parts = raw[end:].lstrip(b'\0').split(b'\0') if argc > 0 and end > 0 else []
        if len(parts) <= argc:
            raise ValueError('process arguments are unavailable')
        return parts[:argc], parts[argc:]

    def argv(pid):
        return [os.fsdecode(arg) for arg in _procargs(pid)[0]]

    def environ(pid, keys):
        selected = {}
        for entry in _procargs(pid)[1]:
            if not entry:
                break  # Environment ends before the kernel's apple[] strings.
            key, _, value = entry.partition(b'=')
            if os.fsdecode(key) in keys:
                selected[os.fsdecode(key)] = os.fsdecode(value)
        return selected

    def cwd(pid):
        # struct proc_vnodepathinfo: pvi_cdir is a vnode_info followed by its path.
        raw = _pidinfo(pid, _PROC_PIDVNODEPATHINFO, _VNODEPATH_SIZE)
        path = raw[_VNODE_INFO_SIZE:_VNODE_INFO_SIZE + 1024].split(b'\0', 1)[0]
        if not path:
            raise ValueError('process cwd is unavailable')
        return os.fsdecode(path)

    def executable(pid):
        buf = ctypes.create_string_buffer(4096)  # PROC_PIDPATHINFO_MAXSIZE
        if _libc.proc_pidpath(int(pid), buf, len(buf)) <= 0:
            raise _failure(pid)
        return os.fsdecode(buf.value)

else:
    def _root(pid):
        return Path('/proc') / str(pid)

    def stat(pid):
        root = _root(pid)
        raw = (root / 'stat').read_text()
        # Fields after the comm ")": index 1 ppid, 4 tty_nr, 5 tpgid, 19 starttime.
        fields = raw[raw.rindex(')') + 2:].split()
        return Stat(root.stat().st_uid, int(fields[1]), fields[4], int(fields[5]), fields[19])

    def argv(pid):
        return [os.fsdecode(arg) for arg in (_root(pid) / 'cmdline').read_bytes().split(b'\0') if arg]

    def environ(pid, keys):
        selected = {}
        for entry in (_root(pid) / 'environ').read_bytes().split(b'\0'):
            key, _, value = entry.partition(b'=')
            if os.fsdecode(key) in keys:
                selected[os.fsdecode(key)] = os.fsdecode(value)
        return selected

    def cwd(pid):
        return os.readlink(_root(pid) / 'cwd')

    def executable(pid):
        return os.readlink(_root(pid) / 'exe')
