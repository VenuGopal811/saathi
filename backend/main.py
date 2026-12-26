from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import db
from sarvam import SarvamError


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.create_tables()
    yield


app = FastAPI(title="Saathi", lifespan=lifespan)


@app.exception_handler(SarvamError)
async def sarvam_failed(request: Request, error: SarvamError):
    return JSONResponse({"detail": str(error)}, status_code=502)
