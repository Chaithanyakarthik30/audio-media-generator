import asyncio
import json
import math
import os
import random
import shutil
import subprocess
import textwrap
import threading
import time
from pathlib import Path
import edge_tts
import requests

from modules.ass_captions import build_ass_captions
from modules.audio_fx import (
    apply_audio_speed_and_polish,
    build_atempo_chain,
    clamp_speed,
    mix_voice_with_bgm,
    speed_to_edge_rate,
)

VOICE_OPTIONS: dict[str, list[dict[str, str]]] = {
    "en": [
        {"key": "en1", "voice": "en-US-MichelleNeural", "label": "Michelle (US Female)", "rate": "+0%", "pitch": "+0Hz", "style": "neutral"},
        {"key": "en2", "voice": "en-US-RogerNeural", "label": "Roger (US Male)", "rate": "+0%", "pitch": "+0Hz", "style": "neutral"},
        {"key": "en3", "voice": "en-US-SteffanNeural", "label": "Steffan (US Male, Calm)", "rate": "+0%", "pitch": "+0Hz", "style": "calm"},
        {"key": "en4", "voice": "en-US-MichelleNeural", "label": "Michelle Crisp (US Female)", "rate": "+8%", "pitch": "+2Hz", "style": "crisp"},
    ],
    "te": [
        {"key": "te1",  "voice": "te-IN-MohanNeural",  "label": "Mohan Default (Telugu Male)",        "rate": "+0%",  "pitch": "+0Hz",  "style": "neutral"},
        {"key": "te2",  "voice": "te-IN-ShrutiNeural", "label": "Shruti Default (Telugu Female)",     "rate": "+0%",  "pitch": "+0Hz",  "style": "neutral"},
        {"key": "te3",  "voice": "te-IN-MohanNeural",  "label": "Mohan Reels Hook (Fast/Punchy)",     "rate": "+16%", "pitch": "+3Hz",  "style": "reels"},
        {"key": "te4",  "voice": "te-IN-ShrutiNeural", "label": "Shruti Reels Hook (Bright/Fast)",    "rate": "+15%", "pitch": "+5Hz",  "style": "reels"},
        {"key": "te5",  "voice": "te-IN-MohanNeural",  "label": "Mohan Deep Cinema (Slow/Heavy)",     "rate": "-10%", "pitch": "-7Hz",  "style": "cinema"},
        {"key": "te6",  "voice": "te-IN-ShrutiNeural", "label": "Shruti Warm Story (Soft/Calm)",      "rate": "-8%",  "pitch": "-3Hz",  "style": "story"},
        {"key": "te7",  "voice": "te-IN-MohanNeural",  "label": "Mohan Documentary (Steady)",         "rate": "-5%",  "pitch": "-4Hz",  "style": "doc"},
        {"key": "te8",  "voice": "te-IN-ShrutiNeural", "label": "Shruti News/Crisp (Clear)",          "rate": "+9%",  "pitch": "+2Hz",  "style": "crisp"},
        {"key": "te9",  "voice": "te-IN-MohanNeural",  "label": "Mohan High Energy (Hype)",           "rate": "+22%", "pitch": "+6Hz",  "style": "hype"},
        {"key": "te10", "voice": "te-IN-ShrutiNeural", "label": "Shruti Whisper/ASMR (Low/Intimate)", "rate": "-14%", "pitch": "-6Hz",  "style": "asmr"},
        {"key": "te11", "voice": "te-IN-MohanNeural",  "label": "Mohan Authority (Firm/Low)",         "rate": "-7%",  "pitch": "-9Hz",  "style": "firm"},
        {"key": "te12", "voice": "te-IN-ShrutiNeural", "label": "Shruti Playful (Upbeat)",            "rate": "+12%", "pitch": "+7Hz",  "style": "upbeat"},
        {"key": "te13", "voice": "te-IN-MohanNeural",  "label": "Mohan Micro-Pause (Slightly Slow)",  "rate": "-12%", "pitch": "-2Hz",  "style": "story"},
        {"key": "te14", "voice": "te-IN-ShrutiNeural", "label": "Shruti Editorial (Measured)",        "rate": "-4%",  "pitch": "+1Hz",  "style": "doc"},
        {"key": "te15", "voice": "te-IN-MohanNeural",  "label": "Mohan Turbo Short (15s/30s)",        "rate": "+26%", "pitch": "+4Hz",  "style": "turbo"},
        {"key": "te16", "voice": "te-IN-ShrutiNeural", "label": "Shruti Velvet (Gentle)",             "rate": "-11%", "pitch": "-5Hz",  "style": "asmr"},
    ],
    "hi": [
        {"key": "hi1", "voice": "hi-IN-MadhurNeural", "label": "Madhur (Hindi Male)", "rate": "+0%", "pitch": "+0Hz", "style": "neutral"},
        {"key": "hi2", "voice": "hi-IN-SwaraNeural", "label": "Swara (Hindi Female)", "rate": "+0%", "pitch": "+0Hz", "style": "neutral"},
        {"key": "hi3", "voice": "hi-IN-MadhurNeural", "label": "Madhur Narrator (Hindi Male)", "rate": "-3%", "pitch": "-2Hz", "style": "doc"},
        {"key": "hi4", "voice": "hi-IN-SwaraNeural", "label": "Swara Energetic (Hindi Female)", "rate": "+6%", "pitch": "+2Hz", "style": "upbeat"},
    ],
    "ta": [
        {"key": "ta1", "voice": "ta-IN-ValluvarNeural", "label": "Valluvar (Tamil Male)", "rate": "+0%", "pitch": "+0Hz", "style": "neutral"},
        {"key": "ta2", "voice": "ta-IN-PallaviNeural", "label": "Pallavi (Tamil Female)", "rate": "+0%", "pitch": "+0Hz", "style": "neutral"},
        {"key": "ta3", "voice": "ta-IN-ValluvarNeural", "label": "Valluvar Deep (Tamil Male)", "rate": "-4%", "pitch": "-3Hz", "style": "cinema"},
        {"key": "ta4", "voice": "ta-IN-PallaviNeural", "label": "Pallavi Crisp (Tamil Female)", "rate": "+5%", "pitch": "+2Hz", "style": "crisp"},
    ],
    "kn": [
        {"key": "kn1", "voice": "kn-IN-GaganNeural", "label": "Gagan (Kannada Male)", "rate": "+0%", "pitch": "+0Hz", "style": "neutral"},
        {"key": "kn2", "voice": "kn-IN-SapnaNeural", "label": "Sapna (Kannada Female)", "rate": "+0%", "pitch": "+0Hz", "style": "neutral"},
        {"key": "kn3", "voice": "kn-IN-GaganNeural", "label": "Gagan Calm (Kannada Male)", "rate": "-4%", "pitch": "-2Hz", "style": "calm"},
        {"key": "kn4", "voice": "kn-IN-SapnaNeural", "label": "Sapna Bright (Kannada Female)", "rate": "+5%", "pitch": "+3Hz", "style": "upbeat"},
    ],
}

