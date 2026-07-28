"""App FastAPI del anotador: sirve la UI y la API que lee/escribe el CSV."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

from .state import AnnotationState

PACKAGE_DIR = Path(__file__).parent


class LabelRequest(BaseModel):
    label: str


def create_app(csv_path: str | Path, labels: list[str]) -> FastAPI:
    state = AnnotationState(csv_path, labels)
    app = FastAPI(title="Anotador de pasajes")
    app.state.annotation = state
    app.mount("/static", StaticFiles(directory=PACKAGE_DIR / "static"), name="static")
    templates = Jinja2Templates(directory=PACKAGE_DIR / "templates")

    @app.get("/", response_class=HTMLResponse)
    def index(request: Request):
        return templates.TemplateResponse(
            request,
            "index.html",
            {"labels": labels, "csv_path": str(state.csv_path)},
        )

    @app.get("/api/state")
    def get_state():
        return {
            "total": state.total(),
            "labeled_count": state.labeled_count(),
            "current_index": state.first_unlabeled_index(),
            "labels": state.labels,
        }

    @app.get("/api/rows/{index}")
    def get_row(index: int):
        try:
            return state.get_row(index)
        except IndexError:
            raise HTTPException(status_code=404, detail="Fila fuera de rango")

    @app.post("/api/rows/{index}/label")
    def set_label(index: int, body: LabelRequest):
        try:
            when = datetime.now().isoformat(timespec="seconds")
            row = state.set_label(index, body.label, when)
        except IndexError:
            raise HTTPException(status_code=404, detail="Fila fuera de rango")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        return {
            "row": row,
            "labeled_count": state.labeled_count(),
            "next_unlabeled_index": state.next_unlabeled_index(index),
        }

    return app
