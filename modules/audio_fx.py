import math
import subprocess
from pathlib import Path


def clamp_speed(speed: float | None) -> float:
    if speed is None:
        return 1.0
    return max(0.5, min(3.0, float(speed)))


def speed_to_edge_rate(speed: float) -> str:
    pct = round((clamp_speed(speed) - 1.0) * 100)
    pct = max(-50, min(100, pct))
    return f"{pct:+d}%"


def build_atempo_chain(speed: float) -> str:
    s = clamp_speed(speed)
    if math.isclose(s, 1.0, rel_tol=1e-3):
        return "anull"

    factors: list[float] = []
    while s > 2.0:
        factors.append(2.0)
        s /= 2.0
    while s < 0.5:
        factors.append(0.5)
        s /= 0.5
    factors.append(round(s, 4))
    return ",".join(f"atempo={f}" for f in factors)


def _probe_duration_s(ffmpeg_exe: str, media_path: Path) -> float | None:
    ffprobe_exe = str(Path(ffmpeg_exe).with_name("ffprobe.exe"))
    if not Path(ffprobe_exe).exists():
        return None
    proc = subprocess.run(
        [
            ffprobe_exe,
            "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            str(media_path),
        ],
        capture_output=True,
        text=True,
    )
    try:
        val = float(proc.stdout.strip())
        return val if val > 0 else None
    except ValueError:
        return None


def _codec_args_for_output(out_audio: Path) -> list[str]:
    ext = out_audio.suffix.lower()
    if ext == ".mp3":
        return ["-c:a", "libmp3lame", "-q:a", "2"]
    if ext == ".wav":
        return ["-c:a", "pcm_s16le"]
    return ["-c:a", "aac", "-b:a", "192k"]


def apply_audio_speed_and_polish(
    ffmpeg_exe: str,
    in_audio: Path,
    out_audio: Path,
    speed: float = 1.0,
    gain_db: float = 0.0,
    fade_in_s: float = 0.05,
    fade_out_s: float = 0.12,
    normalize: bool = True,
) -> Path:
    out_audio.parent.mkdir(parents=True, exist_ok=True)
    dur = _probe_duration_s(ffmpeg_exe, in_audio)
    eff_speed = clamp_speed(speed)
    codec_args = _codec_args_for_output(out_audio)

    def _run_chain(use_loudnorm: bool, include_fade_out: bool) -> subprocess.CompletedProcess[str]:
        chain: list[str] = []

        tempo = build_atempo_chain(eff_speed)
        if tempo != "anull":
            chain.append(tempo)

        if abs(gain_db) > 0.01:
            chain.append(f"volume={gain_db:+.2f}dB")

        if fade_in_s > 0:
            chain.append(f"afade=t=in:st=0:d={fade_in_s}")

        if include_fade_out and fade_out_s > 0 and dur is not None:
            out_dur = dur / eff_speed
            if out_dur > fade_out_s * 2:
                start_out = max(0.0, out_dur - fade_out_s)
                chain.append(f"afade=t=out:st={start_out:.3f}:d={fade_out_s}")

        if use_loudnorm:
            chain.append("loudnorm=I=-16:TP=-1.5:LRA=11")

        if out_audio.suffix.lower() == ".mp3":
            chain.append("aformat=sample_rates=48000:channel_layouts=stereo")
        else:
            chain.append("aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo")

        cmd = [
            ffmpeg_exe,
            "-y",
            "-i", str(in_audio),
            "-af", ",".join(chain),
            *codec_args,
            str(out_audio),
        ]
        return subprocess.run(cmd, capture_output=True, text=True)

    res = _run_chain(use_loudnorm=normalize, include_fade_out=True)
    if res.returncode != 0 and normalize:
        res = _run_chain(use_loudnorm=False, include_fade_out=True)
    if res.returncode != 0:
        res = _run_chain(use_loudnorm=False, include_fade_out=False)

    if res.returncode != 0:
        raise RuntimeError(
            f"FFmpeg audio polish failed (code {res.returncode}):\n{res.stderr.strip()}"
        )

    return out_audio


def mix_voice_with_bgm(
    ffmpeg_exe: str,
    voice_video: Path,
    bgm_path: Path | None,
    out_video: Path,
    bgm_volume_db: float = -20.0,
    duck_under_voice: bool = True,
) -> Path:
    out_video.parent.mkdir(parents=True, exist_ok=True)
    if not bgm_path or not bgm_path.exists():
        raise FileNotFoundError(f"BGM file not found: {bgm_path}")

    if duck_under_voice:
        fc = (
            f"[1:a]aloop=loop=-1:size=2e+09,volume={bgm_volume_db}dB[bgm];"
            f"[0:a][bgm]sidechaincompress=threshold=0.03:ratio=6:attack=20:release=250:makeup=1[aout]"
        )
    else:
        fc = (
            f"[1:a]aloop=loop=-1:size=2e+09,volume={bgm_volume_db}dB[bed];"
            f"[0:a][bed]amix=inputs=2:duration=first:dropout_transition=2[aout]"
        )

    cmd = [
        ffmpeg_exe,
        "-y",
        "-i", str(voice_video),
        "-i", str(bgm_path),
        "-filter_complex", fc,
        "-map", "0:v",
        "-map", "[aout]",
        "-c:v", "copy",
        "-c:a", "aac",
        "-b:a", "192k",
        "-movflags", "+faststart",
        str(out_video),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(
            f"FFmpeg BGM mix failed (code {proc.returncode}):\n{proc.stderr.strip()}"
        )
    return out_video
