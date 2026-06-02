from fastapi import FastAPI, HTTPException, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
import uvicorn
import json
import time
import logging
from datetime import datetime, timedelta
from typing import Optional
from app.pipeline import VideoPipeline
from app.store import EventStore
from app.models import MetricsResponse, FunnelResponse, AnomalyResponse, HealthResponse

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

app = FastAPI(title="Store Intelligence System", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

event_store = EventStore()
pipeline = VideoPipeline(event_store)


import threading

@app.on_event("startup")
async def startup():
    logger.info("Starting Store Intelligence System...")

    threading.Thread(
        target=pipeline.process_videos,
        args=("/data/videos",),
        daemon=True
    ).start()




@app.get("/health", response_model=HealthResponse)
def health():
    return {
        "status": "ok",
        "timestamp": datetime.utcnow().isoformat(),
        "events_processed": len(event_store.events),
        "videos_processed": pipeline.videos_processed,
    }


@app.get("/metrics", response_model=MetricsResponse)
def metrics(start: Optional[str] = None, end: Optional[str] = None):
    data = event_store.get_metrics(start, end)
    logger.info(f"/metrics called → {data}")
    return data


@app.get("/funnel", response_model=FunnelResponse)
def funnel(start: Optional[str] = None, end: Optional[str] = None):
    data = event_store.get_funnel(start, end)
    logger.info(f"/funnel called → {data}")
    return data


@app.get("/anomalies", response_model=AnomalyResponse)
def anomalies():
    data = event_store.get_anomalies()
    logger.info(f"/anomalies called → {len(data['anomalies'])} anomalies")
    return data


@app.get("/events")
def events(limit: int = 100, event_type: Optional[str] = None):
    evts = event_store.events
    if event_type:
        evts = [e for e in evts if e["event_type"] == event_type]
    return {"events": evts[-limit:], "total": len(evts)}


@app.get("/zones")
def zones():
    return event_store.get_zone_stats()


if __name__ == "__main__":
    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=False)
