"""Gateway app with every stage mounted, plus per-stage factories.

    uvicorn grasp.services.app:create_app --factory              # everything
    uvicorn grasp.services.app:create_detect_app --factory       # e.g. Detect + dashboards only
"""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from grasp.services import dashboard, decide, deliver, detect, ingest, lti, privacy, prove
from grasp.services.context import Context, make_app

DASHBOARD_DIST = Path(__file__).resolve().parents[2] / "dashboard" / "dist"


def create_app(context: Context | None = None) -> FastAPI:
    app = make_app("grasp", ingest.router, detect.router, decide.router, deliver.router, prove.router,
                   privacy.router, lti.router, dashboard.router, context=context)
    app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173"], allow_methods=["*"],
                       allow_headers=["*"])
    if DASHBOARD_DIST.exists():
        app.mount("/app", StaticFiles(directory=DASHBOARD_DIST, html=True), name="dashboard")
    return app


def create_ingest_app(context: Context | None = None) -> FastAPI:
    return make_app("grasp-ingest", ingest.router, privacy.router, context=context)


def create_detect_app(context: Context | None = None) -> FastAPI:
    return make_app("grasp-detect", detect.router, dashboard.router, context=context)


def create_decide_app(context: Context | None = None) -> FastAPI:
    return make_app("grasp-decide", decide.router, context=context)


def create_deliver_app(context: Context | None = None) -> FastAPI:
    return make_app("grasp-deliver", deliver.router, lti.router, context=context)


def create_prove_app(context: Context | None = None) -> FastAPI:
    return make_app("grasp-prove", prove.router, context=context)
