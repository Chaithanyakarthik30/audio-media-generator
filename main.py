import argparse
import inspect
import json
import math
import re
import shutil
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from modules.audio_fx import clamp_speed
from modules.creative_director import generate_video_plan
from modules.media_factory import (
    VOICE_OPTIONS,
    apply_bgm_mix,
    concat_scenes,
    fetch_pexels_clip,
    get_voice_option,
    render_scene,
    retime_video_and_audio,
    synthesize_voice,
)


def _slugify(value: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "_", value.strip().lower()).strip("_")
    return cleaned[:60] or "video"


def _list_voices(lang: str | None) -> None:
    langs = [lang] if lang and lang in VOICE_OPTIONS else list(VOICE_OPTIONS.keys())
    for code in langs:
        print(f"\n[{code}]")
        for opt in VOICE_OPTIONS[code]:
            print(
                f"  {opt['key']:5s} -> {opt['voice']:24s} "
                f"rate={opt['rate']:5s} pitch={opt['pitch']:6s} ({opt['label']})"
            )


def _pick_voice_interactive(lang: str) -> str:
    opts = VOICE_OPTIONS.get(lang, VOICE_OPTIONS["en"])
    print(f"\nSelect voice for [{lang}]:")
    for idx, opt in enumerate(opts, start=1):
        print(f"  {idx}. {opt['key']} - {opt['label']} (rate={opt['rate']}, pitch={opt['pitch']})")
    choice = input("Enter number or key (e.g. te3): ").strip()
    return choice or opts[0]["key"]


def _preflight_checks(args: argparse.Namespace) -> None:
    for binary in ("ffmpeg", "ffprobe"):
        if shutil.which(binary) is None:
            raise RuntimeError(f"Required binary not found on PATH: {binary}")

    if not (0.5 <= args.speed <= 3.0):
        raise ValueError(f"--speed must be between 0.5 and 3.0, got {args.speed}")

    if not (-60.0 <= args.bgm_db <= 12.0):
        raise ValueError(f"--bgm-db must be between -60.0 and 12.0, got {args.bgm_db}")

    if not (-24.0 <= args.voice_db <= 24.0):
        raise ValueError(f"--voice-db must be between -24.0 and 24.0, got {args.voice_db}")


def _is_transient_gemini_error(exc: Exception) -> bool:
    msg = str(exc).upper()
    status = getattr(exc, "status_code", None) or getattr(exc, "code", None)
    if status in (429, 500, 502, 503, 504):
        return True
    return any(
        token in msg
        for token in ("503", "429", "UNAVAILABLE", "RESOURCE_EXHAUSTED", "OVERLOADED")
    )


def _generate_plan_with_retry(
    topic: str,
    mode: str,
    lang: str,
    max_attempts: int = 4,
    base_delay: float = 2.0,
) -> dict[str, Any]:
    sig = inspect.signature(generate_video_plan)
    supports_lang = "lang" in sig.parameters

    for attempt in range(1, max_attempts + 1):
        try:
            if supports_lang:
                return generate_video_plan(topic, mode=mode, lang=lang)
            return generate_video_plan(topic, mode=mode)
        except Exception as exc:
            if attempt >= max_attempts or not _is_transient_gemini_error(exc):
                raise
            sleep_for = base_delay * (2 ** (attempt - 1))
            print(
                f"[warn] Gemini transient error ({exc}); retrying in {sleep_for:.1f}s "
                f"(attempt {attempt}/{max_attempts})"
            )
            time.sleep(sleep_for)

    raise RuntimeError("Unreachable retry loop exit")