VOICE_POOLS: dict[str, list[str]] = {
    lang: [opt["voice"] for opt in opts] for lang, opts in VOICE_OPTIONS.items()
}

DEFAULT_LANG = "en"


def get_ffmpeg_exe() -> str:
    ffmpeg_bin = os.getenv("FFMPEG_BIN", "").strip()
    if ffmpeg_bin:
        candidate = Path(ffmpeg_bin) / "ffmpeg.exe"
        if candidate.exists():
            return str(candidate)
    found = shutil.which("ffmpeg")
    if found:
        return found
    raise RuntimeError("FFmpeg not found. Set FFMPEG_BIN in .env or add ffmpeg to PATH.")


def get_ffprobe_exe() -> str | None:
    ffmpeg_exe = Path(get_ffmpeg_exe())
    candidate = ffmpeg_exe.with_name("ffprobe.exe")
    if candidate.exists():
        return str(candidate)
    return shutil.which("ffprobe")


def _probe_audio_duration(audio_path: Path, default: float = 8.0) -> float:
    ffprobe = get_ffprobe_exe()
    if not ffprobe or not audio_path.exists():
        return default
    try:
        proc = subprocess.run(
            [
                ffprobe,
                "-v", "error",
                "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1",
                str(audio_path),
            ],
            capture_output=True,
            text=True,
            timeout=15,
        )
        val = float((proc.stdout or "").strip())
        if val > 0.5:
            return val
    except Exception:  # noqa: BLE001
        pass
    return default


