# Spec: v1.2.0

Status: built 2026-12-13. The roadmap planned six releases (v1.2 to v1.7); they ship together as v1.2.0. Results are in [DESIGN.md](DESIGN.md) sections 3 and 6. v1.2.1 (not yet released) fixes three gaps found in review; those rules are marked v1.2.1 below.

## Rules

- Ranking stays lines added. New columns never change rank or share.
- Every new column and mode is off by default. The one change in existing numbers is the Files column, which now counts code files only.
- Nothing breaks: `v1` keeps working, and each release gets an exact `vX.Y.Z` tag.

## Features, and how each can fail

| Feature | Rule | Failure modes handled |
|---|---|---|
| Code-only Files | A path counts as a file only if it ends in one of the extensions | Numbers drop for existing users; the changelog says so |
| Relative `since` | Passed to git as-is; for the API cutoff, `git rev-parse --since=` turns it into a timestamp, so both use git's parser | `since` uses commit dates, which a rebase resets; documented |
| Runners | Windows stops with `::error::` before running Python | macOS covered by a CI job |
| Duplicate warnings | Group rows by casefolded name with spaces collapsed, and by GitHub login (noreply or looked up, ignoring case); merge overlapping groups | Two people can share a name, so rows are never merged, only flagged |
| `ios-objc` | `.swift .m .mm .h`, `ios` excludes | Vendored C headers: caught by the existing excludes and `linguist-vendored` |
| Tests column | A third `git log --numstat` pass limited to the test globs, so git matches globs as in the other passes; co-author splitting reused | Rust unit tests inside `src/` can't be told apart by path; documented |
| JSON | Schema 1, one line, to a file and the `json` output | Emails left out by default; outputs have a size cap, so big repos read the file |
| PR comment | Range `HEAD^1..HEAD^2` on `refs/pull/N/merge`; one comment found by a hidden marker, updated in place. v1.2.1: only a bot's comment counts as ours; Still in code and Reviews are turned off in this mode, with a notice, since they cover the whole repo | Fork PRs get a read-only token: 403, then a notice and the job summary. No `pull_request_target`. v1.2.1: a pasted copy of the comment is never edited; no token or repo goes straight to the job summary |
| Still in code | `git ls-files` with the code pathspec, then `git blame --line-porcelain -w -M -C` per file in a thread pool | blame applies `.mailmap` (checked). It rejects short or unknown hashes in the ignore file, so entries are resolved to full hashes first. Only commit authors get credit |
| PRs merged / Reviews | One paginated GraphQL query, merged PRs ordered by last update; stop once a page's oldest update is before `since` (a PR can't merge after its last update) | Rate limits: a failure skips the columns with a notice. Bots, self-reviews and pending reviews are skipped. v1.2.1: failed login lookups are counted apart from "no account" and reported in one notice |
