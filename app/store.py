import json
import logging
from datetime import datetime, timedelta
from collections import defaultdict
from pathlib import Path

logger = logging.getLogger(__name__)
EVENTS_FILE = "/data/events/events.jsonl"


class EventStore:
    def __init__(self):
        self.events = []
        self._entry_ids = set()
        self._exit_ids = set()
        self._purchase_ids = set()
        self._person_sessions = {}  # pid -> {entry_time, zones, exit_time}

    def add_event(self, event: dict):
        self.events.append(event)
        pid = event.get("person_id")
        etype = event.get("event_type")

        if etype == "entry":
            self._entry_ids.add(pid)
            self._person_sessions[pid] = {
                "entry_time": event["timestamp"],
                "zones": [],
                "exit_time": None,
                "purchased": False,
            }
        elif etype == "exit":
            self._exit_ids.add(pid)
            if pid in self._person_sessions:
                self._person_sessions[pid]["exit_time"] = event["timestamp"]
        elif etype == "zone_change":
            if pid in self._person_sessions:
                self._person_sessions[pid]["zones"].append(event.get("to_zone"))
        elif etype == "purchase":
            self._purchase_ids.add(pid)
            if pid in self._person_sessions:
                self._person_sessions[pid]["purchased"] = True

    def has_entry(self, pid: str) -> bool:
        return pid in self._entry_ids

    def finalize(self):
        """Persist events to disk."""
        Path("/data/events").mkdir(parents=True, exist_ok=True)
        with open(EVENTS_FILE, "w") as f:
            for e in self.events:
                f.write(json.dumps(e) + "\n")
        logger.info(f"Persisted {len(self.events)} events to {EVENTS_FILE}")

    def _filter_sessions(self, start=None, end=None):
        sessions = self._person_sessions
        if start:
            s = datetime.fromisoformat(start)
            sessions = {k: v for k, v in sessions.items()
                        if datetime.fromisoformat(v["entry_time"]) >= s}
        if end:
            e = datetime.fromisoformat(end)
            sessions = {k: v for k, v in sessions.items()
                        if datetime.fromisoformat(v["entry_time"]) <= e}
        return sessions

    def get_metrics(self, start=None, end=None) -> dict:
        sessions = self._filter_sessions(start, end)
        total_entries = len(sessions)
        total_exits = sum(1 for s in sessions.values() if s["exit_time"])
        total_purchases = sum(1 for s in sessions.values() if s["purchased"])

        conversion_rate = round(total_purchases / total_entries, 4) if total_entries else 0

        dwell_times = []
        for s in sessions.values():
            if s["entry_time"] and s["exit_time"]:
                entry = datetime.fromisoformat(s["entry_time"])
                exit_ = datetime.fromisoformat(s["exit_time"])
                diff = (exit_ - entry).total_seconds()
                if 0 < diff < 7200:  # sanity: under 2 hours
                    dwell_times.append(diff)

        avg_dwell = round(sum(dwell_times) / len(dwell_times), 1) if dwell_times else 0

        zone_counts = defaultdict(int)
        for s in sessions.values():
            for z in s["zones"]:
                zone_counts[z] += 1

        return {
            "total_entries": total_entries,
            "total_exits": total_exits,
            "total_purchases": total_purchases,
            "conversion_rate": conversion_rate,
            "avg_dwell_seconds": avg_dwell,
            "zone_visit_counts": dict(zone_counts),
            "period": {"start": start, "end": end},
        }

    def get_funnel(self, start=None, end=None) -> dict:
        sessions = self._filter_sessions(start, end)
        entered = len(sessions)
        browsed = sum(1 for s in sessions.values() if len(s["zones"]) > 0)
        reached_counter = sum(
            1 for s in sessions.values()
            if "cash_counter" in s["zones"]
        )
        purchased = sum(1 for s in sessions.values() if s["purchased"])

        def pct(a, b):
            return round(a / b * 100, 1) if b else 0

        return {
            "funnel": [
                {"stage": "Entered Store",      "count": entered,         "drop_pct": 0},
                {"stage": "Browsed Products",   "count": browsed,         "drop_pct": pct(entered - browsed, entered)},
                {"stage": "Reached Counter",    "count": reached_counter, "drop_pct": pct(browsed - reached_counter, browsed)},
                {"stage": "Purchased",          "count": purchased,       "drop_pct": pct(reached_counter - purchased, reached_counter)},
            ],
            "overall_conversion": f"{pct(purchased, entered)}%",
        }

    def get_anomalies(self) -> dict:
        anomalies = []

        # Anomaly 1: Loitering — dwell > 30 minutes without purchase
        for pid, s in self._person_sessions.items():
            if s["exit_time"] and not s["purchased"]:
                entry = datetime.fromisoformat(s["entry_time"])
                exit_ = datetime.fromisoformat(s["exit_time"])
                dwell = (exit_ - entry).total_seconds()
                if dwell > 1800:
                    anomalies.append({
                        "type": "loitering",
                        "person_id": pid,
                        "dwell_seconds": int(dwell),
                        "timestamp": s["entry_time"],
                        "severity": "medium",
                        "description": f"Person stayed {int(dwell/60)} min without purchase",
                    })

        # Anomaly 2: Crowd surge — more than 15 people in store at same time
        # Build occupancy timeline
        timeline = defaultdict(int)
        for s in self._person_sessions.values():
            if s["entry_time"]:
                bucket = s["entry_time"][:13]  # hourly bucket
                timeline[bucket] += 1

        avg_occ = sum(timeline.values()) / len(timeline) if timeline else 0
        for bucket, count in timeline.items():
            if count > max(15, avg_occ * 2):
                anomalies.append({
                    "type": "crowd_surge",
                    "timestamp": bucket + ":00:00",
                    "count": count,
                    "severity": "high",
                    "description": f"Unusually high footfall: {count} entries in hour {bucket}",
                })

        # Anomaly 3: Entry without exit (possible tailgating / missed exit)
        no_exit = [
            pid for pid, s in self._person_sessions.items()
            if not s["exit_time"]
        ]
        if len(no_exit) > 5:
            anomalies.append({
                "type": "missing_exits",
                "count": len(no_exit),
                "severity": "low",
                "description": f"{len(no_exit)} people tracked without recorded exit (occlusion/blind spot)",
                "timestamp": datetime.utcnow().isoformat(),
            })

        return {"anomalies": anomalies, "total": len(anomalies)}

    def get_zone_stats(self) -> dict:
        zone_counts = defaultdict(int)
        zone_unique = defaultdict(set)
        for pid, s in self._person_sessions.items():
            for z in s["zones"]:
                zone_counts[z] += 1
                zone_unique[z].add(pid)

        return {
            "zones": [
                {
                    "name": z,
                    "total_visits": zone_counts[z],
                    "unique_visitors": len(zone_unique[z]),
                }
                for z in zone_counts
            ]
        }
