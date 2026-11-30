"""The 9router client against a stub server on this machine."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from visualseek_api.application.llm_router import RouterClient, RouterError, strict_schema


@pytest.fixture
def stub():
    seen: list[dict] = []
    replies: list[tuple[int, dict]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append({"path": self.path, "auth": self.headers["Authorization"], "body": body})
            status, payload = replies.pop(0)
            data = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/v1"
    yield RouterClient(url, "secret-key", 10), seen, replies
    server.shutdown()
    server.server_close()


def reply(content: str, finish: str = "stop") -> dict:
    return {
        "choices": [{"message": {"content": content}, "finish_reason": finish}],
        "usage": {"total_tokens": 3},
    }


def test_a_call_sends_the_key_the_schema_and_the_effort(stub) -> None:
    client, seen, replies = stub
    replies.append((200, reply('{"ok": true}')))

    text, usage = client.chat(
        "cx/model",
        "system",
        "đầu vào",
        {"type": "object", "properties": {"a": {"type": "string"}}},
        "medium",
    )

    assert (text, usage) == ('{"ok": true}', {"total_tokens": 3})
    request = seen[0]
    assert (request["path"], request["auth"]) == ("/v1/chat/completions", "Bearer secret-key")
    body = request["body"]
    assert (body["model"], body["stream"], body["reasoning_effort"]) == (
        "cx/model",
        False,
        "medium",
    )
    assert [m["content"] for m in body["messages"]] == ["system", "đầu vào"]
    schema = body["response_format"]["json_schema"]["schema"]
    assert (schema["additionalProperties"], schema["required"]) == (False, ["a"])


@pytest.mark.parametrize(
    ("status", "message", "retry"),
    [
        (401, "Missing API key", False),
        (400, "unknown model", False),
        (400, "Quota exceeded, try again", True),
        (429, "slow down", True),
        (502, "bad gateway", True),
    ],
)
def test_errors_say_whether_to_retry_and_never_show_the_key(stub, status, message, retry) -> None:
    client, _, replies = stub
    replies.append((status, {"error": {"message": message}}))

    with pytest.raises(RouterError) as error:
        client.chat("m", "s", "u")

    assert (error.value.retry, message in str(error.value)) == (retry, True)
    assert "secret-key" not in str(error.value)


@pytest.mark.parametrize("payload", [reply("   "), reply('{"a"', "length"), {"choices": []}])
def test_an_unusable_answer_is_retried(stub, payload) -> None:
    client, _, replies = stub
    replies.append((200, payload))

    with pytest.raises(RouterError) as error:
        client.chat("m", "s", "u")

    assert error.value.retry


def test_a_router_that_is_not_running_is_named() -> None:
    client = RouterClient("http://127.0.0.1:9/v1", "k", 5)

    with pytest.raises(RouterError, match="9router") as error:
        client.chat("m", "s", "u")

    assert not error.value.retry


def test_strict_schema_closes_nested_objects() -> None:
    schema = strict_schema(
        {
            "type": "object",
            "properties": {
                "rows": {
                    "type": "array",
                    "items": {"type": "object", "properties": {"k": {"type": "string"}}},
                }
            },
        }
    )

    item = schema["properties"]["rows"]["items"]
    assert (item["additionalProperties"], item["required"]) == (False, ["k"])
