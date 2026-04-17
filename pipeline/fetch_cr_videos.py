#!/usr/bin/env python3
"""
Fetch, transcribe, and package CR coaching videos from whitelisted channels.
Outputs transcript JSONs to /data/transcripts/ for Workflow A to pick up.

Channels: Ian77, Hunter CR, Ryley Clash Royale
Date range: Oct 2025 – Apr 2026
Filters: regular uploaded videos, PoL/ladder only (no special modes)
"""

import http.client
import json
import re
import sys
import time
from pathlib import Path

import whisper
import yt_dlp

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

CHANNELS = {
    "Ian77 - Clash Royale": "UCraJG1NiZLjNDBQLhUZqWAg",
    "Hunter CR": "UCL6PpZ1j5Rnp6Dnc0ozdzjQ",
    "Ryley - Clash Royale": "UCAw2ZHAIP177ryD3WF9iXmw",
}

DATE_START = "20251001"
DATE_END = "20260430"

TRANSCRIPT_DIR = Path("/data/transcripts")
AUDIO_TMP_DIR = Path("/tmp/cr_audio")
MAX_VIDEOS = 50
WHISPER_MODEL = "large-v3-turbo"
OLLAMA_HOST = "172.18.0.1"
OLLAMA_PORT = 11434
OLLAMA_MODEL = "qwen3.5-35b:latest"
MIN_VIDEO_DURATION_SECONDS = 120
YYYYMMDD_LEN = 8

# Keywords that disqualify a video — checked against a normalized title
# (lowercase, dots/hyphens stripped) so "C.H.A.O.S" → "chaos" matches
BLOCKLIST_TITLE = [
    "chaos",
    "2v2",
    "draft",
    "party",
    "halloween",
    "goblinstein",
    "squad busters",
    "special challenge",
    "triple elixir challenge",
    "special mode",
    "world championship",
    "blindfold",
    "worst deck",
    "random deck",
    "worst cards",
    "challenge mode",
    "retro royale",
    "global tournament",
    "bo7",
    "bo5",
    "snipe",
    "sniped",
    "collab",
    "reacts",
    "react to",
    "watching",
    "review",
]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def in_date_range(upload_date: str) -> bool:
    """upload_date is YYYYMMDD string."""
    if not upload_date:
        return False
    return DATE_START <= upload_date <= DATE_END


def normalize_title(title: str) -> str:
    """Lowercase and strip punctuation so C.H.A.O.S → chaos, bo7 → bo7."""
    return re.sub(r"[.\-_!?]", "", title.lower())


def is_special_mode(title: str) -> bool:
    t = normalize_title(title)
    return any(kw in t for kw in BLOCKLIST_TITLE)


def ollama_chat(prompt: str, system: str, timeout: int = 120) -> str:
    payload = json.dumps(
        {
            "model": OLLAMA_MODEL,
            "stream": False,
            "options": {"temperature": 0.1, "num_predict": 600, "num_ctx": 4096},
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
        }
    ).encode()

    conn = http.client.HTTPConnection(OLLAMA_HOST, OLLAMA_PORT, timeout=timeout)
    conn.request("POST", "/api/chat", body=payload, headers={"Content-Type": "application/json"})
    resp = conn.getresponse()
    data = json.loads(resp.read())
    return data.get("message", {}).get("content", "")


def extract_metadata_via_llm(
    title: str, description: str, transcript_text: str, channel: str
) -> dict:
    """Ask qwen3.5-35b to extract structured metadata from a CR video."""
    system = (
        "You are a Clash Royale expert. Extract structured information from a CR video "
        "transcript. Output ONLY valid JSON, no markdown, no explanation."
    )
    prompt = f"""Channel: {channel}
Title: {title}
Description (first 300 chars): {description[:300]}
Transcript excerpt (first 800 chars): {transcript_text[:800]}

Extract:
- player: the name of the person playing/commentating (string)
- deck: list of up to 8 card names the main player is using (lowercase, list of strings, empty list if unknown)
- opponent_deck: list of opponent cards mentioned (lowercase, list of strings, empty list if unknown)
- content_type: one of "coaching", "educational", "gameplay", "entertainment"
- result: "win", "loss", "mixed", or "unknown"
- is_ladder_or_pol: true if this is regular ladder/Path of Legends gameplay, false if special mode

Output JSON only: {{"player":"...","deck":[...],"opponent_deck":[...],"content_type":"...","result":"...","is_ladder_or_pol":true}}"""

    raw = ollama_chat(prompt, system, timeout=120)

    # Strip <think> if present
    think_end = raw.rfind("</think>")
    if think_end != -1:
        raw = raw[think_end + 8 :].strip()

    match = re.search(r"\{[\s\S]*\}", raw)
    if not match:
        return {}
    try:
        return json.loads(match.group())
    except json.JSONDecodeError:
        return {}


