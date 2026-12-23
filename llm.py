"""Клиент Chat Completions. Передать токен и разрешить HTTP должен вызывающий код."""

import json
from http.client import HTTPException
from urllib import error, parse, request

DEFAULT_URL = "http://77.50.203.6/v1/chat/completions"
DEFAULT_MODEL = "qwen3.6-27b"


class ModelError(Exception):
    """Сообщение для пользователя без реквизитов запроса и тела ответа."""


class _NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _validate_url(url):
    try:
        parts = parse.urlsplit(url)
        host = parts.hostname
        port = parts.port
    except ValueError:
        raise ModelError("Некорректный адрес модели.") from None
    if (not host or port == 0 or parts.username is not None or parts.fragment
            or any(ch.isspace() or ord(ch) < 32 for ch in url)):
        raise ModelError("Некорректный адрес модели.")
    local = host in {"localhost", "127.0.0.1", "::1"}
    if parts.scheme != "https" and url != DEFAULT_URL and not (parts.scheme == "http" and local):
        raise ModelError("Для этого адреса модели необходим HTTPS.")


def _read_reply(response):
    """Собираем только content. В потоке usage может прийти без choices."""
    pieces, tokens, finish = [], None, None
    ended = False
    for line in response:
        line = line.strip()
        if line.startswith(b"data:"):
            payload = line[5:].strip()
            if payload == b"[DONE]":
                ended = True
                break
            if not payload:
                continue
            event = json.loads(payload)
        elif line.startswith(b"{"):
            # Некоторые серверы возвращают обычный JSON даже при stream=True.
            event = json.loads(line + b"\n" + response.read())
            ended = True
        else:
            continue
        if event.get("error"):
            raise ModelError("Модель вернула ошибку во время генерации.")
        usage = event.get("usage") or {}
        total = usage.get("total_tokens")
        if total is None and "prompt_tokens" in usage and "completion_tokens" in usage:
            total = usage["prompt_tokens"] + usage["completion_tokens"]
        if type(total) is int and total >= 0:
            tokens = total
        choices = event.get("choices")
        if choices:
            choice = choices[0]
            message = choice.get("delta") or choice.get("message") or {}
            pieces.append(message.get("content") or "")
            finish = choice.get("finish_reason") or finish
    if not ended and not finish:
        raise ModelError("Неполный ответ от модели. Повторите запрос.")
    text = "".join(pieces).strip()
    if not text:
        raise ModelError("Модель не вернула текст ответа.")
    return {"text": text, "tokens": tokens, "finish_reason": finish}


class Client:
    def __init__(self, token: str, url: str = DEFAULT_URL,
                 model: str = DEFAULT_MODEL, timeout: float = 90, stream: bool = True):
        _validate_url(url)
        token = token.strip()
        if not token or not token.isascii() or not token.isprintable() or " " in token:
            raise ModelError("Проверьте токен модели.")
        self._token = token
        self.url, self.model, self.timeout = url, model, timeout
        self._opener = request.build_opener(_NoRedirect())
        self.stream = stream
        self._include_usage = stream

    def complete(self, messages: list[dict]) -> dict:
        body = {"model": self.model, "stream": self.stream, "messages": messages}
        if self._include_usage:
            body["stream_options"] = {"include_usage": True}
        headers = {"Authorization": f"Bearer {self._token}", "Content-Type": "application/json"}
        while True:
            try:
                req = request.Request(self.url, json.dumps(body).encode(), headers)
                with self._opener.open(req, timeout=self.timeout) as response:
                    reply = _read_reply(response)
                self._include_usage = "stream_options" in body
                return reply
            except error.HTTPError as exc:
                exc.close()
                # Один повтор в исходном формате преподавателя для старых серверов.
                if exc.code in (400, 422) and body.pop("stream_options", None):
                    continue
                if exc.code in (401, 403):
                    raise ModelError(f"HTTP {exc.code}. Проверьте токен и доступ.") from None
                if exc.code == 429:
                    raise ModelError("HTTP 429. Лимит запросов, повторите позже.") from None
                raise ModelError(f"Ошибка API модели (HTTP {exc.code}).") from None
            except TimeoutError:
                raise ModelError("Истекло время ожидания модели.") from None
            except (OSError, HTTPException):
                raise ModelError("Проверьте сеть и адрес модели.") from None
            except (ValueError, TypeError, AttributeError, KeyError):
                raise ModelError("Не удалось разобрать ответ модели.") from None
