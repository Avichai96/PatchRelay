"""The middlewares every request passes through; `fastforge add` adds each one here."""

from fastapi import FastAPI

# fastforge:imports


def add_middlewares(app: FastAPI) -> None:
    """Add every middleware to app; the last one added is the first to see a request."""
    # fastforge:middlewares
