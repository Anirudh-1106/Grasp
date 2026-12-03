"""Gateway app with every stage mounted, plus per-stage factories.

    uvicorn grasp.services.app:create_app --factory              # everything
    uvicorn grasp.services.app:create_detect_app --factory       # e.g. Detect + dashboards only
"""

from __future__ import annotations

import os
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from grasp.services import dashboard, decide, deliver, detect, ingest, lti, privacy, prove
from grasp.services.context import Context, make_app

ROOT = Path(__file__).resolve().parents[2]
# Built front-end assets. Defaults suit a source checkout; containers set the env vars.
DASHBOARD_DIST = Path(os.environ.get("GRASP_DASHBOARD_DIST", ROOT / "dashboard" / "dist"))
SDK_DIST = Path(os.environ.get("GRASP_SDK_DIST", ROOT / "sdk" / "dist"))


def create_app(context: Context | None = None) -> FastAPI:
    app = make_app("grasp", ingest.router, detect.router, decide.router, deliver.router, prove.router,
                   privacy.router, lti.router, dashboard.router, context=context, run_retention=True)
    origins = [o.strip() for o in app.state.ctx.settings.cors_origins.split(",") if o.strip()]
    app.add_middleware(CORSMiddleware, allow_origins=origins, allow_methods=["*"],
                       allow_headers=["Authorization", "Content-Type"])
    if DASHBOARD_DIST.exists():
        app.mount("/app", StaticFiles(directory=DASHBOARD_DIST, html=True), name="dashboard")
    if SDK_DIST.exists():
        app.mount("/sdk", StaticFiles(directory=SDK_DIST), name="sdk")   # ES module for LMS pages
    return app


def create_ingest_app(context: Context | None = None) -> FastAPI:
    return make_app("grasp-ingest", ingest.router, privacy.router, context=context, run_retention=True)


def create_detect_app(context: Context | None = None) -> FastAPI:
    return make_app("grasp-detect", detect.router, dashboard.router, context=context)


def create_decide_app(context: Context | None = None) -> FastAPI:
    return make_app("grasp-decide", decide.router, context=context)


def create_deliver_app(context: Context | None = None) -> FastAPI:
    return make_app("grasp-deliver", deliver.router, lti.router, context=context)


def create_prove_app(context: Context | None = None) -> FastAPI:
    return make_app("grasp-prove", prove.router, context=context)
