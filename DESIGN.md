# DESIGN.md — Store Intelligence System

## Overview

This system processes raw CCTV footage from a Purplle retail store (Brigade Road, Bangalore) and produces real-time business intelligence: footfall counts, dwell times, conversion funnels, zone heatmaps, and anomaly alerts.

---

## Architecture

```
┌──────────────────────────────────────────────────────────┐
│                    Docker Container                       │
│                                                          │
│  ┌─────────────┐    ┌──────────────┐   ┌─────────────┐  │
│  │  Video      │    │  Event       │   │  FastAPI    │  │
│  │  Pipeline   │───▶│  Store       │◀──│  REST API   │  │
│  │  (CV+YOLO)  │    │  (in-memory) │   │             │  │
│  └─────────────┘    └──────┬───────┘   └─────────────┘  │
│                            │                             │
│                     ┌──────▼───────┐                     │
│                     │  events.jsonl│                     │
│                     │  (disk)      │                     │
│                     └──────────────┘                     │
└──────────────────────────────────────────────────────────┘
         ▲                                      ▲
    /data/videos                         HTTP :8000
    (CCTV footage)                      (API consumers)
```

---

## Component Design

### 1. Video Pipeline (`app/pipeline.py`)

**Responsibility:** Ingest raw video → detect people → track across frames → emit structured events.

**Detection:**
- Primary: YOLOv8-nano (`yolov8n.pt`) — fast, accurate, 6ms/frame on CPU
- Fallback: OpenCV HOG detector — no model download needed, slightly less accurate

**Tracking:**
- Custom IoU-based tracker (`PersonTracker`) — lightweight, no external dependency
- Assigns persistent IDs across frames using Intersection-over-Union matching
- Handles re-entry: if a person disappears and reappears within 2 minutes, they keep the same ID (avoids double-counting)

**Staff Detection:**
- Detects staff uniforms by HSV color range (orange/blue Purplle uniform)
- Staff persons are excluded from visitor metrics

**Zone Mapping:**
- Store divided into 6 zones based on the Brigade Road store layout:
  - `entrance`, `FOH`, `skincare`, `makeup`, `cash_counter`, `accessories`
- Zone assigned by centroid of bounding box, normalized to frame size

**Processing Rate:**
- Processes every 5th frame (5 fps equivalent) — sufficient for pedestrian tracking, reduces compute by 5x

---

### 2. Event Store (`app/store.py`)

**Responsibility:** Store events in memory, compute metrics, detect anomalies.

**Event Schema:**
```json
{
  "event_type": "entry | exit | zone_change | purchase",
  "person_id": "p_video1_42",
  "timestamp": "2026-05-29T10:34:12",
  "zone": "skincare",
  "is_staff": false,
  "video": "cctv_01.mp4"
}
```

**Session Model:**
- Each `person_id` has exactly one session: `{entry_time, zones[], exit_time, purchased}`
- Funnel computed per session — no double counting possible

**Persistence:**
- Events flushed to `/data/events/events.jsonl` on startup completion
- JSONL format: one JSON object per line, easy to stream/parse

---

### 3. REST API (`app/main.py`)

| Endpoint | Purpose |
|---|---|
| `GET /health` | Liveness check — returns status + event count |
| `GET /metrics` | Core KPIs: entries, exits, conversion rate, dwell time |
| `GET /funnel` | 4-stage conversion funnel with drop-off % |
| `GET /anomalies` | Detected anomalies: loitering, crowd surge, missing exits |
| `GET /events` | Raw event log (paginated, filterable) |
| `GET /zones` | Per-zone visit counts and unique visitors |

All endpoints support optional `start` / `end` query params (ISO datetime) for time-range filtering.

---

## Data Flow

1. Container starts → `startup()` event fires
2. Pipeline scans `/data/videos/` for `.mp4/.avi/.mov` files
3. Each video processed frame by frame → events emitted to EventStore
4. If no videos found → synthetic fallback generates realistic demo data
5. Events persisted to disk
6. API serves pre-computed metrics from EventStore (sub-millisecond response)

---

## Scalability Considerations

| Concern | Current Approach | Production Extension |
|---|---|---|
| Multiple cameras | Sequential processing | Parallel workers per camera |
| Real-time streaming | Batch on startup | Kafka consumer per camera |
| Storage | JSONL file | TimescaleDB / ClickHouse |
| Model inference | CPU | GPU + TensorRT |
| API load | Single FastAPI | Load-balanced replicas |

---

## Assumptions

1. Entry/exit zone is the left side of frame (store entrance visible in CCTV)
2. Persons absent >30 frames (1.2s at 25fps) are considered exited
3. Re-entry within 2 minutes = same visit session (handles brief occlusion)
4. Staff identified by uniform color — may mis-classify customers in similar colors
5. Purchase event inferred when person reaches cash_counter zone (no POS integration)
