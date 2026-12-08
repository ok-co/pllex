# Report

## Live pilot results (measured, 8 December 2026)

Run from a local box with `python -m pllex pilot --act kodeks-pracy` against a depth-1 checkout of lexifina/poland-law. Model `claude-sonnet-5-5`. Budget guard: `BUDGET_USD = 10.0`, checked before every call (stop at spent ≥ $9.95, or when spent plus 1.35 × the last per-article cost would pass $10), never raised. Every call's usage is appended to `data/formalize/calls.jsonl` (copy in `results/`). Per-call prompts and raw responses are in `results/prompts/`. The raw logs of the run are in `logs/`.

Prices (verified against the Anthropic Pricing page, https://platform.claude.com/docs/en/about-claude/pricing, on 8 December 2026, and equal to `src/pllex/pricing.py`): Sonnet 5.5 input $2 / MTok, 5-minute cache write $2.50, cache read $0.10, output $10. The Batch API is 50% off both input and output (same page).

### Cost

The dry run gave $0.7367 for 102 articles (34 calls), as expected. The live run cost **$1.3928**, which is 1.89 times the estimate.

| | Tokens | USD |
| --- | ---: | ---: |
| Input (uncached) | 69,592 | 0.1392 |
| Cache write (5 min) | 578 | 0.0014 |
| Cache read | 23,120 | 0.0023 |
| Output | 124,981 | 1.2498 |
| **Total** | | **1.3928** |

91% of the money is output. 41 calls: 34 first-pass calls ($1.1162, 100,081 output tokens, 981 per article) and 7 repair calls ($0.2765). The estimate assumed 650 output tokens per article. The measured figure is 1,225 per article including repairs (981 without). Polish and the Lean-oriented JSON are token-heavy, and a rule has about 11 fields.

Measured cost per article: **$0.013654** (with repairs), **$0.010943** (first pass only, which is what the parser fix below should give). The estimate was $0.00723.

The 7 repairs were needed because in 7 of 34 calls the model returned one JSON object per line instead of one array. `_extract_json` took the text from the first `[` to the last `]` and failed with "Extra data". The repair re-sent the whole prompt each time. All 7 repairs succeeded. Peak single call: $0.082 and 7,411 output tokens. No call hit `max_tokens`. Prompt caching engaged for 40 of 41 calls but only saves $0.002, because the system prompt is 578 tokens.

### Coverage and compilation

| | |
| --- | ---: |
| Articles attempted | 102 |
| Articles with at least one rule | 102 (100%) |
| Rules | 350 (3.4 per article, 1 to 12) |
| Deontic mix | 115 obligation, 95 declaration, 83 permission, 32 prohibition, 21 definition, 4 empowerment |
| Rules with at least one condition | 262 |
| Rules with a deadline | 71 |
| Exception citations | 49 |
| Citations (`citations` field) | 447, none resolved to a unit (`target := none` everywhere) |
| `lake build` of the generated `Kp.lean` (350 rules) | **success, 10/10 jobs, 100% compile** |
| Source quotation found verbatim in its own article | 346 / 350 (98.9%); the other 4 are quotations shortened with "…", or joined across paragraphs |

100% compile is a weak result. The Lean file is a list of data literals in a fixed schema, and the renderer escapes strings, so it type-checks by construction. It shows the JSON is well formed. It does not show that the law was captured correctly. The strongest automated fidelity signal is the 98.9% verbatim-quote match (the model did not invent text), and it does not tell whether the rule's action or actor is right.

### Consistency check

`python -m pllex check`: **0 conflicts, 0 exception cycles** over 350 rules. That is the expected result for this check, and it says almost nothing about the Kodeks pracy. `conflictsOn` needs the same actor, the same model-chosen condition key, an obligation and a prohibition, and similar action text. Condition keys are mostly unique (the most common key appears 4 times). The `conditions` of one rule are a flat list with no and/or. Art. 148 is a list of alternative groups, but it is written as 5 keys that read as all required (`harmful_factors_exceeded`, `pregnant_employee`, `child_under_4_care`, ...). Citations are not resolved to units, so exception cycles can only be found through article numbers. As built, the check cannot find real contradictions. It needs a normalised condition vocabulary, and resolved citations.

### Spot check against the Polish text (8 articles)

Judged by reading the Polish source next to the rules (`scripts/show.py`).

| Art. | Verdict | Notes |
| --- | --- | --- |
| 22 | Faithful, 1 small flaw | 6 rules. § 1 (definition), § 1¹ ("bez względu na nazwę zawartej przez strony umowy"), § 1² (prohibition of replacing a contract with a civil-law one), § 2, § 3 are all right. § 1² gets actors employer and employee, which the statute does not name. |
| 29 | Faithful but lossy, actor errors | 12 rules. § 3 information duties of the employer ("nie później niż w terminie 7 dni od dnia dopuszczenia pracownika do pracy") are right. Several long lists are collapsed into one rule ("...and other listed matters"). "Conclude the contract in writing" has actors `employer, employee`; § 2 binds the employer. |
| 45 | Faithful, 1 mislabel | The court's powers are correct ("sąd pracy ... orzeka o bezskuteczności wypowiedzenia"). § 3 is encoded as a `prohibition` on the court ("may not refuse reinstatement") with the exception cited as `art. 41[1]`, which is the statute's own "chyba że ... art. 41[1]". It is a restriction of a permission, not a clean prohibition. |
| 55 | Mostly faithful, 1 miss | "Pracownik może rozwiązać umowę o pracę bez wypowiedzenia, jeżeli zostanie wydane orzeczenie lekarskie..." becomes a permission with 2 conditions. § 2 "powinno nastąpić na piśmie" is turned into an `obligation` of the employee. The cross-reference "Przepis art. 52 § 2 stosuje się odpowiednio" (a time limit on the statement) is not captured as a rule or a citation. |
| 128 | Faithful | 4 definitions (working time, shift work, managers, doba and tydzień) match. The actor field is noise in definitions (`employee` for "shift work"). |
| 129 | Faithful, 1 structural gap | § 1's limit of 8 h per day and 40 h per week is correct, and its exceptions "art. 135-138, 143 i 144" are captured as `exceptions`. § 4 ("Pracodawca nie ma obowiązku sporządzania rozkładu") is a `permission` to not prepare a schedule, and the duty it is an exception to is not a rule of its own. The 1-week notice of § 3 is captured as a deadline. |
| 148 | Faithful in content, wrong logic | Three alternative groups of employees are joined in one prohibition and 5 flat condition keys, which a checker would read as all-of. Also `no_employee_consent` as a condition of "bez ich zgody" is right. |
| 151 | Mostly faithful, 2 flaws | Overtime definition, the two permitted cases, the 150-hour cap with exception `§ 4`, and the part-time supplement are captured. The overtime definition is assigned actor `employee` and written as "define overtime". The cap's `deadlines` field holds "150 godzin w roku kalendarzowym", which is a quantity limit, not a deadline. |

Short examples. Art. 129 § 3 source "Pracodawca przekazuje pracownikowi rozkład czasu pracy co najmniej na 1 tydzień przed rozpoczęciem pracy" becomes `obligation / employer / "Give the employee the working time schedule before work begins in the period it covers" / deadline "at least 1 week before the start of work in the schedule period"`. That one is exact. Art. 151^9 § 1 "Dniami wolnymi od pracy są niedziele i święta" becomes a `definition` with an empty actors list, which is fine. Art. 29 § 3 pkt 1 information duty has a correct 7-day deadline but the model merged a long list of items into one clause.

Overall: no invented duties or permissions were found in the 8 articles. The text is conserved. The recurrent problems are in structure: wrong or padded `actors`, flat conditions with no and/or, lists of items merged into one rule, "deadlines" used for quantity limits, and no resolved citations. A human or a second model pass is needed before any rule is trusted as a formal statement. This is a spot check of 8 of 102 articles, not a measured accuracy.

### Reference graph on the full corpus

`python -m pllex refs` ran on all 17,058 acts. It took over an hour of CPU (single process), which does not scale well. 522,442 references: 263,914 resolved (50.5%), 156,458 dangling (30.0%), 102,070 unresolved (19.5%). The "dangling" bucket is dominated by `missing_unit` (154,861) and is likely largely parser misses, not errors in the law, as the code warns. For the Kodeks pracy as source: 895 resolved, 34 dangling (mainly references to repealed articles), 71 unresolved, out of 1,000. The graph is useful for the Kodeks pracy and noisy elsewhere.

### Recalculated projection (from the measured per-article cost)

Counts as before: indexed statutes with the codes 28,280 articles; plus the Constitution 28,523; plus regulations 51,229 provisions in total (28,523 + 22,706 `par` units).

| Scope | Provisions | Old estimate | Measured rate, with repairs ($0.01365) | Parser fixed, first pass only ($0.01094) | Same, Batch API (50% off) |
| --- | ---: | ---: | ---: | ---: | ---: |
| (a) indexed ustawy incl. codes | 28,280 | $204 | **$386** | **$309** | $155 |
| (a′) plus Constitution | 28,523 | $206 | $389 | $312 | $156 |
| (b) plus indexed regulations | 51,229 | $370 | **$700** | **$561** | $280 |

Caveats. This is a linear extrapolation with the assumption that every provision costs what a Kodeks pracy article in this pilot did. The pilot articles average 928 characters. All ustawa articles in the corpus average 1,135 characters (median 375, a long tail), and a regulation `par` unit averages 182 characters. Scaling by characters instead gives a statute figure higher than the flat one (about $378 to $472 for (a)) and a much lower figure for the regulations (about $60 for the 22,706 extra `par` units, so (b) about $426 to $537). The chapters formalised here (contract of employment and working time) are rule-dense, so a flat per-article rate may be high for definitions-heavy or amending acts and low for long ones. The projections ignore the quality fixes the spot check calls for (condition vocabulary, citation targets, a review pass), which would add calls. Plan for roughly $300 to $700 for a first pass over everything, or about half of that through the Batch API, and treat any larger figure as a function of what the second pass costs. Nothing beyond the pilot was run.

### Code changes made in this run

- `src/pllex/formalize.py`, `_extract_json`: if the text has no valid single array, it now accepts a run of JSON objects (`raw_decode`). This is the 7-of-34 parse failure above. The pilot's own 7 repairs ran with the old parser. The new one was checked on one of the stored failing responses (it returns the 3 articles). `pytest` still passes (11). The budget guard, the cap and the prices were not touched.
- Added `scripts/analyze.py` (quote-match and coverage figures) and `scripts/show.py` (article text next to its rules). Added `results/` (copies of the run's logs; `data/` is gitignored).

---

The corpus is a checkout of [lexifina/poland-law](https://github.com/lexifina/poland-law) at commit `ed6ec71c5c` (8 December 2026, "Sprawdzenie 2026-12-08"). Lexifina's tooling and history are CC0. The words are the official text. This project does not reimplement the detectors in [poland-law/vulnerabilities](https://github.com/lexifina/poland-law/tree/main/vulnerabilities) or [global-law/vulnerabilities/scripts](https://github.com/lexifina/global-law/tree/main/vulnerabilities/scripts). Those already flag lapsed time limits, repeal gaps, same-day conflicts, retroactive dates, stale amounts, references to deleted provisions, references to repealed placeholders, and duplicate numbering. On their 16 November 2026 run they raised 1,028 flags; after review, none of the 18 that survived was a mistake in Polish law, and one likely drafting mistake (Kodeks spółek handlowych art. 594 still punishing failure to keep the share register book under the repealed art. 341) was found by reading. The graph below is a separate citation index for the Lean pilot, not a second audit of those flags.

The Sejm ELI API was not used for the corpus. An earlier attempt is described under "API limits" so the client that is still in the tree has a recorded bound.

## Corpus

`python -m pllex import` read every folder of the form `<kind>/<year>/<number>` that contains `art-*.md` or `par-*.md`.

| | Measured |
| --- | ---: |
| Act folders imported | 17,058 |
| Units | 625,621 |
| Articles (`art`) | 74,957 |
| Paragraphs (`par`, including `§` inside articles and regulation paragraphs) | 76,283 |

Lexifina's own indexes, in the same checkout:

| Index | Rows |
| --- | ---: |
| `data/ustawy.csv` | 1,600 |
| `data/rozporzadzenia.csv` | 2,226 |
| `data/paths.json` folders | 3,835 |

Of the `paths.json` folders, 3,750 were imported (they have provision files). 85 were not: they have no `art-` or `par-` file. Among the imported indexed folders:

| Kind | Folders | Articles | Paragraph units |
| --- | ---: | ---: | ---: |
| ustawa (includes the codes) | 1,523 | 28,280 | 14,067 |
| konstytucja | 1 | 243 | 0 |
| rozporzadzenie | 2,226 | 0 | 22,706 |

1,515 of the 1,600 csv statutes were imported, with 21,108 articles. The other 85 csv rows are the folders with no provision file. The eight ustawa folders that are in `paths.json` but not in `ustawy.csv` are the codes and similar acts kept outside that table; together with the 1,515 they make the 28,280 articles. The checkout also contains 13,308 further folders with provision files that are not in `paths.json` (older texts still in the tree). Those are in the 17,058.

Kodeks pracy is `ustawa/1974/141`, official ELI `DU/1974/141`. The README in the checkout says the unified text is Dz.U. 2026 poz. 1245, current as of 2026-07-08. The import produced 502 article units and 979 paragraph units for that act. Lexifina has 483 `art-*.md` files there; the extra article units are repealed ranges named in chapter headings, such as "(zawierający art. 19-21 - uchylony)", stored as repealed placeholders.

The clone is shallow. `python -m pllex versions` therefore does not see `Latest-amendment` or `Affecting` trailers. Those trailers are how Lexifina attributes a change to an amending act. A deepened clone (`git fetch --deepen`) is what makes per-article amending acts available. The act-level date above is read from the README, which the shallow tree does contain.

The GitHub history of `ustawa/1974/141`, read from the API while this report was written (commit `79cb384698496632b0ff4f6f0a7f01341731eeb9`), is the consolidation "Kodeks pracy: tekst jednolity Dz.U. 2026 poz. 1245". Its trailers say `In-force: 2026-07-08`, `Latest-amendment: DU/2026/473`, and list the articles that consolidation changed. That commit is not in the depth-1 clone, so the importer did not attach those article ids by itself.

## Reference graph

`python -m pllex refs` walks the imported units. A citation of `art. N` (with optional `§`, `ust.`, `pkt`, `lit.`) that names an imported act is **resolved** when the unit exists, and **dangling** when that act was imported and the unit is missing or marked repealed. A bare `§` or `pkt` that does not match the article it sits in is **unresolved** (`relative_not_in_this_unit`), not dangling: it is usually a citation of some other article's subdivision. An act that was not imported is unresolved.

Measured on the 17,058 imported folders (625,621 units):

| | Count |
| --- | ---: |
| References | 522,442 |
| Resolved | 263,946 (50.5%) |
| Unresolved | 102,041 |
| Dangling | 156,455 |

Units by kind: 74,957 articles, 149,160 ustępy, 76,283 paragrafy, 233,381 punkty, 84,199 litery, 1 tiret, 742 działy, 6,144 rozdziały, 427 oddziały, 80 części, 17 ksiąg, 219 tytuły.

Resolved citations break down as 168,837 relative (`§` / `ust.` inside the same article), 83,721 intra-act `art.` citations, 8,447 code-name aliases, and 2,941 mentions of a code with no article number. Unresolved citations are 54,327 relative subdivisions that are not in the current article, 43,086 articles whose act was not in the catalog (`art. N`, `art. N ust. N`, and `art. N pkt N` are the most common shapes), 4,627 EU instruments (`dyrektywy` and the like), and 1 bad date. Dangling citations are 154,861 missing units and 1,594 repealed units.

The missing-unit count is dominated by a regulation or short act saying `art. 10` or `art. 124 § 2` with no statute name in the window, which the resolver treats as internal. Those are not, by themselves, evidence that a provision was repealed. Lexifina's detectors, which refuse a reference when another act's name follows it, are the careful count: 2 references to deleted provisions and 37 to repealed placeholders in their November 2026 run.

Inside the Kodeks pracy alone the same pass is much tighter: 1,000 citations, 895 resolved (89.5%), 71 unresolved, 34 dangling. The dangling ones are repealed ranges the consolidation still names, for example `art. 19-21` and `art. 67[1]`–`art. 67[4]`, plus `art. 12`. Those match chapter notes such as "(zawierający art. 19-21 - uchylony)". A few of the range expansions are parser artefacts: `art. 67[1]-67` was read as `67^1` through `67^4` rather than a span ending at article 67. That is a parser error, and it is labelled as one.

## Kodeks pracy pilot (dry run; see "Live pilot results" above for measured numbers)

The live call was not made. `ANTHROPIC_API_KEY` is not in this environment, by design. The pipeline is `python -m pllex pilot --act kodeks-pracy`. It reads the key from the environment, sends the cached system prompt, batches three articles per call, logs input, output, cache-write and cache-read tokens to `data/formalize/calls.jsonl`, and stops before a further call would take the recorded spend past **$10**. `--dry-run` does not call the API and does not read the key.

The dry run, on the imported Kodeks pracy, selected **102 articles**: Dział drugi, Rozdział I, articles 22–24; Rozdział II, *Umowa o pracę*; and Dział szósty, *Czas pracy*. Repealed articles are skipped.

Model intended for the live run: `claude-sonnet-5-5`. Prices, from Anthropic's pricing page on 8 December 2026, <https://platform.claude.com/docs/en/about-claude/pricing>:

| | USD per million tokens |
| --- | ---: |
| Input | 2 |
| 5-minute cache write | 2.50 |
| Cache read | 0.10 |
| Output | 10 |

Input tokens were counted with `tiktoken` encoding `o200k_base`. That is not Anthropic's tokenizer. Output is not measured: the estimate assumes **650 output tokens per article**. Cache reads assume every call after the first hits the 5-minute cache. All three of those are estimates, not measurements.

| | Estimate |
| --- | ---: |
| System prompt | 389 tokens |
| Fresh input (user messages) | 36,112 tokens |
| Cache write | 389 tokens |
| Cache read | 12,837 tokens |
| Assumed output | 66,300 tokens |
| Estimated cost | **$0.74** |
| Input-only estimate (output assumed to be zero) | $0.07 |
| Articles that fit under $10 | 102 of 102 |

$0.74 is under the cap, so the estimate says the selected 102 articles can be formalised in one live run. If the model's answers are several times longer than 650 tokens, the guard still stops at $10 of **measured** API spend. No live token counts exist yet, so there is no measured dollar cost and no compile rate for generated rules. The schema and the conflict predicate do compile: `lake build` in `lean/` succeeded on Lean 4.36.0 with an empty `kpRules` list. Spot-checks of model output, and the conflict and cycle checks, run only after a live `pilot` followed by `python -m pllex check`.

## Projected cost (original estimate, superseded by the measured projection above)

The per-article rate used here is the dry-run estimate for these 102 Kodeks pracy articles ($0.7367 / 102 ≈ $0.00723), scaled by the same user-token density (36,112 / 102 input tokens per article) and the same assumed 650 output tokens. Kodeks pracy articles in these chapters are not a random statute article. Treating every other provision as the same size is an **estimate**. Cache overhead of the system prompt is included and is negligible at this scale.

| Scope | Provisions (measured) | Estimated cost |
| --- | ---: | ---: |
| (a) Indexed ustawy, including the codes | 28,280 articles | $204 |
| (a′) Those plus the Constitution | 28,523 articles | $206 |
| (b) (a′) plus indexed regulations | 22,706 further paragraph units (51,229 provisions) | $370 |

(a) is the 1,523 `paths.json` ustawa folders, which is Lexifina's current-statute index including the codes, not the 13,308 extra historical folders. (b) adds the 2,226 indexed regulations, counting each `par-*.md` as one provision of the same estimated cost as a Kodeks pracy article. That equivalence is an assumption. The 85 indexed folders with no provision file contribute nothing to the count. A live run's `calls.jsonl` would replace the $0.00723 rate with a measured one.

## API limits (not used for this corpus)

The Sejm edge filter, from this environment, rejected `GET /acts/search` (so `inForce=1` cannot be used), rejected `GET /acts/DU` on the retries we made, and after a successful walk of 1918–1989 rejected `GET /acts/DU/1990`, `/1991` and `/1992`. The client stopped rather than request 1993–2026. Details by ISAP address and consolidated PDFs did answer. Year indexes are cached. Rejections are not. The Lexifina checkout is the source of the numbers above.

## GitHub

Pushing `main` to https://github.com/ok-co/lex-lean-pl failed:

```text
fatal: could not read Username for 'https://github.com': No such device or address
```

No credential was invented or substituted. The commits are on the Origin remote for this run.
