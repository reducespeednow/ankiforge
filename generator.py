import argparse
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import Callable, Optional

import genanki
from dotenv import load_dotenv
from PIL import Image

load_dotenv()

PROVIDERS = ("gemini", "claude")

GEMINI_MODELS = [
    "gemini-2.5-flash",
    "gemini-2.0-flash-lite",
    "gemini-flash-lite-latest",
]

CLAUDE_DEFAULT_MODEL = "sonnet"
CLAUDE_TIMEOUT_SECONDS = 300


# ─────────────────────────────────────────────────────────────────────────────
# Anki model IDs — must stay stable once you've imported a deck into Anki,
# otherwise Anki treats them as brand-new card types.
# ─────────────────────────────────────────────────────────────────────────────
VOCAB_MODEL_ID = 1_607_392_319  # Japanese
GRAMMAR_MODEL_ID = 1_607_392_320  # Japanese
RU_VOCAB_MODEL_ID = 1_607_392_321
RU_GRAMMAR_MODEL_ID = 1_607_392_322

JA_FONT = '"Noto Sans JP", "Hiragino Sans", sans-serif'
RU_FONT = '"Noto Sans", "PT Sans", "Segoe UI", Roboto, sans-serif'


# ─────────────────────────────────────────────────────────────────────────────
# Anki card models
# ─────────────────────────────────────────────────────────────────────────────


def make_vocab_model() -> genanki.Model:
    return genanki.Model(
        VOCAB_MODEL_ID,
        "Japanese Vocabulary",
        fields=[
            {"name": "Word"},
            {"name": "Reading"},
            {"name": "Meaning"},
        ],
        templates=[
            {
                "name": "Vocab Card",
                "qfmt": '<div class="word">{{Word}}</div>',
                "afmt": """
                    <div class="word">{{Word}}</div>
                    <hr>
                    <div class="reading">{{Reading}}</div>
                    <div class="meaning">{{Meaning}}</div>
                """,
            }
        ],
        css="""
            .card {
                font-family: "Noto Sans JP", "Hiragino Sans", sans-serif;
                text-align: center;
                background: #fafafa;
                padding: 20px;
            }
            .word    { font-size: 48px; font-weight: bold; color: #1a1a2e; margin: 20px 0; }
            .reading { font-size: 24px; color: #4a4a8a; margin: 10px 0; }
            .meaning { font-size: 22px; color: #2d2d2d; margin: 10px 0; }
            hr       { border: none; border-top: 1px solid #ddd; margin: 15px 0; }
        """,
    )


def make_ru_vocab_model() -> genanki.Model:
    return genanki.Model(
        RU_VOCAB_MODEL_ID,
        "Russian Vocabulary",
        fields=[
            {"name": "Word"},
            {"name": "Grammar"},
            {"name": "Meaning"},
        ],
        templates=[
            {
                "name": "Vocab Card",
                "qfmt": '<div class="word">{{Word}}</div>',
                "afmt": """
                    <div class="word">{{Word}}</div>
                    <hr>
                    <div class="meaning">{{Meaning}}</div>
                    <div class="grammar">{{Grammar}}</div>
                """,
            }
        ],
        css=f"""
            .card {{
                font-family: {RU_FONT};
                text-align: center;
                background: #fafafa;
                padding: 20px;
            }}
            .word    {{ font-size: 44px; font-weight: bold; color: #1a1a2e; margin: 20px 0; }}
            .meaning {{ font-size: 24px; color: #2d2d2d; margin: 10px 0; }}
            .grammar {{ font-size: 17px; color: #4a4a8a; margin: 10px 0; }}
            hr       {{ border: none; border-top: 1px solid #ddd; margin: 15px 0; }}
        """,
    )