def _load_voice_pools() -> dict[str, list[str]]:
    pools = {k: list(v) for k, v in VOICE_POOLS.items()}
    raw_override = os.getenv("VOICE_POOL_JSON", "").strip()
    if not raw_override:
        return pools
    try:
        parsed = json.loads(raw_override)
        if isinstance(parsed, dict):
            for lang, voices in parsed.items():
                if isinstance(voices, list) and voices:
                    cleaned = [str(v).strip() for v in voices if str(v).strip()]
                    if cleaned:
                        pools[str(lang).lower()] = cleaned
    except json.JSONDecodeError:
        pass
    return pools


def detect_language(text: str, hint: str | None = None) -> str:
    if hint:
        h = hint.strip().lower()
        for prefix in ("te", "hi", "en", "ta", "kn"):
            if h.startswith(prefix):
                return prefix

    if any("\u0c00" <= ch <= "\u0c7f" for ch in text):
        return "te"
    if any("\u0900" <= ch <= "\u097f" for ch in text):
        return "hi"
    if any("\u0b80" <= ch <= "\u0bff" for ch in text):
        return "ta"
    if any("\u0c80" <= ch <= "\u0cff" for ch in text):
        return "kn"
    return DEFAULT_LANG


def get_voice_option(
    choice: str | None,
    lang: str = "en",
    scene_index: int = 0,
    randomize: bool = False,
) -> dict[str, str]:
    lang_key = detect_language("", hint=lang)
    options = VOICE_OPTIONS.get(lang_key, VOICE_OPTIONS[DEFAULT_LANG])

    if choice:
        cleaned = choice.strip()
        lower = cleaned.lower()
        if lower not in {"auto", "pool", "rotate"}:
            for opt in options:
                if opt["key"].lower() == lower or opt["voice"].lower() == lower:
                    return dict(opt)
            if lower.isdigit():
                idx = (int(lower) - 1) % len(options)
                return dict(options[idx])
            return {
                "key": "custom",
                "voice": cleaned,
                "label": cleaned,
                "rate": "+0%",
                "pitch": "+0Hz",
                "style": "custom",
            }

    if randomize:
        return dict(random.choice(options))
    return dict(options[scene_index % len(options)])


def resolve_voice(
    text: str = "",
    voice: str | None = None,
    lang: str | None = None,
    scene_index: int | None = None,
    randomize: bool = False,
) -> str:
    explicit = (voice or "").strip()
    if explicit and explicit.lower() not in {"auto", "pool", "rotate"}:
        resolved_lang = detect_language(text, hint=lang or os.getenv("TTS_LANG", "").strip() or None)
        opt = get_voice_option(explicit, lang=resolved_lang, scene_index=scene_index or 0)
        return opt["voice"]

    env_lang = os.getenv("TTS_LANG", "").strip() or None
    resolved_lang = detect_language(text, hint=lang or env_lang)
    pools = _load_voice_pools()
    candidates = pools.get(resolved_lang) or pools[DEFAULT_LANG]

    if randomize:
        return random.choice(candidates)
    if scene_index is not None:
        return candidates[scene_index % len(candidates)]
    return candidates[0]


def _run_coro_sync(coro):
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)

    result: dict[str, object] = {}
    error: dict[str, BaseException] = {}

    def _worker() -> None:
        try:
            result["value"] = asyncio.run(coro)
        except BaseException as exc:  # noqa: BLE001
            error["exc"] = exc

    thread = threading.Thread(target=_worker, daemon=True)
    thread.start()
    thread.join()
    if "exc" in error:
        raise error["exc"]
    return result.get("value")


async def _tts_save(
    text: str,
    voice: str,
    out_path: Path,
    rate: str = "+0%",
    pitch: str = "+0Hz",
) -> None:
    communicate = edge_tts.Communicate(text, voice, rate=rate, pitch=pitch)
    await communicate.save(str(out_path))


