"""The technical log. It says what happened and where in the code, never what was asked for or found.

Error messages can hold file paths, addresses or parts of an email, so they are never written. An error is logged
as its type and the place in the code. Lines from other libraries are reduced to who logged them.
"""

from __future__ import annotations

import logging
import re
import traceback
from pathlib import Path

LOG = Path.home() / "Library/Logs/deskdoer.log"
log = logging.getLogger("deskdoer")
_LINE = re.compile(r"^\d{4}-\d\d-\d\d [\d:,]+ (DEBUG|INFO|WARNING|ERROR|CRITICAL) [\w ,.()%-]*$")


class SafeFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        where = f"{record.module} line {record.lineno}"
        if record.name == log.name and not record.args:
            text = str(record.msg)  # our own fixed wording
        else:
            text = f"{record.name.split('.')[0]} reported something in {where}"
        exc = record.exc_info
        if exc and exc[0]:
            text += f" ({exc[0].__name__})"
            frames = [f for f in traceback.extract_tb(exc[2])][-6:]
            text += "".join(f", {Path(f.filename).stem} line {f.lineno}" for f in frames)
        line = f"{self.formatTime(record)} {record.levelname} {text}"
        return re.sub(r"[^\w ,.():%-]", "", line)


def scrub() -> None:
    """Drop lines written before the log was limited this way."""
    if not LOG.exists():
        return
    lines = LOG.read_text(errors="replace").splitlines()
    keep = [ln for ln in lines if _LINE.match(ln)]
    if len(keep) != len(lines):
        LOG.write_text("".join(ln + "\n" for ln in keep))


def start() -> None:
    LOG.parent.mkdir(parents=True, exist_ok=True)
    scrub()
    handler = logging.FileHandler(LOG)
    handler.setFormatter(SafeFormatter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(logging.WARNING)
    log.setLevel(logging.INFO)
