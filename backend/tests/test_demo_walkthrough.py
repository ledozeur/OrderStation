import sys
from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.models.user import User, UserRole  # noqa: E402
from app.utils.security import hash_password  # noqa: E402
from scripts.demo_walkthrough import run_walkthrough  # noqa: E402
from scripts.seed_demo_data import seed_all  # noqa: E402


@pytest.mark.asyncio
async def test_demo_walkthrough_e2e(
    client: AsyncClient,
    session_factory: async_sessionmaker[AsyncSession],
):
    async with session_factory() as db:
        res = await db.execute(select(User).where(User.email == "admin@example.com"))
        if res.scalar_one_or_none() is None:
            db.add(
                User(
                    email="admin@example.com",
                    hashed_password=hash_password("admin"),
                    full_name="Demo Admin",
                    role=UserRole.manager,
                    is_active=True,
                )
            )
            await db.commit()
        await seed_all(db)

    await run_walkthrough(client, use_local_db=False)
