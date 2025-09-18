import sys
from pathlib import Path

import pytest
from aiohttp import test_utils
import fakeredis.aioredis
import asyncpg

sys.path.append(str(Path(__file__).resolve().parents[1]))
import chat_server


@pytest.mark.asyncio
async def test_signup_and_login():
    redis = fakeredis.aioredis.FakeRedis()
    pg_pool = await asyncpg.create_pool("postgresql://postgres:postgres@localhost/chatapp")
    await chat_server.init_db(pg_pool)
    app = chat_server.create_app(redis, pg_pool)

    server = test_utils.TestServer(app)
    client = test_utils.TestClient(server)
    async with server, client:
        resp = await client.post('/signup', json={'email': 'user@example.com', 'password': 'secret'})
        assert resp.status == 201
        resp = await client.post('/login', json={'email': 'user@example.com', 'password': 'secret'})
        assert resp.status == 200
        data = await resp.json()
        assert 'token' in data
