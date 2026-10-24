# Disease Wiki backend

FastAPI 2.0 reads the existing PostgreSQL disease schema with SQLAlchemy and optionally reads MongoDB WHO observations. Start the server **from this directory** with:

```bash
pip install -r requirements.txt
uvicorn main:app --reload --port 7777
```

Without `DATABASE_URL`, the original local PostgreSQL credentials are used. For the portable preview, set `DATABASE_URL=sqlite:///../demo/disease_wiki_demo.sqlite` before starting. Visit `/docs` for the endpoint schema and `/wiki` for the actual site.

Full setup, SQL import cautions and MongoDB configuration are in the project-root `README.md`.
