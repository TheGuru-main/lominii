"""
LOMINII — Main FastAPI Application.
Shared platform with independent application modules.
"""

import asyncio

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from sqlalchemy import text
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from apps.lominii.admin.router import router as admin_router
from apps.lominii.auth.router import router as auth_router
from apps.lominii.chat.router import router as chat_router
from apps.lominii.football.router import router as football_router
from apps.lominii.games.router import router as games_router
from apps.lominii.search.router import router as search_router
from apps.lominii.search.home_router import router as home_router
from apps.lominii.media.router import router as scrapingbee_router

from lominii_platform.models.crawler import (
    CrawlerPage,
    CrawlerWebsiteToken,
    CrawlerWebsiteCharacter,
)

from lominii_platform.database import Base, engine
from lominii_platform.game_engine import active_sessions
from lominii_platform.sportmonk_service import start_webhook_proxy_loop


app = FastAPI(
    title="LOMINII Platform",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(search_router)
app.include_router(home_router)
app.include_router(scrapingbee_router)
app.include_router(games_router)
app.include_router(auth_router)
app.include_router(admin_router)
app.include_router(football_router)
app.include_router(chat_router)


@app.on_event("startup")
async def startup():
    """Initialize database tables and start the live-score proxy."""
    async with engine.begin() as connection:
        await connection.execute(text("CREATE SCHEMA IF NOT EXISTS news"))
        await connection.execute(text("CREATE SCHEMA IF NOT EXISTS search"))
        await connection.execute(text("CREATE SCHEMA IF NOT EXISTS game"))
        await connection.execute(text("CREATE SCHEMA IF NOT EXISTS messaging"))
        await connection.execute(text("CREATE SCHEMA IF NOT EXISTS crawler"))

        # Idempotent compatibility migration for existing user tables.
        # create_all() creates missing tables but does not add missing columns.
        await connection.execute(text("CREATE TABLE IF NOT EXISTS public.users ("
            "id UUID PRIMARY KEY, email VARCHAR(255) UNIQUE NOT NULL, "
            "full_name VARCHAR(255) NOT NULL, password_hash VARCHAR(255) NOT NULL)"))

        user_column_migrations = [
            "ALTER TABLE public.users ADD COLUMN IF NOT EXISTS google_id VARCHAR(255)",
            "ALTER TABLE public.users ADD COLUMN IF NOT EXISTS phone VARCHAR(20)",
            "ALTER TABLE public.users ADD COLUMN IF NOT EXISTS country VARCHAR(100)",
            "ALTER TABLE public.users ADD COLUMN IF NOT EXISTS state VARCHAR(100)",
            "ALTER TABLE public.users ADD COLUMN IF NOT EXISTS lga VARCHAR(100)",
            "ALTER TABLE public.users ADD COLUMN IF NOT EXISTS city VARCHAR(100)",
            "ALTER TABLE public.users ADD COLUMN IF NOT EXISTS primary_community_1 VARCHAR(150)",
            "ALTER TABLE public.users ADD COLUMN IF NOT EXISTS primary_community_2 VARCHAR(150)",
            "ALTER TABLE public.users ADD COLUMN IF NOT EXISTS profile_picture_url VARCHAR(500)",
            "ALTER TABLE public.users ADD COLUMN IF NOT EXISTS additional_image_url VARCHAR(500)",
            "ALTER TABLE public.users ADD COLUMN IF NOT EXISTS lomimail_address VARCHAR(255)",
            "ALTER TABLE public.users ADD COLUMN IF NOT EXISTS lomimail_uid VARCHAR(20)",
            "ALTER TABLE public.users ADD COLUMN IF NOT EXISTS phone_verified BOOLEAN NOT NULL DEFAULT FALSE",
            "ALTER TABLE public.users ADD COLUMN IF NOT EXISTS lomimail_handshake_at TIMESTAMP WITHOUT TIME ZONE",
            "ALTER TABLE public.users ADD COLUMN IF NOT EXISTS lomimail_startrow SMALLINT",
            "ALTER TABLE public.users ADD COLUMN IF NOT EXISTS occupation VARCHAR(100)",
            "ALTER TABLE public.users ADD COLUMN IF NOT EXISTS language VARCHAR(10) DEFAULT 'en'",
            "ALTER TABLE public.users ADD COLUMN IF NOT EXISTS news_preferences JSON",
            "ALTER TABLE public.users ADD COLUMN IF NOT EXISTS subscription_status VARCHAR(20) DEFAULT 'free'",
            "ALTER TABLE public.users ADD COLUMN IF NOT EXISTS role VARCHAR(20) DEFAULT 'user'",
            "ALTER TABLE public.users ADD COLUMN IF NOT EXISTS created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now()",
        ]
        for migration_sql in user_column_migrations:
            await connection.execute(text(migration_sql))

        await connection.run_sync(Base.metadata.create_all)

        # Alphabet-grid / number-marker columns (tables exist after create_all).
        token_marker_migrations = [
            "ALTER TABLE IF EXISTS crawler.website_tokens ADD COLUMN IF NOT EXISTS kind VARCHAR(1) NOT NULL DEFAULT 'L'",
            "ALTER TABLE IF EXISTS crawler.website_characters ADD COLUMN IF NOT EXISTS kind VARCHAR(1) NOT NULL DEFAULT 'L'",
            "ALTER TABLE IF EXISTS crawler.website_characters ALTER COLUMN character TYPE VARCHAR(8)",
            "ALTER TABLE IF EXISTS crawler.website_tokens ADD COLUMN IF NOT EXISTS gsp_cell VARCHAR(12)",
            "ALTER TABLE IF EXISTS crawler.website_characters DROP COLUMN IF EXISTS gsp_cell",
            "ALTER TABLE IF EXISTS crawler.pages ADD COLUMN IF NOT EXISTS payload JSONB",
            "ALTER TABLE IF EXISTS crawler.pages ADD COLUMN IF NOT EXISTS media_type VARCHAR(16)",
            "ALTER TABLE IF EXISTS crawler.pages ADD COLUMN IF NOT EXISTS nsid SMALLINT",
            "ALTER TABLE IF EXISTS crawler.pages ADD COLUMN IF NOT EXISTS pagerank DOUBLE PRECISION DEFAULT 0",
            "ALTER TABLE IF EXISTS crawler.pages ADD COLUMN IF NOT EXISTS gsp_cell VARCHAR(10)",
            "ALTER TABLE IF EXISTS crawler.pages ADD COLUMN IF NOT EXISTS last_crawled TIMESTAMP",
            "ALTER TABLE IF EXISTS crawler.website_characters ADD COLUMN IF NOT EXISTS token_id SMALLINT",
            "ALTER TABLE IF EXISTS search.dictionary_lexical_tokens ADD COLUMN IF NOT EXISTS kind VARCHAR(1) NOT NULL DEFAULT 'L'",
            "ALTER TABLE IF EXISTS search.dictionary_letter_index ADD COLUMN IF NOT EXISTS kind VARCHAR(1) NOT NULL DEFAULT 'L'",
            "ALTER TABLE IF EXISTS search.dictionary_grid_entries ADD COLUMN IF NOT EXISTS grid_columns SMALLINT",
        ]
        for migration_sql in token_marker_migrations:
            await connection.execute(text(migration_sql))

    asyncio.create_task(_ensure_search_indexes())
    try:
        from apps.lominii.search.seeder import run_dictionary_seeder
        asyncio.create_task(run_dictionary_seeder())
    except Exception as exc:
        print(f"Dictionary seeder not started: {exc}")
    asyncio.create_task(start_webhook_proxy_loop())
    try:
        from lominii_platform.database import async_session
        from lominii_platform.ingest import tokenization_bot
        async def _sync_memory_grid():
            async with async_session() as db:
                await tokenization_bot.sync_from_db(db, limit=1000)
        asyncio.create_task(_sync_memory_grid())
    except Exception as exc:
        print(f"MemoryGrid sync skipped: {exc}")
    try:
        from lominii_platform.crawler import run_autonomous_web_crawler
        asyncio.create_task(run_autonomous_web_crawler())
        print("Autonomous web crawler task started")
    except Exception as exc:
        print(f"Autonomous web crawler not started: {exc}")

    try:
        from lominii_platform.database import async_session
        from lominii_platform.crawler import seed_first_party_pages
        async def _boot_first_party_seed():
            await asyncio.sleep(8)
            try:
                async with async_session() as db:
                    n = await seed_first_party_pages(db)
                    await db.commit()
                    print(f"Boot first-party seed complete: {n} pages")
                    try:
                        from lominii_platform.crawler import seed_knowledge_wiki
                        k = await seed_knowledge_wiki(db, limit=20)
                        await db.commit()
                        print(f"Boot knowledge wiki seed: {k}")
                    try:
                        from lominii_platform.crawler import seed_video_metadata
                        v = await seed_video_metadata(db, limit=10)
                        await db.commit()
                        print(f"Boot video metadata seed: {v}")
                    except Exception as vexc:
                        print(f"Boot video metadata seed failed: {type(vexc).__name__}: {vexc}")
                    except Exception as kexc:
                        print(f"Boot knowledge wiki seed failed: {type(kexc).__name__}: {kexc}")
            except Exception as exc:
                print(f"Boot first-party seed failed: {type(exc).__name__}: {exc}")
        asyncio.create_task(_boot_first_party_seed())
    except Exception as exc:
        print(f"Boot first-party seed not scheduled: {exc}")



async def _ensure_search_indexes():
    """Trigram indexes so the crawler's fallback ILIKE search stops scanning every page.

    Built CONCURRENTLY in the background so startup and writes are not blocked.
    If pg_trgm is unavailable this only logs and search keeps working.
    """
    statements = [
        "CREATE EXTENSION IF NOT EXISTS pg_trgm",
        "CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_crawler_pages_title_trgm "
        "ON crawler.pages USING gin (title gin_trgm_ops)",
        "CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_crawler_pages_content_trgm "
        "ON crawler.pages USING gin (content gin_trgm_ops)",
        "CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_crawler_pages_media_type "
        "ON crawler.pages (media_type) WHERE media_type IS NOT NULL",
        "CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_crawler_website_characters_token_id "
        "ON crawler.website_characters (language, kind, token_id)",
        "CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_crawler_website_tokens_cell "
        "ON crawler.website_tokens (gsp_cell)",
    ]
    try:
        async with engine.connect() as connection:
            connection = await connection.execution_options(isolation_level="AUTOCOMMIT")
            for statement in statements:
                try:
                    await connection.execute(text(statement))
                except Exception as exc:
                    print(f"Search index step skipped: {exc}")
                    if statement.startswith("CREATE EXTENSION"):
                        return
    except Exception as exc:
        print(f"Search index setup skipped: {exc}")


@app.get("/health")
async def health():
    """Return the application health status (and crawl budget if DB is up)."""
    payload = {"status": "ok", "app": "LOMINII"}
    try:
        from sqlalchemy import func, select, text as sql_text
        from lominii_platform.database import async_session
        from lominii_platform.models.crawler import CrawlerPage
        import os
        budget = int(os.getenv("CRAWLER_TEXT_BUDGET_BYTES", str(250 * 1024 * 1024)))
        async with async_session() as db:
            stored = (
                await db.execute(
                    select(func.coalesce(func.sum(func.length(CrawlerPage.content)), 0))
                )
            ).scalar()
            stored = int(stored or 0)
        payload["crawler"] = {
            "stored_text_bytes": stored,
            "budget_bytes": budget,
            "budget_full": stored >= budget,
        }
    except Exception as exc:
        payload["crawler"] = {"error": type(exc).__name__}
    return payload


@app.websocket("/ws/games/{room_id}")
async def game_websocket(websocket: WebSocket, room_id: str):
    """Relay messages between connected players in an active game."""
    session = active_sessions.get(room_id)

    if session is None:
        await websocket.close(code=1008)
        return

    await websocket.accept()

    connections = session.setdefault("connections", [])

    if websocket not in connections:
        connections.append(websocket)

    try:
        while True:
            data = await websocket.receive_text()

            for connection in list(connections):
                if connection is websocket:
                    continue

                try:
                    await connection.send_text(data)
                except Exception:
                    if connection in connections:
                        connections.remove(connection)

    except WebSocketDisconnect:
        if websocket in connections:
            connections.remove(websocket)

        if not connections:
            session.pop("connections", None)


app.mount(
    "/",
    StaticFiles(directory="public", html=True),
    name="static",
)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8000)
