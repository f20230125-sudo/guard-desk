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

# Only the words to be spoken go to the model: an instruction in the same text gets read out
# (the first clips began "Read this in a calm, dry, confident voice..."). The voice carries the
# character; `check()` transcribes every clip and compares it with its caption.

# (agent, voice, words). The same words are shown as captions while the clip plays.
LINES = [
    (
        "warden",
        "Charon",
        "Hi, I'm Warden. I run this desk. Uzair gives me a goal in plain English, like: make Footnote safe before Friday, "
        "no big upgrades. If something is unclear, I ask. Then I split the work into steps and hand each step to the right "
        "teammate. When something goes wrong, I change the plan. And nothing touches his GitHub until he says yes.",
    ),
    (
        "scout",
        "Puck",
        "I'm Scout. I keep watch over Uzair's forty or so repositories. Every three hours I read their dependency lists and "
        "check every package against the public security databases. When one matches, I open a case and rank it, most "
        "dangerous first. And if he goes ten days without pushing any code, I get grumpy. There's nothing for me to watch.",
    ),
    (
        "trace",
        "Kore",
        "I'm Trace, the detective. A scanner says: you have a vulnerable version, panic. I ask: does your code actually use "
        "the broken part? I read the advisory and the fix, then search the repository, and I cite the exact file and line "
        "for everything I claim. Most alerts turn out to be harmless, and that saves hours of pointless upgrades.",
    ),
    (
        "mend",
        "Orus",
        "I'm Mend, the fixer. When Trace confirms a real problem, I find the smallest safe upgrade, read the release notes "
        "for anything that could break, and test it with the project's own build and tests on GitHub. If the test fails, "
        "I try another version.",
    ),
    (
        "herald",
        "Aoede",
        "I'm Herald. I write it all up: a pull request when there is a real fix, or a short not-affected statement when there "
        "is nothing to fix, with the evidence attached. Then I ask Uzair. He approves, edits, or says no, and only then does "
        "anything reach GitHub.",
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


def generate(agent: str, voice: str, text: str) -> bytes:
    body = {
        "contents": [{"parts": [{"text": text}]}],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}},
        },
    }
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
    for agent, voice, text in LINES:
        captions[agent] = {"voice": voice, "text": text, "file": f"/voices/{agent}.wav"}
        path = OUT / f"{agent}.wav"
        if path.exists() and not force:
            continue
        if made:
            time.sleep(22)  # 3 requests a minute
        path.write_bytes(generate(agent, voice, text))
        made += 1
        print(f"{agent}: {path.stat().st_size // 1024} KB")
    (OUT / "captions.json").write_text(json.dumps(captions, indent=1), encoding="utf-8")
    print("captions written")


def _words(t: str) -> list[str]:
    import re

    return re.findall(r"[a-z0-9]+", t.lower())


def check() -> bool:
    """Transcribe each clip (Groq's free Whisper) and compare it with its caption."""
    import difflib

    import httpx

    ok = True
    for agent, _voice, text in LINES:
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
