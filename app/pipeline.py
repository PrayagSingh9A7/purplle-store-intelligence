import cv2
import os
import json
import time
import logging
import numpy as np
from datetime import datetime, timedelta
from pathlib import Path

logger = logging.getLogger(__name__)

# Zone definitions based on Brigade Road store layout
# Normalized coordinates (0-1) relative to frame size
ZONES = {
    "entrance": {"x1": 0.0, "y1": 0.3, "x2": 0.08, "y2": 0.8},
    "FOH":       {"x1": 0.2, "y1": 0.2, "x2": 0.75, "y2": 0.85},
    "skincare":  {"x1": 0.08, "y1": 0.05, "x2": 0.55, "y2": 0.25},
    "makeup":    {"x1": 0.35, "y1": 0.55, "x2": 0.65, "y2": 0.85},
    "cash_counter": {"x1": 0.75, "y1": 0.2, "x2": 0.92, "y2": 0.65},
    "accessories": {"x1": 0.78, "y1": 0.05, "x2": 0.95, "y2": 0.25},
}

# Staff badge color range (orange/blue uniform detection in HSV)
STAFF_HSV_LOWER = np.array([10, 100, 100])
STAFF_HSV_UPPER = np.array([25, 255, 255])

REENTRY_WINDOW_SECONDS = 120  # person re-entering within 2 min = same visit


class PersonTracker:
    """Simple IoU-based tracker to maintain person IDs across frames."""

    def __init__(self, max_disappeared=30, iou_threshold=0.3):
        self.next_id = 0
        self.tracks = {}          # id -> {bbox, last_seen, zone, is_staff}
        self.max_disappeared = max_disappeared
        self.iou_threshold = iou_threshold
        self.lost_tracks = {}     # id -> last_seen_time (for re-entry)

    def _iou(self, a, b):
        ax1, ay1, ax2, ay2 = a
        bx1, by1, bx2, by2 = b
        ix1, iy1 = max(ax1, bx1), max(ay1, by1)
        ix2, iy2 = min(ax2, bx2), min(ay2, by2)
        inter = max(0, ix2 - ix1) * max(0, iy2 - iy1)
        if inter == 0:
            return 0.0
        area_a = (ax2 - ax1) * (ay2 - ay1)
        area_b = (bx2 - bx1) * (by2 - by1)
        return inter / (area_a + area_b - inter)

    def update(self, detections, frame_time):
        """detections: list of (x1,y1,x2,y2, is_staff)"""
        if not detections:
            for tid in list(self.tracks.keys()):
                self.tracks[tid]["disappeared"] += 1
                if self.tracks[tid]["disappeared"] > self.max_disappeared:
                    self.lost_tracks[tid] = frame_time
                    del self.tracks[tid]
            return {}

        matched = {}
        unmatched_det = list(range(len(detections)))

        for tid, track in list(self.tracks.items()):
            best_iou, best_det = 0, -1
            for di in unmatched_det:
                score = self._iou(track["bbox"], detections[di][:4])
                if score > best_iou:
                    best_iou, best_det = score, di
            if best_iou >= self.iou_threshold and best_det >= 0:
                matched[tid] = best_det
                unmatched_det.remove(best_det)
                self.tracks[tid].update({
                    "bbox": detections[best_det][:4],
                    "disappeared": 0,
                    "last_seen": frame_time,
                    "is_staff": detections[best_det][4],
                })
            else:
                self.tracks[tid]["disappeared"] += 1
                if self.tracks[tid]["disappeared"] > self.max_disappeared:
                    self.lost_tracks[tid] = frame_time
                    del self.tracks[tid]

        new_ids = {}
        for di in unmatched_det:
            # Check re-entry: if a lost track was near this bbox recently
            tid = self._check_reentry(detections[di][:4], frame_time)
            if tid is None:
                tid = self.next_id
                self.next_id += 1
            self.tracks[tid] = {
                "bbox": detections[di][:4],
                "disappeared": 0,
                "last_seen": frame_time,
                "is_staff": detections[di][4],
                "first_seen": frame_time,
            }
            new_ids[tid] = di

        return new_ids

    def _check_reentry(self, bbox, frame_time):
        for tid, lost_time in list(self.lost_tracks.items()):
            if (frame_time - lost_time).total_seconds() < REENTRY_WINDOW_SECONDS:
                del self.lost_tracks[tid]
                return tid  # same person re-entered
        return None

    def get_zone(self, bbox, frame_w, frame_h):
        cx = ((bbox[0] + bbox[2]) / 2) / frame_w
        cy = ((bbox[1] + bbox[3]) / 2) / frame_h
        for zone_name, z in ZONES.items():
            if z["x1"] <= cx <= z["x2"] and z["y1"] <= cy <= z["y2"]:
                return zone_name
        return "floor"


