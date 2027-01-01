import argparse
import inspect
import math
import re
from pathlib import Path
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


def main() -> None:
    load_dotenv()

    parser = argparse.ArgumentParser(description="Multi-language Reels/Shorts & video generator")
    parser.add_argument("topic", nargs="?", default="Test topic", help="Video topic")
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

    args = parser.parse_args()

    if args.list_voices:
        _list_voices(args.lang)
        return

    speed = clamp_speed(args.speed)
    selected_voice = _pick_voice_interactive(args.lang) if args.pick_voice else args.voice

    sig = inspect.signature(generate_video_plan)
    if "lang" in sig.parameters:
        plan = generate_video_plan(args.topic, mode=args.mode, lang=args.lang)
    else:
        plan = generate_video_plan(args.topic, mode=args.mode)

    slug = _slugify(args.topic)
    work_dir = Path("output") / "work" / slug
    work_dir.mkdir(parents=True, exist_ok=True)
    out_dir = Path("output")
    out_dir.mkdir(parents=True, exist_ok=True)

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

    merged_path = out_dir / f"{slug}_{args.mode}.mp4"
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

    print(f"Done: {merged_path.resolve()}")


if __name__ == "__main__":
    main()