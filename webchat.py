"""Локальный однопользовательский чат. Запускать в одной вкладке браузера."""
import json
import secrets
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from agent import Agent
from baseline import Baseline


VERSIONS = {"direct": Baseline, "loop": Agent}


def serve(client, demo: bool, port: int = 8765, variant: str = "loop"):
    if variant not in VERSIONS:
        raise ValueError("Выбери direct или loop.")
    page = Path(__file__).with_name("chat.html").read_text(encoding="utf-8")
    page = page.replace("__MODE__", "Демо без Qwen" if demo else "Qwen · API")
    session = secrets.token_hex(24)
    agent = VERSIONS[variant](client, variant=variant)

    class Chat(BaseHTTPRequestHandler):
        def reply(self, body, status=200, html=False):
            mime = "text/html" if html else "application/json"
            data = (body if html else json.dumps(body, ensure_ascii=False)).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", mime + "; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'unsafe-inline'; "
                             "style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; "
                             "base-uri 'none'; form-action 'none'")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.headers.get("Host") != host or self.path != "/":
                return self.reply({}, 404)
            self.reply(page.replace("__VARIANT__", variant).replace("__SESSION__", session), html=True)

        def do_POST(self):
            nonlocal agent, session, variant
            if (self.headers.get("Host") != host or self.headers.get("Origin") != origin
                    or self.headers.get("X-Session") != session
                    or self.headers.get_content_type() != "application/json"):
                return self.reply({}, 403)
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 16384:
                    raise ValueError()
                data = json.loads(self.rfile.read(length).decode("utf-8"))
                if not isinstance(data, dict):
                    raise ValueError()
            except (ValueError, RecursionError):
                return self.reply({}, 400)

            if self.path == "/reset":
                version = data.get("variant", variant)
                if not isinstance(version, str) or version not in VERSIONS:
                    return self.reply({}, 400)
                # При смене архитектуры восстанавливаем начальные данные магазина.
                new_agent = VERSIONS[version](client, variant=version)
                agent.shop.close()
                agent, variant = new_agent, version
                session = secrets.token_hex(24)
                return self.reply({"session": session, "variant": variant})

            text = data.get("text")
            if self.path != "/ask" or not isinstance(text, str) or not 0 < len(text.strip()) <= 2000:
                return self.reply({}, 400)
            self.reply(agent.ask(text.strip()))

        def log_message(self, *args):
            pass  # Вопросы покупателей не записываются в журнал HTTP.

    try:
        with HTTPServer(("127.0.0.1", port), Chat) as server:
            host = f"127.0.0.1:{server.server_port}"
            origin = f"http://{host}"
            print(f"Открой {origin}/ в одной вкладке. Остановка — Ctrl+C.", flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        agent.shop.close()
