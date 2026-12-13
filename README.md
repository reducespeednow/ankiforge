# ankiforge

generates Anki flashcard decks from photos of Japanese or Russian textbook pages using Gemini or Claude

Two languages, picked with `--language`:

| Language | Flag                      | Vocab card back                                     |
| -------- | ------------------------- | --------------------------------------------------- |
| Japanese | `--language ja` (default) | reading in kana + meaning                           |
| Russian  | `--language ru`           | meaning + grammar notes (gender, aspect, key forms) |

Two ways to run the model:

|               | Gemini                            | Claude                                                      |
| ------------- | --------------------------------- | ----------------------------------------------------------- |
| Needs         | a Gemini API key                  | Claude Code signed in with a paid Claude plan (Pro, Max, …) |
| Billing       | Gemini API (free tier or paid)    | your plan's usage limits, no API key or per-token billing   |
| Default model | cascade: `gemini-2.5-flash` → …   | `sonnet`                                                    |
| Select with   | `--provider gemini` (the default) | `--provider claude`                                         |

## Setup

### 1. Install dependencies

**pip**

```bash
pip install -r requirements.txt
```

`google-genai` is only needed for Gemini. If you only use Claude you can leave it out.

**Nix**

A `shell.nix` is included. It provides Python with all dependencies, plus Tesseract with English, Japanese and Russian data for the OCR fallback (step 3 is already done for you)

```bash
nix-shell                         # Python deps + Tesseract
nix-shell --arg withClaude true   # also adds the Claude Code CLI from nixpkgs
```

Skip `withClaude` if `claude` is already on your `PATH` from another install; the shell keeps your `PATH`. The nixpkgs `claude-code` package is unfree, so `shell.nix` allows that one package only.

### 2a. Gemini: add your API key

Create a `.env` file in the same directory as the script

```
GEMINI_API_KEY=key_here
```

### 2b. Claude: use your Claude plan

The Claude provider doesn't call the Anthropic API directly. It runs the [Claude Code](https://code.claude.com/docs/en/setup) CLI (`claude -p`) once per image, and Claude Code uses whatever account it's signed in with. Signed in with your claude.ai account, the calls count against your plan's usage limits, same as using Claude Code yourself, with no API key needed.

(Optional) Make Claude the default so you can drop `--provider claude`. Add this to `.env`

```
ANKIFORGE_PROVIDER=claude
```

`ANKIFORGE_LANGUAGE=ru` works the same way if you mostly make Russian cards.

### 3. (Optional) Enable OCR fallback

If the model you're using hits its rate limit (Gemini) or your plan's usage limit (Claude), the script falls back to local OCR via Tesseract. To enable it, install the Tesseract engine with the language data for your textbook (`jpn` for Japanese, `rus` for Russian)

```bash
# Debian / Ubuntu
sudo apt install tesseract-ocr tesseract-ocr-jpn tesseract-ocr-rus

# Arch
sudo pacman -S tesseract tesseract-data-jpn tesseract-data-rus

# macOS (tesseract-lang includes every language)
brew install tesseract tesseract-lang

# Nix: already included in shell.nix
```

If Tesseract or the language data isn't installed, the script skips the OCR step and moves on

## Usage

```bash
python3 generator.py --images page1.jpg page2.jpg
```

You'll be prompted to choose what to generate

```
What would you like to generate?
  [1] Vocabulary cards
  [2] Grammar cards
```

Or skip the prompt by passing `--mode` directly

```bash
python3 generator.py --images page1.jpg --mode vocab
python3 generator.py --images page1.jpg --mode grammar
```

For a Russian textbook, add `--language ru`

```bash
python3 generator.py --images урок1.jpg --mode vocab --language ru
python3 generator.py --images урок1.jpg урок2.jpg --mode grammar --language ru
```

Using Claude instead of Gemini

```bash
python3 generator.py --images page1.jpg --mode vocab --provider claude
python3 generator.py --images page*.jpg --mode grammar --provider claude --model opus
python3 generator.py --images урок*.jpg --mode vocab --provider claude --language ru
```

