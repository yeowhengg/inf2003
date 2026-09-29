from fastapi import FastAPI
from routers import data
import uvicorn
from database.db import create_database_tables

app = FastAPI(
    title="Disease api",
    description="all api come from here",
    version="1.0.0"
)

app.include_router(data.router)

@app.get("/")
async def root():
    return {"message": "sanity check"}

if __name__ == "__main__":
    create_database_tables()
    uvicorn.run("main:app", host="127.0.0.1", port=7777, reload=True)
