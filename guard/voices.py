"""The agents' spoken introductions, generated once with Gemini's free text-to-speech and
shipped as static files (web/public/voices). Visitors who press play cost no tokens.

    python -m guard.voices            # generate the missing clips (3 requests a minute, 10 a day)
    python -m guard.voices --force
"""

from __future__ import annotations

import base64
import json
import sys
import time
import urllib.request

from .config import ROOT, settings

MODEL = "gemini-3.8-flash-tts"
OUT = ROOT / "web" / "public" / "voices"

STYLE = "Read this in a calm, dry, confident voice, like a senior engineer introducing themselves to a professor. Natural pace, no drama: "

# (agent, voice, words). The same words are shown as captions while the clip plays.
LINES = [
    (
        "warden",
        "Charon",
        "I'm Warden, the coordinator. Uzair tells me what he wants in plain words, like: make Footnote safe before Friday, nothing major. "
        "I turn that into standing orders, ask about anything that's missing, and write the plan as tasks with dependencies. "
        "When something changes, I replan. And nothing leaves this desk without his approval.",
    ),
    (
        "scout",
        "Puck",
        "Scout here. I watch Uzair's GitHub, about forty repositories. I read every manifest and lockfile, look each installed version up "
        "in the public advisory databases, and open a case when one matches. Most matches are noise, so I rank them against his orders. "
        "And if he hasn't pushed anything for ten days, I get annoyed. Nothing to watch.",
    ),
    (
        "trace",
        "Kore",
        "I'm Trace. Being installed is not the same as being exposed. For every case, I read the advisory and the upstream fix to learn "
        "what the vulnerable code really is, then search the repository to see whether anything reaches it. Every claim I make cites a file "
        "and a line, and a critic checks me before my verdict counts. That's what saves Uzair from fixing things that were never broken.",
    ),
    (
        "mend",
        "Orus",
        "Mend. When Trace says a repository really is affected, I pick the smallest safe release that the orders allow, read its release "
        "notes for breaking changes, and run the project's own install, build and tests in GitHub Actions. If it fails, I try the next version.",
    ),
    (
        "herald",
        "Aoede",
        "Herald. I review the evidence and write the pull request: what changes, why, and how it was checked. If a repository isn't affected, "
        "I write a VEX statement instead, so nobody has to look at it again. Then I ask Uzair. Nothing reaches his GitHub without his yes.",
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
        "contents": [{"parts": [{"text": STYLE + text}]}],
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


if __name__ == "__main__":
    main()
