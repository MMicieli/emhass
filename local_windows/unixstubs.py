# Throwaway: lets gunicorn.config import on Windows so the two Gunicorn-gated tests can run (indicative only).
import sys
from unittest.mock import MagicMock
for m in ("fcntl", "grp", "pwd", "resource"):
    sys.modules.setdefault(m, MagicMock())
import os, socket
for _n in ("geteuid", "getegid", "getuid", "getgid"):
    if not hasattr(os, _n):
        setattr(os, _n, lambda: 1000)
if not hasattr(socket, "AF_UNIX"):
    socket.AF_UNIX = 1
