"""Production entry point (e.g. Render: gunicorn wsgi:app).

Importing app seeds the demo database idempotently, so both
`gunicorn wsgi:app` and `gunicorn app:app` work.
"""
from app import app  # noqa: F401