def _tts_save_with_retry(
    text: str,
    voice: str,
    out_path: Path,
    rate: str = "+0%",
    pitch: str = "+0Hz",
    retries: int = 4,
    base_delay: float = 1.5,
    max_delay: float = 12.0,
) -> Path:
    if not text or not text.strip():
        raise ValueError("Cannot synthesize empty TTS text.")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = out_path.with_name(f"{out_path.stem}.part{out_path.suffix}")
    last_err: BaseException | None = None

    for attempt in range(1, retries + 1):
        try:
            tmp_path.unlink(missing_ok=True)
            _run_coro_sync(_tts_save(text, voice, tmp_path, rate=rate, pitch=pitch))

            if not tmp_path.exists() or tmp_path.stat().st_size == 0:
                raise RuntimeError(f"Edge TTS returned an empty audio file for voice '{voice}'.")

            os.replace(tmp_path, out_path)
            return out_path
        except Exception as exc:  # noqa: BLE001
            last_err = exc
            tmp_path.unlink(missing_ok=True)
            if attempt >= retries:
                break
            delay = min(max_delay, base_delay * (2 ** (attempt - 1))) + random.uniform(0.0, 0.5)
            print(
                f"[TTS retry {attempt}/{retries}] {voice} ({rate}, {pitch}) "
                f"failed: {type(exc).__name__}: {exc} -> sleeping {delay:.1f}s"
            )
            time.sleep(delay)

    assert last_err is not None
    raise last_err


def synthesize_voice(
    text: str,
    voice: str | None,
    out_path: Path,
    lang: str | None = None,
    scene_index: int | None = None,
    randomize: bool = False,
    rate: str = "+0%",
    pitch: str = "+0Hz",
    speed: float = 1.0,
    speed_scope: str = "video",
    gain_db: float = 0.0,
    normalize: bool = True,
) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    active_voice = resolve_voice(
        text=text,
        voice=voice,
        lang=lang,
        scene_index=scene_index,
        randomize=randomize,
    )

    tts_rate = rate
    post_speed = 1.0
    clamped_speed = clamp_speed(speed)
    if speed_scope == "voice" and not math.isclose(clamped_speed, 1.0, rel_tol=1e-3):
        if clamped_speed <= 1.5:
            tts_rate = speed_to_edge_rate(clamped_speed)
        else:
            tts_rate = "+50%"
            post_speed = clamped_speed / 1.5

    raw_path = out_path.with_suffix(".raw.mp3")
    try:
        _tts_save_with_retry(text, active_voice, raw_path, rate=tts_rate, pitch=pitch)
    except Exception:
        if tts_rate != "+0%" or pitch != "+0Hz":
            print(f"[TTS fallback] Retrying {active_voice} with neutral prosody (+0%, +0Hz).")
            _tts_save_with_retry(text, active_voice, raw_path, rate="+0%", pitch="+0Hz")
        else:
            raise

    needs_polish = (
        not math.isclose(post_speed, 1.0, rel_tol=1e-3)
        or abs(gain_db) > 0.01
        or normalize
    )
    if needs_polish:
        apply_audio_speed_and_polish(
            ffmpeg_exe=get_ffmpeg_exe(),
            in_audio=raw_path,
            out_audio=out_path,
            speed=post_speed,
            gain_db=gain_db,
            normalize=normalize,
        )
        raw_path.unlink(missing_ok=True)
    else:
        os.replace(raw_path, out_path)

    return out_path


def _escape_filter_path(path_str: str) -> str:
    normalized = path_str.replace("\\", "/")
    if len(normalized) >= 2 and normalized[1] == ":":
        normalized = normalized[0] + "\\:" + normalized[2:]
    return normalized.replace("'", "\\'")


def _build_ass_filter(ass_path: Path, width: int, height: int) -> str:
    escaped_ass = _escape_filter_path(str(ass_path.resolve()))
    fonts_dir = Path("C:/Windows/Fonts")
    if fonts_dir.exists():
        escaped_fonts = _escape_filter_path(str(fonts_dir.resolve()))
        return f"ass='{escaped_ass}':fontsdir='{escaped_fonts}'"
    return f"ass='{escaped_ass}'"


def _get_fontfile(text: str, lang: str | None = None) -> str | None:
    resolved_lang = detect_language(text, hint=lang)
    if resolved_lang in {"te", "hi", "kn"}:
        candidates = [
            "C:/Windows/Fonts/NirmalaUI.ttf",
            "C:/Windows/Fonts/nirmalaui.ttf",
            "C:/Windows/Fonts/Nirmala.ttc",
            "C:/Windows/Fonts/nirmala.ttc",
        ]
    elif resolved_lang == "ta":
        candidates = [
            "C:/Windows/Fonts/Latha.ttf",
            "C:/Windows/Fonts/Nirmala.ttc",
            "C:/Windows/Fonts/nirmala.ttc",
        ]
    else:
        candidates = [
            "C:/Windows/Fonts/arialbd.ttf",
            "C:/Windows/Fonts/arial.ttf",
        ]

    for path in candidates:
        if Path(path).exists():
            return path
    return None


