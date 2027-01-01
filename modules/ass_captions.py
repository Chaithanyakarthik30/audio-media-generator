from __future__ import annotations

import re
from pathlib import Path


def _format_ass_time(seconds: float) -> str:
    total = max(0.0, float(seconds))
    hours = int(total // 3600)
    minutes = int((total % 3600) // 60)
    secs = total % 60
    return f"{hours}:{minutes:02d}:{secs:05.2f}"


def _escape_ass_text(text: str) -> str:
    cleaned = re.sub(r"\s+", " ", text.strip())
    return cleaned.replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}")


def _font_for_lang(lang: str) -> str:
    code = (lang or "en").lower()
    if code.startswith("hi"):
        return "Nirmala UI"
    if code.startswith("te"):
        return "Nirmala UI"
    return "Arial"


def _split_chunks(text: str, max_words: int = 4) -> list[str]:
    words = [w for w in re.split(r"\s+", text.strip()) if w]
    if not words:
        return []
    return [" ".join(words[i : i + max_words]) for i in range(0, len(words), max_words)]


def build_ass_captions(
    script_text: str,
    duration_seconds: float,
    output_ass: str | Path,
    lang: str = "en",
    max_words: int = 4,
) -> Path:
    ass_path = Path(output_ass)
    ass_path.parent.mkdir(parents=True, exist_ok=True)

    chunks = _split_chunks(script_text, max_words=max_words)
    if not chunks:
        chunks = [script_text.strip() or ""]

    font_name = _font_for_lang(lang)
    total_dur = max(2.0, float(duration_seconds))
    step = total_dur / len(chunks)

    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{font_name},74,&H00FFFFFF,&H0000FFFF,&H00000000,&H99000000,-1,0,0,0,100,100,0,0,1,4,2,2,70,70,260,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""

    lines = [header.rstrip()]
    for idx, chunk in enumerate(chunks):
        start = idx * step
        end = total_dur if idx == len(chunks) - 1 else (idx + 1) * step
        safe_text = _escape_ass_text(chunk)
        lines.append(
            f"Dialogue: 0,{_format_ass_time(start)},{_format_ass_time(end)},Default,,0,0,0,,{safe_text}"
        )

    ass_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return ass_path