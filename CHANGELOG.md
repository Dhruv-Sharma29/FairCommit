# Changelog

`v1` always points at the latest 1.x release. Pin an exact tag, such as `@v1.2.0`, for numbers that never change under you.

## v1.2.1 (2026-12-13)

Fixes from the v1.2.0 review. No change to the README table.

- **PR comment mode turns off `surviving` and `reviews`.** Both cover the whole repo, so a comment headed "contributors in this pull request" listed every reviewer in the repo. They now print a notice and stay off for that run. Without a token, PR comment mode puts the table in the job summary instead of trying to call the API.
- **Failed login lookups are reported.** One notice gives the number of lookups that failed (network or rate limit). Those people show no avatar, and with `reviews: true` their reviews land on a separate `@login` row.
- **Only the bot's own PR comment is updated.** A person's pasted copy of the comment, with the same hidden marker, is no longer picked, and the misleading fork notice that followed it is gone.

## v1.2.0 (2026-12-13)

### Changes in numbers
- **Files column counts code files only**, and its header names them ("Swift files", "Kotlin/Java files", …). Before, it counted every file a person touched, including READMEs, images and lockfiles, so most Files numbers drop.
- The unknown-preset error now lists `ios-objc`.

Nothing else changes for existing workflows: every new column and mode below is off by default.

### New
- **Possible-duplicate warnings:** rows with the same name or GitHub login get a warning in the log and the job summary, with a ready-to-paste `.mailmap` line. Never merged automatically.
- **`ios-objc` preset:** `.swift .m .mm .h`, label "Swift/ObjC", same excludes as `ios`.
- **`show-tests`:** a Tests column with lines added under test paths. Default test paths per preset; `tests` overrides them.
- **`json-file`:** the stats as one-line JSON (schema 1) in a file and the `json` output. No emails unless `json-emails: true`.
- **`pr-comment`:** on pull requests, one comment with the PR's own contributors, updated on each push. Fork PRs fall back to the job summary.
- **`surviving`:** a "Still in code" column, each person's lines still at HEAD by `git blame`.
- **`reviews`:** "PRs merged" and "Reviews" columns from the GitHub API. People who only review get their own row.
- **`since` accepts relative dates**, e.g. `30 days ago`.
- **Runners:** a macOS smoke test in CI. On Windows the action stops with a clear error.
- **Docs:** `concurrency` in the workflow examples, an "Opting out" section, and a note that `since` uses commit dates, which a rebase resets.

### Decisions
- Ranking stays "lines added". If deletions counted, `git rm` on a big folder would be the cheapest way to climb the table. Work that lines added misses (tests, code that lasted, reviews) gets columns, not a different rank.

## v1.1.0 (2026-12-12)
- Language presets: `android`, `web`, `python`, `go`, `rust`.
- `co-authors: true` credits `Co-authored-by:` trailers, splitting lines evenly.
- Commits in `.git-blame-ignore-revs` add no lines; files marked `linguist-generated` or `linguist-vendored` are skipped.
- The table is also written to the job summary.
- Fix: commits that git's history simplification hid from the line count are now counted.

## v1.0.0 (2026-12-11)
- First release: Swift lines per contributor with Xcode noise filtered out, avatars, `.mailmap`, bot filtering, and a quiet bot commit.