def make_grammar_model(
    model_id: int = GRAMMAR_MODEL_ID,
    name: str = "Japanese Grammar",
    font: str = JA_FONT,
) -> genanki.Model:
    return genanki.Model(
        model_id,
        name,
        fields=[
            {"name": "GrammarPoint"},
            {"name": "Meaning"},
            {"name": "Examples"},
            {"name": "Explanation"},
        ],
        templates=[
            {
                "name": "Grammar Card",
                "qfmt": """
                    <div class="label">Grammar Point</div>
                    <div class="grammar-point">{{GrammarPoint}}</div>
                """,
                "afmt": """
                    <div class="grammar-point">{{GrammarPoint}}</div>
                    <div class="meaning">{{Meaning}}</div>
                    <hr>
                    <div class="section-label">Examples</div>
                    <div class="examples">{{Examples}}</div>
                    <hr>
                    <div class="section-label">Explanation</div>
                    <div class="explanation">{{Explanation}}</div>
                """,
            }
        ],
        css="""
            .card {
                font-family: FONT_STACK;
                text-align: left;
                background: #fafafa;
                padding: 20px;
                max-width: 600px;
                margin: 0 auto;
            }
            .label         { font-size: 13px; color: #888; text-transform: uppercase; letter-spacing: 1px; }
            .grammar-point { font-size: 36px; font-weight: bold; color: #1a1a2e; margin: 12px 0; }
            .meaning       { font-size: 20px; color: #4a4a8a; margin: 8px 0 16px; }
            .section-label { font-size: 12px; color: #aaa; text-transform: uppercase; margin: 10px 0 4px; }
            .examples      { font-size: 17px; line-height: 1.8; color: #2d2d2d; }
            .explanation   { font-size: 16px; line-height: 1.7; color: #444; }
            hr             { border: none; border-top: 1px solid #ddd; margin: 14px 0; }
        """.replace(
            "FONT_STACK", font
        ),
    )


def make_ru_grammar_model() -> genanki.Model:
    return make_grammar_model(RU_GRAMMAR_MODEL_ID, "Russian Grammar", RU_FONT)


# ─────────────────────────────────────────────────────────────────────────────
# Extraction prompts (shared by both providers)
# ─────────────────────────────────────────────────────────────────────────────

JA_VOCAB_PROMPT = """Analyse the textbook page image(s) carefully. Extract ALL vocabulary items from the page. Respond with ONLY a JSON array.
Each element must have exactly these keys:
  "word"    – the word in kanji/kana exactly as it appears in the book
  "reading" – the full reading in hiragana (or katakana for loanwords)
  "meaning" – clear English translation(s)

Example output:
[
  {"word": "学生", "reading": "がくせい", "meaning": "student"},
  {"word": "食べる", "reading": "たべる", "meaning": "to eat"}
]

If no vocabulary is found, return an empty array: []
"""

JA_GRAMMAR_PROMPT = """Analyse this textbook page image carefully. Extract ALL grammar points or grammar patterns taught on this page.

Respond with ONLY a JSON array.
Each element must have exactly these keys:
  "grammar_point" – the pattern in Japanese (e.g. 〜てもいいです, Nounの, etc.)
  "meaning"       – a concise English gloss of what it expresses
  "examples"      –  single STRING (not an array) containing 2-3 example sentence pairs.
                    Format: "Japanese sentence。\\nEnglish translation."
                    Separate pairs with "\\n\\n".
                    Example value: "寒くなります。\\nIt becomes cold.\\n\\n元気になります。\\nI will get well."
  "explanation"   – a clear English explanation of when/how to use the pattern,
                    including conjugation or attachment rules

If no grammar points are found, return an empty array: []
"""

RU_VOCAB_PROMPT = """Analyse the textbook page image(s) carefully. Extract ALL Russian vocabulary items from the page. Respond with ONLY a JSON array.
Each element must have exactly these keys:
  "word"    – the dictionary form in Cyrillic, with the stressed vowel marked by a
              combining acute accent (U+0301), e.g. "молоко́". Keep the stress marks
              printed in the book; if the book doesn't mark stress, add it.
              Don't mark one-syllable words, and write ё wherever the word has it
              (ё is always stressed, so it needs no mark).
              If a verb is listed as an aspect pair, keep the pair: "imperfective / perfective".
  "grammar" – one short line of English grammar notes: the part of speech; for nouns
              the gender (m. / f. / n., or "pl. only") plus any irregular or
              stress-shifting form worth learning; for verbs the aspect, the aspect
              partner if it isn't already in "word", and the я / ты / они forms when
              the conjugation is irregular or the stress moves
  "meaning" – clear English translation(s)

Example output:
[
  {"word": "молоко́", "grammar": "noun, n.", "meaning": "milk"},
  {"word": "оте́ц", "grammar": "noun, m. · gen. sg. отца́ (fleeting е)", "meaning": "father"},
  {"word": "писа́ть / написа́ть", "grammar": "verb, impf. / pf. · пишу́, пи́шешь, пи́шут", "meaning": "to write"}
]

If no vocabulary is found, return an empty array: []
"""

