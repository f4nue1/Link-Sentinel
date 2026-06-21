# Link Sentinel

I kept shipping docs with dead links and a couple of images that were silently
broken, so I wrote this. It walks a folder of markdown files, finds the links
and images that don't resolve, and prints a health score you can gate CI on.

No dependencies, just the standard library. Python 3.10+ (I run it on 3.14).

What it checks:

- local file links that point at something that isn't there
- `#heading` anchors, in the same file and across files (GitHub-style slugs)
- images/media that exist but are corrupt — empty, truncated, or a `.png`
  that isn't actually a png (it reads the file header, no image libraries)
- reference-style links with a missing definition
- inline links, autolinks, and raw `<a>`/`<img>` html
- external http(s) links, but only if you ask (`--check-external`)

Links inside code blocks and inline `code` are ignored, so syntax examples
don't get flagged.

## Install

Once it's on PyPI:

```bash
pip install link-sentinel
```

Straight from GitHub (works right now, before any PyPI release):

```bash
pip install git+https://github.com/f4nue1/Link-Sentinel.git
```

Or clone it and install in editable mode if you want to hack on it:

```bash
git clone https://github.com/f4nue1/Link-Sentinel.git
cd Link-Sentinel
pip install -e .
```

Any of these gives you the `linksentinel` command. Needs Python 3.10+.

## Usage

```bash
python main.py examples/docs
# or
python -m linksentinel examples/docs
```

Output looks like this:

```
LinkSentinel — Markdown Link Health
────────────────────────────────────────────────────────────

docs/README.md  (75.0%)
  9:22    ✗ BROKEN   CHANGELOG.md         — file not found: CHANGELOG.md
  13:52   ⚠ CORRUPT  assets/thumb.png     — invalid PNG header — file may be corrupt
  22:41   ✗ BROKEN   #nonexistent-heading — anchor '#nonexistent-heading' not found

────────────────────────────────────────────────────────────
Health score: 75.0%  (grade C)
  3 files · 18 references checked
  ✓ 12 ok   ✗ 3 broken   ⚠ 1 corrupt   • 2 external/skipped
```

## Options

```
linksentinel [PATH ...] [options]

--check-external      check http(s) links over the network
--timeout SECS        timeout per external request (default 5)
--workers N           parallel workers for external checks (default 8)
--no-anchors          skip #fragment anchor checking
--no-media            skip media corruption checks
--exclude GLOB        skip paths matching a glob (can repeat)
--format {text,json}  output format
--json                same as --format json
--no-color            no ANSI colors
-q, --quiet           summary only
-v, --verbose         also show the links that are fine
--fail-under SCORE    exit non-zero if the score is under SCORE
```

## Exit codes

- `0` — clean (or score ≥ `--fail-under`)
- `1` — found problems (or score below `--fail-under`)
- `2` — a path you passed doesn't exist

So in CI:

```yaml
- run: python -m linksentinel docs --fail-under 95
```

## Score

It's just the share of checkable references that are healthy:

```
score = 100 × ok / (total − external)
```

External links left unchecked don't count toward the denominator, so an offline
run still gives a real number. Grades: A ≥ 95, B ≥ 85, C ≥ 70, D ≥ 50, else F.

## Using it from Python

```python
from pathlib import Path
from linksentinel import Checker, summarize

reports = Checker(Path("docs")).run([Path("docs")])
print(summarize(reports).score)
for report in reports:
    for r in report.failures:
        print(report.file, r.line, r.target, r.reason)
```

## Layout

```
linksentinel/
  parser.py    find links/images/refs (skips code)
  anchors.py   heading slugs + #fragment checks
  media.py     magic-byte corruption checks
  checker.py   resolve and validate each reference
  report.py    scoring + text/json output
  cli.py       argument parsing
tests/         python -m unittest discover -s tests
examples/docs/ sample docs with some broken stuff to try it on
```

## Tests

```bash
python -m unittest discover -s tests -v
```

MIT.