# ---------------------------------------------------------------------------
# Step 1: Discover candidate video IDs from channels
# ---------------------------------------------------------------------------


def discover_videos() -> list[dict]:
    """Return flat list of {id, title, channel} for recent uploads."""
    candidates = []

    flat_opts = {
        "quiet": True,
        "extract_flat": True,
        "playlistend": 80,  # fetch last 80 per channel, then filter by date
        "ignoreerrors": True,
    }

    for channel_name, channel_id in CHANNELS.items():
        url = f"https://www.youtube.com/channel/{channel_id}/videos"
        print(f"[discover] {channel_name}...", flush=True)
        try:
            with yt_dlp.YoutubeDL(flat_opts) as ydl:
                info = ydl.extract_info(url, download=False)
            entries = info.get("entries") or []
            for e in entries:
                vid_id = e.get("id")
                title = e.get("title", "")
                if vid_id and not is_special_mode(title):
                    candidates.append(
                        {
                            "id": vid_id,
                            "title": title,
                            "channel": channel_name,
                        }
                    )
            print(
                f"  → {len(entries)} listed, {sum(1 for c in candidates if c['channel'] == channel_name)} after title filter"
            )
        except Exception as exc:
            print(f"  ERROR: {exc}", file=sys.stderr)

    return candidates


# ---------------------------------------------------------------------------
# Step 2: Fetch full metadata and filter
# ---------------------------------------------------------------------------


def filter_candidates(candidates: list[dict]) -> list[dict]:
    """Fetch upload_date + live_status for each candidate and filter."""
    approved = []
    meta_opts = {"quiet": True, "skip_download": True, "ignoreerrors": True}

    already_done = {p.stem for p in TRANSCRIPT_DIR.glob("*.json")}

    print(f"\n[filter] Checking metadata for {len(candidates)} candidates...", flush=True)

    for i, c in enumerate(candidates):
        if len(approved) >= MAX_VIDEOS:
            break
        if c["id"] in already_done:
            print(f"  [{i + 1}/{len(candidates)}] {c['id']} — already in /data/transcripts/, skip")
            continue

        try:
            with yt_dlp.YoutubeDL(meta_opts) as ydl:
                info = ydl.extract_info(
                    f"https://www.youtube.com/watch?v={c['id']}", download=False
                )
            if not info:
                continue
        except Exception as exc:
            print(f"  [{i + 1}] {c['id']} ERROR: {exc}", file=sys.stderr)
            continue

        upload_date = info.get("upload_date", "")
        was_live = info.get("was_live", False)
        live_status = info.get("live_status", "")
        duration = info.get("duration", 0)

        skip_reason = None
        if not in_date_range(upload_date):
            skip_reason = f"date {upload_date} out of range"
        elif was_live or live_status == "was_live":
            skip_reason = "stream VOD"
        elif duration and duration < MIN_VIDEO_DURATION_SECONDS:
            skip_reason = f"too short ({duration}s)"

        if skip_reason:
            print(f"  [{i + 1}/{len(candidates)}] {c['id']} SKIP: {skip_reason}")
            continue

        print(
            f"  [{i + 1}/{len(candidates)}] {c['id']} OK: {upload_date} | {duration}s | {c['title'][:55]}"
        )
        c.update(
            {
                "upload_date": upload_date,
                "duration": duration,
                "description": info.get("description", ""),
            }
        )
        approved.append(c)
        time.sleep(0.3)  # be polite to YouTube

    print(f"\n[filter] {len(approved)} videos approved")
    return approved


# ---------------------------------------------------------------------------
# Step 3: Download audio
# ---------------------------------------------------------------------------


def download_audio(video_id: str) -> Path | None:
    AUDIO_TMP_DIR.mkdir(parents=True, exist_ok=True)
    out_path = AUDIO_TMP_DIR / f"{video_id}.%(ext)s"

    dl_opts = {
        "quiet": True,
        "format": "bestaudio/best",
        "outtmpl": str(out_path),
        "postprocessors": [
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "128",
            }
        ],
        "ignoreerrors": True,
    }

    try:
        with yt_dlp.YoutubeDL(dl_opts) as ydl:
            ydl.download([f"https://www.youtube.com/watch?v={video_id}"])
        mp3 = AUDIO_TMP_DIR / f"{video_id}.mp3"
        if mp3.exists():
            return mp3
    except Exception as exc:
        print(f"  audio download failed: {exc}", file=sys.stderr)
    return None


# ---------------------------------------------------------------------------
# Step 4: Whisper transcription
# ---------------------------------------------------------------------------