RU_GRAMMAR_PROMPT = """Analyse this textbook page image carefully. Extract ALL grammar points or grammar patterns taught on this page.

Respond with ONLY a JSON array.
Each element must have exactly these keys:
  "grammar_point" – a short name for the point, using Russian for the pattern itself
                    (e.g. "Prepositional case: в / на + -е", "у меня́ есть + nominative",
                    "Verbs of motion: идти́ / ходи́ть")
  "meaning"       – a concise English gloss of what it expresses
  "examples"      – a single STRING (not an array) containing 2-3 example sentence pairs.
                    Mark stress with a combining acute accent (U+0301) on words of more
                    than one syllable.
                    Format: "Russian sentence.\\nEnglish translation."
                    Separate pairs with "\\n\\n".
                    Example value: "Я живу́ в Москве́.\\nI live in Moscow.\\n\\nКни́га на столе́.\\nThe book is on the table."
  "explanation"   – a clear English explanation of when/how to use it, including the
                    endings (by gender and number) or conjugation rules, and common exceptions

If no grammar points are found, return an empty array: []
"""


# ─────────────────────────────────────────────────────────────────────────────
# Text clean-up
# ─────────────────────────────────────────────────────────────────────────────

# Models sometimes write stress with a look-alike Latin letter (Latin "ó" inside a
# Cyrillic word) instead of Cyrillic vowel + U+0301. It looks the same but breaks
# Anki search and duplicate checks, so swap them for the proper Cyrillic form.
_LATIN_STRESSED = {
    "á": "а́",
    "é": "е́",
    "ó": "о́",
    "ý": "у́",
    "Á": "А́",
    "É": "Е́",
    "Ó": "О́",
    "Ý": "У́",
}
_LATIN_STRESSED_RE = re.compile(r"(?<=[Ѐ-ӿ])[áéóýÁÉÓÝ]|[áéóýÁÉÓÝ](?=[Ѐ-ӿ])")


def clean_russian(text: str) -> str:
    text = unicodedata.normalize("NFC", text)
    return _LATIN_STRESSED_RE.sub(lambda m: _LATIN_STRESSED[m.group()], text)


# ─────────────────────────────────────────────────────────────────────────────
# Languages
# ─────────────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Language:
    code: str
    name: str
    vocab_prompt: str
    grammar_prompt: str
    make_vocab_model: Callable[[], genanki.Model]
    make_grammar_model: Callable[[], genanki.Model]
    vocab_keys: tuple[str, str, str]  # JSON keys, in note-field order
    ocr_lang: str  # Tesseract language codes
    default_outputs: tuple[str, str]  # (vocab, grammar)
    clean: Optional[Callable[[str], str]] = None


LANGUAGES = {
    "ja": Language(
        code="ja",
        name="Japanese",
        vocab_prompt=JA_VOCAB_PROMPT,
        grammar_prompt=JA_GRAMMAR_PROMPT,
        make_vocab_model=make_vocab_model,
        make_grammar_model=make_grammar_model,
        vocab_keys=("word", "reading", "meaning"),
        ocr_lang="jpn+eng",
        default_outputs=("vocab.apkg", "grammar.apkg"),
    ),
    "ru": Language(
        code="ru",
        name="Russian",
        vocab_prompt=RU_VOCAB_PROMPT,
        grammar_prompt=RU_GRAMMAR_PROMPT,
        make_vocab_model=make_ru_vocab_model,
        make_grammar_model=make_ru_grammar_model,
        vocab_keys=("word", "grammar", "meaning"),
        ocr_lang="rus+eng",
        default_outputs=("russian_vocab.apkg", "russian_grammar.apkg"),
        clean=clean_russian,
    ),
}

