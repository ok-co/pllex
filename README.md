# pllex

A Lean 4 layer for Polish statutes, on top of [Lexifina's corpus of Polish law](https://github.com/lexifina/poland-law) (part of [global-law](https://github.com/lexifina/global-law)).

Lexifina publishes one file per article, checked word by word against the Sejm's texts, with one commit per in-force version attributed to the amending act. The Constitution, the main codes, PIT, CIT and VAT with their history, the current text of about 1,600 statutes and 2,226 regulations, and `data/paths.json` are already there. Their tooling and history are [CC0](https://github.com/lexifina/poland-law/blob/main/LICENSE). Polish normative texts are not copyrighted (ustawa z dnia 4 lutego 1994 r. o prawie autorskim i prawach pokrewnych, art. 4 pkt 1 i 2). This repository does not copy that corpus. It reads a local checkout.

Lexifina already runs the mechanical detectors from global-law's [`vulnerabilities/scripts`](https://github.com/lexifina/global-law/tree/main/vulnerabilities/scripts), with Polish adjustments in [`poland-law/vulnerabilities`](https://github.com/lexifina/poland-law/tree/main/vulnerabilities): lapsed time limits, repeal gaps, same-day conflicts, retroactive dates, stale amounts, references to deleted provisions, references to repealed placeholders, and duplicate numbering. Those flags are theirs. This project does not reimplement them. What it adds is a citation graph aimed at formalisation, and a Lean schema for rules of the Kodeks pracy.

## Setup

Python 3.11 or newer, and [Lean 4](https://lean-lang.org/) v4.36.0 (`lean/lean-toolchain`). `tiktoken` is used only by the dry run.

```bash
pip install -e .
git clone --depth 1 https://github.com/lexifina/poland-law.git
export POLAND_LAW_ROOT=$PWD/poland-law
```

A depth-1 clone is enough for the text and the graph. Per-article amending acts live in older commits (`In-force:`, `Latest-amendment:`, `Affecting:`). Deepen the clone before expecting those:

```bash
git -C "$POLAND_LAW_ROOT" fetch --deepen=80
```

`ANTHROPIC_API_KEY` is required only for the live pilot. It is read from the environment. Nothing else looks for it.

## Import and reference graph

```bash
python -m pllex import          # reads $POLAND_LAW_ROOT, writes data/corpus/*.jsonl
python -m pllex refs            # data/graph/references.jsonl and stats.json
python -m pllex versions        # README stamp and, when history is present, commit trailers
```

Article files (`art-018-3a.md`, and `par-001.md` for regulations) become units. A superscript in the Lexifina text (`Art. 18³ᵃ`, `§ 1¹`) is stored as `18^3a` and `1^1`. Markdown list markers (`- 1)`, `  - a)`) become punkt and litera. The id looks like:

```text
pl:ustawa/1974/141/dzial/DRUGI/rozdzial/II/art/22/par/1^1/pkt/1/lit/a
```

`python -m pllex refs` resolves, with no model in the loop:

- `art. 22 § 1`, `art. 18[3a]`, `art. 18^3a`, `ust.`, `pkt`, `lit.`
- a bare `§` or `ust.` against the article that contains it
- `Kodeksu pracy`, `k.c.`, `k.p.c.` and the other code names in `src/pllex/refs.py`
- `ustawy z dnia 26 czerwca 1974 r.` by the date in the act's title

**Resolved** means the cited act was imported and the unit exists. **Dangling** means the act was imported and the unit is missing or marked `(uchylony)`. **Unresolved** means the act is not in the imported text. A dangling hit can be a parser miss. Lexifina's own count of references to deleted or repealed provisions is the one to read for that question; this graph is not a second audit of those flags.

`sample/` holds a few units. `data/` is gitignored.

## Kodeks pracy pilot

The model is Claude Sonnet 5.5 (`claude-sonnet-5-5`). The budget guard uses Anthropic's prices as published on 8 December 2026 ([Pricing](https://platform.claude.com/docs/en/about-claude/pricing)): $2 / MTok input, $2.50 / MTok for a 5-minute cache write, $0.10 / MTok for a cache read, $10 / MTok output.

The system prompt is sent with `cache_control: ephemeral`. Articles go three at a time. Every live response appends input, output, cache-write and cache-read tokens, and the dollars, to `data/formalize/calls.jsonl`. The next call is not started when the recorded spend, plus a conservative estimate of that call, would pass **$10**.

```bash
python -m pllex pilot --act kodeks-pracy --dry-run
python -m pllex pilot --act kodeks-pracy          # needs ANTHROPIC_API_KEY
python -m pllex check
python -m pllex lean
```

The dry run does not call the API and does not read the key. It counts input tokens with `tiktoken`'s `o200k_base` encoding, which is not Anthropic's tokenizer, so the count and the dollars are an **estimate**. It assumes 650 output tokens per article and that later calls hit the 5-minute cache. Neither assumption is a measurement. The live run replaces both with the API's usage object.

The chapters are Rozdział II *Umowa o pracę* of Dział drugi, articles 22–24, and Dział szósty *Czas pracy*. Repealed articles are skipped.

The model returns JSON. `src/pllex/lean_render.py` writes `lean/PlLex/Generated/Kp.lean`, so the model never emits Lean syntax. `lake build` compiles the schema, a hand-written conflict predicate, and the generated list.

### Lean schema

`lean/PlLex/Basic.lean` is one `Rule`: a deontic mode (`obligation`, `prohibition`, `permission`, `definition`, `empowerment`, `declaration`), actors, an action, conditions (`key` plus Polish text), exception citations, deadlines, citations, and a short quotation. The unit id is the link back to the article.

`lean/PlLex/Check.lean` defines `conflictsOn`: the same actor and the same condition key, with both an obligation and a prohibition. `src/pllex/consistency.py` runs that test on the generated rules and looks for cycles in exception citations. A hit is a candidate. The condition key is chosen by the model.

### Version of a rule

`python -m pllex versions` reads the Kodeks pracy README (`Tekst jednolity`, `stan na`) and, when git history contains them, the trailers `In-force`, `Latest-amendment` and `Affecting`. A shallow clone usually has only the tip commit, so the amending act for each article is absent until the clone is deepened. The README date is still recorded.

## Layout

```text
src/pllex/lexifina.py     Markdown articles to units
src/pllex/refs.py         citation extractor and resolver
src/pllex/formalize.py    Claude calls, $10 guard, dry run
src/pllex/versions.py     README stamp and commit trailers
src/pllex/lean_render.py  JSON rules to Lean
lean/PlLex/Basic.lean     the schema
```

`python -m pllex catalog` and `python -m pllex fetch` are the earlier Sejm ELI client. The edge filter rejects `GET /acts/search`, often rejects `GET /acts/DU`, and rejected year indexes from 1990 onward in the run that produced this repository. The Lexifina checkout replaces that path. The client is still here, with caching and backoff, for anyone who wants to retry the API.

## Limitations

- A depth-1 clone cannot attribute each article to the amending act. That attribution is in older commits.
- `§` and `ust.` with the same number are treated as one unit when only one of them exists.
- Code abbreviations (`k.p.`, `k.c.`) are bound to the act whose title contains that code's name. A citation of an act that was not imported is unresolved, not dangling.
- The dry-run dollar figure is an estimate. Only `data/formalize/calls.jsonl` from a live run is a measured cost.
- The Anthropic Batch API is not used. It is cheaper and asynchronous, and this command has to compile in the same run.
