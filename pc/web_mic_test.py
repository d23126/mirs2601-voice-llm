import argparse
import json
import os
import tempfile
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from raspi.raspi_voice_client import post_audio, synthesize_voicevox


def forward_audio(jetson_url: str, wav: bytes, timeout: float) -> dict:
    result = post_audio(
        f"{jetson_url.rstrip('/')}/respond_audio",
        wav,
        timeout,
    )
    if result.get("status") != "ok":
        raise RuntimeError(str(result))
    return result


def play_on_windows(wav: bytes) -> None:
    import winsound

    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as audio_file:
        audio_file.write(wav)
        path = audio_file.name
    try:
        winsound.PlaySound(path, winsound.SND_FILENAME)
    finally:
        os.unlink(path)


class Handler(BaseHTTPRequestHandler):
    jetson_url = ""
    timeout = 120.0
    speaker_id = None

    def send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if self.path == "/api/health":
            try:
                with urllib.request.urlopen(
                    f"{self.jetson_url.rstrip('/')}/health",
                    timeout=4,
                ) as response:
                    health = json.loads(response.read().decode("utf-8"))
                self.send_json(200, health)
            except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as error:
                self.send_json(502, {"status": "error", "detail": repr(error)})
            return
        if self.path not in ("/", "/index.html"):
            self.send_json(404, {"error": "not found"})
            return
        page = Path(__file__).with_name("index.html").read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(page)))
        self.end_headers()
        self.wfile.write(page)

    def do_POST(self) -> None:
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length <= 0 or length > 20 * 1024 * 1024:
                raise ValueError("Content-Length must be between 1 byte and 20 MB")
            body = self.rfile.read(length)

            if self.path == "/api/audio":
                result = forward_audio(self.jetson_url, body, self.timeout)
                self.send_json(200, result)
                return

            if self.path == "/api/speak":
                payload = json.loads(body.decode("utf-8"))
                text = payload.get("text") if isinstance(payload, dict) else None
                if not isinstance(text, str) or not text.strip():
                    raise ValueError("text must be a non-empty string")
                audio = synthesize_voicevox(text, self.speaker_id)
                play_on_windows(audio)
                self.send_json(200, {"status": "ok"})
                return

            self.send_json(404, {"error": "not found"})
        except json.JSONDecodeError:
            self.send_json(400, {"error": "invalid JSON"})
        except ValueError as error:
            self.send_json(400, {"error": str(error)})
        except (RuntimeError, urllib.error.URLError, TimeoutError) as error:
            self.send_json(502, {"error": str(error)})


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Browser microphone test: PC -> Jetson ASR/LLM -> PC VOICEVOX"
    )
    parser.add_argument("--jetson-url", default="http://100.64.96.104:18100")
    parser.add_argument("--timeout", type=float, default=120.0)
    parser.add_argument("--speaker-id", type=int, default=-1)
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()

    Handler.jetson_url = args.jetson_url
    Handler.timeout = args.timeout
    Handler.speaker_id = args.speaker_id if args.speaker_id >= 0 else None
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"Open http://127.0.0.1:{args.port} in your browser", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
