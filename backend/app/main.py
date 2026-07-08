from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from app.database import Base, engine
from app.mqtt_client import iniciar_assinante_telemetria, parar_assinante_telemetria
from app.routers import auth, devices

settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    iniciar_assinante_telemetria()
    yield
    parar_assinante_telemetria()


app = FastAPI(title="HydroPrecision Cloud API", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[origem.strip() for origem in settings.cors_origins.split(",")],
    allow_methods=["*"],
    allow_headers=["*"],
)

Base.metadata.create_all(bind=engine)

app.include_router(auth.router)
app.include_router(devices.router)


@app.get("/health")
def health():
    return {"status": "ok"}
