"""Entry point for production servers:
    gunicorn -c gunicorn.conf.py wsgi:app      (Linux / macOS / Docker / Render)
    waitress-serve --port=8000 wsgi:app        (Windows)
"""
from app import app  # noqa: F401
