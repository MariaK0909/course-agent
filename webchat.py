"""Локальный однопользовательский чат. Клиент модели и ключ остаются в Python."""
import json
import secrets
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from agent import Agent


def serve(client, demo: bool, port: int = 8765):
    page = Path(__file__).with_name("chat.html").read_text(encoding="utf-8")
    mode = "ДЕМО · без модели" if demo else "Qwen · API"
    agent = Agent(client)
    session = secrets.token_hex(24)

    class Chat(BaseHTTPRequestHandler):
        def reply(self, body, mime="application/json", status=200):
            data = body.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", mime + "; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'unsafe-inline'; "
                             "style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.headers.get("Host") != host or self.path != "/":
                return self.reply("{}", status=404)
            self.reply(page.replace("__SESSION__", session).replace("__MODE__", mode), "text/html")

        def do_POST(self):
            nonlocal agent, session
            if (self.headers.get("Host") != host or self.headers.get("Origin") != origin
                    or self.headers.get("X-Session") != session
                    or self.headers.get_content_type() != "application/json"):
                return self.reply("{}", status=403)
            try:
                n = int(self.headers.get("Content-Length", "0"))
                if not 0 < n <= 16384:
                    raise ValueError()
                data = json.loads(self.rfile.read(n).decode("utf-8"))
                if not isinstance(data, dict):
                    raise ValueError()
            except (ValueError, RecursionError):
                return self.reply("{}", status=400)

            if self.path == "/reset":
                agent.shop.close()
                agent = Agent(client)
                session = secrets.token_hex(24)  # Старые вкладки теряют доступ.
                return self.reply(json.dumps({"session": session}))
            text = data.get("text")
            if self.path != "/ask" or not isinstance(text, str) or not 0 < len(text.strip()) <= 2000:
                return self.reply("{}", status=400)
            self.reply(json.dumps(agent.ask(text.strip()), ensure_ascii=False))

        def log_message(self, *args):
            pass  # Личные данные покупателя не попадают в консоль.

    with HTTPServer(("127.0.0.1", port), Chat) as server:
        host = f"127.0.0.1:{server.server_port}"
        origin = f"http://{host}"
        print(f"Открой {origin}/ в одной вкладке. Остановка — Ctrl+C.", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            agent.shop.close()
