from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, Request
from pydantic import BaseModel, Field

from common.web import create_app
from services.embedding.model import embed_texts, load_model


class EmbedRequest(BaseModel):
    texts: list[str] = Field(min_length=1, max_length=64)
    kind: Literal["document", "query"]


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.model = load_model()  # load before the service reports healthy
    yield


app = create_app("embedding", lifespan=lifespan)


@app.post("/embed")
def embed(body: EmbedRequest, request: Request) -> dict:
    return {"vectors": embed_texts(request.app.state.model, body.texts, body.kind)}