class _WhisperLoader:
    """Lazy singleton — loads the model once, reuses across calls."""

    def __init__(self) -> None:
        self._model = None

    def transcribe_audio(self, audio_path: Path) -> dict:
        if self._model is None:
            print(f"  [whisper] loading {WHISPER_MODEL}...", flush=True)
            self._model = whisper.load_model(WHISPER_MODEL)
        return self._model.transcribe(str(audio_path), language="en", verbose=False)


_whisper = _WhisperLoader()


def transcribe(audio_path: Path) -> list[dict]:
    """Returns list of {start, end, text} segments."""
    result = _whisper.transcribe_audio(audio_path)
    return [
        {"start": round(s["start"], 2), "end": round(s["end"], 2), "text": s["text"].strip()}
        for s in result["segments"]
        if s["text"].strip()
    ]


# ---------------------------------------------------------------------------
# Step 5: Write transcript JSON
# ---------------------------------------------------------------------------


def write_transcript(video: dict, segments: list[dict], meta: dict) -> Path:
    TRANSCRIPT_DIR.mkdir(parents=True, exist_ok=True)

    upload_date = video.get("upload_date", "")
    if len(upload_date) == YYYYMMDD_LEN:
        upload_date = f"{upload_date[:4]}-{upload_date[4:6]}-{upload_date[6:]}"

    record = {
        "video_id": video["id"],
        "title": video["title"],
        "channel": video["channel"],
        "player": meta.get("player") or "unknown",
        "upload_date": upload_date,
        "duration_seconds": video.get("duration", 0),
        "content_type": meta.get("content_type") or "gameplay",
        "deck": meta.get("deck") or [],
        "opponent_deck": meta.get("opponent_deck") or [],
        "result": meta.get("result") or "unknown",
        "transcript": segments,
    }

    out = TRANSCRIPT_DIR / f"{video['id']}.json"
    out.write_text(json.dumps(record, indent=2, ensure_ascii=False))
    return out


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def main():
    print("=== CR Video Ingestion Pipeline ===\n")

    # Step 1
    candidates = discover_videos()
    print(f"\nTotal candidates after title filter: {len(candidates)}\n")

    # Step 2
    approved = filter_candidates(candidates)
    if not approved:
        print("No videos approved. Exiting.")
        return

    # Steps 3-5: process each approved video
    success = 0
    for i, video in enumerate(approved):
        vid_id = video["id"]
        print(f"\n[{i + 1}/{len(approved)}] {vid_id} — {video['title'][:60]}")

        # Download audio
        print("  downloading audio...", flush=True)
        audio = download_audio(vid_id)
        if not audio:
            print("  SKIP: audio download failed")
            continue

        # Transcribe
        print(f"  transcribing with whisper {WHISPER_MODEL}...", flush=True)
        try:
            segments = transcribe(audio)
        except Exception as exc:
            print(f"  SKIP: whisper failed: {exc}", file=sys.stderr)
            audio.unlink(missing_ok=True)
            continue

        # Extract metadata via LLM — non-fatal if Ollama is unavailable
        print("  extracting metadata via LLM...", flush=True)
        transcript_text = " ".join(s["text"] for s in segments)
        llm_ok = False
        try:
            meta = extract_metadata_via_llm(
                video["title"], video.get("description", ""), transcript_text, video["channel"]
            )
            llm_ok = bool(meta)
        except Exception as exc:
            print(f"  WARNING: LLM metadata failed ({exc})", flush=True)
            meta = {}

        # Content gate — must confirm it's CR ladder/PoL gameplay.
        # When LLM succeeds: trust its is_ladder_or_pol verdict directly.
        # When LLM fails: fall back to title keyword check — require at least
        # one CR indicator so a non-CR video (e.g. CookieRun) cannot slip
        # through on an Ollama timeout.
        cr_title_keywords = ["clash royale", "clash", "royale", " cr "]
        if llm_ok:
            if meta.get("is_ladder_or_pol") is False:
                print("  SKIP: LLM flagged as non-ladder/non-CR content")
                audio.unlink(missing_ok=True)
                continue
        else:
            title_lower = video["title"].lower()
            if not any(kw in title_lower for kw in cr_title_keywords):
                print(f"  SKIP: LLM unavailable and title has no CR keywords — '{video['title']}'")
                audio.unlink(missing_ok=True)
                continue
            print("  LLM unavailable — title passed CR keyword check, proceeding")

        # Write JSON
        out_path = write_transcript(video, segments, meta)
        print(f"  written → {out_path}")
        audio.unlink(missing_ok=True)
        success += 1

    print(f"\n=== Done: {success}/{len(approved)} videos written to {TRANSCRIPT_DIR} ===")


if __name__ == "__main__":
    main()
