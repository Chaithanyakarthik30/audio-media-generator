from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path


def run_job(job: dict, dry_run: bool = False) -> dict:
    topic = str(job["topic"]).strip()
    mode = str(job.get("mode", "short")).strip()
    lang = str(job.get("lang", "en")).strip()
    voice = str(job.get("voice", "auto")).strip()

    cmd = [
        sys.executable,
        "main.py",
        topic,
        "--mode", mode,
        "--lang", lang,
        "--voice", voice,
    ]

    if "speed" in job:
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
        }

    proc = subprocess.run(cmd)
    elapsed = round(time.time() - started, 2)
    status = "ok" if proc.returncode == 0 else f"failed({proc.returncode})"

    return {
        "topic": topic,
        "mode": mode,
        "lang": lang,
        "voice": voice,
        "status": status,
        "seconds": elapsed,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run a batch queue of Reels/Shorts jobs.")
    parser.add_argument("manifest", help="Path to JSON jobs file (e.g. jobs.json)")
    parser.add_argument("--dry-run", action="store_true", help="Print commands without rendering")
    parser.add_argument("--report", default="output/batch_report.json", help="Path to write run summary")
    args = parser.parse_args()

    manifest_path = Path(args.manifest)
    if not manifest_path.exists():
        raise FileNotFoundError(f"Manifest not found: {manifest_path}")

    jobs = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(jobs, list) or not jobs:
        raise ValueError("Manifest must be a non-empty JSON list of job objects.")

    results = []
    for idx, job in enumerate(jobs, start=1):
        print(f"\n=== Job {idx}/{len(jobs)} ===")
        try:
            res = run_job(job, dry_run=args.dry_run)
        except Exception as exc:
            res = {
                "topic": job.get("topic", ""),
                "status": f"error({type(exc).__name__}: {exc})",
                "seconds": 0.0,
            }
        results.append(res)

    report_path = Path(args.report)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")

    ok_count = sum(1 for r in results if r["status"] == "ok")
    print(f"\n[BATCH DONE] {ok_count}/{len(results)} succeeded. Report: {report_path}")


if __name__ == "__main__":
    main()