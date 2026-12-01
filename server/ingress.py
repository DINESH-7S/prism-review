"""Phase-4 webhook ingress (not used in Action mode). Run: uvicorn server.ingress:app"""
import json
import os
from contextlib import asynccontextmanager

from arq import create_pool
from arq.connections import RedisSettings
from fastapi import FastAPI, HTTPException, Request

from prism.webhook import review_job, verify_signature

SECRET = os.environ["GH_WEBHOOK_SECRET"]


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.redis = await create_pool(RedisSettings.from_dsn(os.environ["REDIS_URL"]))
    yield
    await app.state.redis.aclose()


app = FastAPI(lifespan=lifespan)


@app.post("/webhook", status_code=202)
async def webhook(request: Request) -> dict:
    body = await request.body()
    if not verify_signature(SECRET, body, request.headers.get("x-hub-signature-256")):
        raise HTTPException(401, "invalid signature")
    delivery = request.headers.get("x-github-delivery", "")
    if not await request.app.state.redis.set(f"prism:delivery:{delivery}", 1, nx=True, ex=86_400):
        return {"status": "duplicate"}
    job = review_job(request.headers.get("x-github-event"), json.loads(body))
    if job is None:
        return {"status": "ignored"}
    job_id = f"{job['repo']}#{job['number']}@{job['head_sha']}"  # one job per commit
    await request.app.state.redis.enqueue_job("review", job, _job_id=job_id)
    return {"status": "queued"}
