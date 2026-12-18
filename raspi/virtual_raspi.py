import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .raspi_voice_client import play_wav, post_audio, post_json, synthesize_voicevox


class VirtualRaspi:
    def __init__(self, args: argparse.Namespace) -> None:
        self.args = args

    def process_text(self, text: str) -> dict:
        result = post_json(
            f"{self.args.jetson_url}/respond_text",
            {"text": text},
            self.args.jetson_timeout,
        )
        print(f"ASR: {result.get('asr_text', '')}", flush=True)
        print(f"LLM: {result['reply']}", flush=True)
        if not self.args.no_speak:
            play_wav(
                synthesize_voicevox(
                    result["reply"],
                    self.args.speaker_id if self.args.speaker_id >= 0 else None,
                ),
                self.args.audio_device,
            )
        return result

    def process_audio(self, audio: bytes) -> dict:
        result = post_audio(
            f"{self.args.jetson_url}/respond_audio",
            audio,
            self.args.jetson_timeout,
        )
        print(f"ASR: {result.get('asr_text', '')}", flush=True)
        print(f"LLM: {result['reply']}", flush=True)
        if not self.args.no_speak:
            play_wav(
                synthesize_voicevox(
                    result["reply"],
                    self.args.speaker_id if self.args.speaker_id >= 0 else None,
                ),
                self.args.audio_device,
            )
        return result


class Handler(BaseHTTPRequestHandler):
    raspi = None

    def do_GET(self) -> None:
        if self.path not in ("/", "/index.html"):
            self.send_json(404, {"status": "error", "detail": "not found"})
            return
        page = Path(__file__).with_name("text_test.html").read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(page)))
        self.end_headers()
        self.wfile.write(page)

    def send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length <= 0 or length > 20 * 1024 * 1024:
                raise ValueError("invalid Content-Length")
            data = self.rfile.read(length)
            if self.path == "/virtual_text":
                payload = json.loads(data.decode("utf-8"))
                text = payload.get("text")
                if not isinstance(text, str) or not text.strip():
                    raise ValueError("text is required")
                result = self.raspi.process_text(text)
                self.send_json(200, result)
            elif self.path == "/virtual_audio":
                result = self.raspi.process_audio(data)
                self.send_json(200, result)
            else:
                self.send_json(404, {"status": "error", "detail": "not found"})
        except (json.JSONDecodeError, ValueError, RuntimeError) as error:
            self.send_json(400, {"status": "error", "detail": str(error)})


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Virtual Raspberry Pi voice client")
    parser.add_argument("--jetson-url", default="http://mirs-agx:18100")
    parser.add_argument("--jetson-timeout", type=float, default=120.0)
    parser.add_argument("--speaker-id", type=int, default=-1)
    parser.add_argument("--audio-device", default="")
    parser.add_argument("--no-speak", action="store_true")
    parser.add_argument("--text", default="")
    parser.add_argument("--audio-file", default="")
    parser.add_argument("--serve", action="store_true")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=18200)
    args = parser.parse_args()

    raspi = VirtualRaspi(args)
    if args.serve:
        Handler.raspi = raspi
        server = ThreadingHTTPServer((args.host, args.port), Handler)
        print(f"Virtual Raspberry Pi listening on http://{args.host}:{args.port}")
        server.serve_forever()
    elif args.text:
        raspi.process_text(args.text)
    elif args.audio_file:
        with open(args.audio_file, "rb") as audio:
            print(json.dumps(raspi.process_audio(audio.read()), ensure_ascii=False))
    else:
        parser.error("use --text, --audio-file, or --serve")


if __name__ == "__main__":
    main()
