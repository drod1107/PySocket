import asyncio
import json

import aiohttp
import asyncpg
import fakeredis.aioredis
import pytest
import websockets

import chat_server

@pytest.mark.asyncio
async def test_message_persistence_and_access_control():
    redis_client = fakeredis.aioredis.FakeRedis()
    pg_pool = await asyncpg.create_pool("postgresql://postgres:postgres@localhost/chatapp")
    await chat_server.init_db(pg_pool)
    ws_task = asyncio.create_task(chat_server.websocket_main(redis_client, pg_pool))
    auth_task = asyncio.create_task(chat_server.auth_main(redis_client, pg_pool))
    await asyncio.sleep(0.5)
    async with aiohttp.ClientSession() as session:
        await session.post("http://localhost:8001/signup", json={"email": "a@example.com", "password": "pw"})
        await session.post("http://localhost:8001/signup", json={"email": "b@example.com", "password": "pw"})
        await session.post("http://localhost:8001/signup", json={"email": "c@example.com", "password": "pw"})
        token_a = (await (await session.post("http://localhost:8001/login", json={"email": "a@example.com", "password": "pw"})).json())["token"]
        token_b = (await (await session.post("http://localhost:8001/login", json={"email": "b@example.com", "password": "pw"})).json())["token"]
        token_c = (await (await session.post("http://localhost:8001/login", json={"email": "c@example.com", "password": "pw"})).json())["token"]
        headers = {"Authorization": f"Bearer {token_a}"}
        conv_id = (await (await session.post("http://localhost:8001/conversations", headers=headers, json={"members": ["a@example.com", "b@example.com"]})).json())["id"]
    uri_a = f"ws://localhost:6789?token={token_a}&conv={conv_id}"
    uri_b = f"ws://localhost:6789?token={token_b}&conv={conv_id}"
    async with websockets.connect(uri_a) as ws_a, websockets.connect(uri_b) as ws_b:
        await ws_a.send(json.dumps({"text": "hello"}))
        msg = await asyncio.wait_for(ws_b.recv(), timeout=1)
        data = json.loads(msg)
        assert data["text"] == "hello"
        assert data["sender"] == "a@example.com"
    # user b logs in again and reconnects
    async with aiohttp.ClientSession() as session:
        token_b2 = (await (await session.post("http://localhost:8001/login", json={"email": "b@example.com", "password": "pw"})).json())["token"]
    uri_b2 = f"ws://localhost:6789?token={token_b2}&conv={conv_id}"
    async with websockets.connect(uri_b2) as ws_b2:
        msg = await asyncio.wait_for(ws_b2.recv(), timeout=1)
        data = json.loads(msg)
        assert data["text"] == "hello"
    # user c cannot access conversation
    uri_c = f"ws://localhost:6789?token={token_c}&conv={conv_id}"
    ws_c = await websockets.connect(uri_c)
    with pytest.raises(websockets.exceptions.ConnectionClosedOK):
        await ws_c.recv()
    await ws_c.wait_closed()
    ws_task.cancel()
    auth_task.cancel()
    await asyncio.gather(ws_task, auth_task, return_exceptions=True)
