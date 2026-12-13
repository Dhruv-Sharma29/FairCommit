# FairCommit design

## 1. Problem

Contributor tables built from raw `git log` line counts mislead in iOS repos. Whoever adds files to the Xcode project, edits a storyboard, or bumps a dependency looks like the top contributor. Teams (student project groups especially) use these numbers to judge who did what, so the distortion matters.

The same happens in other ecosystems with lockfiles, build output and vendored code, which is why presets were added later (section 3).

**Who it's for:** small teams and course project groups on GitHub who want a fair, automatic "who wrote what" table. iOS first; Android, web, Python, Go and Rust through presets.

**Success looks like:** per-person line totals that match an independent hand count exactly, and a ranking that differs from the unfiltered count on real multi-author repos.

## 2. Alternatives and why this is different

- Existing contributor Actions. Surveyed 2026-12-12 by reading each project's README and, for metrics, its plugin source. Star counts are from that day:

  | Project | What it shows | Basis |
  |---|---|---|
  | [akhilmhdh/contributors-readme-action](https://github.com/akhilmhdh/contributors-readme-action) (209★) | Avatar grid in the README | GitHub's contributor API |
  | [jaywcjlove/github-action-contributors](https://github.com/jaywcjlove/github-action-contributors) (48★) | Contributor image | GitHub's list-contributors API (commit counts) |
  | [wow-actions/contributors-list](https://github.com/wow-actions/contributors-list) (59★) | `contributors.svg`, optionally sorted by contributions | Same API |
  | [lowlighter/metrics](https://github.com/lowlighter/metrics) (17.5k★) | `contributors` plugin; optional categories group people by which file globs they touched. `lines` plugin: lines changed across repositories | Git and the API. Categories record who touched files, not how many lines |
  | [all-contributors](https://github.com/all-contributors/allcontributors.org) (8.1k★) | Contribution types (code, docs, design…) that people add by hand | No counting |

  None of the five shows per-person line counts filtered by file type and generated or vendored noise. This survey is not exhaustive.
- GitHub's Insights → Contributors graph counts all additions and deletions on the default branch. It can't be filtered and can't go in the README.
- `git shortlog -sn` by hand: commits only, no line counts, not automated.

FairCommit's only claim to novelty is **ecosystem-aware filtering**, iOS first: counting by file type plus a per-ecosystem noise list, each checked against a hand count on a real repo.

## 3. Counting rules (as built)

Two `git log` passes over `HEAD`, both with `--use-mailmap`, `--no-merges` (unless `include-merges`) and `--since`:

1. **Commits:** `--format=%aN%x1f%aE` over all files. A commit that only touches the Xcode project still counts as a commit.
2. **Lines:** `--full-history -M --numstat -z` limited by pathspec `. :(glob,exclude)<pattern>...`. Git applies the exclude globs itself, so pattern semantics are git's (`**/` matches zero or more directories, `*` doesn't cross `/`). No custom glob code. With default excludes on, the pathspec also has `:(exclude,attr:linguist-generated)` and `:(exclude,attr:linguist-vendored)`, each in its bare and `=true` form, so files the repo's `.gitattributes` marks as generated or vendored are skipped by git too.

| Metric | Rule |
|---|---|
| Commits | Commits per person from pass 1 |
| Swift + / − | numstat added/removed for non-excluded paths ending in one of `extensions` (default `.swift`) |
| Files touched | Distinct non-excluded paths from pass 2, any type |

Decisions:

- **Sort:** by lines added, then commits, then name. Added rather than added + removed, so a big deletion doesn't outrank writing code.
- **Renames:** detected (`-M`). The new path is credited with only the lines that changed. `--no-renames` would count a moved file in full, which is the kind of inflation this tool exists to remove.
- **Binary files:** numstat prints `-`; counted as touched, 0 lines.
- **Identity:** grouped by mailmapped email (lowercased). The name shown is the most recent one used with that email. Emails never appear in the table.
- **Bots:** any name ending in `[bot]`, or an email containing `[bot]@`, is always skipped. That's a suffix check, not an fnmatch glob, because in fnmatch `*[bot]` is a character class matching any name ending in b, o or t.
- **`since`:** a bare `YYYY-MM-DD` becomes `YYYY-MM-DD 00:00:00`. Git otherwise fills in the *current* time of day, so the same input would give different results depending on when the job ran. The fixture test caught this.
- **Extensions:** added after the hand check showed a real repo with 9.6k lines of JS that a Swift-only count drops. It also covers Objective-C (`.swift .m .h`).
- **`.gitattributes` markers:** the repo's own `linguist-generated` / `linguist-vendored` attributes are honoured, the markers GitHub's language bar uses. A bare attribute is "set" while `=true` is a value, so both spellings are listed; `=false` matches neither and stays counted. Git reads the attributes from the checked-out tree and applies today's rules to all of history.
- **`--full-history` on the lines pass:** with a pathspec, `git log` simplifies history. At a merge whose tree matches one parent, it follows only that parent and drops commits that exist only on the other side. The real-repo check on `pallets/click` caught this: 9 commits and 1,184 Python lines were missing. The commits pass has no pathspec, so it was never affected. `test_side_branch_hidden_by_history_simplification_still_counts` covers it.
- **Presets:** `PRESETS` in the script maps each ecosystem to a label, extensions and excludes. `preset` (default `ios`) takes space-separated names; extensions and excludes are unioned in order. A user's `extensions` replaces the preset's file types but keeps its excludes. `default-excludes: false` drops the preset's excludes and the `.gitattributes` markers. The column label is the preset's (`Swift`, `Kotlin/Java`, `JS/TS`, `Python`, `Go`, `Rust`) for one preset whose extensions weren't changed, otherwise `Code`. That keeps an explicit `extensions: .swift` reading "Swift", as it did before presets. Android's label is `Kotlin/Java` rather than the spec's `Kotlin`, because it counts `.java` too.
- **Preset open questions, decided:** Django `migrations/` stay counted (people edit them, and no checked repo needed it). `*.d.ts` stays counted (often handwritten). Go's `// Code generated ... DO NOT EDIT.` header is invisible to a path filter, so the README points to `linguist-generated`. `.kts` stays out of android (build config, and the checked repo had none). `uv.lock` was added to python after `pallets/click` turned out to commit one.
- **Co-authors (`co-authors: true`, off by default):** each `Co-authored-by:` person gets the commit and an even share of its lines. Any remainder goes to the first people listed, author first, so totals stay exact. A split rather than full credit because full credit would make the shares add up to more than 100% and the footer total wrong. Trailers are run through `git check-mailmap`, since `%aN`/`%aE` don't mailmap them. The author repeated as a co-author, duplicates and bots are dropped. Off by default so `@v1` users' numbers don't change.
- **`.git-blame-ignore-revs`:** commits listed there (mass reformats) still count as commits but add no lines or files. Entries need 7+ hex digits, so a short typo can't match many commits by prefix. Tied to `default-excludes`, like the `.gitattributes` markers.
- **Job summary:** the table is appended to `$GITHUB_STEP_SUMMARY`, so it shows on the run page even when nothing is committed.
- **v1.2.0 features** (spec: [spec-v1.2.md](spec-v1.2.md)). The roadmap's six releases shipped together:
  - **Files** counts code files only, so it agrees with the line columns. The only change in existing numbers.
  - **Duplicate warnings** group rows by casefolded name and by GitHub login, ignoring case. Overlapping groups are merged, so one person gets one warning. The login part caught "Edward G" and "Edward Girling" on `pallets/click`, the same account under different names. Rows are never merged.
  - **Tests column** uses a third `git log` pass limited to the test globs, so git matches globs exactly as in the line count. Python's fnmatch treats `**` differently.
  - **Still in code** runs `git blame -w -M -C` per file, in a thread pool sized at 2 per CPU. blame applies `.mailmap`, checked on git 2.54. It stops on any unresolvable or abbreviated hash in an ignore file, so FairCommit writes resolved full hashes to its own file in `.git/`.
  - **Reviews** use GraphQL `reviews(first: 50)`. Cost is about PRs × 50 / 100 points, so ~0.5 points per PR against `GITHUB_TOKEN`'s 1,000 points per hour per repository (GitHub docs, 2026-12-13). `latestReviews` would be cheaper, but it undercounted on `pallets/click` (davidism 22 instead of 24). PRs are ordered by last update; paging stops once a page's oldest update is before `since`, because a PR can't be merged after its last update. Any submitted review counts, comment-only included.
  - **PR comment** uses `HEAD^1..HEAD^2` on the PR merge commit, and finds its own comment by a hidden marker on a comment whose author is a bot (v1.2.1: a person's pasted copy was matched before). It turns off `surviving` and `reviews`, which cover the whole repo (v1.2.1). On GitHub, `contents: read` plus `pull-requests: write` was enough. The comment's author is the token's owner (`github-actions`), so the heading names FairCommit.
- **Ranking by lines added (decided):** removed lines stay visible but don't affect rank or share. If they did, `git rm` on a big folder would be the cheapest way to climb the table. Refactoring and reviewing show up through "Still in code" and "Reviews" instead.
- **Known limit, renames out of excluded folders:** git applies the pathspec before rename detection, so a file moved out of an excluded folder looks newly added and counts in full. Found on `moment/moment` (`qunit.js`, 1,417 lines, 0.16% of the total). Fixing it would mean matching globs in Python instead of git, so it's documented instead.

Default excludes are in `DEFAULT_EXCLUDES` in [scripts/faircommit.py](../scripts/faircommit.py). The extension filter already drops pbxproj and storyboards from the line counts, so the excludes matter most for **vendored and generated Swift** (Pods, Carthage, `.build`, SourcePackages, SwiftGen/R.swift output) and for the files-touched column.

## 4. Architecture

```
action.yml                 composite action: run script, then commit + push if changed
scripts/faircommit.py      Python 3.9+, stdlib only (git, parse, render, README rewrite)
tests/test_faircommit.py   unittest; builds a fixture repo with known history
.github/workflows/test.yml CI: unit tests + run the action on this repo with commit: false
```

Flow:

1. Fail if `git rev-parse --is-shallow-repository` is `true`.
2. Two log passes, aggregate, render a Markdown table.
3. Replace the text between `<!-- start -->` and `<!-- end -->`. Missing markers fail the run.
4. Write `changed=true|false` to `$GITHUB_OUTPUT`.
5. If changed and `commit: true`: commit as `github-actions[bot]`, push to `HEAD:$GITHUB_REF`.

Inputs reach the script through `env:` only, never interpolated into the shell, so a hostile input value can't inject commands.

### Table design

GitHub strips CSS from READMEs, so the layout uses only what survives sanitizing: an `<a><img></a>` avatar (32 px, from `github.com/<login>.png`), bold names linked to profiles, `+added / −removed` with thousands separators, and a 10-cell share bar in a code span so it stays monospaced. The bar is `█` on a `▁` track; `░` looked speckled in both themes when compared in GitHub's own renderer. The avatar `<img>` is wrapped in a profile link because GitHub otherwise links a bare image to the image file. The footer has totals but **no timestamp**, so the table changes only when the numbers do.

Logins come from `noreply` emails without any network call, otherwise from `GET /repos/{repo}/commits?author=<email>` with the workflow token, for displayed rows only. Anyone without a login, including after an API failure, gets GitHub's `ghost` placeholder avatar, so the column has no gaps, and the run never fails because of it. Names are HTML- and Markdown-escaped, because anyone can set their git author name in a PR.

## 5. Failure modes

| Failure | Handling |
|---|---|
| Shallow clone | Detected; run fails with "set fetch-depth: 0" |
| Branch protection | Push rejected by GitHub ("Changes must be made through a pull request"); run fails with a FairCommit hint to use `commit: false`. Tested |
| Workflow loop | The rerun after the bot commit produces the same table, so `changed=false` and nothing is committed. `[skip ci]` in the message as well. Tested |
| Squash merges | Commit counts low; lines correct. Documented |
| Missing markers | Run fails with the expected marker text. Tested |
| Concurrent push | Bot push rejected; next run catches up. Documented |
| `pull_request` events | The first `v1` tried to push to `refs/pull/N/merge` and failed ("deny updating a hidden ref"). Fixed: the commit step only runs on `refs/heads/*`, otherwise it skips with a notice. Tested |
| Huge history | 3,923 commits took 15 s locally (see 6.3). Two log passes, linear in history size |

## 6. Validation (done)

1. **Fixture test** ([tests/test_faircommit.py](../tests/test_faircommit.py)), 36 tests: Xcode noise, Pods Swift, generated Swift, a bot, a commit that only touches pbxproj, a rename with +1 line, a binary file, a merge, two emails merged by `.mailmap`, `since`, `ignore-authors`, `extensions`, README rewrite, the no-op rerun, missing markers, a shallow clone, `.gitattributes` generated/vendored markers, a side branch hidden by history simplification, every preset (one noise file per pattern, mixed presets, an `extensions` override, labels, an unknown name), co-author splitting with mailmap, a repeated author and a bot co-author, `.git-blame-ignore-revs` with a short hash and a too-short entry, the job summary, relative `since`, code-only Files, duplicate warnings (name, noreply login, looked-up login, silenced by `.mailmap`), the Tests column with co-authors, extra columns in the table, JSON with and without emails, a PR's own range, blame with `.mailmap` and an ignored reformat, review counting from recorded GraphQL pages, comment updating that skips a pasted copy, PR comment mode turning off Still in code and Reviews, and counting failed login lookups. All pass.
2. **Hand check on a real repo** (41-commit SwiftUI app): FairCommit gave 41 commits, +12,443 / −5,834 Swift. An independent count (`git log --numstat` + grep + awk) gave exactly the same. With `extensions: .swift .js`, both gave +22,024 / −15,415. The raw all-files count was +24,236 / −15,721.
3. **Multi-author ranking evidence** on the public `duckduckgo/iOS` repo (cloned 2026-12-11, 3,923 non-merge commits, 130 people, no `.mailmap`). "Raw" means every file's lines count, as generic tools do:

   | | Raw | FairCommit |
   |---|---|---|
   | Lines added, all people | 1,404,293 | 333,164 Swift (24%) |
   | Raw top 10 still in FairCommit's top 10 | | 7 of 10 |
   | Raw top 10 who move 3+ places | | 7 of 10 |
   | Biggest drop | raw #10 (41,902 lines) | #55 (20 Swift lines) |

   What inflated the raw counts, by file type for three of the movers:
   - raw #2: 142,806 lines of `.pdf` (vector icons that git diffs as text), 15,263 `.json`, 13,120 `.swift`
   - raw #7: 42,458 `.json`, 11,130 `.strings`, 7,870 `.swift`
   - raw #10: 37,972 `.json`, 3,439 `.yaml`, 20 `.swift`

   **What this changes:** in a real large repo the main inflators were asset PDFs, JSON data and `.strings` localization, not `pbxproj` (about 1k lines per person). Counting by extension removes all of them, so the default behaviour was right but the README's story needed updating. **Caveat:** some of that JSON or YAML may be real hand-written work (CI config, tracker data). FairCommit measures Swift written, not total contribution. The full run took 15 s.

4. **Edge cases on GitHub** (2026-12-11, temporary branches, PR and ruleset in a private test repo, all removed afterwards):
   - **Python 3.9:** `actions/setup-python` 3.9.25 on ubuntu-22.04. All 11 tests pass and the action writes the right table. CI now runs on 3.9 and 3.12.
   - **`pull_request`:** with `commit: false` the table is correct and includes the PR's own commits. With the default `commit: true`, the first `v1` failed every PR run. That led to the fix above.
   - **Branch protection:** a ruleset requiring PRs made the bot's push fail with GitHub's GH013 message. Failing is correct here; the hint was added.
   - **The fixed commit step**, run against a local bare remote: a PR ref and a tag ref skip (exit 0), a branch pushes (exit 0), and a rejected push fails with the hint (exit 1).
5. **Preset hand checks** (2026-12-12, one public repo per preset, cloned with full history and deleted afterwards). For each, FairCommit's total with the preset and with `default-excludes: false` was compared with `git log --no-merges -M --numstat` piped through `awk`, filtering extensions and the same exclude patterns by hand. After the `--full-history` fix, all ten totals match exactly. "Raw" means every file's lines, as generic tools count:

   | Preset | Repo | People | Raw lines | Preset lines | Raw top 10 still in top 10 |
   |---|---|---|---|---|---|
   | android | `android/sunflower` | 109 | 41,200 | 13,512 Kotlin/Java (33%) | 9 |
   | web | `sindresorhus/ky` | 131 | 52,797 | 49,342 JS/TS (93%) | 9 |
   | python | `pallets/click` | 464 | 91,693 | 60,492 Python (66%) | 7 |
   | go | `spf13/cobra` | 343 | 42,393 | 33,367 Go (79%) | 9 |
   | rust | `BurntSushi/ripgrep` | 555 | 154,917 | 105,564 Rust (68%) | 9 |

   The biggest movers were inflated by non-code files: android raw #2 had 9,133 lines of `.txt` and 300 `.kt`; python raw #7 had 1,393 lines of `.md` and no Python (to #337); rust raw #9 was mostly `Cargo.lock` (to #82).

   **What this changes:** on all five repos the noise lists removed **0** code lines. The extension filter did that work, so the preset's main job is choosing the file types. The lists only trimmed the Files column (Gradle wrapper and `.idea` in sunflower, `go.sum` in cobra, three `Cargo.lock` in ripgrep). They stay as a guard for repos that commit build output or vendored code, which none of these well-kept libraries do. **Caveat:** one repo per preset is a small sample.

6. **End to end with `@v1`** in a private test repo: the bot committed the expected table, `[skip ci]` stopped a second run, and a manual rerun gave `changed=false` with no commit.
7. **Preset on GitHub** (2026-12-12, private repo `faircommit-preset-test`): `@v1` with `preset: android` committed a table headed "Kotlin/Java written" with exactly the expected lines (+10, +6). A 200-line `.kt` file in `build/` and the Gradle wrapper were left out. Side finding: `alice@example.com` and `bob@example.com` belong to real GitHub accounts, so their avatars appeared. Test fixtures should use `.invalid` addresses.
8. **Presets on messier repos** (2026-12-12, cloned and deleted afterwards). The five libraries in 6.5 commit no build output, so two repos that do were added:

   | Preset | Repo | Lines without excludes | With the preset's excludes | Removed |
   |---|---|---|---|---|
   | go | `golang/dep` (204 people, commits `vendor/`) | 361,589 Go | 116,004 Go | 245,585 (68%), all `vendor/` |
   | web | `moment/moment` (716 people, commits `dist/`, `min/`) | 927,933 JS/TS | 884,595 JS/TS | 43,338 (5%) |

   Here the noise lists do real work: on `golang/dep` two thirds of the Go lines were vendored dependencies. Without excludes, both totals match the hand count exactly. With excludes, `golang/dep` matches a hand count that parses `-z` output the same way, and `moment` is 1,417 lines higher, explained by the rename limit in section 3.

9. **v1.2.0 checks** (2026-12-13, clones deleted afterwards):
   - **`ios-objc` on `CocoaLumberjack`** (231 people, mixed Objective-C and Swift): 88,131 Swift/ObjC lines, matching a `--full-history` hand count exactly. The Swift-only default counts 6,468, and only 4 of the `ios-objc` top 10 are in its top 10. The `ios-objc` #1 is #33 Swift-only.
   - **Tests column on `pallets/click`**: 26,380 of 60,492 Python lines are tests, matching a hand count exactly.
   - **Still in code on `CocoaLumberjack`**: everyone's surviving lines add up to 38,909, exactly the line count of the counted files. On `duckduckgo/iOS` (1,202 Swift files) blame took 25 s with 8 workers and 74 s with 2 on a 10-core laptop.
   - **Reviews on `pallets/click` since 2026-01-01** (191 merged PRs): PRs merged and PRs reviewed match an independent `gh pr list` count for all 54 people. The only difference is Copilot's reviewer bot, which FairCommit skips. 18 people only reviewed and got their own rows. The run took 35 s: 2 GraphQL pages and about 30 REST login lookups.
   - **PR comment on GitHub** (private repo `faircommit-preset-test`, PR #1): the bot posted one comment with only the PR's commits. A second push updated the same comment. A job with `pull-requests: read`, standing in for a fork PR, got 403 and fell back to the summary with a notice. A real fork PR wasn't tested: it needs a second account.

## 7. Milestones

- [x] 1. Script works locally
- [x] 2. Fixture test passes
- [x] 3. README rewrite + no-op when unchanged
- [x] 4. `action.yml` + CI smoke test
- [x] 5. Hand check against a real repo
- [x] 0. Multi-author ranking evidence (see 6.3)
- [x] 6. First CI run green on GitHub, tag `v1`
- [x] 7. Publish to Marketplace (https://github.com/marketplace/actions/faircommit)

## 8. Open questions

- Cache logins between runs (e.g. in the JSON file)? `reviews: true` looks up every committer on every push. Not done in v1.2.1: failures are now reported, and a cache adds a file to keep consistent. Revisit if teams hit the rate limit.
- PR comment mode from a real fork is still untested. It needs a second account (a teammate's), not a simulated read-only token.

- Which columns does the iOS team actually read? Ask before adding more.
- Should a team ever rank by "Still in code" instead of lines added? Not until a team asks.
