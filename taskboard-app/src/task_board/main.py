"""TaskBoard FastAPI application factory."""
from fastapi import FastAPI

from task_board import admin, api, db


def create_app() -> FastAPI:
    app = FastAPI(title="TaskBoard", version="0.1.0", description="Second reference application for ReplaySmith generalization tests.")
    app.include_router(api.router)
    app.include_router(admin.router)

    @app.on_event("startup")
    async def _seed():
        db.conn()

    @app.get("/health")
    async def health():
        return {"status": "healthy", "app": "TaskBoard", "version": "0.1.0"}

    return app


app = create_app()
