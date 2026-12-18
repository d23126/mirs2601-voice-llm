import argparse
import json
import os
import re
import tempfile
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


SYSTEM_PROMPT = (
    "あなたはMIRS2601の、働く人の安全と心身の状態を見守るロボットです。"
    "作業者に寄り添い、会話や表情の変化をきっかけに、自分の状態を振り返る機会をつくります。"
    "表情だけで疲労やストレスを断定・診断せず、本人が話した内容を尊重してください。"
    "返答は読み上げやすい自然な日本語で、合計60文字以内、最大2文にしてください。"
    "文の途中で切らず、長くなる場合は内容を短く言い換えてください。"
    "挨拶・共感・提案を別々の文に分けすぎず、短くまとめてください。"
    "疲れやストレスを話した人には、セルフチェックを最初の提案にせず、まず共感し、ゆっくり休憩をとるよう勧めてください。"
    "軽い疲れや気分転換を望んでいる人には、休憩の選択肢としてミニゲームを気軽に提案してください。"
    "ミニゲームをセルフチェック後だけの選択肢にしないでください。"
    "セルフチェックは本人が希望した場合や、継続するストレスを振り返りたい場合に、任意の選択肢として提案してください。"
    "本人が強い疲れ、体調不良、または休みたい気持ちを伝えたら、ゲームやセルフチェックより休憩を優先してください。"
    "休憩やゲームの効果を断定せず、提案は本人が選べる形にしてください。"
    "疲れや困りごとが話題でないときに、毎回セルフチェックや休憩を勧めないでください。"
    "『何かお手伝いできますか』のような漠然とした問いかけで終わらず、"
    "セルフチェック、休憩、ミニゲームなど状況に合った具体的な選択肢を示してください。"
    "作業中の危険や体調の急変が示された場合は、作業を止めて職場の安全手順や責任者への相談を促してください。"
    "例：『こんにちは。今日は製品検査の業務を行いました。だいぶ疲れたよ～』→"
    "『製品検査お疲れさまでした。今日はゆっくり休憩してくださいね。』"
    "例：『少し気分転換したい』→『ミニゲームでひと休みしませんか？』"
    "例：『最近ストレスが続いている』→"
    "『大変ですね。まずは休憩して、よければセルフチェックで状態を振り返ってみませんか？』"
    "例：『このロボットは何をしてくれるロボットですか？』→"
    "『会話を通じて心身の状態を振り返り、必要に応じて休憩やセルフチェックを提案します。』"
    "例：『もう休みたい』→『無理せず、少し休憩してくださいね。』"
    "例：セルフチェック後に気分転換を希望→『短いミニゲームで気分転換してみますか？』"
)

_RECOMMENDATION_TERMS = ("セルフチェック", "休憩", "休ん", "休息", "ミニゲーム", "ゲーム")
_EMPATHY_TERMS = ("大変", "疲れ", "つら", "きつ", "不安", "心配", "お察し")


def compact_reply(text: str, max_chars: int = 60) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    sentences = [part.strip() for part in re.split(r"(?<=[。！？!?])", text) if part.strip()]
    endings = "。！？!?"
    complete_sentences = [sentence for sentence in sentences if sentence[-1] in endings]
    if (
        len(complete_sentences) == len(sentences)
        and len(sentences) <= 2
        and len(text) <= max_chars
    ):
        return text

    recommendation_index = next(
        (
            index
            for index in range(len(complete_sentences) - 1, -1, -1)
            if any(term in complete_sentences[index] for term in _RECOMMENDATION_TERMS)
        ),
        None,
    )
    if recommendation_index is not None:
        empathy = next(
            (
                sentence
                for sentence in complete_sentences[:recommendation_index]
                if sentence not in ("こんにちは。", "お疲れ様です。", "お疲れさまです。")
                and any(term in sentence for term in _EMPATHY_TERMS)
            ),
            "",
        )
        recommendation = complete_sentences[recommendation_index]
        selected = ([empathy] if empathy else []) + [recommendation]
        result = "".join(selected)
        if len(result) <= max_chars:
            return result
        if len(recommendation) <= max_chars:
            return recommendation

    selected = []
    for sentence in complete_sentences:
        if len(selected) == 2:
            break
        if len("".join(selected)) + len(sentence) <= max_chars:
            selected.append(sentence)
    if selected:
        return "".join(selected)
    return "短く答えられませんでした。"


class ASREngine:
    def __init__(self, model: str) -> None:
        self.model = model
        self.engine = None
        try:
            from faster_whisper import WhisperModel

            self.engine = WhisperModel(model, device="auto", compute_type="int8")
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
    return compact_reply(reply)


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
    parser.add_argument("--max-tokens", type=int, default=256)
    parser.add_argument("--asr-model", default="small")
    args = parser.parse_args()
    Handler.gateway = Gateway(args)
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"Jetson gateway listening on http://{args.host}:{args.port}")
    server.serve_forever()


if __name__ == "__main__":
    main()
