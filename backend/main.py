from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.middleware.cors import CORSMiddleware
from pathlib import Path
from routers import data
import uvicorn
from database.db import create_database_tables

app = FastAPI(
    title="Disease api",
    description="all api come from here",
    version="1.0.0"
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Allows all origins (change to specific domains in production)
    allow_credentials=True,
    allow_methods=["*"],  # Allows all methods (GET, POST, etc.)
    allow_headers=["*"],  # Allows all headers
)
# Include your data router
app.include_router(data.router)

@app.get("/")
async def root():
    return {"message": "sanity check"}

# Serve the frontend HTML page from the sibling 'frontend' folder
@app.get("/wiki", include_in_schema=False)
async def serve_wiki():
    # Goes up one directory from backend, then into frontend/index.html
    html_path = Path(__file__).resolve().parent.parent / "frontend" / "index.html"
    return FileResponse(html_path)

if __name__ == "__main__":
    create_database_tables()
    uvicorn.run("main:app", host="127.0.0.1", port=7777, reload=True)