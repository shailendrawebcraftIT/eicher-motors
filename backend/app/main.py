import logging
import sys
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import get_settings
from app.core.logger import setup_logging
from app.db.mongodb import init_indexes
from app.routes import auth, maps, dxf, compare

setup_logging()
logger = logging.getLogger(__name__)
settings = get_settings()

# Ensure existing pipeline modules are importable (ocr_engine.py etc.).
pipeline_root = Path(settings.pipeline_root).resolve()
if str(pipeline_root) not in sys.path:
    sys.path.append(str(pipeline_root))

app = FastAPI(title=settings.project_name)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list(),
    allow_credentials=True,
    allow_methods=['*'],
    allow_headers=['*'],
)

app.include_router(auth.router, prefix=settings.api_prefix)
app.include_router(maps.router, prefix=settings.api_prefix)
app.include_router(dxf.router, prefix=settings.api_prefix)
app.include_router(compare.router, prefix=settings.api_prefix)

from fastapi.staticfiles import StaticFiles
static_dir = Path("static")
if not static_dir.exists():
    static_dir.mkdir(parents=True, exist_ok=True)
    logger.info("Created missing static directory: %s", static_dir.resolve())

app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")


@app.get('/health')
async def health() -> dict:
    return {'status': 'ok'}


@app.on_event('startup')
async def on_startup() -> None:
    settings.upload_path()
    await init_indexes()
    logger.info('API started with upload dir: %s', settings.upload_path())
