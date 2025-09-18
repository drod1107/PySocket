"""WebSocket chat with Redis auth and PostgreSQL persistence."""
import asyncio
import hashlib
import json
import os
import secrets
from threading import Thread
import http.server
import socketserver
from urllib.parse import parse_qs, urlparse

import aiohttp.web
import asyncpg
import redis.asyncio as redis
import websockets

rooms = {}


async def init_db(pool: asyncpg.pool.Pool) -> None:
    async with pool.acquire() as conn:
        await conn.execute("CREATE TABLE IF NOT EXISTS conversations (id SERIAL PRIMARY KEY)")
        await conn.execute(
            "CREATE TABLE IF NOT EXISTS memberships (conv_id INTEGER, email TEXT)"
        )
        await conn.execute(
            """
            CREATE TABLE IF NOT EXISTS messages (
                id SERIAL PRIMARY KEY,
                conv_id INTEGER,
                sender TEXT,
                text TEXT,
                ts TIMESTAMP DEFAULT NOW()
            )
            """
        )


def create_app(redis_client: redis.Redis, pg_pool: asyncpg.pool.Pool) -> aiohttp.web.Application:
    """Create aiohttp app with signup, login and conversation routes."""

    async def signup(request: aiohttp.web.Request) -> aiohttp.web.Response:
        data = await request.json()
        email = data["email"]
        password = data["password"]
        hashed = hashlib.sha256(password.encode()).hexdigest()
        key = f"user:{email}"
        if await redis_client.exists(key):
            return aiohttp.web.json_response({"error": "exists"}, status=400)
        await redis_client.set(key, hashed)
        return aiohttp.web.json_response({"status": "created"}, status=201)

    async def login(request: aiohttp.web.Request) -> aiohttp.web.Response:
        data = await request.json()
        email = data["email"]
        password = data["password"]
        hashed = hashlib.sha256(password.encode()).hexdigest()
        key = f"user:{email}"
        stored = await redis_client.get(key)
        if not stored or stored.decode() != hashed:
            return aiohttp.web.json_response({"error": "invalid"}, status=400)
        token = secrets.token_hex(16)
        await redis_client.set(f"token:{token}", email, ex=3600)
        return aiohttp.web.json_response({"token": token})

    async def create_conversation(request: aiohttp.web.Request) -> aiohttp.web.Response:
        auth = request.headers.get("Authorization", "")
        if not auth.startswith("Bearer "):
            return aiohttp.web.json_response({"error": "unauthorized"}, status=401)
        token = auth.split()[1]
        email = await redis_client.get(f"token:{token}")
        if not email:
            return aiohttp.web.json_response({"error": "unauthorized"}, status=401)
        data = await request.json()
        members = data["members"]
        async with pg_pool.acquire() as conn:
            conv_id = await conn.fetchval("INSERT INTO conversations DEFAULT VALUES RETURNING id")
            for m in members:
                await conn.execute(
                    "INSERT INTO memberships (conv_id, email) VALUES ($1,$2)", conv_id, m
                )
        return aiohttp.web.json_response({"id": conv_id}, status=201)

    app = aiohttp.web.Application()
    app.add_routes([
        aiohttp.web.post("/signup", signup),
        aiohttp.web.post("/login", login),
        aiohttp.web.post("/conversations", create_conversation),
    ])
    return app


async def websocket_main(redis_client: redis.Redis, pg_pool: asyncpg.pool.Pool) -> None:
    async def handler(websocket):
        qs = parse_qs(urlparse(websocket.path).query)
        token = qs.get("token", [None])[0]
        conv = qs.get("conv", [None])[0]
        if not token or not conv:
            await websocket.close()
            return
        conv_id = int(conv)
        email = await redis_client.get(f"token:{token}")
        if not email:
            await websocket.close()
            return
        email = email.decode()
        async with pg_pool.acquire() as conn:
            member = await conn.fetchval(
                "SELECT 1 FROM memberships WHERE conv_id=$1 AND email=$2", conv_id, email
            )
        if not member:
            await websocket.close()
            return
        async with pg_pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT sender, text FROM messages WHERE conv_id=$1 ORDER BY id", conv_id
            )
        for row in rows:
            await websocket.send(json.dumps({"sender": row["sender"], "text": row["text"]}))
        room = rooms.setdefault(conv_id, set())
        room.add(websocket)
        try:
            async for msg in websocket:
                data = json.loads(msg)
                text = data["text"]
                async with pg_pool.acquire() as conn:
                    await conn.execute(
                        "INSERT INTO messages (conv_id, sender, text) VALUES ($1,$2,$3)",
                        conv_id,
                        email,
                        text,
                    )
                for ws in list(room):
                    if ws != websocket:
                        await ws.send(json.dumps({"sender": email, "text": text}))
        finally:
            room.remove(websocket)
            if not room:
                del rooms[conv_id]

    async with websockets.serve(handler, "0.0.0.0", 6789):
        await asyncio.Future()


def serve_http() -> None:
"""Simple WebSocket chat server.

Runs a WebSocket server on port 6789 and an HTTP server on port 8000
serving files from the current directory. Messages from any connected
client are broadcast to all others.
"""
import asyncio
from threading import Thread
import http.server
import socketserver
import websockets

clients = set()

async def chat_handler(websocket):
    clients.add(websocket)
    try:
        async for message in websocket:
            # Broadcast incoming message to all other clients
            for ws in clients:
                if ws != websocket:
                    await ws.send(message)
    finally:
        clients.remove(websocket)

async def websocket_main():
    async with websockets.serve(chat_handler, "0.0.0.0", 6789):
        await asyncio.Future()  # run forever

def serve_http():
    handler = http.server.SimpleHTTPRequestHandler
    with socketserver.TCPServer(("", 8000), handler) as httpd:
        httpd.serve_forever()


async def auth_main(redis_client: redis.Redis, pg_pool: asyncpg.pool.Pool) -> None:
    app = create_app(redis_client, pg_pool)
    runner = aiohttp.web.AppRunner(app)
    await runner.setup()
    site = aiohttp.web.TCPSite(runner, "0.0.0.0", 8001)
    await site.start()
    await asyncio.Future()


async def main() -> None:
    redis_url = os.environ.get("REDIS_URL", "redis://localhost:6379")
    db_url = os.environ.get("DATABASE_URL", "postgresql://postgres:postgres@localhost/chatapp")
    redis_client = redis.from_url(redis_url)
    pg_pool = await asyncpg.create_pool(db_url)
    await init_db(pg_pool)
    await asyncio.gather(websocket_main(redis_client, pg_pool), auth_main(redis_client, pg_pool))


if __name__ == "__main__":
    Thread(target=serve_http, daemon=True).start()
    asyncio.run(main())
if __name__ == "__main__":
    Thread(target=serve_http, daemon=True).start()
    asyncio.run(websocket_main())
