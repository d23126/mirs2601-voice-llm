from pc import web_mic_test


def test_forward_audio_posts_wav_to_jetson(monkeypatch) -> None:
    seen = []

    def fake_post_audio(url, audio, timeout):
        seen.append((url, audio, timeout))
        return {"status": "ok", "asr_text": "こんにちは", "reply": "お疲れさまです。"}

    monkeypatch.setattr(web_mic_test, "post_audio", fake_post_audio)

    result = web_mic_test.forward_audio(
        "http://jetson:18100/",
        b"RIFF-test",
        90.0,
    )

    assert result["asr_text"] == "こんにちは"
    assert seen == [
        ("http://jetson:18100/respond_audio", b"RIFF-test", 90.0)
    ]
