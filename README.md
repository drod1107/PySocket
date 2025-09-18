# PySocket

Minimal WebSocket chat demo.

## Requirements
- Python 3.12+
- websockets library (`pip install -r requirements.txt`)

## Usage
1. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
2. Run the server:
   ```bash
   python chat_server.py
   ```
   The HTTP server listens on [http://localhost:8000](http://localhost:8000)
   and the WebSocket server on ws://localhost:6789.
3. Open `http://localhost:8000/index.html` in two browser windows or
   machines and start chatting.

Messages from one browser window will appear in the other in real time.
