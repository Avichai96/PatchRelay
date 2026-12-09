"""The AsyncSession PostgresClient hands out, with fuzzy search."""

from collections.abc import Sequence

from sqlalchemy import SQLColumnExpression, func, literal
from sqlmodel import SQLModel, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.client.postgres_client.constants import DEFAULT_SEARCH_LIMIT


class PostgresSession(AsyncSession):
    """An AsyncSession that can also rank rows by similarity.

    fuzzy_search tolerates typos in text through pg_trgm.
    """

    async def fuzzy_search[T: SQLModel](
        self,
        model: type[T],
        column: SQLColumnExpression[str],
        text: str,
        *,
        limit: int = DEFAULT_SEARCH_LIMIT,
    ) -> Sequence[T]:
        """Find rows whose column holds text or a word close to it, best first."""
        # `<%` forgives typos, and ILIKE still finds substrings too short for trigrams.
        escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        statement = (
            select(model)
            .where(literal(text).op("<%")(column) | column.ilike(f"%{escaped}%"))
            .order_by(func.word_similarity(text, column).desc())
            .limit(limit)
        )
        return (await self.exec(statement)).all()
