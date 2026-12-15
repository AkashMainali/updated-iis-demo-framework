"""evidence-api: reads the evidence records for other services and screens. API only, no screen."""
from fastapi import FastAPI

import queries

app = FastAPI(title="evidence-api")
app.include_router(queries.audit_router)
app.include_router(queries.usage_router)


@app.get("/healthz")
def healthz():
    return {"ok": True}