LANGUAGE_ALIASES = {"japanese": "ja", "jp": "ja", "russian": "ru"}


def resolve_language(value: Optional[str]) -> Language:
    code = (value or "ja").strip().lower()
    code = LANGUAGE_ALIASES.get(code, code)
    if code not in LANGUAGES:
        sys.exit(f"  Unknown language '{value}'. Use one of: {', '.join(LANGUAGES)}")
    return LANGUAGES[code]


def clean_items(items: list[dict], lang: Language) -> list[dict]:
    if not lang.clean:
        return items
    return [
        (
            {k: lang.clean(v) if isinstance(v, str) else v for k, v in item.items()}
            if isinstance(item, dict)
            else item
        )
        for item in items
    ]


# ─────────────────────────────────────────────────────────────────────────────
# Image helpers
# ─────────────────────────────────────────────────────────────────────────────


def load_image_bytes(path: str) -> bytes:
    img = Image.open(path)
    if img.mode in ("RGBA", "P"):
        img = img.convert("RGB")
    buf = BytesIO()
    img.save(buf, format="JPEG", quality=90)
    return buf.getvalue()


def parse_response(raw: str, label: str) -> list[dict]:
    raw = (raw or "").strip()

    if raw.startswith("```"):
        raw = raw.split("```")[1]
        if raw.startswith("json"):
            raw = raw[4:]
        raw = raw.strip()
    try:
        items = json.loads(raw)
    except json.JSONDecodeError:
        # The model wrapped the array in prose; pull out the outermost [...].
        start, end = raw.find("["), raw.rfind("]")
        if start == -1 or end <= start:
            raise
        items = json.loads(raw[start : end + 1])
    if not isinstance(items, list):
        raise ValueError("Expected a JSON array")
    return items


def ocr_fallback(image_path: str, label: str, lang: Language) -> list[dict]:
    hint = (
        f"install pytesseract, Tesseract and the {lang.name} Tesseract language pack."
    )
    try:
        import pytesseract
    except ImportError:
        print(f"  OCR fallback unavailable - {hint}")
        return []

    print("  Falling back to OCR ...")
    img = Image.open(image_path)
    try:
        text = pytesseract.image_to_string(img, lang=lang.ocr_lang)
    except (pytesseract.TesseractNotFoundError, pytesseract.TesseractError) as e:
        reason = (str(e).strip().splitlines() or [type(e).__name__])[0]
        if "Failed loading language" in reason:
            reason = f"no Tesseract data for '{lang.ocr_lang}'"
        elif len(reason) > 100:
            reason = reason[:100] + "…"
        print(f"  OCR fallback failed ({reason}) - {hint}")
        return []
    out_path = Path(image_path).with_name(Path(image_path).stem + "_ocr.txt")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(f"# OCR output for: {Path(image_path).name}\n")
        f.write(f"# Mode: {label}\n\n")
        f.write(text)

    print(f"  OCR text saved to {out_path} - review and add cards manually")
    return []


# ─────────────────────────────────────────────────────────────────────────────
# Gemini provider (Gemini API key)
# ─────────────────────────────────────────────────────────────────────────────


def make_gemini_client():
    try:
        from google import genai
    except ImportError:
        sys.exit(
            "  The google-genai package isn't installed (pip install google-genai).\n"
            "  Or use your Claude plan instead: --provider claude"
        )

    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        sys.exit(
            "  GEMINI_API_KEY not found.\n"
            "  Add it to a .env file in this directory:\n"
            "      GEMINI_API_KEY=your_key_here\n"
            "  Or use your Claude plan instead: --provider claude"
        )
    return genai.Client(api_key=api_key)


