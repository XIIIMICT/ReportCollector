from fastapi import APIRouter

from .auth.router import router as auth_router
from .collab.ws import router as collab_ws_router
from .kppk.router import router as kppk_router
from .logistics.router import router as logistics_router
from .mappings.router import router as mappings_router
from .raw_materials.router import router as raw_materials_router
from .renovation.router import router as renovation_router

api_router = APIRouter(prefix="/api")
api_router.include_router(auth_router)
api_router.include_router(raw_materials_router)
api_router.include_router(renovation_router)
api_router.include_router(kppk_router)
api_router.include_router(logistics_router)
api_router.include_router(mappings_router)
api_router.include_router(collab_ws_router)
