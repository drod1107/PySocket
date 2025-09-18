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

if __name__ == "__main__":
    Thread(target=serve_http, daemon=True).start()
    asyncio.run(websocket_main())