def is_staff(frame, bbox):
    """Detect staff by checking for staff uniform color in bbox region."""
    x1, y1, x2, y2 = [int(v) for v in bbox]
    h, w = frame.shape[:2]
    x1, y1 = max(0, x1), max(0, y1)
    x2, y2 = min(w, x2), min(h, y2)
    if x2 <= x1 or y2 <= y1:
        return False
    roi = frame[y1:y2, x1:x2]
    if roi.size == 0:
        return False
    hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, STAFF_HSV_LOWER, STAFF_HSV_UPPER)
    ratio = np.count_nonzero(mask) / (roi.shape[0] * roi.shape[1])
    return ratio > 0.15  # >15% orange pixels = staff


class VideoPipeline:
    def __init__(self, event_store):
        self.event_store = event_store
        self.videos_processed = 0

    def process_videos(self, video_dir: str):
        path = Path(video_dir)
        if not path.exists():
            logger.warning(f"Video directory {video_dir} not found — using synthetic mode")
            self._synthetic_fallback()
            return

        video_files = sorted(
            list(path.glob("*.mp4")) +
            list(path.glob("*.avi")) +
            list(path.glob("*.mov")) +
            list(path.glob("*.mkv"))
        )

        if not video_files:
            logger.warning("No video files found — using synthetic mode")
            self._synthetic_fallback()
            return

        logger.info(f"Found {len(video_files)} video(s) to process")

        # Try loading YOLO model
        try:
            from ultralytics import YOLO
            model = YOLO("yolov8n.pt")
            use_yolo = True
            logger.info("YOLOv8 model loaded successfully")
        except Exception as e:
            logger.warning(f"YOLO not available ({e}), using HOG detector")
            use_yolo = False
            hog = cv2.HOGDescriptor()
            hog.setSVMDetector(cv2.HOGDescriptor_getDefaultPeopleDetector())

        base_time = datetime(2026, 5, 29, 10, 0, 0)

        for video_path in video_files:
            logger.info(f"Processing {video_path.name}...")
            cap = cv2.VideoCapture(str(video_path))
            fps = cap.get(cv2.CAP_PROP_FPS) or 25
            total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
            tracker = PersonTracker()
            known_ids = set()
            frame_idx = 0
            process_every = max(1, int(fps ))  # process 5 fps

            while True:
                ret, frame = cap.read()
                if not ret:
                    break

                if frame_idx % process_every != 0:
                    frame_idx += 1
                    continue

                h, w = frame.shape[:2]
                frame_time = base_time + timedelta(seconds=frame_idx / fps)

                # Detect people
                detections = []
                if use_yolo:
                    results = model(frame, classes=[0], conf=0.4, verbose=False)
                    for r in results:
                        for box in r.boxes:
                            x1, y1, x2, y2 = box.xyxy[0].tolist()
                            staff = is_staff(frame, (x1, y1, x2, y2))
                            detections.append((x1, y1, x2, y2, staff))
                else:
                    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
                    rects, _ = hog.detectMultiScale(
                        gray, winStride=(8, 8), padding=(4, 4), scale=1.05
                    )
                    for (x, y, bw, bh) in rects:
                        staff = is_staff(frame, (x, y, x + bw, y + bh))
                        detections.append((x, y, x + bw, y + bh, staff))

                new_ids = tracker.update(detections, frame_time)

                # Emit entry event for new persons near entrance
                for tid, det_idx in new_ids.items():
                    if tid not in known_ids:
                        zone = tracker.get_zone(detections[det_idx][:4], w, h)
                        if detections[det_idx][4]:  # staff
                            continue
                        known_ids.add(tid)
                        self.event_store.add_event({
                            "event_type": "entry",
                            "person_id": f"p_{video_path.stem}_{tid}",
                            "timestamp": frame_time.isoformat(),
                            "zone": zone,
                            "is_staff": False,
                            "video": video_path.name,
                            "frame": frame_idx,
                        })

                # Emit zone_change events
                for tid, track in tracker.tracks.items():
                    zone = tracker.get_zone(track["bbox"], w, h)
                    prev_zone = track.get("zone", None)
                    if zone != prev_zone and not track.get("is_staff", False):
                        self.event_store.add_event({
                            "event_type": "zone_change",
                            "person_id": f"p_{video_path.stem}_{tid}",
                            "timestamp": frame_time.isoformat(),
                            "from_zone": prev_zone,
                            "to_zone": zone,
                            "video": video_path.name,
                        })
                        tracker.tracks[tid]["zone"] = zone

                # Emit exit events for disappeared tracks near entrance
                for tid, lost_time in list(tracker.lost_tracks.items()):
                    pid = f"p_{video_path.stem}_{tid}"
                    if self.event_store.has_entry(pid):
                        self.event_store.add_event({
                            "event_type": "exit",
                            "person_id": pid,
                            "timestamp": lost_time.isoformat(),
                            "video": video_path.name,
                        })

                frame_idx += 1

                             

                if frame_idx % 100 == 0:
                    logger.info(
                        f"{video_path.name}: {frame_idx}/{total_frames} frames "
                        f"({(frame_idx/total_frames)*100:.1f}%), "
                        f"{len(known_ids)} people seen"
                    )
            cap.release()
            base_time += timedelta(hours=2)
            self.videos_processed += 1
            logger.info(f"Done {video_path.name}: {len(known_ids)} unique visitors")

        self.event_store.finalize()

    def _synthetic_fallback(self):
        """Generate realistic synthetic events when no videos present."""
        import random
        random.seed(42)
        logger.info("Generating synthetic events for demo...")

        base_time = datetime(2026, 5, 29, 10, 0, 0)
        person_id = 0

        # Simulate 5 videos / ~8 min each = busy store day
        hourly_traffic = [12, 18, 25, 30, 22, 15]  # morning to evening

        for hour_offset, traffic in enumerate(hourly_traffic):
            for _ in range(traffic):
                entry_time = base_time + timedelta(
                    hours=hour_offset,
                    minutes=random.randint(0, 59),
                    seconds=random.randint(0, 59)
                )
                pid = f"p_synth_{person_id}"
                person_id += 1

                self.event_store.add_event({
                    "event_type": "entry",
                    "person_id": pid,
                    "timestamp": entry_time.isoformat(),
                    "zone": "entrance",
                    "is_staff": False,
                    "video": f"synthetic_hour_{hour_offset}.mp4",
                })

                # Zones visited
                zones = random.sample(["skincare", "FOH", "makeup", "accessories"], k=random.randint(1, 3))
                t = entry_time
                for z in zones:
                    t += timedelta(seconds=random.randint(30, 180))
                    self.event_store.add_event({
                        "event_type": "zone_change",
                        "person_id": pid,
                        "timestamp": t.isoformat(),
                        "from_zone": "entrance",
                        "to_zone": z,
                        "video": f"synthetic_hour_{hour_offset}.mp4",
                    })

                # 40% convert (go to cash counter)
                if random.random() < 0.40:
                    t += timedelta(seconds=random.randint(60, 300))
                    self.event_store.add_event({
                        "event_type": "zone_change",
                        "person_id": pid,
                        "timestamp": t.isoformat(),
                        "from_zone": zones[-1],
                        "to_zone": "cash_counter",
                        "video": f"synthetic_hour_{hour_offset}.mp4",
                    })
                    self.event_store.add_event({
                        "event_type": "purchase",
                        "person_id": pid,
                        "timestamp": (t + timedelta(seconds=random.randint(60, 120))).isoformat(),
                        "video": f"synthetic_hour_{hour_offset}.mp4",
                    })

                # Exit
                exit_time = t + timedelta(seconds=random.randint(30, 120))
                self.event_store.add_event({
                    "event_type": "exit",
                    "person_id": pid,
                    "timestamp": exit_time.isoformat(),
                    "video": f"synthetic_hour_{hour_offset}.mp4",
                })

        self.event_store.finalize()
        logger.info(f"Synthetic mode: {len(self.event_store.events)} events generated")
        self.videos_processed = 5
