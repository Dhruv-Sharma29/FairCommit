# FairCommit design

## 1. Problem

Contributor tables built from raw `git log` line counts mislead in iOS repos. Whoever adds files to the Xcode project, edits a storyboard, or bumps a dependency looks like the top contributor. Teams (student project groups especially) use these numbers to judge who did what, so the distortion matters.

**Who it's for:** small iOS teams and course project groups on GitHub who want a fair, automatic "who wrote what" table.

**Success looks like:** on a real team repo, FairCommit's per-person Swift line totals match a hand count from `git log --numstat` (after applying the same filters) exactly, and the ranking differs visibly from the unfiltered count.

## 2. Alternatives and why this is different

- Existing contributor-table Actions on the Marketplace: count commits or all lines, with no notion of generated files. *(Survey a few before v1 and list them here with links.)*
- GitHub's Insights → Contributors graph: counts all additions/deletions on the default branch, can't be filtered, can't go in the README.
- Running `git shortlog -sn` by hand: commits only, no line counts, not automated.

FairCommit's only claim to novelty is **iOS-aware filtering**. If that filtering doesn't change the ranking on real repos, the project has no reason to exist. Check that first (milestone 0).

## 3. Counting rules

Source of truth: `git log --numstat --use-mailmap -z` on the checked-out branch.

| Metric | Rule |
|---|---|
| Commits | Non-merge commits per author (merges only if `include-merges: true`) |
| Swift + / Swift − | Sum of numstat added/removed for `*.swift` files not matching any exclude pattern |
| Files touched | Distinct non-excluded paths the author changed (any file type) |

Edge cases to handle:

- **Binary files:** numstat prints `-` for added/removed. Count them as touched, 0 lines.
- **Renames:** with rename detection, numstat prints `old => new` path forms. Use `-z` so paths come out unambiguous, or pass `--no-renames` and accept that a rename counts as delete + add. Pick one and document it.
- **Generated Swift:** default excludes should cover common SwiftGen/R.swift output paths (`**/Generated/**`, `*.generated.swift`, `R.generated.swift`). Users add their own via `exclude`.
- **Bots:** skip authors matching `ignore-authors` (default `*[bot]`).
- **Identity:** `.mailmap` merges one person's multiple emails. Group by mailmapped email, display the mailmapped name.
- **Co-authors:** `Co-authored-by:` trailers are ignored in v1 (see open questions).

### Default excludes

```
**/*.xcodeproj/**
**/*.xcworkspace/**
**/*.storyboard
**/*.xib
**/*.xcassets/**
Pods/**
Carthage/**
**/Package.resolved
Podfile.lock
**/Generated/**
**/*.generated.swift
```

## 4. Architecture

Composite action, no build step, runs on `ubuntu-latest`.

```
action.yml              inputs, then one step that runs the script
scripts/faircommit.py   reads git log, filters, aggregates, rewrites README
tests/                  fixture repo built by a script + expected table
.github/workflows/      CI: run tests, and dogfood the action on this repo
```

Script language: **Python 3, stdlib only** (preinstalled on Ubuntu runners; `fnmatch`/`pathlib` handle globs, `subprocess` runs git). Bash + awk would work but glob matching and table formatting get ugly fast.

Flow:

1. Validate `fetch-depth`: if `git rev-parse --is-shallow-repository` is `true`, fail with a clear message.
2. Run `git log`, parse, filter, aggregate.
3. Render a Markdown table, sorted by Swift lines changed (decide: added only, or added + removed?).
4. Replace the text between the README markers. If the markers are missing, fail with a message.
5. If the README is unchanged, exit without committing. Otherwise commit as `github-actions[bot]` and push.

## 5. Failure modes

| Failure | Symptom | Handling |
|---|---|---|
| Shallow clone | Totals far too low | Detect and fail (step 1) |
| Branch protection | Push rejected | Document: use a PR-based flow or an allowed bot; offer an output-only mode (`commit: false`) |
| Infinite loop | Bot commit triggers the workflow again | Bot commit doesn't change the table on the rerun, so no second commit. Also add `[skip ci]` to the message |
| Squash merges | Commit counts low | Document; line counts are still correct |
| Missing markers | Nothing written | Fail loudly |
| Huge history | Slow parse | Measure on a large repo before optimizing |

## 6. Validation plan

1. **Fixture test:** a script builds a throwaway repo with known commits (Swift edits, a pbxproj edit, a storyboard edit, a bot commit, two emails + `.mailmap`). Assert the exact table.
2. **Hand check on a real repo:** run on KeepKram, then compute two authors' totals by hand with `git log --numstat --author=...` and the same filters. Numbers must match exactly.
3. **Before/after:** record the ranking with and without filtering on 2–3 real iOS repos. This is the evidence that the project is useful.

## 7. Milestones

0. **Evidence:** run raw vs filtered numstat by hand on 2–3 iOS repos. Does the ranking change? If not, stop or rethink.
1. Script works locally: `python3 scripts/faircommit.py` prints the table.
2. Fixture test passes.
3. README marker rewrite + no-op when unchanged.
4. `action.yml` + dogfood workflow on this repo.
5. Hand check against KeepKram.
6. Tag `v1`, publish to Marketplace.

## 8. Open questions

- Sort by Swift lines added, added + removed, or net?
- Credit `Co-authored-by:` trailers (common after squash merges)?
- Count Objective-C (`*.m`, `*.h`) too, behind an input?
- Should the table show percentages?
