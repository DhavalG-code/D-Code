import os
from collections.abc import AsyncIterator
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from nightcode.db.models import Base

DATABASE_URL = os.getenv("DATABASE_URL") or "sqlite+aiosqlite:///./nightcode.db"

engine = create_async_engine(DATABASE_URL, future = True)

SessionLocal = async_sessionmaker(engine, expire_on_commit=False, class_ = AsyncSession)

## asyncio.create_task(async func) 

async def init_db() -> None:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all) ## joins tables from .models
        

async def get_db() -> AsyncIterator[AsyncSession]:
    async with SessionLocal() as session:
        yield session