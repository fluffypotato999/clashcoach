#!/usr/bin/env python3
"""
Ingest a YouTube URL directly into the transcript pipeline.

Usage:
    python3 ingest_url.py <youtube_url> [--queue-id <id>]

Downloads audio via yt-dlp, transcribes with openai-whisper, writes the
resulting transcript JSON to /data/transcripts/<video_id>.json, and updates
the queue entry status.  Bypasses all Workflow-A filters.
"""

import argparse
import json
import subprocess
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path

import whisper  # openai-whisper

TRANSCRIPTS_DIR = Path("/data/transcripts")
QUEUE_FILE = Path("/data/ingest_queue.jsonl")

WHISPER_MODEL = "base"
YTDLP_TIMEOUT_SECS = 300
GET_ID_TIMEOUT_SECS = 30


def _update_queue(queue_id: str, **fields: object) -> None:
    if not queue_id or not QUEUE_FILE.exists():
        return
    lines = QUEUE_FILE.read_text().splitlines()
    updated = []
    for raw in lines:
        try:
            entry = json.loads(raw)
        except json.JSONDecodeError:
            updated.append(raw)
            continue
        if entry.get("id") == queue_id:
            entry.update(fields)
        updated.append(json.dumps(entry))
    tmp = QUEUE_FILE.with_suffix(".tmp")
    tmp.write_text("\n".join(updated) + ("\n" if updated else ""))
    tmp.replace(QUEUE_FILE)


def _get_video_id(url: str) -> str:
    result = subprocess.run(
        ["yt-dlp", "--get-id", url],
        capture_output=True,
        text=True,
        timeout=GET_ID_TIMEOUT_SECS,
        check=True,
    )
    return result.stdout.strip()


def _download_audio(url: str, output_dir: Path) -> Path:
    subprocess.run(
        [
            "yt-dlp",
            "-x",
            "--audio-format",
            "mp3",
            "-o",
            str(output_dir / "audio.%(ext)s"),
            url,
        ],
        check=True,
        timeout=YTDLP_TIMEOUT_SECS,
    )
    candidates = list(output_dir.glob("audio.*"))
    if not candidates:
        raise FileNotFoundError("yt-dlp produced no audio file")
    return candidates[0]


def _transcribe(audio_path: Path) -> list[dict]:
    model = whisper.load_model(WHISPER_MODEL)
    result = model.transcribe(str(audio_path), verbose=False)
    return [
        {
            "start": round(seg["start"], 2),
            "end": round(seg["end"], 2),
            "text": seg["text"].strip(),
        }
        for seg in result["segments"]
    ]


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Ingest a YouTube URL into the transcript pipeline"
    )
    parser.add_argument("url", help="YouTube URL")
    parser.add_argument("--queue-id", default="", help="Queue entry ID to update")
    args = parser.parse_args()

    url: str = args.url
    queue_id: str = args.queue_id

    print(f"[ingest_url] Starting ingest for: {url}", flush=True)

    try:
        video_id = _get_video_id(url)
        if not video_id:
            raise ValueError(f"Could not extract video ID from: {url}")
        print(f"[ingest_url] Video ID: {video_id}", flush=True)

        if queue_id:
            _update_queue(queue_id, status="processing", video_id=video_id)

        out_path = TRANSCRIPTS_DIR / f"{video_id}.json"
        if out_path.exists():
            print(f"[ingest_url] Transcript already exists: {out_path}", flush=True)
        else:
            with tempfile.TemporaryDirectory() as tmpdir:
                audio_path = _download_audio(url, Path(tmpdir))
                print(f"[ingest_url] Transcribing ({WHISPER_MODEL})...", flush=True)
                segments = _transcribe(audio_path)

            TRANSCRIPTS_DIR.mkdir(parents=True, exist_ok=True)
            out_path.write_text(
                json.dumps(
                    {
                        "video_id": video_id,
                        "source_url": url,
                        "ingested_at": datetime.now(UTC).isoformat(),
                        "segments": segments,
                    },
                    indent=2,
                )
            )
            print(f"[ingest_url] Saved: {out_path} ({len(segments)} segments)", flush=True)

        if queue_id:
            _update_queue(
                queue_id,
                status="done",
                video_id=video_id,
                finished_at=datetime.now(UTC).isoformat(),
            )

    except Exception as exc:  # noqa: BLE001
        print(f"[ingest_url] ERROR: {exc}", flush=True)
        if queue_id:
            _update_queue(
                queue_id,
                status="error",
                error=str(exc),
                finished_at=datetime.now(UTC).isoformat(),
            )
        sys.exit(1)


if __name__ == "__main__":
    main()