def _find_local_asset(query: str) -> Path | None:
    search_dirs = [Path("assets/broll"), Path("assets")]
    words = {w.lower().strip(".,!?\"'") for w in query.split() if len(w.strip(".,!?\"'")) > 2}
    extensions = ("*.mp4", "*.mov", "*.webm", "*.mkv")

    for directory in search_dirs:
        if not directory.exists():
            continue
        clips: list[Path] = []
        for ext in extensions:
            clips.extend(directory.rglob(ext))
        valid_clips = [c for c in clips if c.is_file() and c.stat().st_size > 0]
        if not valid_clips:
            continue

        if words:
            scored = []
            for clip in valid_clips:
                stem = clip.stem.lower()
                score = sum(1 for w in words if w in stem)
                if score > 0:
                    scored.append((score, clip))
            if scored:
                scored.sort(key=lambda item: (-item[0], item[1].name))
                return scored[0][1]

        return random.choice(valid_clips)
    return None


def _generate_fallback_clip(out_path: Path, width: int, height: int, duration: int = 6) -> Path:
    ffmpeg_exe = get_ffmpeg_exe()
    vf = (
        f"scale={width}:{height}:flags=lanczos,"
        f"hue=h=t*15:s=0.25,"
        f"vignette=PI/5,"
        f"format=yuv420p"
    )
    cmd = [
        ffmpeg_exe,
        "-y",
        "-f", "lavfi",
        "-i", f"color=c=#1b263b:s={width}x{height}:d={duration}:r=30",
        "-vf", vf,
        "-c:v", "libx264",
        "-preset", "fast",
        "-crf", "23",
        "-pix_fmt", "yuv420p",
        str(out_path),
    ]
    subprocess.run(cmd, check=True)
    return out_path


def _pick_pexels_video_file(video_files: list[dict], orientation: str) -> dict | None:
    mp4_files = [
        f for f in video_files
        if f.get("link") and "mp4" in (f.get("file_type") or "mp4").lower()
    ]
    candidates = mp4_files or [f for f in video_files if f.get("link")]
    if not candidates:
        return None

    if orientation == "portrait":
        oriented = [f for f in candidates if (f.get("height") or 0) > (f.get("width") or 0)]
    else:
        oriented = [f for f in candidates if (f.get("width") or 0) >= (f.get("height") or 0)]

    pool = oriented or candidates
    hd = [f for f in pool if (f.get("width") or 0) >= 720 or (f.get("height") or 0) >= 1280]
    ranked = hd or pool
    return max(ranked, key=lambda f: (f.get("width") or 0) * (f.get("height") or 0))


def _build_pexels_queries(query: str, orientation: str) -> list[str]:
    cleaned = " ".join(query.split()).strip()
    queries: list[str] = []
    if cleaned:
        queries.append(cleaned)
        words = [w for w in cleaned.split() if len(w) > 1]
        if len(words) > 2:
            short_query = " ".join(words[:2])
            if short_query not in queries:
                queries.append(short_query)

    fallback_query = "vertical lifestyle" if orientation == "portrait" else "cinematic background"
    if fallback_query not in queries:
        queries.append(fallback_query)
    return queries


def fetch_pexels_clip(
    query: str,
    out_path: Path,
    orientation: str = "portrait",
    width: int | None = None,
    height: int | None = None,
) -> Path:
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    default_w, default_h = (1080, 1920) if orientation == "portrait" else (1920, 1080)
    target_w = width or default_w
    target_h = height or default_h

    api_key = os.getenv("PEXELS_API_KEY", "").strip()
    if api_key and not api_key.startswith("your_"):
        headers = {"Authorization": api_key}
        for q in _build_pexels_queries(query, orientation):
            try:
                resp = requests.get(
                    "https://api.pexels.com/videos/search",
                    headers=headers,
                    params={"query": q, "orientation": orientation, "per_page": 5},
                    timeout=30,
                )
                if resp.status_code == 401:
                    break
                resp.raise_for_status()

                videos = resp.json().get("videos", [])
                for video in videos:
                    chosen = _pick_pexels_video_file(video.get("video_files", []), orientation)
                    if not chosen:
                        continue
                    dl = requests.get(chosen["link"], timeout=60)
                    dl.raise_for_status()
                    if dl.content:
                        tmp_path = out_path.with_name(f"{out_path.stem}.part{out_path.suffix}")
                        tmp_path.write_bytes(dl.content)
                        os.replace(tmp_path, out_path)
                        return out_path
            except requests.RequestException:
                continue

    local_clip = _find_local_asset(query)
    if local_clip is not None:
        shutil.copy2(local_clip, out_path)
        return out_path

    return _generate_fallback_clip(out_path, width=target_w, height=target_h)


