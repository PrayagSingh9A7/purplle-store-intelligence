# Store Intelligence System
### Purplle Tech Challenge 2026 — Round 2

An end-to-end AI-powered store intelligence pipeline that processes raw CCTV footage and produces business metrics including footfall counts, dwell times, conversion funnels, zone analytics, and anomaly detection.

---

## Quick Start

```bash
# 1. Clone the repo
git clone <your-repo-url>
cd store-intelligence

# 2. Place your CCTV video files
mkdir -p data/videos
cp /path/to/your/videos/*.mp4 data/videos/

# 3. Run
docker compose up --build

# 4. API is available at http://localhost:8000
```

> **Note:** If no videos are placed in `data/videos/`, the system runs in **synthetic demo mode** and generates realistic store traffic data automatically.

---

## API Endpoints

| Endpoint | Description |
|---|---|
| `GET /health` | System health + processing status |
| `GET /metrics` | KPIs: entries, conversion rate, dwell time |
| `GET /funnel` | 4-stage conversion funnel |
| `GET /anomalies` | Detected anomalies |
| `GET /events?limit=100` | Raw event log |
| `GET /zones` | Per-zone visit stats |

### Optional query params (metrics + funnel):
```
?start=2026-05-29T10:00:00&end=2026-05-29T18:00:00
```

### Example responses:

```bash
curl http://localhost:8000/metrics
```
```json
{
  "total_entries": 122,
  "total_exits": 118,
  "total_purchases": 49,
  "conversion_rate": 0.4016,
  "avg_dwell_seconds": 312.4,
  "zone_visit_counts": {
    "skincare": 89,
    "FOH": 76,
    "makeup": 54,
    "cash_counter": 49
  }
}
```

```bash
curl http://localhost:8000/funnel
```
```json
{
  "funnel": [
    {"stage": "Entered Store",    "count": 122, "drop_pct": 0},
    {"stage": "Browsed Products", "count": 108, "drop_pct": 11.5},
    {"stage": "Reached Counter",  "count": 52,  "drop_pct": 51.9},
    {"stage": "Purchased",        "count": 49,  "drop_pct": 5.8}
  ],
  "overall_conversion": "40.2%"
}
```

---

## Architecture

See [DESIGN.md](DESIGN.md) for full system architecture.

See [CHOICES.md](CHOICES.md) for engineering decisions and trade-offs.

---

## Detection Pipeline

- **Primary detector:** YOLOv8-nano (people class only, conf=0.4)
- **Fallback:** OpenCV HOG detector (no model download needed)
- **Tracker:** Custom IoU-based tracker with re-entry handling
- **Staff exclusion:** HSV color-based uniform detection
- **Zone mapping:** 6 zones based on Brigade Road store layout

---

## Running Tests

```bash
# Without Docker
pip install -r requirements.txt
pip install pytest
pytest tests/ -v

# With Docker
docker compose exec store-intelligence pytest tests/ -v
```

---

## Project Structure

```
store-intelligence/
├── app/
│   ├── main.py          # FastAPI app + endpoints
│   ├── pipeline.py      # Video processing + YOLO detection
│   ├── store.py         # Event store + metrics computation
│   └── models.py        # Pydantic response models
├── tests/
│   └── test_system.py   # Unit + integration tests
├── data/
│   ├── videos/          # Place CCTV footage here
│   └── events/          # Generated events.jsonl
├── Dockerfile
├── docker-compose.yml
├── requirements.txt
├── DESIGN.md
└── CHOICES.md
```
## Notes

- Video processing runs asynchronously in the background after startup.
- API endpoints become available immediately.
- Metrics update progressively as videos are processed.
- If YOLO model loading is unavailable, the system automatically falls back to OpenCV HOG detection.
