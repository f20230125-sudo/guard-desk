"""The agents' spoken introductions, generated once with Gemini's free text-to-speech and
shipped as static files (web/public/voices). Visitors who press play cost no tokens.

    python -m guard.voices            # generate the missing clips (3 requests a minute, 10 a day)
    python -m guard.voices --force
"""

from __future__ import annotations

import base64
import json
import os
import sys
import time
import urllib.request

from .config import ROOT, settings

MODEL = os.environ.get("GUARD_TTS_MODEL", "gemini-3.8-flash-tts")
OUT = ROOT / "web" / "public" / "voices"

# (agent, voice, how it is said, words). Only a short "Say ..." direction goes with the words (a
# long instruction once got read out); `check()` transcribes every clip and compares it with its
# caption, and `main()` drops the direction for a clip whose direction was spoken.
LINES = [
    (
        "warden",
        "Charon",
        "Say this confidently, like a friendly team lead with a smile",
        "Hi, I'm Warden, and I run this desk. Uzair tells me what he wants in plain English, like: make Footnote safe "
        "before Friday, no big upgrades. If anything is unclear, I ask. Then I split the work into steps and hand each "
        "one to the right teammate. And nothing touches his GitHub until he says yes.",
    ),
    (
        "scout",
        "Puck",
        "Say this playfully, with cheeky energy",
        "Hey, I'm Scout! I keep watch over Uzair's forty or so repositories. Every three hours I check every package "
        "against the public security databases, and when something matches, I open a case and rank it, scariest first. "
        "Fair warning: if he goes ten days without pushing any code, I get grumpy. There's nothing for me to watch!",
    ),
    (
        "trace",
        "Laomedeia",
        "Excited, animated and playful, a quick tempo with big rises and falls, like she is thrilled to crack a case",
        "I'm Vera, the detective. A scanner says: vulnerable version, panic! I say: hold on. Does your code actually use "
        "the broken part? I read the advisory and the fix, then dig through the repository, and I cite the exact file "
        "and line for everything I claim. Most alerts turn out to be harmless, and that saves everyone hours.",
    ),
    (
        "mend",
        "Fenrir",
        "Say this cheerfully, like an easygoing handyman",
        "I'm Mend, the fixer. When Vera finds a real problem, I pick the smallest safe upgrade, read the release notes "
        "for anything that might break, and test it with the project's own build on GitHub. Test fails? No drama. I try "
        "the next version.",
    ),
    (
        "herald",
        "Gacrux",
        "Warm, relaxed and friendly, a calm unhurried pace and a smile in the voice, like reassuring a friend",
        "Hello, I'm Iris. I write everything up: a pull request when there is a real fix, or a short not-affected note "
        "when there is nothing to fix, with all the evidence attached. Then I ask Uzair. He can approve it, edit it, or "
        "say no, and only then does anything reach GitHub.",
    ),
]


def wav_header(pcm: bytes, rate: int = 24000) -> bytes:
    import struct

    return (
        b"RIFF"
        + struct.pack("<I", 36 + len(pcm))
        + b"WAVEfmt "
        + struct.pack("<IHHIIHH", 16, 1, 1, rate, rate * 2, 2, 16)
        + b"data"
        + struct.pack("<I", len(pcm))
        + pcm
    )


def generate(agent: str, voice: str, text: str, how: str | None = None) -> bytes:
    body = {
        "contents": [{"parts": [{"text": text}]}],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}},
        },
    }
    if how:  # director's notes, then the transcript: only the transcript is spoken
        body["contents"][0]["parts"][0]["text"] = f"### DIRECTOR'S NOTES\nStyle: {how}.\n\n### TRANSCRIPT\n{text}"
    req = urllib.request.Request(
        f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "x-goog-api-key": settings().google_api_key},
    )
    part = json.load(urllib.request.urlopen(req, timeout=180))["candidates"][0]["content"]["parts"][0]["inlineData"]
    data = base64.b64decode(part["data"])
    if "wav" in part["mimeType"] or data[:4] == b"RIFF":
        return data
    rate = 24000
    if "rate=" in part["mimeType"]:
        rate = int(part["mimeType"].split("rate=")[1].split(";")[0])
    return wav_header(data, rate)


def main() -> None:
    if "--check" in sys.argv:
        sys.exit(0 if check() else 1)
    force = "--force" in sys.argv
    OUT.mkdir(parents=True, exist_ok=True)
    captions = {}
    made = 0
    only = [a for a in sys.argv[1:] if not a.startswith("--")]
    for agent, voice, how, text in LINES:
        captions[agent] = {"voice": voice, "text": text, "file": f"/voices/{agent}.wav"}
        path = OUT / f"{agent}.wav"
        if (path.exists() and not force) or (only and agent not in only):
            continue
        for attempt in (how, None):  # with the direction; without it if the direction was spoken
            if made:
                time.sleep(22)  # 3 requests a minute
            path.write_bytes(generate(agent, voice, text, attempt))
            made += 1
            good, heard = _heard_ok(agent, text)
            kind = "directed" if attempt else "plain"
            print(
                f"{agent} ({voice}, {kind}): {path.stat().st_size // 1024} KB, {'ok' if good else 'MISMATCH'}: {heard[:80]}"
            )
            if good:
                break
    (OUT / "captions.json").write_text(json.dumps(captions, indent=1), encoding="utf-8")
    print("captions written")


def _words(t: str) -> list[str]:
    import re

    return re.findall(r"[a-z0-9]+", t.lower())


def _heard_ok(agent: str, text: str) -> tuple[bool, str]:
    """Transcribe one clip (Groq's free Whisper) and compare it with its caption."""
    import difflib

    import httpx

    resp = httpx.post(
        "https://api.groq.com/openai/v1/audio/transcriptions",
        headers={"Authorization": f"Bearer {settings().groq_api_key}"},
        data={"model": "whisper-large-v3"},
        files={"file": (f"{agent}.wav", (OUT / f"{agent}.wav").read_bytes(), "audio/wav")},
        timeout=120,
    )
    resp.raise_for_status()
    heard = resp.json()["text"]
    said, want = _words(heard), _words(text)
    ratio = difflib.SequenceMatcher(None, said, want).ratio()
    return ratio > 0.9 and len(said) - len(want) < 4, heard


def check() -> bool:
    """Transcribe each clip (Groq's free Whisper) and compare it with its caption."""
    import difflib

    import httpx

    ok = True
    for agent, _voice, _how, text in LINES:
        resp = httpx.post(
            "https://api.groq.com/openai/v1/audio/transcriptions",
            headers={"Authorization": f"Bearer {settings().groq_api_key}"},
            data={"model": "whisper-large-v3"},
            files={"file": (f"{agent}.wav", (OUT / f"{agent}.wav").read_bytes(), "audio/wav")},
            timeout=120,
        )
        resp.raise_for_status()
        heard = resp.json()["text"]
        said, want = _words(heard), _words(text)
        ratio = difflib.SequenceMatcher(None, said, want).ratio()
        extra = len(said) - len(want)
        good = ratio > 0.9 and extra < 4
        ok &= good
        print(f"{agent}: {'ok' if good else 'MISMATCH'} (match {ratio:.2f}, {extra:+d} words) heard: {heard[:90]}...")
    return ok


if __name__ == "__main__":
    main()