def extract_with_gemini(
    client,
    image_path: str,
    prompt: str,
    label: str,
    models: list[str],
    lang: Language,
) -> list[dict]:
    from google.genai import types
    from google.genai.errors import ClientError

    image_bytes = load_image_bytes(image_path)
    for model in models:
        try:
            response = client.models.generate_content(
                model=model,
                contents=[
                    types.Part.from_bytes(data=image_bytes, mime_type="image/jpeg"),
                    prompt,
                ],
            )
            items = parse_response(response.text, label)
            print(f"  {len(items)} {label} item(s) found [model: {model}]")
            return items

        except ClientError as e:
            if e.code == 429:
                print(f"  Rate limit hit on {model}, trying next model ...")
                continue
            raise
        except (json.JSONDecodeError, ValueError) as e:
            print(f"  Could not parse response: {e}")
            return []

    print("  All models rate-limited.")
    return ocr_fallback(image_path, label, lang)


# ─────────────────────────────────────────────────────────────────────────────
# Claude provider (Claude Code CLI, signed in with a Claude Pro/Max plan)
#
# Runs `claude -p` once per image. Claude Code uses whatever login it has, so
# with a claude.ai login the calls count against your plan's usage limits
# instead of being billed per token. ANTHROPIC_API_KEY is removed from the
# child environment because Claude Code would otherwise prefer it over the
# plan login.
# ─────────────────────────────────────────────────────────────────────────────

CLAUDE_SYSTEM_PROMPT = (
    "You turn photos of {language} textbook pages into flashcard data. "
    "Use the Read tool to view the image file named in the request, then reply "
    "with only the JSON it asks for: no commentary and no code fences."
)

_USAGE_LIMIT_RE = re.compile(
    r"usage limit|rate.?limit|limit reached|hit your .*limit|limit will reset|\b429\b",
    re.IGNORECASE,
)
_AUTH_RE = re.compile(
    r"not logged in|/login|no_credential|invalid api key|authenticat|oauth",
    re.IGNORECASE,
)


def find_claude() -> str:
    claude_bin = shutil.which("claude")
    if not claude_bin:
        sys.exit(
            "  The `claude` command (Claude Code) was not found on your PATH.\n"
            "  Install it, run `claude` once and sign in with your Claude account,\n"
            "  then try again. See the README for details."
        )
    if os.environ.get("ANTHROPIC_API_KEY"):
        print(
            "  Note: ANTHROPIC_API_KEY is set; ignoring it so Claude Code uses your plan login."
        )
    return claude_bin


def extract_with_claude(
    claude_bin: str,
    image_path: str,
    prompt: str,
    label: str,
    model: str,
    lang: Language,
) -> list[dict]:
    image_bytes = load_image_bytes(image_path)

    env = os.environ.copy()
    env.pop("ANTHROPIC_API_KEY", None)

    # Run in an empty temp dir: the image sits inside Claude's working
    # directory (so reading it needs no permission prompt) and no project
    # CLAUDE.md, hooks or .mcp.json get picked up.
    with tempfile.TemporaryDirectory(prefix="ankiforge-") as workdir:
        page = Path(workdir) / "page.jpg"
        page.write_bytes(image_bytes)

        request = (
            f"{prompt}\n"
            f"The textbook page photo is the file {page}. "
            "Read it before answering."
        )
        cmd = [
            claude_bin,
            "-p",
            "--output-format",
            "json",
            "--model",
            model,
            "--system-prompt",
            CLAUDE_SYSTEM_PROMPT.format(language=lang.name),
            "--tools",
            "Read",
            "--allowedTools",
            "Read",
            "--strict-mcp-config",
            "--max-turns",
            "4",
            "--no-session-persistence",
        ]
        try:
            proc = subprocess.run(
                cmd,
                input=request,  # prompt via stdin: avoids clashing with variadic flags
                capture_output=True,
                text=True,
                cwd=workdir,
                env=env,
                timeout=CLAUDE_TIMEOUT_SECONDS,
            )
        except subprocess.TimeoutExpired:
            print(
                f"  Claude timed out after {CLAUDE_TIMEOUT_SECONDS}s, skipping this image."
            )
            return []

    stdout, stderr = proc.stdout.strip(), proc.stderr.strip()
    try:
        result = json.loads(stdout)
    except json.JSONDecodeError:
        result = {"is_error": True, "result": stdout or stderr}

    text = str(result.get("result") or "")
    failed = (
        proc.returncode != 0
        or result.get("is_error")
        or result.get("subtype") != "success"
    )

    if failed:
        message = (
            text or stderr or f"claude exited with code {proc.returncode}"
        ).strip()
        first_line = message.splitlines()[0]
        # api_error is a category such as "rate_limit" or "no_credential".
        detail = f"{message} {result.get('api_error') or ''}"
        if _USAGE_LIMIT_RE.search(detail):
            print(f"  Claude usage limit reached: {first_line}")
            return ocr_fallback(image_path, label, lang)
        if _AUTH_RE.search(detail):
            sys.exit(
                f"  Claude Code isn't signed in ({first_line}).\n"
                "  Run `claude` in a terminal, type /login and choose your Claude account."
            )
        if result.get("subtype") == "error_max_turns":
            print("  Claude ran out of turns before answering, skipping this image.")
            return []
        print(f"  Claude call failed, skipping this image: {first_line}")
        return []

    try:
        items = parse_response(text, label)
    except (json.JSONDecodeError, ValueError) as e:
        print(f"  Could not parse response: {e}")
        return []
    print(f"  {len(items)} {label} item(s) found [model: claude/{model}]")
    return items