def _build_sidecar_metadata(
    args: argparse.Namespace,
    slug: str,
    merged_path: Path,
    plan: dict[str, Any],
) -> dict[str, Any]:
    scenes = plan.get("scenes", [])
    chapters: list[dict[str, Any]] = []
    scene_summaries: list[dict[str, Any]] = []

    for idx, scene in enumerate(scenes):
        narration = str(scene.get("narration", "")).strip()
        caption = str(scene.get("caption", narration)).strip()
        query = str(scene.get("search_query", args.topic)).strip()
        scene_lang = str(scene.get("lang", args.lang)).strip()
        title = caption or narration or f"Scene {idx + 1}"
        chapters.append({"index": idx + 1, "title": title[:80]})
        scene_summaries.append(
            {
                "index": idx + 1,
                "lang": scene_lang,
                "search_query": query,
                "caption": caption,
                "narration": narration,
            }
        )

    words = [w for w in re.findall(r"[A-Za-z0-9]+", args.topic) if len(w) > 2]
    hashtags = ["#shorts" if args.mode == "short" else "#video"]
    for word in words[:5]:
        tag = f"#{word.lower()}"
        if tag not in hashtags:
            hashtags.append(tag)

    description_parts = [str(plan.get("description", "")).strip() or f"{args.topic} ({args.mode})."]
    if chapters:
        chapter_lines = "\n".join(f"{c['index']}. {c['title']}" for c in chapters)
        description_parts.append(f"Highlights:\n{chapter_lines}")

    return {
        "schema_version": "2.2",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "topic": args.topic,
        "slug": slug,
        "mode": args.mode,
        "lang": args.lang,
        "output_video": str(merged_path.resolve()),
        "title": str(plan.get("title", "")).strip() or args.topic,
        "description": "\n\n".join(description_parts),
        "hashtags": hashtags,
        "chapters": chapters,
        "scenes": scene_summaries,
        "audio_config": {
            "voice": args.voice,
            "voice_mode": args.voice_mode,
            "speed": args.speed,
            "speed_scope": args.speed_scope,
            "voice_db": args.voice_db,
            "normalize": not args.no_normalize,
            "bgm": args.bgm or None,
            "bgm_db": args.bgm_db if args.bgm else None,
            "duck": not args.no_duck,
        },
    }


def _write_sidecar_metadata(
    args: argparse.Namespace,
    slug: str,
    merged_path: Path,
    plan: dict[str, Any],
) -> Path:
    meta_path = merged_path.with_suffix(".json")
    payload = _build_sidecar_metadata(args, slug, merged_path, plan)
    meta_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return meta_path


def _build_job_namespace(base: argparse.Namespace, job: dict[str, Any]) -> argparse.Namespace:
    topic = str(job.get("topic", "")).strip()
    if not topic:
        raise ValueError("Batch job is missing a non-empty 'topic'")

    return argparse.Namespace(
        topic=topic,
        mode=job.get("mode", base.mode),
        lang=job.get("lang", base.lang),
        voice=job.get("voice", base.voice),
        voice_mode=job.get("voice_mode", base.voice_mode),
        list_voices=False,
        pick_voice=False,
        speed=float(job.get("speed", base.speed)),
        speed_scope=job.get("speed_scope", base.speed_scope),
        voice_db=float(job.get("voice_db", base.voice_db)),
        no_normalize=bool(job.get("no_normalize", base.no_normalize)),
        bgm=job.get("bgm", base.bgm),
        bgm_db=float(job.get("bgm_db", base.bgm_db)),
        no_duck=bool(job.get("no_duck", base.no_duck)),
        skip_existing=bool(job.get("skip_existing", base.skip_existing)),
        force=bool(job.get("force", base.force)),
        no_metadata=bool(job.get("no_metadata", base.no_metadata)),
        batch=None,
        stop_on_error=base.stop_on_error,
    )


def _load_batch_jobs(batch_path: Path, defaults: argparse.Namespace) -> list[argparse.Namespace]:
    suffix = batch_path.suffix.lower()
    if suffix == ".json":
        raw = json.loads(batch_path.read_text(encoding="utf-8-sig"))
        if not isinstance(raw, list) or not raw:
            raise ValueError("JSON batch file must contain a non-empty list of job objects")
        return [_build_job_namespace(defaults, item) for item in raw]

    if suffix == ".txt":
        lines = batch_path.read_text(encoding="utf-8-sig").splitlines()
        jobs: list[argparse.Namespace] = []
        for line in lines:
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            jobs.append(_build_job_namespace(defaults, {"topic": stripped}))
        if not jobs:
            raise ValueError("TXT batch file contains no topics")
        return jobs

    raise ValueError(f"Unsupported batch file format: {batch_path.suffix} (use .json or .txt)")


