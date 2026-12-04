import json
from pathlib import Path
from datetime import datetime
from threading import Lock

LOG_FILE = Path(__file__).parent / "agent_logs.jsonl"

_lock = Lock()


def log_event(
    component: str,
    event_type: str,
    message: str,
    **kwargs
):
    record = {
        "timestamp": datetime.utcnow().isoformat() + "Z",
        "component": component,
        "event_type": event_type,
        "message": message,
        **kwargs
    }

    with _lock:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps(record) + "\n")