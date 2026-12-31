import os
from pathlib import Path

from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app.database import engine
from app.routes.category_routes import router as category_router
from app.routes.grievance_routes import router as grievance_router
from app.routes.incident_routes import router as incident_router
from app.routes.auth_routes import router as auth_router
from app.routes.admin_routes import router as admin_router
from app.routes.department_routes import router as department_router
from app.routes.workflow_routes import router as workflow_router
from app.routes.workflow_routes import notifications_router
from app.routes.predictive_routes import router as predictive_router
from app.routes.hotspot_routes import router as hotspot_router
from app.routes.internal_automation_routes import router as internal_automation_router
from app.routes.community_routes import router as community_router
from app.routes.task_coordination_routes import router as task_coordination_router
from app.routes.citizen_draft_routes import router as citizen_draft_router
from app.routes.policy_routes import router as policy_router
from app.routes.supervisor_routes import router as supervisor_router


app = FastAPI(
    title="GrievSathi API",
    description="Grievance redressal platform",
    version="1.1.0",
)

frontend_origins = os.getenv("FRONTEND_ORIGINS", "")
allowed_origins = [
    origin.strip().rstrip("/")
    for origin in frontend_origins.split(",")
    if origin.strip()
]
if not allowed_origins:
    raise RuntimeError(
        "FRONTEND_ORIGINS must contain the deployed Vercel frontend origin."
    )

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(grievance_router)
app.include_router(incident_router)
app.include_router(category_router)
app.include_router(department_router)
app.include_router(workflow_router)
app.include_router(notifications_router)
app.include_router(auth_router)
app.include_router(admin_router)
app.include_router(predictive_router)
app.include_router(hotspot_router)
app.include_router(internal_automation_router)
app.include_router(community_router)
app.include_router(task_coordination_router)
app.include_router(citizen_draft_router)
app.include_router(policy_router)
app.include_router(supervisor_router)


@app.on_event("startup")
def apply_database_migrations():
    """Apply pending migrations without taking the API offline on failure."""
    import logging

    logger = logging.getLogger("grievsathi.migrations")
    backend_dir = Path(__file__).resolve().parent.parent
    alembic_config = Config(str(backend_dir / "alembic.ini"))
    try:
        command.upgrade(alembic_config, "head")
        logger.info("Database migrations are up to date.")
    except Exception:
        logger.exception(
            "Database migration failed during startup. "
            "Continuing with the existing schema; pending migration must be fixed."
        )


@app.get("/")
def home():
    return {"message": "Welcome to GrievSathi API", "status": "running"}


@app.get("/health")
def health():
    return {"status": "healthy"}


@app.get("/db-health")
def database_health():
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        return {"database": "connected", "status": "healthy"}
    except Exception:
        return {"database": "disconnected", "status": "unhealthy"}
