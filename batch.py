from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path


def _slugify(text: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "_", text.strip().lower()).strip("_")
    return cleaned or "job"


def _find_output_video(output_dir: Path, topic: str, mode: str, started_at: float) -> Path | None:
    expected = output_dir / f"{_slugify(topic)}_{_slugify(mode)}.mp4"
    if expected.exists() and expected.stat().st_mtime >= started_at - 2.0:
        return expected

    candidates = [
        p
        for p in output_dir.glob("*.mp4")
        if p.is_file() and p.stat().st_mtime >= started_at - 2.0
    ]
    if not candidates:
        return expected if expected.exists() else None

    candidates.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return candidates[0]


def _archive_result(
    output_dir: Path,
    topic: str,
    mode: str,
    lang: str,
    voice: str,
    started_at: float,
    elapsed: float,
    cmd: list[str],
) -> str | None:
    video_path = _find_output_video(output_dir, topic, mode, started_at)
    if video_path is None or not video_path.exists():
        return None

    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    archive_dir = (
        output_dir
        / "archive"
        / f"{stamp}_{_slugify(lang)}_{_slugify(voice)}_{_slugify(topic)[:32]}"
    )
    archive_dir.mkdir(parents=True, exist_ok=True)

    archived_video = archive_dir / video_path.name
    shutil.copy2(video_path, archived_video)

    manifest = {
        "topic": topic,
        "mode": mode,
        "lang": lang,
        "voice": voice,
        "seconds": elapsed,
        "source_video": str(video_path),
        "archived_video": str(archived_video),
        "command": cmd,
        "archived_at": dt.datetime.now().isoformat(timespec="seconds"),
    }
    (archive_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    return str(archived_video)


def run_job(job: dict, output_dir: Path, dry_run: bool = False) -> dict:
    topic = str(job["topic"]).strip()
    mode = str(job.get("mode", "short")).strip()
    lang = str(job.get("lang", "en")).strip()
    voice = str(job.get("voice", "auto")).strip()

    cmd = [
        sys.executable,
        "main.py",
        topic,
        "--mode",
        mode,
        "--lang",
        lang,
        "--voice",
        voice,
    ]

    if "speed" in job and job["speed"] is not None:
        cmd.extend(["--speed", str(job["speed"])])
    if "bgm" in job and job["bgm"]:
        cmd.extend(["--bgm", str(job["bgm"])])

    started = time.time()
    print(f"\n[BATCH] Running: {' '.join(cmd)}")

    if dry_run:
        return {
            "topic": topic,
            "mode": mode,
            "lang": lang,
            "voice": voice,
            "status": "dry-run",
            "seconds": 0.0,
            "archived_video": None,
        }

    proc = subprocess.run(cmd)
    elapsed = round(time.time() - started, 2)
    status = "ok" if proc.returncode == 0 else f"failed({proc.returncode})"

    archived_video = None
    if proc.returncode == 0:
        archived_video = _archive_result(
            output_dir=output_dir,
            topic=topic,
            mode=mode,
            lang=lang,
            voice=voice,
            started_at=started,
            elapsed=elapsed,
            cmd=cmd,
        )

    return {
        "topic": topic,
        "mode": mode,
        "lang": lang,
        "voice": voice,
        "status": status,
        "seconds": elapsed,
        "archived_video": archived_video,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run a batch queue of Reels/Shorts jobs.")
    parser.add_argument("manifest", help="Path to JSON jobs file (e.g. jobs.json)")
    parser.add_argument("--dry-run", action="store_true", help="Print commands without rendering")
    parser.add_argument("--report", default="output/batch_report.json", help="Path to write run summary")
    parser.add_argument("--output-dir", default="output", help="Base output directory")
    args = parser.parse_args()

    manifest_path = Path(args.manifest)
    if not manifest_path.exists():
        raise FileNotFoundError(f"Manifest not found: {manifest_path}")

    jobs = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(jobs, list) or not jobs:
        raise ValueError("Manifest must be a non-empty JSON list of job objects.")

    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    results = []
    for idx, job in enumerate(jobs, start=1):
        print(f"\n=== Job {idx}/{len(jobs)} ===")
        try:
            res = run_job(job, output_dir=output_dir, dry_run=args.dry_run)
        except Exception as exc:  # noqa: BLE001
            res = {
                "topic": job.get("topic", ""),
                "status": f"error({type(exc).__name__}: {exc})",
                "seconds": 0.0,
                "archived_video": None,
            }
        results.append(res)

    report_path = Path(args.report)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")

    ok_count = sum(1 for r in results if r["status"] == "ok")
    print(f"\n[BATCH DONE] {ok_count}/{len(results)} succeeded. Report: {report_path}")


if __name__ == "__main__":
    main()