def _run_single_job(args: argparse.Namespace) -> dict[str, Any]:
    _preflight_checks(args)

    slug = _slugify(args.topic)
    out_dir = Path("output")
    out_dir.mkdir(parents=True, exist_ok=True)
    merged_path = out_dir / f"{slug}_{args.mode}.mp4"
    meta_path = merged_path.with_suffix(".json")

    if args.skip_existing and not args.force and merged_path.exists() and merged_path.stat().st_size > 0:
        resolved = merged_path.resolve()
        print(f"Skipped (exists): {resolved}")
        return {
            "status": "skipped",
            "output_path": str(resolved),
            "metadata_path": str(meta_path.resolve()) if meta_path.exists() else None,
        }

    speed = clamp_speed(args.speed)
    selected_voice = _pick_voice_interactive(args.lang) if args.pick_voice else args.voice

    plan = _generate_plan_with_retry(topic=args.topic, mode=args.mode, lang=args.lang)

    work_dir = out_dir / "work" / slug
    work_dir.mkdir(parents=True, exist_ok=True)

    orientation = "portrait" if args.mode == "short" else "landscape"
    scene_files: list[Path] = []

    for i, scene in enumerate(plan["scenes"]):
        narration = scene.get("narration", "")
        query = scene.get("search_query", args.topic)
        caption = scene.get("caption", narration)
        scene_lang = scene.get("lang", args.lang)

        randomize = args.voice_mode == "random"
        scene_index = i if args.voice_mode == "rotate" else 0
        voice_choice = selected_voice if args.voice_mode == "fixed" else "auto"

        opt = get_voice_option(
            choice=voice_choice,
            lang=scene_lang,
            scene_index=scene_index,
            randomize=randomize,
        )

        audio_path = work_dir / f"scene_{i:02d}.mp3"
        clip_path = work_dir / f"scene_{i:02d}.mp4"
        rendered_path = work_dir / f"scene_{i:02d}_rendered.mp4"

        synthesize_voice(
            text=narration,
            voice=opt["voice"],
            out_path=audio_path,
            lang=scene_lang,
            scene_index=scene_index,
            randomize=randomize,
            rate=opt.get("rate", "+0%"),
            pitch=opt.get("pitch", "+0Hz"),
            speed=speed,
            speed_scope=args.speed_scope,
            gain_db=args.voice_db,
            normalize=not args.no_normalize,
        )
        fetch_pexels_clip(query=query, out_path=clip_path, orientation=orientation)
        render_scene(
            clip_path=clip_path,
            audio_path=audio_path,
            out_path=rendered_path,
            mode=args.mode,
            caption=caption,
            lang=scene_lang,
        )
        scene_files.append(rendered_path)

    concat_scenes(scene_files, merged_path)

    current_final = merged_path
    if args.speed_scope == "video" and not math.isclose(speed, 1.0, rel_tol=1e-3):
        retimed_path = out_dir / f"{slug}_{args.mode}_tmp_speed.mp4"
        retime_video_and_audio(current_final, retimed_path, speed=speed)
        retimed_path.replace(merged_path)
        current_final = merged_path

    if args.bgm:
        bgm_path = Path(args.bgm)
        if not bgm_path.exists() or not bgm_path.is_file():
            print(f"[warn] BGM file not found: {bgm_path}. Keeping voice-only render.")
        else:
            mixed_path = out_dir / f"{slug}_{args.mode}_tmp_bgm.mp4"
            try:
                apply_bgm_mix(
                    video_path=current_final,
                    out_path=mixed_path,
                    bgm_path=bgm_path,
                    bgm_db=args.bgm_db,
                    duck=not args.no_duck,
                )
                if mixed_path.exists() and mixed_path.stat().st_size > 0:
                    mixed_path.replace(merged_path)
                else:
                    print("[warn] BGM mix produced an empty file. Keeping voice-only render.")
            except Exception as exc:
                print(f"[warn] BGM mix failed ({exc}). Keeping voice-only render.")
            finally:
                if mixed_path.exists():
                    mixed_path.unlink(missing_ok=True)

    written_meta: Path | None = None
    if not args.no_metadata:
        written_meta = _write_sidecar_metadata(args, slug, merged_path, plan)
        print(f"Metadata: {written_meta.resolve()}")

    resolved = merged_path.resolve()
    print(f"Done: {resolved}")
    return {
        "status": "ok",
        "output_path": str(resolved),
        "metadata_path": str(written_meta.resolve()) if written_meta else None,
    }


