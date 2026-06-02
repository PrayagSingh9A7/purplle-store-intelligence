# CHOICES.md — Engineering Decisions & Trade-offs

## 1. YOLOv8-nano over Larger Models

**Decision:** Use `yolov8n` (nano) as the primary detector.

**Reasoning:**
- This challenge runs on reviewer laptops — likely no GPU available
- YOLOv8n runs at ~30fps on CPU vs ~3fps for YOLOv8m (medium)
- For pedestrian counting at a store entrance, nano-level accuracy (mAP~37) is sufficient — we don't need to distinguish facial features
- The larger models improve accuracy by ~10% absolute but cost 10x more compute

**Trade-off:** May miss some partially occluded people. Acceptable given the stated goal: "reasonable error margin, not perfection."

---

## 2. Custom IoU Tracker over DeepSORT / ByteTrack

**Decision:** Implement a simple IoU-based tracker instead of using DeepSORT or ByteTrack.

**Reasoning:**
- DeepSORT requires a re-identification model (another 50MB+ download)
- ByteTrack adds a Kalman filter — beneficial for fast-moving objects, overkill for slow-walking shoppers
- In a retail store, people move slowly and predictably — simple IoU matching with a 30-frame buffer is sufficient
- Fewer dependencies = faster `docker compose up` = better reviewer experience

**Trade-off:** May lose track of people during severe occlusion. Mitigated by the 2-minute re-entry window.

---

## 3. In-Memory EventStore over a Database

**Decision:** Keep all events in a Python dict/list during runtime. Flush to JSONL at the end.

**Reasoning:**
- For 5 videos × 8 minutes = 40 minutes of footage, total events will be ~10,000 — trivially fits in RAM
- Adding PostgreSQL or Redis adds setup complexity and docker-compose dependencies that could fail during reviewer evaluation
- Sub-millisecond API responses from in-memory store vs ~5ms for DB queries — faster demo

**Trade-off:** Events lost on crash before finalize(). Acceptable for a batch processing system. In production, would stream to Kafka → TimescaleDB.

---

## 4. Background Video Processing over Startup Blocking

Decision: Start API immediately and process videos asynchronously in the background.

Reasoning:
- Reviewers can access /health and /metrics immediately after docker compose up.
- Processing large CCTV footage may take several minutes.
- Background processing improves usability and reviewer experience.
- Metrics are updated incrementally as events are generated.

Trade-off:
Metrics may be partially populated while processing is ongoing. The /health endpoint exposes processing progress.
---

## 5. Synthetic Fallback Mode

**Decision:** If no videos are found in `/data/videos/`, generate realistic synthetic events.

**Reasoning:**
- Ensures the system is always demonstrable even without video files
- Reviewers can run `docker compose up` and immediately see all API endpoints working
- Synthetic data follows realistic retail traffic patterns (hourly variation, 40% conversion rate)
- Makes the system self-contained for evaluation

**Trade-off:** Synthetic data is not real. Clearly labeled in event schema with `video: "synthetic_*"`.

---

## 6. Staff Exclusion by HSV Color Detection

**Decision:** Detect staff by orange uniform color in HSV color space.

**Reasoning:**
- Purplle store staff wear identifiable orange uniforms
- HSV-based color detection is fast (< 1ms per bbox) and requires no additional model
- Alternative: train a custom staff/visitor classifier — too complex for this timeline

**Trade-off:** May mis-classify customers in orange clothing as staff. Acceptable edge case; the threshold is set conservatively at 15% orange pixels.

---

## 7. Session-based Funnel (No Double Counting)

**Decision:** Funnel computed per session (one entry = one session) not per event.

**Reasoning:**
- A person visiting the cash counter twice in one trip should count as 1 conversion, not 2
- Session model is the standard retail analytics approach
- Prevents inflated conversion rates from re-entry or zone revisits

**Implementation:** `_person_sessions[pid]` dict is updated on each event; funnel reads final state per session.

---

## What I Would Do With More Time

1. **Re-ID model** — Add appearance features to tracker to handle cross-camera tracking
2. **RTSP ingestion** — Replace batch processing with real-time stream consumer
3. **Dashboard** — Add a Grafana dashboard connected to the `/metrics` endpoint
4. **Better staff detection** — Fine-tune a classifier on Purplle staff images
5. **Heatmap generation** — Generate spatial heatmaps of zone density over time
6. **POS integration** — Replace inferred purchases with real transaction data
