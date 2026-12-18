import argparse
import shutil
import subprocess

from .raspi_voice_client import play_wav, post_audio, synthesize_voicevox


def main() -> None:
    parser = argparse.ArgumentParser(description="Record microphone audio and send it to Jetson")
    parser.add_argument("--jetson-url", default="http://mirs-agx:18100")
    parser.add_argument("--duration", type=int, default=5)
    parser.add_argument("--device", default="default")
    parser.add_argument("--timeout", type=float, default=120.0)
    parser.add_argument("--speaker-id", type=int, default=-1)
    parser.add_argument("--audio-device", default="")
    args = parser.parse_args()

    arecord = shutil.which("arecord")
    if arecord is None:
        raise SystemExit("arecord is not installed; sudo apt install alsa-utils")
    command = [
        arecord,
        "-D",
        args.device,
        "-f",
        "S16_LE",
        "-r",
        "16000",
        "-c",
        "1",
        "-d",
        str(args.duration),
        "-t",
        "wav",
        "-",
    ]
    completed = subprocess.run(command, stdout=subprocess.PIPE, check=True)
    result = post_audio(
        f"{args.jetson_url}/respond_audio",
        completed.stdout,
        args.timeout,
    )
    print(f"ASR: {result.get('asr_text', '')}")
    print(f"LLM: {result['reply']}", flush=True)
    speaker_id = args.speaker_id if args.speaker_id >= 0 else None
    play_wav(synthesize_voicevox(result["reply"], speaker_id), args.audio_device)


if __name__ == "__main__":
    main()