def _write_caption_files(lines: list[str], out_path: Path) -> list[Path]:
    caption_files: list[Path] = []
    stem = out_path.stem
    for i, line in enumerate(lines):
        txt_path = out_path.parent / f"{stem}_cap_{i}.txt"
        txt_path.write_text(line, encoding="utf-8")
        caption_files.append(txt_path)
    return caption_files


def _build_render_cmd(
    ffmpeg_exe: str,
    clip_path: Path,
    audio_path: Path,
    out_path: Path,
    width: int,
    height: int,
    mode: str,
    clean_caption: str,
    caption_mode: str = "ass",
    ass_file: Path | None = None,
    lang: str | None = None,
) -> tuple[list[str], list[Path]]:
    filters = [
        f"scale={width}:{height}:force_original_aspect_ratio=increase",
        f"crop={width}:{height}",
        "fps=30",
    ]
    caption_files: list[Path] = []

    if clean_caption and caption_mode == "ass" and ass_file and ass_file.exists():
        filters.append(_build_ass_filter(ass_file, width=width, height=height))
    elif clean_caption and caption_mode == "drawtext":
        fontfile = _get_fontfile(clean_caption, lang=lang)
        if fontfile:
            escaped_font = _escape_filter_path(fontfile)
            max_chars = 26 if mode == "short" else 42
            lines = textwrap.wrap(clean_caption, width=max_chars)[:2]
            fontsize = 52 if mode == "short" else 42
            line_gap = int(fontsize * 1.25)
            pad_y = 22
            block_h = line_gap * len(lines) + pad_y * 2

            base_y = int(height * (0.74 if mode == "short" else 0.78))
            box_y = max(20, base_y - pad_y)
            box_x = 60
            box_w = width - 120

            filters.append(
                f"drawbox=x={box_x}:y={box_y}:w={box_w}:h={block_h}:color=black@0.6:t=fill"
            )

            caption_files = _write_caption_files(lines, out_path)
            for i, txt_path in enumerate(caption_files):
                escaped_txt = _escape_filter_path(str(txt_path.resolve()))
                text_y = base_y + i * line_gap
                filters.append(
                    f"drawtext=fontfile='{escaped_font}':"
                    f"textfile='{escaped_txt}':fontcolor=white:fontsize={fontsize}:"
                    f"x=(w-text_w)/2:y={text_y}"
                )

    filters.append("format=yuv420p")
    vf = ",".join(filters)

    cmd = [
        ffmpeg_exe,
        "-y",
        "-stream_loop", "-1",
        "-i", str(clip_path),
        "-i", str(audio_path),
        "-vf", vf,
        "-c:v", "libx264",
        "-preset", "fast",
        "-crf", "23",
        "-c:a", "aac",
        "-b:a", "192k",
        "-shortest",
        str(out_path),
    ]
    return cmd, caption_files


