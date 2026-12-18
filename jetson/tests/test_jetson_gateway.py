import argparse
import json
import sys
import types
from io import BytesIO
import urllib.request

from jetson import jetson_gateway


def test_asr_automatically_selects_available_device(monkeypatch) -> None:
    options = {}

    class FakeWhisperModel:
        def __init__(self, model, **kwargs):
            options.update(model=model, **kwargs)

    fake_module = types.ModuleType("faster_whisper")
    fake_module.WhisperModel = FakeWhisperModel
    monkeypatch.setitem(sys.modules, "faster_whisper", fake_module)

    jetson_gateway.ASREngine("tiny")

    assert options == {"model": "tiny", "device": "auto", "compute_type": "int8"}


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
    system_prompt = seen[0][1]["messages"][0]["content"]
    assert "セルフチェック" in system_prompt
    assert "休憩" in system_prompt
    assert "ミニゲーム" in system_prompt
    assert "セルフチェックを最初の提案にせず" in system_prompt
    assert "ミニゲームをセルフチェック後だけの選択肢にしない" in system_prompt
    assert "今日はゆっくり休憩してくださいね。" in system_prompt
    assert "何かお手伝いできますか" in system_prompt
    assert "60文字以内" in system_prompt
    assert "最大2文" in system_prompt
    assert "文の途中で切らず" in system_prompt
    assert "このロボットは何をしてくれるロボットですか？" in system_prompt


def test_compact_reply_keeps_empathy_and_actionable_suggestion() -> None:
    verbose_reply = (
        "こんにちは。お疲れ様です。製品検査、大変でしたね。"
        "少し疲れたとのこと、お気持ちお察しします。"
        "画面でセルフチェックしてみませんか？"
    )

    reply = jetson_gateway.compact_reply(verbose_reply)

    assert len(reply) <= 60
    assert sum(reply.count(mark) for mark in "。！？!?") <= 2
    assert "製品検査" in reply
    assert "セルフチェック" in reply


def test_compact_reply_never_returns_an_incomplete_sentence() -> None:
    truncated_reply = (
        "作業中の危険や体調の急変があれば作業を止めて相談を促し、"
        "疲労やストレスを感じている方にはセルフチェックや休憩、"
    )

    reply = jetson_gateway.compact_reply(truncated_reply)
    with_previous_sentence = jetson_gateway.compact_reply(
        "作業お疲れさまでした。" + truncated_reply
    )

    assert reply == "短く答えられませんでした。"
    assert reply.endswith(("。", "！", "？", "!", "?"))
    assert with_previous_sentence == "作業お疲れさまでした。"
