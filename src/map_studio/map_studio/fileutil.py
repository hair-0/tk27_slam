"""Small file helpers: new files get the mode the process umask implies, not mkstemp's 0600."""
import os
from pathlib import Path
import tempfile


def umask_from_status(text):
    """The umask in /proc/self/status text ("Umask:\\t0002"), or None."""
    for line in text.splitlines():
        if line.startswith('Umask:'):
            try:
                return int(line.split(':', 1)[1].strip(), 8)
            except ValueError:
                return None
    return None


def _compute_default_mode():
    # Read, never set: os.umask() would briefly change it for the whole
    # (multithreaded) server, and a concurrently started process could inherit it.
    try:
        umask = umask_from_status(Path('/proc/self/status').read_text())
    except OSError:
        umask = None
    return 0o666 & ~(0o022 if umask is None else umask)


_DEFAULT_MODE = _compute_default_mode()


def default_mode():
    return _DEFAULT_MODE


def write_tmp(dir, final_name, write_fn, mode):
    """Write a temp file in `dir` with `mode` via write_fn(binary file); return its path."""
    fd, tmp = tempfile.mkstemp(dir=dir, prefix=f'.{final_name}.', suffix='.tmp')
    try:
        os.fchmod(fd, mode)
        f = os.fdopen(fd, 'wb')
    except BaseException:
        os.close(fd)
        Path(tmp).unlink(missing_ok=True)
        raise
    try:
        with f:
            write_fn(f)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return tmp