def render_scene(
    clip_path: Path,
    audio_path: Path,
    out_path: Path,
    mode: str = "short",
    caption: str = "",
    lang: str | None = None,
) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg_exe = get_ffmpeg_exe()
    width, height = (1080, 1920) if mode == "short" else (1920, 1080)
    clean_caption = " ".join(caption.split()).strip()
    resolved_lang = detect_language(clean_caption, hint=lang)

    ass_file: Path | None = None
    if clean_caption:
        duration = _probe_audio_duration(audio_path, default=8.0)
        ass_file = out_path.parent / f"{out_path.stem}_{resolved_lang}.ass"
        build_ass_captions(
            script_text=clean_caption,
            duration_seconds=duration,
            output_ass=ass_file,
            lang=resolved_lang,
            max_words=4 if mode == "short" else 6,
        )

    caption_files: list[Path] = []
    try:
        cmd, caption_files = _build_render_cmd(
            ffmpeg_exe=ffmpeg_exe,
            clip_path=clip_path,
            audio_path=audio_path,
            out_path=out_path,
            width=width,
            height=height,
            mode=mode,
            clean_caption=clean_caption,
            caption_mode="ass" if ass_file else "none",
            ass_file=ass_file,
            lang=resolved_lang,
        )
        subprocess.run(cmd, check=True)
    except subprocess.CalledProcessError:
        if not clean_caption:
            raise
        for txt_path in caption_files:
            txt_path.unlink(missing_ok=True)
        fallback_cmd, caption_files = _build_render_cmd(
            ffmpeg_exe=ffmpeg_exe,
            clip_path=clip_path,
            audio_path=audio_path,
            out_path=out_path,
            width=width,
            height=height,
            mode=mode,
            clean_caption=clean_caption,
            caption_mode="drawtext",
            ass_file=None,
            lang=resolved_lang,
        )
        try:
            subprocess.run(fallback_cmd, check=True)
        except subprocess.CalledProcessError:
            for txt_path in caption_files:
                txt_path.unlink(missing_ok=True)
            plain_cmd, _ = _build_render_cmd(
                ffmpeg_exe=ffmpeg_exe,
                clip_path=clip_path,
                audio_path=audio_path,
                out_path=out_path,
                width=width,
                height=height,
                mode=mode,
                clean_caption=clean_caption,
                caption_mode="none",
                ass_file=None,
                lang=resolved_lang,
            )
            subprocess.run(plain_cmd, check=True)
    finally:
        for txt_path in caption_files:
            txt_path.unlink(missing_ok=True)
        if ass_file is not None:
            ass_file.unlink(missing_ok=True)

    return out_path


def concat_scenes(scene_files: list[Path], out_path: Path) -> Path:
    if not scene_files:
        raise RuntimeError("No rendered scene files to concatenate.")

    missing = [str(p) for p in scene_files if not Path(p).exists()]
    if missing:
        raise FileNotFoundError(f"Missing scene file(s): {', '.join(missing)}")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg_exe = get_ffmpeg_exe()

    inputs: list[str] = []
    filter_parts: list[str] = []
    streams: list[str] = []

    for i, path in enumerate(scene_files):
        resolved = str(Path(path).resolve())
        inputs.extend(["-i", resolved])
        filter_parts.append(
            f"[{i}:v]setpts=PTS-STARTPTS,fps=30,format=yuv420p[v{i}];"
            f"[{i}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
            f"aresample=async=1:first_pts=0,asetpts=PTS-STARTPTS[a{i}]"
        )
        streams.append(f"[v{i}][a{i}]")

    filter_complex = (
        ";".join(filter_parts)
        + f";{''.join(streams)}concat=n={len(scene_files)}:v=1:a=1[vout][aout]"
    )

    cmd = [
        ffmpeg_exe,
        "-y",
        *inputs,
        "-filter_complex", filter_complex,
        "-map", "[vout]",
        "-map", "[aout]",
        "-c:v", "libx264",
        "-preset", "fast",
        "-crf", "23",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-b:a", "192k",
        "-movflags", "+faststart",
        str(out_path),
    ]
    subprocess.run(cmd, check=True)
    return out_path


def retime_video_and_audio(in_video: Path, out_video: Path, speed: float) -> Path:
    s = clamp_speed(speed)
    if math.isclose(s, 1.0, rel_tol=1e-3):
        shutil.copy2(in_video, out_video)
        return out_video

    out_video.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg_exe = get_ffmpeg_exe()
    atempo = build_atempo_chain(s)

    cmd = [
        ffmpeg_exe,
        "-y",
        "-i", str(in_video),
        "-vf", f"setpts=PTS/{s},fps=30,format=yuv420p",
        "-af", atempo,
        "-c:v", "libx264",
        "-preset", "fast",
        "-crf", "23",
        "-c:a", "aac",
        "-b:a", "192k",
        "-movflags", "+faststart",
        str(out_video),
    ]
    subprocess.run(cmd, check=True)
    return out_video


def apply_bgm_mix(
    video_path: Path,
    out_path: Path,
    bgm_path: Path,
    bgm_db: float = -20.0,
    duck: bool = True,
) -> Path:
    return mix_voice_with_bgm(
        ffmpeg_exe=get_ffmpeg_exe(),
        voice_video=video_path,
        bgm_path=bgm_path,
        out_video=out_path,
        bgm_volume_db=bgm_db,
        duck_under_voice=duck,
    )