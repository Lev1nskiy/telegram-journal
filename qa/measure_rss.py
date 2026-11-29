import importlib.util
import resource
import sqlite3
import sys
from pathlib import Path

from cryptography.fernet import Fernet

path = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(path.parent))
spec = importlib.util.spec_from_file_location("measured_bot", path)
bot = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bot)
db = sqlite3.connect(":memory:")
store = bot.Store(db, Fernet.generate_key())
with db:
    store.put(11, "owner")
    store.put(True, "conn", "mock")
debug = None
if bot.VERSION != "2.1":
    debug = bot.Diagnostics(22, lambda line: None)
    if sys.argv[2] == "on":
        debug.command("/debug_on")
for mid in range(1, 1001):
    msg = {"business_connection_id": "mock", "chat": {"id": 22, "type": "private"},
           "from": {"id": 22}, "message_id": mid, "date": 1_800_000_000,
           "photo": [{"file_id": "x", "file_unique_id": "y"}]}
    event = {"update_id": mid, "business_message": msg}
    with db:
        bot.handle(store, event, "", None)
    if debug is not None:
        debug.observe(store, event, 1_800_000_000)
print(f"{bot.VERSION}, debug={sys.argv[2]}, rows={debug.written if debug else 0}, peak_RSS={resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024:.2f} MiB")