`--model` takes a Claude Code model alias (`sonnet`, `opus`, `haiku`) or a full model name. `haiku` uses less of your plan's limits; `opus` is worth trying on dense or hard-to-read pages. With Gemini, `--model` picks a single model and skips the cascade.

Each Claude call starts Claude Code, so expect a few extra seconds per image compared with Gemini.

## Options

| Flag          | Short | Description                                                                |
| ------------- | ----- | -------------------------------------------------------------------------- |
| `--images`    | `-i`  | One or more image paths (required)                                         |
| `--mode`      | `-m`  | `vocab` or `grammar`                                                       |
| `--deck-name` | `-d`  | Custom deck name                                                           |
| `--output`    | `-o`  | Output `.apkg` filename                                                    |
| `--language`  | `-l`  | `ja` or `ru` (default: `$ANKIFORGE_LANGUAGE`, otherwise `ja`)              |
| `--provider`  | `-p`  | `gemini` or `claude` (default: `$ANKIFORGE_PROVIDER`, otherwise `gemini`)  |
| `--model`     |       | Model to use (Claude default: `sonnet`; Gemini default: the cascade below) |

## Environment variables

Read from the environment or from `.env`

| Variable             | Used for                                  |
| -------------------- | ----------------------------------------- |
| `GEMINI_API_KEY`     | Gemini provider (required for it)         |
| `ANKIFORGE_PROVIDER` | Default provider, `gemini` or `claude`    |
| `ANKIFORGE_LANGUAGE` | Default textbook language, `ja` or `ru`   |
| `ANTHROPIC_API_KEY`  | Not used. Removed before calling `claude` |

## Card formats

### Japanese

**Vocabulary**: front shows the Japanese word, back reveals the reading and English meaning

**Grammar**: front shows the grammar pattern (e.g. `〜てもいいです`), back reveals the meaning, example sentences, and a full explanation

### Russian

**Vocabulary**: front shows the word with its stress marked (e.g. `молоко́`, or an aspect pair like `писа́ть / написа́ть`), back reveals the English meaning and a line of grammar notes, such as gender, aspect partner, and irregular or stress-shifting forms (`noun, m. · gen. sg. отца́`)

**Grammar**: front shows the grammar point (e.g. `Prepositional case: в / на + -е`), back reveals the meaning, stressed example sentences, and an explanation with the endings

Stress marks printed in the book are kept. If the book doesn't mark stress, the model adds it, so check those words against a dictionary, especially rarer ones. Stress is written as a combining accent (U+0301), so in Anki use `nc:молоко` to search while ignoring stress marks.

Russian cards use their own note types ("Russian Vocabulary" and "Russian Grammar"), separate from the Japanese ones, so both can live in the same Anki collection

## Output

Produces an `.apkg` file that you can import directly into Anki via **File → Import**. Default names:

| Language | Vocabulary           | Grammar                |
| -------- | -------------------- | ---------------------- |
| Japanese | `vocab.apkg`         | `grammar.apkg`         |
| Russian  | `russian_vocab.apkg` | `russian_grammar.apkg` |

If the OCR fallback is triggered, a `_ocr.txt` file is saved next to each affected image with the raw extracted text for manual review

## Fallback

**Gemini** tries these models in order if rate limits are hit

1. `gemini-2.5-flash`
2. `gemini-2.0-flash-lite`
3. `gemini-flash-lite-latest`
4. OCR fallback (if Tesseract is installed)

**Claude** uses one model (`sonnet` unless you pass `--model`). If your plan's usage limit is reached, it goes straight to the OCR fallback for that image. Wait for the limit to reset, or switch to `--provider gemini`, to get proper cards.

## Troubleshooting (Claude)

| Message                                          | Fix                                                                                |
| ------------------------------------------------ | ---------------------------------------------------------------------------------- |
| `The claude command (Claude Code) was not found` | Install Claude Code (step 2b) and check `claude --version` works in the same shell |
| `Claude Code isn't signed in`                    | Run `claude`, type `/login`, and choose your Claude account                        |
| `Claude usage limit reached`                     | Your plan's limit is used up; wait for it to reset or use Gemini                   |
| `Could not parse response`                       | The model didn't return clean JSON for that page; rerun it, or try `--model opus`  |
