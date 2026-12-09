"""FastAPI app. Vercel entry point; every route lives under /api."""
from fastapi import FastAPI

app = FastAPI(title="Talkendar API", docs_url="/api/docs", openapi_url="/api/openapi.json")


@app.get("/api/health")
def health() -> dict:
    return {"ok": True}
