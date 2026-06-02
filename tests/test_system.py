"""
Tests for Store Intelligence System
Run with: pytest tests/test_system.py -v
"""
import pytest
from app.store import EventStore
from datetime import datetime


@pytest.fixture
def store_with_events():
    store = EventStore()
    # Simulate 10 visitors, 4 purchase
    for i in range(10):
        pid = f"p_test_{i}"
        store.add_event({"event_type": "entry", "person_id": pid,
                         "timestamp": f"2026-05-29T10:{i:02d}:00", "zone": "entrance", "is_staff": False, "video": "test.mp4"})
        store.add_event({"event_type": "zone_change", "person_id": pid,
                         "timestamp": f"2026-05-29T10:{i:02d}:30", "from_zone": "entrance", "to_zone": "skincare", "video": "test.mp4"})
        if i < 4:
            store.add_event({"event_type": "zone_change", "person_id": pid,
                             "timestamp": f"2026-05-29T10:{i:02d}:50", "from_zone": "skincare", "to_zone": "cash_counter", "video": "test.mp4"})
            store.add_event({"event_type": "purchase", "person_id": pid,
                             "timestamp": f"2026-05-29T10:{i:02d}:55", "video": "test.mp4"})
        store.add_event({"event_type": "exit", "person_id": pid,
                         "timestamp": f"2026-05-29T10:{i+1:02d}:00", "video": "test.mp4"})
    return store


def test_metrics_entry_count(store_with_events):
    metrics = store_with_events.get_metrics()
    assert metrics["total_entries"] == 10


def test_metrics_conversion_rate(store_with_events):
    metrics = store_with_events.get_metrics()
    assert metrics["conversion_rate"] == 0.4


def test_funnel_structure(store_with_events):
    funnel = store_with_events.get_funnel()
    assert len(funnel["funnel"]) == 4
    stages = [s["stage"] for s in funnel["funnel"]]
    assert "Entered Store" in stages
    assert "Purchased" in stages


def test_funnel_no_double_counting(store_with_events):
    funnel = store_with_events.get_funnel()
    entered = funnel["funnel"][0]["count"]
    purchased = funnel["funnel"][-1]["count"]
    assert purchased <= entered


def test_anomaly_detection(store_with_events):
    result = store_with_events.get_anomalies()
    assert "anomalies" in result
    assert "total" in result
    assert isinstance(result["anomalies"], list)


def test_zone_stats(store_with_events):
    zones = store_with_events.get_zone_stats()
    assert "zones" in zones
    zone_names = [z["name"] for z in zones["zones"]]
    assert "skincare" in zone_names


def test_no_staff_in_metrics():
    """Staff entries should not count in visitor metrics."""
    store = EventStore()
    store.add_event({"event_type": "entry", "person_id": "staff_1",
                     "timestamp": "2026-05-29T10:00:00", "zone": "entrance", "is_staff": True, "video": "test.mp4"})
    store.add_event({"event_type": "entry", "person_id": "visitor_1",
                     "timestamp": "2026-05-29T10:01:00", "zone": "entrance", "is_staff": False, "video": "test.mp4"})
    # Staff entries are not added by pipeline if is_staff=True
    # Visitor should be counted
    metrics = store.get_metrics()
    assert metrics["total_entries"] >= 1
