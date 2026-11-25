import pytest

from app.core.config import Settings


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        # Neon prints libpq-style URLs
        (
            "postgresql://u:p@ep-x.aws.neon.tech/neondb?sslmode=require&channel_binding=require",
            "postgresql+asyncpg://u:p@ep-x.aws.neon.tech/neondb?ssl=require",
        ),
        # Heroku/Render-style scheme
        ("postgres://u:p@host:5432/db", "postgresql+asyncpg://u:p@host:5432/db"),
        # Already correct: unchanged
        ("postgresql+asyncpg://voxsell:voxsell@db:5432/voxsell", "postgresql+asyncpg://voxsell:voxsell@db:5432/voxsell"),
    ],
)
def test_database_url_is_normalised_for_asyncpg(given, expected):
    assert Settings(database_url=given).database_url == expected
