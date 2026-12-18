import argparse
import json
import os
import tempfile
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


SYSTEM_PROMPT = (
    "あなたは工場で働く作業者に声をかける、やさしいロボットです。"
    "親しみやすい日本語で、短く自然に返答してください。"
)


class ASREngine:
    def __init__(self, model: str) -> None:
        self.model = model
        self.engine = None
        try:
            from faster_whisper import WhisperModel

            self.engine = WhisperModel(model, device="cuda", compute_type="int8")
        except ImportError:
            try:
                import whisper

                self.engine = ("openai-whisper", whisper.load_model(model))
            except ImportError:
                raise RuntimeError(
                    "ASR package is required: pip install faster-whisper "
                    "or pip install openai-whisper"
                )

    def transcribe(self, wav_path: str) -> str:
        if isinstance(self.engine, tuple):
            result = self.engine[1].transcribe(wav_path, language="ja")
            return str(result.get("text", "")).strip()
        segments, _ = self.engine.transcribe(wav_path, language="ja", beam_size=5)
        return "".join(segment.text for segment in segments).strip()


def generate_reply(llm_url: str, text: str, timeout: float, max_tokens: int) -> str:
    payload = {
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": text},
        ],
        "stream": False,
        "max_tokens": max_tokens,
        "temperature": 0.7,
    }
    request = urllib.request.Request(
        llm_url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            result = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", "replace")[:500]
        raise RuntimeError(f"LLM HTTP {error.code}: {detail}") from error
    except (urllib.error.URLError, TimeoutError) as error:
        raise RuntimeError(f"LLM request failed: {error}") from error
    choices = result.get("choices") if isinstance(result, dict) else None
    if not choices:
        raise RuntimeError("LLM returned no choices")
    reply = choices[0].get("message", {}).get("content")
    if not isinstance(reply, str) or not reply.strip():
        raise RuntimeError("LLM returned an empty reply")
    return reply.strip()


class Gateway:
    def __init__(self, args: argparse.Namespace) -> None:
        self.args = args
        self.asr = ASREngine(args.asr_model) if args.asr_model else None

    def process_text(self, text: str) -> dict:
        text = text.strip()
        if not text:
            raise ValueError("text is required")
        reply = generate_reply(
            self.args.llm_url,
            text,
            self.args.llm_timeout,
            self.args.max_tokens,
        )
        return {"status": "ok", "asr_text": text, "reply": reply}

    def process_audio(self, audio: bytes) -> dict:
        if self.asr is None:
            raise RuntimeError("ASR is disabled")
        if not audio:
            raise ValueError("audio is required")
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as wav:
            wav.write(audio)
            wav_path = wav.name
        try:
            text = self.asr.transcribe(wav_path)
        finally:
            os.unlink(wav_path)
        if not text:
            raise RuntimeError("ASR returned an empty transcription")
        return self.process_text(text)


class Handler(BaseHTTPRequestHandler):
    gateway = None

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
            if self.path == "/respond_text":
                payload = json.loads(data.decode("utf-8"))
                result = self.gateway.process_text(payload.get("text", ""))
            elif self.path == "/respond_audio":
                result = self.gateway.process_audio(data)
            else:
                self.send_json(404, {"status": "error", "detail": "not found"})
                return
            self.send_json(200, result)
        except json.JSONDecodeError:
            self.send_json(400, {"status": "error", "detail": "invalid JSON"})
        except (ValueError, RuntimeError) as error:
            self.send_json(400, {"status": "error", "detail": str(error)})

    def do_GET(self) -> None:
        if self.path == "/health":
            self.send_json(200, {"status": "ok", "asr": bool(self.gateway.asr)})
        else:
            self.send_json(404, {"status": "error", "detail": "not found"})


def main() -> None:
    parser = argparse.ArgumentParser(description="Jetson ASR/LLM HTTP gateway")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=18100)
    parser.add_argument("--llm-url", default="http://127.0.0.1:8080/v1/chat/completions")
    parser.add_argument("--llm-timeout", type=float, default=120.0)
    parser.add_argument("--max-tokens", type=int, default=120)
    parser.add_argument("--asr-model", default="small")
    args = parser.parse_args()
    Handler.gateway = Gateway(args)
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"Jetson gateway listening on http://{args.host}:{args.port}")
    server.serve_forever()


if __name__ == "__main__":
    main()
