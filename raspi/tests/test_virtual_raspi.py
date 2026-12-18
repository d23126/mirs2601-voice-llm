import argparse
import json
import threading
import urllib.request
from http.server import ThreadingHTTPServer
from io import BytesIO
from urllib.request import Request

import pytest

from raspi import virtual_raspi
from raspi.raspi_voice_client import synthesize_voicevox
from raspi.virtual_raspi import Handler, VirtualRaspi


def test_text_web_page_serves_and_forwards_jetson_text(monkeypatch) -> None:
    seen = []

    def fake_post_json(url, payload, timeout):
        seen.append((url, payload, timeout))
        return {"status": "ok", "asr_text": payload["text"], "reply": "休憩しましょう。"}

    monkeypatch.setattr(virtual_raspi, "post_json", fake_post_json)
    Handler.raspi = VirtualRaspi(
        argparse.Namespace(
            jetson_url="http://jetson:18100",
            jetson_timeout=20.0,
            speaker_id=-1,
            audio_device="",
            no_speak=True,
        )
    )
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    base_url = f"http://127.0.0.1:{server.server_port}"
    try:
        with urllib.request.urlopen(base_url, timeout=5) as response:
            page = response.read().decode("utf-8")
        assert "Jetson テキスト送信テスト" in page
        assert 'id="sent"' in page
        assert 'id="received"' in page

        request = Request(
            f"{base_url}/virtual_text",
            data=json.dumps({"text": "今日は少し疲れました"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=5) as response:
            result = json.loads(response.read().decode("utf-8"))

        assert result["asr_text"] == "今日は少し疲れました"
        assert result["reply"] == "休憩しましょう。"
        assert seen == [
            (
                "http://jetson:18100/respond_text",
                {"text": "今日は少し疲れました"},
                20.0,
            )
        ]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
        Handler.raspi = None


def test_virtual_text_calls_jetson_and_skips_speech(monkeypatch) -> None:
    seen = []

    def fake_post_json(url, payload, timeout):
        seen.append((url, payload, timeout))
        return {"status": "ok", "asr_text": "少し疲れたよ", "reply": "休憩しましょう。"}

    monkeypatch.setattr("raspi.virtual_raspi.post_json", fake_post_json)
    args = argparse.Namespace(
        jetson_url="http://mirs-agx:18100",
        jetson_timeout=120.0,
        speaker_id=-1,
        audio_device="",
        no_speak=True,
    )

    result = virtual_raspi.VirtualRaspi(args).process_text("少し疲れたよ")

    assert result["reply"] == "休憩しましょう。"
    assert seen == [
        (
            "http://mirs-agx:18100/respond_text",
            {"text": "少し疲れたよ"},
            120.0,
        )
    ]


def test_virtual_audio_calls_jetson_audio_endpoint(monkeypatch) -> None:
    seen = []

    def fake_post_audio(url, audio, timeout):
        seen.append((url, audio, timeout))
        return {"status": "ok", "asr_text": "疲れました", "reply": "休憩しましょう。"}

    monkeypatch.setattr("raspi.virtual_raspi.post_audio", fake_post_audio)
    args = argparse.Namespace(
        jetson_url="http://mirs-agx:18100",
        jetson_timeout=120.0,
        speaker_id=-1,
        audio_device="",
        no_speak=True,
    )

    result = virtual_raspi.VirtualRaspi(args).process_audio(b"RIFFwav-data")

    assert result["asr_text"] == "疲れました"
    assert seen == [
        ("http://mirs-agx:18100/respond_audio", b"RIFFwav-data", 120.0)
    ]


def test_voicevox_synthesis_error_includes_provider_status(monkeypatch) -> None:
    responses = [
        BytesIO(
            json.dumps(
                {
                    "success": True,
                    "audioStatusUrl": "https://example.test/status",
                    "wavDownloadUrl": "https://example.test/audio.wav",
                }
            ).encode()
        ),
        BytesIO(
            json.dumps(
                {
                    "success": True,
                    "isAudioReady": False,
                    "isAudioError": True,
                    "status": "audioConcatFailed",
                }
            ).encode()
        ),
    ]

    monkeypatch.setattr(urllib.request, "urlopen", lambda *args, **kwargs: responses.pop(0))

    with pytest.raises(RuntimeError, match="audioConcatFailed"):
        synthesize_voicevox("テストです")
