"""A separate picture model keeps speech settings and uses bounded local transport.

Provider answers are stand-ins; this checks routing and settings, not a model's
ability to understand a real game frame.
"""
import base64
import json
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, ".")


def check(name, value):
    if not value:
        raise AssertionError(name)
    print("PASS " + name)


class Reply:
    def __init__(self, data, status=200):
        self.status_code = status
        self.data = data
        self.text = json.dumps(data)
        self.headers = {}

    def json(self):
        return self.data


def main(folder):
    os.environ.update(PEAKCUT_DATA=folder, DATABASE_URL="", PEAKCUT_PROFILE="ru", PEAKCUT_FETCH_MODEL="0",
                      PEAKCUT_UPDATE_CHECK="0", PEAKCUT_AI_PROVIDER="ollama", PEAKCUT_AI_MODELS="gemma3:4b",
                      PEAKCUT_AI_BASE_URL="http://127.0.0.1:9/v1", PEAKCUT_AI_KEY="", PEAKCUT_AI_KEY_FILE="",
                      PEAKCUT_ACCOUNTS="0")
    from studio import ai, config
    with patch.object(config, "VISION_MODEL", "qwen3.5:0.8b", create=True):
        check("default picture model does not replace the speech model",
              ai.models() == ["gemma3:4b"] and ai.vision_model() == "qwen3.5:0.8b")
        with patch.object(config, "LIVE_AI_TIMEOUT", 90):
            check("an existing environment time limit stays effective before a dashboard choice",
                  ai.live_timeout() == 90 and ai.public()["live_timeout"] == 90)
        saved = ai.save("ollama", ["gemma3:4b"], vision_model="qwen3-vl:2b", live_timeout=135.5)
        check("a live-check time limit is saved and exposed without replacing model choices",
              saved["live_timeout"] == 135.5 and ai.live_timeout() == 135.5)
        for invalid in (29, 301, float("nan"), float("inf"), True, False, "180", "", None, {}, []):
            try:
                ai.save("ollama", ["gemma3:4b"], live_timeout=invalid)
            except ValueError:
                pass
            else:
                raise AssertionError("invalid live-check time limit was accepted")
        check("invalid live-check limits leave the saved limit and picture choice intact",
              ai.live_timeout() == 135.5 and ai.vision_model() == "qwen3-vl:2b")
        check("picture choice is saved and exposed independently",
              saved["vision_model"] == "qwen3-vl:2b" and saved["models"] == ["gemma3:4b"]
              and saved["saved_vision_model"] == "qwen3-vl:2b")
        ai.save("openai", ["fixture-text-model"], new_key="fixture-key-not-a-real-secret")
        check("switching text provider preserves the picture choice and live-check limit",
              ai.vision_model() == "qwen3-vl:2b" and ai.live_timeout() == 135.5)
        ai.remove_key()
        check("removing a text key preserves picture settings and removes the secret",
              ai.vision_model() == "qwen3-vl:2b" and not ai.key() and ai.live_timeout() == 135.5)
        ai.save("ollama", ["gemma3:4b"], vision_model="")
        check("omitting a live-check limit when changing picture settings preserves it",
              ai.live_timeout() == 135.5)
        check("empty picture choice restores the configured default", ai.vision_model() == "qwen3.5:0.8b")
        for boundary in (30, 300):
            ai.save("ollama", ["gemma3:4b"], live_timeout=boundary)
            check("live-check time limit accepts boundary " + str(boundary), ai.live_timeout() == boundary)
        with patch.object(config, "VISION_MODEL", ""):
            check("without a configured picture model speech fallback remains available", ai.vision_model() == "gemma3:4b")
        for invalid in ("qwen:cloud", "qwen-cloud", "qwen:cloud-q8", "library/cloud/model", "bad model", "x;command", "x" * 121, 42, {}):
            try:
                ai.save("ollama", ["gemma3:4b"], vision_model=invalid)
            except ValueError:
                pass
            else:
                raise AssertionError("invalid picture model was accepted")
        check("invalid and named cloud picture models are rejected", ai.vision_model() == "qwen3.5:0.8b")
        with patch.object(config, "VISION_MODEL", "model:cloud"):
            check("a stale cloud environment setting does not become an image destination", ai.vision_model() == "")

    schema = {"type": "OBJECT", "properties": {"event": {"type": "BOOLEAN"}}, "required": ["event"]}
    selected = {"provider": "ollama", "models": ["gemma3:4b"], "base_url": "http://127.0.0.1:11435/v1",
                "key": "fixture-local-key", "vision_model": "qwen3.5:0.8b"}
    calls = []

    def native(url, **kwargs):
        calls.append((url, kwargs))
        selected.update(provider="openai", base_url="https://cloud.invalid/v1", key="fixture-cloud-key")
        return Reply({"message": {"content": '{"items":{"event":false}}', "thinking": "ignored"},
                      "prompt_eval_count": 111, "eval_count": 22})

    with patch.object(ai, "current", side_effect=lambda: selected), patch.object(ai.httpx, "post", side_effect=native):
        out, sent, wrote = ai.call("qwen3.5:0.8b", "Проверь кадры.", schema, timeout=12, temperature=0,
                                  images=[(b"frame-one", "image/jpeg"), (b"frame-two", "image/jpeg")], local_only=True)
    url, options = calls[0]
    body = options["json"]
    check("Qwen uses its local native chat route without changing the text model", url == "http://127.0.0.1:11435/api/chat")
    check("hidden thinking and streaming are off", body["think"] is False and body["stream"] is False)
    check("images remain separate and ordered", body["messages"][0]["images"] ==
          [base64.b64encode(b"frame-one").decode(), base64.b64encode(b"frame-two").decode()])
    check("native schema and output budget are bounded", body["format"]["properties"]["items"]["type"] == "object"
          and body["options"]["num_ctx"] == 4096 and 128 <= body["options"]["num_predict"] <= 4096)
    check("settings and authorization stay frozen if the dashboard changes mid-call",
          options["headers"] == {"Authorization": "Bearer fixture-local-key"} and "cloud" not in url)
    check("local images bypass proxy environment variables and share one deadline",
          options["trust_env"] is False and 0 < options["timeout"] <= 12 and len(calls) == 1)
    check("native response reads only final JSON and preserves token counts", out == {"event": False} and (sent, wrote) == (111, 22))

    selected.update(provider="ollama", base_url="http://127.0.0.1:11435/v1", key="fixture-local-key")
    with patch.object(ai, "current", side_effect=lambda: selected), patch.object(ai.httpx, "post") as post:
        for model in ("qwen3.5:cloud", "qwen3.5-cloud"):
            try:
                ai.call(model, "frame", schema, images=[(b"frame", "image/jpeg")], local_only=True)
            except ai.AIError:
                pass
            else:
                raise AssertionError("cloud model received image")
        check("named cloud models cannot receive image evidence even through loopback", not post.called)
        selected.update(provider="openai", base_url="https://cloud.invalid/v1")
        try:
            ai.call("qwen3.5:0.8b", "frame", schema, images=[(b"frame", "image/jpeg")], local_only=True)
        except ai.AIError:
            pass
        check("switching away from local Ollama blocks image transport before HTTP", not post.called)

    selected.update(provider="ollama", base_url="http://127.0.0.1:11435/v1", key="fixture-local-key")
    with patch.object(ai, "current", side_effect=lambda: selected), \
            patch.object(ai.httpx, "post", return_value=Reply({"error": "fixture-local-key rejected"}, 400)) as post:
        try:
            ai.call("qwen3.5:0.8b", "frame", schema, local_only=True)
        except ai.AIError as error:
            check("native errors do not expose the frozen credential", "fixture-local-key" not in str(error))
        else:
            raise AssertionError("failed native response was accepted")
        check("native errors do not fall back to a different endpoint", post.call_count == 1)
    with patch.object(ai, "current", side_effect=lambda: selected), \
            patch.object(ai.httpx, "post", return_value=Reply({"message": {"thinking": "not final JSON"}, "prompt_eval_count": 9, "eval_count": 6})):
        try:
            ai.call("qwen3.5:0.8b", "frame", schema, local_only=True)
        except ai.Unreadable as error:
            check("unfinished native output counts tokens without treating thoughts as a result", (error.sent, error.wrote) == (9, 6))
        else:
            raise AssertionError("thinking was treated as final content")
    with patch.object(ai, "current", side_effect=lambda: selected), patch.object(ai.httpx, "post") as post, \
            patch.object(ai.time, "monotonic", side_effect=[10, 12]):
        try:
            ai.call("qwen3.5:0.8b", "frame", schema, timeout=1, local_only=True)
        except ai.httpx.TimeoutException:
            pass
        check("an exhausted native deadline never begins a request", not post.called)
    with patch.object(ai, "current", side_effect=lambda: selected), \
            patch.object(ai.httpx, "post", return_value=Reply({"choices": [{"message": {"content": '{"items":{"event":false}}'}}]})) as post:
        ai.call("gemma3:4b", "frame", schema, local_only=True)
        check("Gemma retains the tested OpenAI-compatible path", post.call_args.args[0].endswith("/chat/completions"))

    from fastapi.testclient import TestClient
    from studio import db, server
    db.init()
    client = TestClient(server.app, base_url="http://localhost", headers={"Origin": "http://localhost"})
    try:
        response = client.put("/api/ai", json={"provider": "ollama", "models": "gemma3:4b", "vision_model": "qwen3-vl:2b", "live_timeout": 195})
        check("the settings API accepts a saved live-check time limit",
              response.status_code == 200 and response.json()["live_timeout"] == 195)
        check("the settings API accepts an independent picture choice", response.status_code == 200 and response.json()["vision_model"] == "qwen3-vl:2b")
        response = client.put("/api/ai", json={"provider": "ollama", "models": "gemma3:4b"})
        check("an older UI that omits the new field does not erase it", response.status_code == 200 and response.json()["vision_model"] == "qwen3-vl:2b")
        check("an older UI that omits the live-check limit preserves it", response.json()["live_timeout"] == 195)
        for invalid in (29, 301, True, "180", None):
            response = client.put("/api/ai", json={"provider": "ollama", "models": "gemma3:4b", "live_timeout": invalid})
            check("the settings API rejects an invalid live-check limit " + repr(invalid), response.status_code == 400)
        check("a rejected time limit leaves the saved value available through GET",
              client.get("/api/ai").json()["live_timeout"] == 195)
        response = client.put("/api/ai", json={"provider": "ollama", "models": "gemma3:4b", "vision_model": "qwen:cloud"})
        check("the settings API refuses a cloud image model", response.status_code == 400)
    finally:
        client.close()
        db.engine.dispose()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="pc-vision-model-") as folder:
        main(folder)
