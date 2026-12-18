import argparse
import json
from io import BytesIO
import urllib.request

from jetson import jetson_gateway


def test_process_text_returns_llm_reply(monkeypatch) -> None:
    seen = []

    def fake_urlopen(request, **kwargs):
        seen.append((request.full_url, json.loads(request.data.decode("utf-8"))))
        return BytesIO(
            json.dumps(
                {"choices": [{"message": {"content": "少し休憩しましょう。"}}]}
            ).encode("utf-8")
        )

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    args = argparse.Namespace(
        llm_url="http://127.0.0.1:8080/v1/chat/completions",
        llm_timeout=120.0,
        max_tokens=120,
        asr_model="",
    )
    gateway = jetson_gateway.Gateway(args)

    result = gateway.process_text("少し疲れたよ")

    assert result["status"] == "ok"
    assert result["asr_text"] == "少し疲れたよ"
    assert result["reply"] == "少し休憩しましょう。"
    assert seen[0][0].endswith("/v1/chat/completions")
