"""Disease Wiki FastAPI entrypoint.

Run from the backend directory: uvicorn main:app --reload --port 7777
"""
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from routers import data

FRONTEND = Path(__file__).resolve().parent.parent / "frontend"

app = FastAPI(title="Disease Wiki API", description="Disease information and WHO indicators", version="2.0.0")
app.include_router(data.router)
app.mount("/static", StaticFiles(directory=FRONTEND), name="static")


@app.get("/", include_in_schema=False)
def home():
    return RedirectResponse(url="/wiki")


@app.get("/wiki", include_in_schema=False)
def wiki():
    return FileResponse(FRONTEND / "index.html")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=7777)
