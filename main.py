"""Vercel entrypoint. The API is built in app.main."""

from app.main import app as fastapi_app

app = fastapi_app

__all__ = ["app"]
