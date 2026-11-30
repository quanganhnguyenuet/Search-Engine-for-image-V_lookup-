"""Chat completions through a local 9router (an OpenAI-compatible proxy that holds the Codex and
Antigravity logins). The API key comes from the settings and is never logged."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from urllib.parse import urlsplit

LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
OVERLOAD = ("quota", "rate limit", "resource_exhausted", "high demand", "overloaded", "try again")


class RouterError(Exception):
    def __init__(self, message: str, retry: bool) -> None:
        super().__init__(message)
        self.retry = retry


def strict_schema(node):
    """The schema in OpenAI strict form: every object closed and all of its properties required."""
    if isinstance(node, dict):
        out = {key: strict_schema(value) for key, value in node.items()}
        if out.get("type") == "object" and "properties" in out:
            out["additionalProperties"] = False
            out["required"] = list(out["properties"])
        return out
    if isinstance(node, list):
        return [strict_schema(value) for value in node]
    return node


def _error_message(body: bytes) -> str:
    text = body.decode("utf-8", "replace")
    try:
        parsed = json.loads(text)
        error = parsed.get("error")
        text = str(error.get("message") if isinstance(error, dict) else error or text)
    except (ValueError, AttributeError):
        pass
    return " ".join(text.split())[:200]


class RouterClient:
    def __init__(self, base_url: str, api_key: str, timeout: float) -> None:
        self.url = base_url.rstrip("/") + "/chat/completions"
        self.timeout = timeout
        self._key = api_key
        # A system proxy must not see requests to the router on this machine.
        local = urlsplit(self.url).hostname in LOCAL_HOSTS
        self._opener = urllib.request.build_opener(
            *([urllib.request.ProxyHandler({})] if local else [])
        )

    def chat(
        self,
        model: str,
        system: str,
        user: str,
        schema: dict | None = None,
        effort: str = "",
    ) -> tuple[str, dict]:
        """(reply text, token usage). Raises RouterError; ``retry`` says whether to try again."""
        body: dict = {
            "model": model,
            "stream": False,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }
        if schema is not None:
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "reply", "strict": True, "schema": strict_schema(schema)},
            }
        if effort:
            body["reasoning_effort"] = effort
        request = urllib.request.Request(
            self.url,
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self._key}",
            },
        )
        try:
            with self._opener.open(request, timeout=self.timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            message = _error_message(error.read())
            if error.code in (401, 403):
                raise RouterError(
                    f"9router từ chối ({error.code}): {message}. Kiểm tra NINE_ROUTER_API "
                    "và đăng nhập của provider trong 9router.",
                    False,
                ) from error
            retry = (
                error.code == 429
                or error.code >= 500
                or any(word in message.lower() for word in OVERLOAD)
            )
            raise RouterError(f"{model}: HTTP {error.code} {message}", retry) from error
        except TimeoutError as error:
            raise RouterError(f"{model}: quá {self.timeout:.0f}s không trả lời", True) from error
        except urllib.error.URLError as error:
            if isinstance(error.reason, TimeoutError):
                raise RouterError(
                    f"{model}: quá {self.timeout:.0f}s không trả lời", True
                ) from error
            raise RouterError(
                f"Không kết nối được 9router tại {self.url} ({error.reason}). Hãy chạy 9router.",
                False,
            ) from error
        except (OSError, ValueError) as error:  # a dropped connection, or a body that is not JSON
            raise RouterError(f"{model}: không đọc được phản hồi ({error})", True) from error
        try:
            choice = payload["choices"][0]
            text = choice["message"]["content"]
        except (KeyError, IndexError, TypeError) as error:
            raise RouterError(f"{model}: phản hồi không có nội dung", True) from error
        if choice.get("finish_reason") == "length":
            raise RouterError(f"{model}: câu trả lời bị cắt giữa chừng", True)
        if not isinstance(text, str) or not text.strip():
            raise RouterError(f"{model}: câu trả lời rỗng", True)
        return text, payload.get("usage") or {}
