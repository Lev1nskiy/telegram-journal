"""Exit 0 healthy, 1 internal fault, 2 external API stale; never prints secrets.

Combine with the existing systemd Cronitor check; do not replace its unit check.
Use the installed protected OS Python: /usr/bin/python3 -I check_health.py PATH.
"""
import json
import os
import stat
from pathlib import Path
import sys
import time


def check(path, now=None):
    now = time.time() if now is None else now
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, 'rb') as source:
            info = os.fstat(source.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > 16384:
                return 1
            value = json.loads(source.read(16385))
        if value.get('format') != 1 or now-value['at'] > 20 or now-value['heartbeat'] > 20 or not value['healthy']:
            return 1
        return 2 if value['external_api_stale'] else 0
    except (OSError, ValueError, KeyError, TypeError):
        return 1


if __name__ == '__main__':
    code = check(sys.argv[1])
    print(('Journal healthy', 'Journal internal fault or stale heartbeat', 'Journal Telegram API unavailable')[code])
    raise SystemExit(code)