# ─────────────────────────────────────────────────────────────────────────────
# Deck builders — one per mode
# ─────────────────────────────────────────────────────────────────────────────


def build_vocab_deck(deck_name: str, items: list[dict], lang: Language) -> genanki.Deck:
    deck = genanki.Deck(random.randrange(1_000_000_000, 2_000_000_000), deck_name)
    model = lang.make_vocab_model()
    word_key, middle_key, meaning_key = lang.vocab_keys
    seen = set()

    for item in items:
        word = str(item.get(word_key, "")).strip()
        middle = str(
            item.get(middle_key, "")
        ).strip()  # reading (ja) / grammar notes (ru)
        meaning = str(item.get(meaning_key, "")).strip()

        if not word or word in seen:
            continue
        seen.add(word)
        deck.add_note(genanki.Note(model=model, fields=[word, middle, meaning]))

    print(f"\n  Vocabulary deck '{deck_name}': {len(seen)} card(s)")
    return deck


def build_grammar_deck(
    deck_name: str, items: list[dict], lang: Language
) -> genanki.Deck:
    deck = genanki.Deck(random.randrange(1_000_000_000, 2_000_000_000), deck_name)
    model = lang.make_grammar_model()
    seen = set()

    for item in items:
        point = str(item.get("grammar_point", "")).strip()
        meaning = str(item.get("meaning", "")).strip()
        examples = str(item.get("examples", "")).strip()
        explanation = str(item.get("explanation", "")).strip()

        if not point or point in seen:
            continue
        seen.add(point)

        examples_html = examples.replace("\n\n", "<br><br>").replace("\n", "<br>")
        explanation_html = explanation.replace(
            "\n", "<br>"
        )  # keep endings lists readable
        deck.add_note(
            genanki.Note(
                model=model,
                fields=[point, meaning, examples_html, explanation_html],
            )
        )

    print(f"\n  Grammar deck '{deck_name}': {len(seen)} card(s)")
    return deck


# ─────────────────────────────────────────────────────────────────────────────
# Interactive mode selection
# ─────────────────────────────────────────────────────────────────────────────


def prompt_mode(lang: Language) -> str:
    title = f"   {lang.name} Anki Flashcard Generator   "
    print("\n┌" + "─" * len(title) + "┐")
    print("│" + title + "│")
    print("└" + "─" * len(title) + "┘")
    print("\nWhat would you like to generate?")
    print("  [1] Vocabulary cards")
    print("  [2] Grammar cards")

    while True:
        choice = input("\nEnter 1 or 2: ").strip()
        if choice == "1":
            return "vocab"
        if choice == "2":
            return "grammar"
        print("  Please enter 1 or 2.")


