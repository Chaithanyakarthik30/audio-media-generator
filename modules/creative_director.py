import json
import os
from google import genai
from google.genai import types

LANGUAGE_NAMES: dict[str, tuple[str, str]] = {
    "en": ("English", "Latin script (English)"),
    "te": ("Telugu", "Telugu script (తెలుగు)"),
    "hi": ("Hindi", "Devanagari script (हिन्दी)"),
    "ta": ("Tamil", "Tamil script (தமிழ்)"),
    "kn": ("Kannada", "Kannada script (ಕನ್ನಡ)"),
}


def normalize_lang(lang: str | None) -> str:
    if not lang:
        return "en"
    cleaned = lang.strip().lower()
    for code in LANGUAGE_NAMES:
        if cleaned == code or cleaned.startswith(f"{code}-") or cleaned.startswith(f"{code}_"):
            return code
    return "en"


def generate_video_plan(
    topic: str,
    mode: str = "short",
    lang: str | None = "en",
) -> dict:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key or api_key.startswith("your_"):
        raise RuntimeError("GEMINI_API_KEY is missing or still a placeholder in .env")

    lang_code = normalize_lang(lang or os.getenv("TTS_LANG", "en"))
    lang_name, script_desc = LANGUAGE_NAMES[lang_code]

    client = genai.Client(api_key=api_key)
    aspect_label = (
        "9:16 vertical short (35-55s, 4-6 scenes)"
        if mode == "short"
        else "16:9 widescreen video (2-4 min, 6-10 scenes)"
    )

    prompt = f"""
Create a concise video plan for a {aspect_label} about: {topic}

Language rules (STRICT):
- Write "title", every scene's "narration", and every scene's "caption" strictly in natural {lang_name} using {script_desc}.
- Do NOT output English narration or English captions when the target language is Telugu, Hindi, Tamil, or Kannada.
- Keep "search_query" in simple English (2-4 words) so Pexels video search returns relevant footage.
- Set every scene's "lang" field to "{lang_code}".

Return ONLY valid JSON matching this schema:
{{
  "title": "string in {lang_name}",
  "lang": "{lang_code}",
  "voice": "en-US-ChristopherNeural",
  "scenes": [
    {{
      "lang": "{lang_code}",
      "narration": "spoken sentence in {lang_name}",
      "search_query": "2-4 word english pexels query",
      "caption": "short on-screen caption in {lang_name}"
    }}
  ]
}}
"""
    response = client.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents=prompt,
        config=types.GenerateContentConfig(response_mime_type="application/json"),
    )

    raw = (response.text or "").strip()
    if raw.startswith("```"):
        lines = raw.splitlines()
        raw = "\n".join(line for line in lines if not line.startswith("```")).strip()

    plan = json.loads(raw)
    if not isinstance(plan, dict) or not plan.get("scenes"):
        raise RuntimeError("Gemini returned an invalid video plan (missing scenes).")

    plan.setdefault("title", topic)
    plan["lang"] = lang_code
    plan.setdefault("voice", "en-US-ChristopherNeural")

    for scene in plan["scenes"]:
        if isinstance(scene, dict):
            scene["lang"] = lang_code

    return plan