# KAeasy

Georgian (ქართული) writing skills for AI agents. A [Hermes Agent](https://hermes-agent.nousresearch.com/docs)
plugin that helps cheap models (DeepSeek, GLM, gemma) write Georgian that a native editor would publish.

It covers morphology (cases, noun stems, verb forms, person markers), syntax (agreement, word order, clauses,
punctuation), natural style, names and numbers, and speech text. The grammar rules come from four Georgian books:
Peikrishvili's morphology, Kvachadze's syntax, and Chikobava's and Khalvashi's general linguistics. Each rule is
checked against the page and written in our own words with its source.

**Zero runtime cost.** No LLM calls, no API keys, no network. Knowledge lives in skills (rules +
`references/` + many wrong → right `examples/`); a deterministic linter checks the mechanical rules; a shared
mistakes memory feeds every correction back to all agents.

## What is inside

| Part | What it does |
|---|---|
| `skills/georgian-writing` | Entry point: workflow, the ten most-broken rules, which sibling to load |
| `skills/georgian-grammar` | Cases by verb series, numerals, adjectives, postpositions, verbs, agreement |
| `skills/georgian-natural-style` | Calques (EN/RU), AI filler, passive, rewrites |
| `skills/georgian-names-numbers` | Brands in Latin + hyphenated endings, countries, terms, numbers, dates, punctuation |
| `skills/georgian-news` | Articles and headlines (tbilisi.today, sitech.ge blog) |
| `skills/georgian-social` | Posts, ads, cards, on-screen video text |
| `skills/georgian-ui` | Buttons, statuses, errors, forms |
| `skills/georgian-speech` | `speech_text` for TTS: numbers in words, brands in Georgian letters |
| `skills/georgian-proofread` | Three-pass self-edit, review format, learning loop |
| `skills/georgian-business` | Commercial correspondence, invoices, B2B, email etiquette |
| `skills/georgian-marketing` | Hype-free copy, CTAs, landing pages, campaigns |
| `skills/georgian-official` | Official notices, legal citations, bureaucratic forms |
| `skills/georgian-legal` | Legal text: citations (prime articles), Constitution, 9 codes, courts, confusable terms, contracts |
| `skills/georgian-support` | Customer support, empathy, problem-resolution tone |
| `skills/georgian-translation` | Translation protocol, false friends, localization |
| `evals/` | 121 offline benchmark tasks (news rewrite, headline, Shorts hook, UI error) with mistake checklists & scoring |
| `ka_lint` tool | Mechanical checks, modes `article / social / ui / speech`, `strict` for publish gates, `fields` for JSON scripts (`{"say": "speech", "*": "social"}`) |
| `ka_fix` tool | Fixes what strict lint flags and a machine can fix: quotes, brand hyphens, transliterated brands, decimal comma, dashes, spacing. Never grammar |
| `ka_speech` tool | Written Georgian → TTS text: numbers with case, halves, times, ranges, money, units, phone numbers, versions, brands (`data/lexicon_ka.json`, endings by `data/latin_endings.json`), acronyms. Port of SiTech Shorts' `normalize_ka.py` |
| `ka_learn` / `ka_mistakes` tools | Shared memory of corrections (JSONL), most frequent first |
| `ka_teach` tool, `python -m kaeasy.teach` | Lessons for the gate (`lessons.py`): an append-only log of single wrong words. Enforced lessons fire as the strict check `learned_form`, shadow ones as the warning `learned_hint`; `usage` lessons never block. Teachers (`teachers.json`) approve, retire, reopen and judge firings |
| `pre_llm_call` hook | One short hint per session so agents know the skills exist |

Skills are registered as `kaeasy:<name>` (`skill_view("kaeasy:georgian-writing")`). Plugin skills are read-only
and are not listed in `<available_skills>`, which is why the hook exists. Disable the hint with `KAEASY_HINT=0`.

## Install on a Hermes host

```bash
git clone https://github.com/sitechfromgeorgia/KAeasy /root/.hermes/shared-plugins/kaeasy
ln -s /root/.hermes/shared-plugins/kaeasy /root/.hermes/profiles/<profile>/plugins/kaeasy
# enable it for the profile (hermes plugins enable kaeasy, or plugins.enabled in config.yaml), then restart
# the gateway and check:  hermes plugins list
```

Shared learning across the fleet: set `KAEASY_DATA_DIR` to one directory for every profile (for example
`/root/.hermes/shared-knowledge/kaeasy`). Without it, each profile keeps its own memory in Hermes' plugin data dir.

## Staying up to date (other projects)

KAeasy learns every hour on the tbilisi.today host: Antigravity reads what was published, the evidence check accepts or
refuses each new pair, and `scripts/learned_sync.py` commits the compiled rules to `data/learned/` and pushes them here
(one version per day, see `CHANGELOG.md`). A project that uses KAeasy only has to pull:

```bash
git -C /path/to/kaeasy pull --ff-only     # e.g. from a daily cron
```

The linter reads the live table in its data directory when that host learns on its own, and otherwise the snapshot in
`data/learned/learned_forms.json`, so a fresh clone enforces the same learned rules as the host that taught them.
The writer card and `ka_mistakes` read `data/learned/mistakes.jsonl` as well, next to the corrections of their own host.

## Writer card (for any model that writes Georgian)

`prompt.py` builds the text a model should read **before** it writes public Georgian: the ten rules of
`skills/georgian-writing/SKILL.md` ("The ten rules broken most often"), then the most frequent learned wrong -> right
pairs of the shared memory (only rows a language job produced: agents `corpus-review`, `human`, `teacher`; 1 to 4
words; retired lessons and the `tt-shorts` context-edit rows never appear). No model call, no network.

```python
from kaeasy.prompt import writer_card          # or load prompt.py by file path
system_prompt += "\n\n" + writer_card(limit=15, max_chars=2500)   # '' on any error, never raises
```

```bash
python prompt.py --print [--limit 15] [--max-chars 2500]   # for shell, JS, any non-Python consumer
python prompt.py                                           # only the size in characters
```

The rules always come first and whole; learned pairs follow one per line while they fit in `max_chars` (about 1,900
characters in all today). Order is stable for the same memory, so prompt caches stay warm. The card is advice for the
writer, not a gate: still run `lint.py --strict` on the result.

## Linter outside Hermes

```bash
python lint.py --text "Microsoftმა 5 სტატიები გამოაქვეყნა" --strict
python lint.py --file draft.md --mode social --summary
```

## Evals ($0)

`evals/tasks.json` has 121 tasks; `evals/score.py` scores answers offline. `evals/run_opencode.py --n 5` runs 20
of them through a free opencode model with and without KAeasy and writes `evals/RESULTS.md` (40 requests; it stops
when the free quota, shared with SiTech Shorts, is used up).

## Seed the memory

`python3 -m kaeasy.scripts.import_edits /root/sitech-shorts-lab/data/edits.jsonl` imports the language edits of
the Shorts review (with `KAEASY_DATA_DIR` set). Run it once per file.

## Develop

```bash
uv run --with pytest --with pyyaml python -m pytest -q
uv run --with ruff ruff check .
```

## Evals Benchmark

See [`evals/README.md`](evals/README.md) for the 121-task benchmark and zero-cost offline scoring utility:

```bash
# Inspect a task prompt, reference answer, and mistake checklist
uv run python evals/score.py --inspect news_001

# Score model output manually
uv run python evals/score.py --task news_001 --text "Microsoft-მა..."
```

See `AGENTS.md` for the rules of the repo (how to add a rule or an example without breaking anything).

## Credits

The linter and the first rules come from the SiTech fleet's `ge_ka_lint.py`, `GEORGIAN-STYLE.md` and the
`georgian-copy-quality` skill, plus the SiTech Shorts rulebook (K1-K22), `normalize_ka.py`, its lexicon and
review edits.

## Changelog

- **0.8.0**: Wave B. `stats.py` (per-channel gate and per-lane review counters in SQLite), `lessons.reverify()` (old lessons re-read against evidence; only evidence demotes or removes), `scripts/learned_sync.py` (learned data mirrored to `data/learned/`, committed and pushed automatically, patch version bumped per data release; see `CHANGELOG.md`).
- **0.7.2**: The name is written KAeasy (repo renamed to `sitechfromgeorgia/KAeasy`; the plugin id stays `kaeasy`).
- **0.7.1**: Louie's answers to the round-2 questions: `რამეთუ` (= `რადგან`) is correct; `მთასა და ბარს` is preferred, `მთას და ბარს` is not an error; `რაც არ უნდა მოხდეს` is preferred; `ფასები გაიზარდა` stays the news rule; `T` in acronyms stays `ტ`; `BOG` is read `საქართველოს ბანკი` and `GWP` `ჯივიპი`. `punctuation.md` notes that Edo's no-dash rule governs published copy.
- **0.7.0**: Round 2 of the book rules. The 187 cards left out of 0.6.0 were held back mostly because the books are old; Louie decided the books decide, so 138 were rechecked by Opus against the page images (132 kept) and 157 were written into the grammar, style and support references. Fixes found on the way: `არავინ იცის` and `არ იდარდო` were wrongly marked ❌ in `grammar-fixes.md`; `ნუ` takes the present or future, not the optative; native `-ძე` surnames truncate (`ჭელიძის`). New `wrong_form`: `ჩემს მიერ` → `ჩემ მიერ`; new advice: `ჩემსკენ` → `ჩემკენ`.
- **0.6.0**: Rules from four Georgian grammar books (Peikrishvili, Kvachadze, Chikobava, Khalvashi), in the writer's own words with the source. New references: `case-use`, `adjectives-pronouns`, `verb-forms`, `clauses`, `punctuation`, `particles-adverbs`. New checks: `wrong_form` (strict, exact forms from `data/wrong_forms.json`) and `dated_form` (advice). All 14 book-review points are decided (`docs/NEEDS-REVIEW.md`): the first is written `1-ლი`, whole hundreds `მე-100`, and `ორი ათას` keeps its nominative, all three strict; `ჩვენთაგანი` gets advice; `რომ` may be dropped after wish and necessity; subject-verb-object is a usual order. Speech now reads ordinals with case endings (`1-ლში`, `21-ეზე`).
- **0.5.3**: Added `negation` lint & auto-fix rule for `ვერცერთი`/`არცერთი` (inherent negation takes positive verb without `არ`/`ვერ`), `negation_split` warning for split spelling, grammar docs, and eval task `news_031`.
