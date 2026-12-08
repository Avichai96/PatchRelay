"""What main.py sets up around the app: its lifespan and its middlewares."""

from .lifespan import lifespan
from .middlewares import add_middlewares

__all__ = ["add_middlewares", "lifespan"]