def _run_batch(batch_path: Path, defaults: argparse.Namespace) -> int:
    jobs = _load_batch_jobs(batch_path, defaults)
    out_dir = Path("output")
    out_dir.mkdir(parents=True, exist_ok=True)

    results: list[dict[str, Any]] = []
    succeeded = 0
    skipped = 0
    failures = 0

    for idx, job_args in enumerate(jobs, start=1):
        print(f"\n=== Batch [{idx}/{len(jobs)}]: {job_args.topic} ({job_args.mode}, {job_args.lang}) ===")
        try:
            job_result = _run_single_job(job_args)
            status = job_result["status"]
            if status == "skipped":
                skipped += 1
            else:
                succeeded += 1
            results.append(
                {
                    "index": idx,
                    "topic": job_args.topic,
                    "mode": job_args.mode,
                    "lang": job_args.lang,
                    "voice": job_args.voice,
                    "status": status,
                    "output_path": job_result["output_path"],
                    "metadata_path": job_result["metadata_path"],
                    "error": None,
                }
            )
        except Exception as exc:
            failures += 1
            print(f"[error] Batch job failed ({job_args.topic}): {exc}", file=sys.stderr)
            results.append(
                {
                    "index": idx,
                    "topic": job_args.topic,
                    "mode": job_args.mode,
                    "lang": job_args.lang,
                    "voice": job_args.voice,
                    "status": "error",
                    "output_path": None,
                    "metadata_path": None,
                    "error": str(exc),
                }
            )
            if defaults.stop_on_error:
                break

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    report_path = out_dir / f"batch_report_{stamp}.json"
    report = {
        "batch_file": str(batch_path.resolve()),
        "total": len(jobs),
        "succeeded": succeeded,
        "skipped": skipped,
        "failed": failures,
        "results": results,
    }
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nBatch report written: {report_path.resolve()}")
    return 1 if failures else 0


def main() -> int:
    load_dotenv()

    parser = argparse.ArgumentParser(description="Multi-language Reels/Shorts & video generator")
    parser.add_argument("topic", nargs="?", default=None, help="Video topic")
    parser.add_argument("--mode", choices=["short", "long"], default="short")
    parser.add_argument("--lang", default="en", help="Language code: en, te, hi, ta, kn")
    parser.add_argument("--voice", default="auto", help="Voice key (e.g. te3) or Edge voice name")
    parser.add_argument("--voice-mode", choices=["fixed", "rotate", "random"], default="fixed")
    parser.add_argument("--list-voices", action="store_true", help="Print available voices and exit")
    parser.add_argument("--pick-voice", action="store_true", help="Interactively pick a voice")

    # Full audio / speed / mix controls
    parser.add_argument("--speed", type=float, default=1.0, help="Speed multiplier (0.5 to 3.0)")
    parser.add_argument("--speed-scope", choices=["video", "voice"], default="video")
    parser.add_argument("--voice-db", type=float, default=0.0, help="Narration gain in dB")
    parser.add_argument("--no-normalize", action="store_true", help="Disable loudnorm")
    parser.add_argument("--bgm", default="", help="Optional background music file path")
    parser.add_argument("--bgm-db", type=float, default=-20.0, help="Background music volume in dB")
    parser.add_argument("--no-duck", action="store_true", help="Disable sidechain ducking under voice")

    # Batch & resume controls
    parser.add_argument("--batch", default=None, help="Path to .json or .txt batch file")
    parser.add_argument(
        "--stop-on-error",
        action="store_true",
        help="Stop batch execution after the first failed job",
    )
    parser.add_argument(
        "--skip-existing",
        action="store_true",
        help="Skip rendering when output MP4 already exists and is non-empty",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Re-render even if --skip-existing is set",
    )
    parser.add_argument(
        "--no-metadata",
        action="store_true",
        help="Skip writing sidecar <slug>_<mode>.json metadata",
    )

    args = parser.parse_args()

    if args.list_voices:
        _list_voices(args.lang)
        return 0

    if args.batch:
        batch_path = Path(args.batch)
        if not batch_path.exists() or not batch_path.is_file():
            print(f"[error] Batch file not found: {batch_path}", file=sys.stderr)
            return 2
        return _run_batch(batch_path, args)

    if not args.topic:
        args.topic = "Test topic"

    try:
        _run_single_job(args)
    except Exception as exc:
        print(f"[error] {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())