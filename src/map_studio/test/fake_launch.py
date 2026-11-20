"""Stand-in for `ros2 launch` in ProcessManager tests.

usage: fake_launch.py normal|stubborn|immortal|grandchild|crash
"""
import signal
import subprocess
import sys
import time

mode = sys.argv[1]
if mode in ('stubborn', 'immortal'):
    signal.signal(signal.SIGINT, signal.SIG_IGN)
if mode == 'immortal':
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
if mode == 'grandchild':
    # Ignores SIGINT like a stuck node, so only the final group SIGKILL removes it.
    child = subprocess.Popen(['sleep', '60'],
                             preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_IGN))
    print(f'grandchild {child.pid}', flush=True)
print('ready', flush=True)
if mode == 'crash':
    time.sleep(0.3)
    print('boom', flush=True)
    sys.exit(3)
try:
    while True:
        time.sleep(0.05)
except KeyboardInterrupt:
    print('bye', flush=True)
