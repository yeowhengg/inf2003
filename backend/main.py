"""Disease Wiki FastAPI entrypoint.

From the project root: python backend/main.py
"""

from pathlib import Path
import sys

# Allow the same ETL package to be used by this entrypoint and by its CLI scripts.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi import FastAPI
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from routers import data

FRONTEND = Path(__file__).resolve().parent.parent / "frontend"

app = FastAPI(
    title="Disease Wiki API",
    description="Disease information and WHO indicators",
    version="2.0.0",
)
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
