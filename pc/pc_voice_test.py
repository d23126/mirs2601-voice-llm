import argparse
import sys
import tempfile
import os

from raspi.raspi_voice_client import post_json, synthesize_voicevox


DEFAULT_TEXT = "こんにちは。今日は製品検査の業務を行いました。だいぶ疲れたよ～"
DEFAULT_JETSON_URL = "http://100.64.96.104:18100"


def play_on_windows(wav: bytes) -> None:
    import winsound

    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as audio_file:
        audio_file.write(wav)
        path = audio_file.name
    try:
        winsound.PlaySound(path, winsound.SND_FILENAME)
    finally:
        os.unlink(path)


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(
        description="Send text to Jetson and play its LLM reply on this Windows PC"
    )
    parser.add_argument("--jetson-url", default=DEFAULT_JETSON_URL)
    parser.add_argument("--text", default=DEFAULT_TEXT)
    parser.add_argument("--timeout", type=float, default=120.0)
    parser.add_argument("--speaker-id", type=int, default=-1)
    args = parser.parse_args()

    print(f"Sending to Jetson: {args.text}", flush=True)
    result = post_json(
        f"{args.jetson_url.rstrip('/')}/respond_text",
        {"text": args.text},
        args.timeout,
    )
    print(f"Recognized/input text: {result['asr_text']}", flush=True)
    print(f"LLM reply: {result['reply']}", flush=True)

    speaker_id = args.speaker_id if args.speaker_id >= 0 else None
    print("Synthesizing VOICEVOX audio for this PC...", flush=True)
    audio = synthesize_voicevox(result["reply"], speaker_id)
    play_on_windows(audio)
    print("Playback finished.", flush=True)


if __name__ == "__main__":
    main()
