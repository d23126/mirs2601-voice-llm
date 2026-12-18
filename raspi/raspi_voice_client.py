import json
import shutil
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request


DEFAULT_VOICEVOX_URL = "https://api.tts.quest/v3/voicevox/synthesis"


def post_json(url: str, payload: dict, timeout: float = 30.0) -> dict:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            result = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", "replace")[:500]
        raise RuntimeError(f"Jetson HTTP {error.code}: {detail}") from error
    except (urllib.error.URLError, TimeoutError) as error:
        raise RuntimeError(f"Jetson request failed: {error}") from error
    if result.get("status") != "ok":
        raise RuntimeError(str(result))
    return result


def post_audio(url: str, audio: bytes, timeout: float = 60.0) -> dict:
    request = urllib.request.Request(
        url,
        data=audio,
        headers={"Content-Type": "application/octet-stream"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", "replace")[:500]
        raise RuntimeError(f"Jetson HTTP {error.code}: {detail}") from error
    except (urllib.error.URLError, TimeoutError) as error:
        raise RuntimeError(f"Jetson audio request failed: {error}") from error


def synthesize_voicevox(text: str, speaker_id: int | None = None) -> bytes:
    url = DEFAULT_VOICEVOX_URL
    if speaker_id is not None:
        url = f"{url}?{urllib.parse.urlencode({'speaker': speaker_id})}"
    request = urllib.request.Request(
        url,
        data=urllib.parse.urlencode({"text": text}).encode("utf-8"),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        synthesis = json.loads(response.read().decode("utf-8"))
    if synthesis.get("success") is not True:
        raise RuntimeError(str(synthesis))

    status_url = synthesis["audioStatusUrl"]
    audio_url = synthesis["wavDownloadUrl"]
    deadline = time.monotonic() + 180
    while True:
        with urllib.request.urlopen(status_url, timeout=30) as response:
            status = json.loads(response.read().decode("utf-8"))
        if status.get("isAudioReady") is True:
            break
        if status.get("isAudioError") is True or status.get("success") is False:
            detail = status.get("status") or "unknown error"
            raise RuntimeError(f"VOICEVOX synthesis failed: {detail}")
        if time.monotonic() >= deadline:
            raise RuntimeError("VOICEVOX synthesis timed out")
        time.sleep(1)

    with urllib.request.urlopen(audio_url, timeout=30) as response:
        audio = response.read()
    if not audio:
        raise RuntimeError("VOICEVOX returned an empty audio file")
    return audio


def play_wav(wav: bytes, audio_device: str = "") -> None:
    player = shutil.which("aplay")
    if player is None:
        raise RuntimeError("aplay is not installed")
    command = [player, "-q"]
    if audio_device:
        command.extend(["-D", audio_device])
    command.append("-")
    subprocess.run(command, input=wav, check=True)
