import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import db
import server

_DB_READY = False


def ensure_db():
    global _DB_READY
    if not _DB_READY or (not db.IS_POSTGRES and not db.DB_PATH.exists()):
        db.init_db()
        _DB_READY = True


class handler(server.QuadDropHandler):
    def do_GET(self):
        ensure_db()
        super().do_GET()

    def do_POST(self):
        ensure_db()
        super().do_POST()