# ─────────────────────────────────────────────────────────────────────────────
# CLI
# ─────────────────────────────────────────────────────────────────────────────


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Generate Anki flashcards from Japanese or Russian textbook photos "
        "using Gemini or Claude."
    )
    p.add_argument(
        "--images",
        "-i",
        nargs="+",
        required=True,
        metavar="IMAGE",
        help="One or more image paths (jpg, png, etc.)",
    )
    p.add_argument(
        "--mode",
        "-m",
        choices=["vocab", "grammar"],
        default=None,
        help="What to extract: 'vocab' or 'grammar'. Prompted interactively if omitted.",
    )
    p.add_argument(
        "--deck-name",
        "-d",
        default=None,
        help="Name for the Anki deck. Defaults to '<Language> Vocabulary' or '<Language> Grammar'.",
    )
    p.add_argument(
        "--output",
        "-o",
        default=None,
        help="Output .apkg file path. Defaults to vocab.apkg / grammar.apkg (Japanese) "
        "or russian_vocab.apkg / russian_grammar.apkg (Russian).",
    )
    p.add_argument(
        "--language",
        "-l",
        default=None,
        help="Textbook language: 'ja' (Japanese) or 'ru' (Russian). "
        "Defaults to $ANKIFORGE_LANGUAGE, else 'ja'.",
    )
    p.add_argument(
        "--provider",
        "-p",
        choices=PROVIDERS,
        default=None,
        help="'gemini' (API key) or 'claude' (Claude Code with your Claude plan). "
        "Defaults to $ANKIFORGE_PROVIDER, else 'gemini'.",
    )
    p.add_argument(
        "--model",
        default=None,
        help="Model to use. Gemini: a model name (skips the fallback cascade). "
        f"Claude: an alias like sonnet, opus or haiku (default: {CLAUDE_DEFAULT_MODEL}).",
    )
    return p.parse_args()


def main() -> None:
    args = parse_args()

    lang = resolve_language(args.language or os.environ.get("ANKIFORGE_LANGUAGE"))

    provider = (
        args.provider or os.environ.get("ANKIFORGE_PROVIDER") or "gemini"
    ).lower()
    if provider not in PROVIDERS:
        sys.exit(f"  Unknown provider '{provider}'. Use one of: {', '.join(PROVIDERS)}")

    if provider == "gemini":
        client = make_gemini_client()
        models = [args.model] if args.model else GEMINI_MODELS

        def extract(image_path: str, prompt: str, label: str) -> list[dict]:
            return extract_with_gemini(client, image_path, prompt, label, models, lang)

    else:
        claude_bin = find_claude()
        model = args.model or CLAUDE_DEFAULT_MODEL

        def extract(image_path: str, prompt: str, label: str) -> list[dict]:
            return extract_with_claude(
                claude_bin, image_path, prompt, label, model, lang
            )

    for path in args.images:
        if not Path(path).exists():
            sys.exit(f"  Image not found: {path}")

    mode = args.mode or prompt_mode(lang)

    if mode == "vocab":
        deck_name = args.deck_name or f"{lang.name} Vocabulary"
        output_path = args.output or lang.default_outputs[0]
        prompt = lang.vocab_prompt
        label = "vocab"
    else:
        deck_name = args.deck_name or f"{lang.name} Grammar"
        output_path = args.output or lang.default_outputs[1]
        prompt = lang.grammar_prompt
        label = "grammar"

    print(
        f"\n  Language: {lang.name} | Mode: {mode.upper()} | Provider: {provider} "
        f"| {len(args.images)} image(s)\n"
    )

    all_items = []
    for image_path in args.images:
        print(f"  Processing {Path(image_path).name} …")
        items = extract(image_path, prompt, label)
        all_items.extend(items)

    if not all_items:
        sys.exit("  No items extracted. Check your images and try again.")

    all_items = clean_items(all_items, lang)

    if mode == "vocab":
        deck = build_vocab_deck(deck_name, all_items, lang)
    else:
        deck = build_grammar_deck(deck_name, all_items, lang)

    genanki.Package(deck).write_to_file(output_path)
    print(f"  Saved: {output_path}\n")


if __name__ == "__main__":
    main()
