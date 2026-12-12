<div align="center">

<h1>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/logo-dark.svg">
    <img alt="FairCommit" src="docs/logo-light.svg" width="300">
  </picture>
</h1>

**Fair contributor stats for your README.**<br>
Counts the code people actually wrote and skips generated, vendored and build noise.<br>
Swift and Xcode by default, with presets for Android, web, Python, Go and Rust.

[![GitHub Marketplace](https://img.shields.io/badge/Marketplace-FairCommit-2088FF?logo=githubactions&logoColor=white)](https://github.com/marketplace/actions/faircommit)
[![Release](https://img.shields.io/github/v/release/Dhruv-Sharma29/FairCommit?label=release&color=orange)](https://github.com/Dhruv-Sharma29/FairCommit/releases)
[![Test](https://github.com/Dhruv-Sharma29/FairCommit/actions/workflows/test.yml/badge.svg)](https://github.com/Dhruv-Sharma29/FairCommit/actions/workflows/test.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/preview-dark.png">
  <img alt="FairCommit table: avatar, contributor, Swift lines written, share bar, commits and files for three contributors" src="docs/preview-light.png" width="732">
</picture>

[Quick start](#quick-start) · [Why it's fairer](#why-its-fairer) · [Recipes](#recipes) · [Inputs](#inputs) · [How it counts](#how-it-counts)

</div>

## Features

<table>
<tr>
<td width="33%" valign="top">

**Code only**<br>
Counts `.swift` lines and filters out Xcode project files, storyboards, vendored and generated code. [Presets](#recipes) for Android, web, Python, Go and Rust.

</td>
<td width="33%" valign="top">

**Avatars and links**<br>
Each contributor gets their GitHub photo, a share bar and readable numbers.

</td>
<td width="33%" valign="top">

**One row per person**<br>
`.mailmap` merges multiple emails, and bots are skipped.

</td>
</tr>
<tr>
<td valign="top">

**Quiet history**<br>
The bot commits only when the numbers change, as `FairCommit[bot]`.

</td>
<td valign="top">

**Safe on PRs and tags**<br>
Pull requests and tag pushes get a notice instead of a failed push.

</td>
<td valign="top">

**No setup**<br>
One Python script with no packages, on the standard Ubuntu runner.

</td>
</tr>
</table>

## Quick start

**1.** Add `.github/workflows/contributors.yml`:

```yaml
name: Contributors
on:
  push:
    branches: [main]
  workflow_dispatch:

permissions:
  contents: write   # lets the bot commit the updated README

jobs:
  stats:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0   # required: full history
      - uses: Dhruv-Sharma29/FairCommit@v1
```

**2.** Put these markers in your README where the table should go:

```markdown
## Contributors

<!-- faircommit:start -->
<!-- faircommit:end -->
```

**3.** Push to `main`. The table appears when the workflow finishes, and updates on every push after that.

## Why it's fairer

Generic contributor stats count every changed line, so whoever commits lockfiles, data files, icons or, in an iOS repo, Xcode project changes looks like the top contributor.

Tested on the public [`duckduckgo/iOS`](https://github.com/duckduckgo/iOS) repo (130 contributors, 3,923 commits):

| | Generic line count | FairCommit |
|---|--:|--:|
| Lines added, everyone | 1,404,293 | **333,164** Swift (24%) |
| Raw top 10 who move 3+ places | | **7 of 10** |
| Biggest drop | #10 with 41,902 lines | **#55** with 20 Swift lines |

Every other preset was checked the same way on a public repo (`android/sunflower`, `sindresorhus/ky`, `pallets/click`, `spf13/cobra`, `BurntSushi/ripgrep`), and FairCommit's totals matched a hand count exactly. [Results](docs/DESIGN.md#6-validation-done).

<details>
<summary><b>What gets filtered out, and why</b></summary>

| Noise source | Why it inflates counts |
|---|---|
| `.pdf` vector icons | Git diffs them as text: one person had 142,806 "lines" of icons |
| `.json`, `.strings` | Data files and localization, often tool-generated |
| `*.xcodeproj/project.pbxproj` | Rewritten whenever a file is added, moved or renamed |
| `*.storyboard`, `*.xib` | XML; moving one view rewrites dozens of lines |
| `Pods/`, `Carthage/`, `.build/` | Vendored code, including vendored Swift |
| `Package.resolved`, `Podfile.lock` | Lock files |
| SwiftGen / R.swift output | Generated Swift |
| Marked `linguist-generated` or `linguist-vendored` | Your own `.gitattributes` says it's generated or vendored |
| Commits listed in `.git-blame-ignore-revs` | Mass reformats: one person "writes" every line the formatter touched |

Full method and numbers: [docs/DESIGN.md](docs/DESIGN.md#6-validation-done).

</details>

> [!NOTE]
> FairCommit measures **code written** (Swift by default), not total contribution or effort. Some JSON or YAML may be real work, and a small hard fix looks smaller than a big refactor. Use the table as a rough picture, not a grade.

## Recipes

<details>
<summary><b>Android, web, Python, Go or Rust</b></summary>

```yaml
- uses: Dhruv-Sharma29/FairCommit@v1
  with:
    preset: android   # or web, python, go, rust; "ios android" for a mixed repo
```

Each preset picks the file types and the noise list for its ecosystem:

| Preset | Counts | Skips |
|---|---|---|
| `ios` (default) | `.swift` | Xcode projects, storyboards, asset catalogs, Pods, Carthage, SwiftPM build output, `Generated/` |
| `android` | `.kt` `.java` | `build/`, `.gradle/`, Gradle wrapper, `.idea/`, `generated/`, lockfiles |
| `web` | `.js` `.jsx` `.ts` `.tsx` `.vue` `.svelte` | `node_modules/`, `dist/`, `build/`, `out/`, `.next/`, `.nuxt/`, `coverage/`, `vendor/`, minified bundles, lockfiles |
| `python` | `.py` | virtualenvs, `__pycache__/`, `build/`, `dist/`, `*.egg-info/`, protobuf output, lockfiles |
| `go` | `.go` | `vendor/`, `go.sum`, `*.pb.go` |
| `rust` | `.rs` | `target/`, `Cargo.lock` |

Go marks generated code with a `// Code generated ... DO NOT EDIT.` header, which a path filter can't see. Mark those files `linguist-generated` in `.gitattributes` (see below).
</details>

<details>
<summary><b>Objective-C or mixed projects</b></summary>

```yaml
- uses: Dhruv-Sharma29/FairCommit@v1
  with:
    extensions: .swift .m .h   # columns read "Code" instead of "Swift"
```
</details>

<details>
<summary><b>Skip your own generated code</b></summary>

Mark it in `.gitattributes`, the same way you'd hide it from GitHub's language bar. FairCommit skips it automatically:

```gitattributes
Sources/Generated/** linguist-generated
Vendor/**            linguist-vendored
```
</details>

<details>
<summary><b>Count only this semester / since a date</b></summary>

```yaml
- uses: Dhruv-Sharma29/FairCommit@v1
  with:
    since: "2026-01-01"   # from midnight on that date
```
</details>

<details>
<summary><b>Write to a separate file instead of the README</b></summary>

```yaml
- uses: Dhruv-Sharma29/FairCommit@v1
  with:
    readme: CONTRIBUTORS.md
```
The file needs the same two markers.
</details>

<details>
<summary><b>Pair programming (credit co-authors)</b></summary>

```yaml
- uses: Dhruv-Sharma29/FairCommit@v1
  with:
    co-authors: true
```

Everyone in a commit's `Co-authored-by:` lines gets the commit, and its lines are split evenly between the author and co-authors, so totals and shares stay exact. GitHub adds these lines when you squash-merge a PR with several authors.
</details>

<details>
<summary><b>Skip a formatter run</b></summary>

List the commit in `.git-blame-ignore-revs`, the file GitHub's blame view already uses:

```
# Ran swift-format over everything
3f9a1c27e0b4d5...
```

The commit still counts as a commit, but its lines and files don't. Entries need at least 7 hex digits. Turned off with `default-excludes: false`.
</details>

<details>
<summary><b>Protected main branch</b></summary>

If `main` requires pull requests, the bot can't push. Compute the table without committing, then open a PR with it using another action:

```yaml
- uses: Dhruv-Sharma29/FairCommit@v1
  id: stats
  with:
    commit: "false"
# steps.stats.outputs.changed is "true" when the README changed
```
</details>

<details>
<summary><b>Skip avatars (no API calls)</b></summary>

```yaml
- uses: Dhruv-Sharma29/FairCommit@v1
  with:
    token: ""
```
</details>

## Inputs

**Counting**

| Input | Default | Description |
|---|---|---|
| `preset` | `ios` | Ecosystem: `ios`, `android`, `web`, `python`, `go` or `rust`. Space-separated for mixed repos. Picks the file types and the noise list |
| `extensions` | *(the preset's)* | Extensions whose lines count, space-separated. Replaces the preset's file types but keeps its noise list |
| `exclude` | | Extra [git glob patterns](https://git-scm.com/docs/gitglossary) to ignore, one per line |
| `default-excludes` | `true` | Apply the preset's exclude list ([see script](scripts/faircommit.py)) and skip files `.gitattributes` marks as generated or vendored |
| `since` | *(all history)* | Only count commits from this date, e.g. `2026-01-01` |
| `include-merges` | `false` | Count merge commits |
| `co-authors` | `false` | Credit `Co-authored-by:` trailers. Each co-author gets the commit; its lines are split evenly |
| `ignore-authors` | | Names or emails to skip, one per line. `*[bot]` accounts are always skipped |

**Table**

| Input | Default | Description |
|---|---|---|
| `readme` | `README.md` | File to write the table into |
| `max-rows` | `20` | Maximum rows |
| `marker-start` / `marker-end` | `faircommit:start` / `faircommit:end` | Marker names |
| `token` | `github.token` | Looks up GitHub logins for avatars, one API call per row. `""` skips avatars |

**Committing**

| Input | Default | Description |
|---|---|---|
| `commit` | `true` | Commit and push the change. `false` only edits the file in the workspace |
| `commit-message` | `docs: update contributor stats [skip ci]` | Bot commit message |
| `committer-name` | `FairCommit[bot]` | Name shown on the bot commit |
| `committer-email` | `bot@faircommit.invalid` | Can't belong to any GitHub account, so GitHub shows the name above. Commits from it are never counted |

**Output:** `changed` is `"true"` when the table changed.

## How it counts

- **Commits:** non-merge commits per person, across all files. With `co-authors: true`, co-authors get the commit too.
- **Code + / −:** lines added and removed in the preset's file types (`.swift` by default) outside excluded paths and files your `.gitattributes` marks as `linguist-generated` or `linguist-vendored`. Commits listed in `.git-blame-ignore-revs` add no lines. Renames count only the lines that changed, except a file moved out of an excluded folder, which counts in full because git filters paths before it detects renames.
- **Files:** distinct non-excluded paths the person changed (any file type).
- **Share:** each person's code lines added, out of everyone's. Rows are sorted by lines added, then commits.
- **People:** grouped by email after applying `.mailmap`. Emails are never shown.
- **Job summary:** the table is also written to the workflow run's summary page, so pull-request runs and `commit: false` runs show it too.
- **Avatars:** from GitHub `noreply` emails directly, otherwise from the commit API. Anyone not linked to a GitHub account gets GitHub's grey placeholder and no profile link.

<details>
<summary><b>Same person, several emails</b></summary>

Add a `.mailmap` to your repo root:

```
Alice Smith <alice@company.com> <alice@personal.com>
Alice Smith <alice@company.com> <12345+alice@users.noreply.github.com>
```
</details>

## Known limits

- **Branch protection** that requires pull requests blocks the bot's push; the run fails with a hint. See the [recipe](#recipes).
- **Pull requests:** the table is computed, including the PR's commits, but never committed. The run passes with a notice.
- **Squash merges** turn a PR into one commit, so commit counts run low. Line counts are unaffected. `Co-authored-by:` trailers aren't credited.
- **AI agents** that commit under a person's name count as that person. Git doesn't record who typed the code.
- If another push lands while the job runs, the bot's push is rejected. The next run catches up.

<details>
<summary><b>Run locally</b></summary>

```bash
cd path/to/your/ios/repo
python3 path/to/FairCommit/scripts/faircommit.py
```

Prints the table. Set `FC_README=README.md` to also write it. Needs Python 3.9+, no packages.
</details>

<details>
<summary><b>Development</b></summary>

```bash
python3 -m unittest discover tests -v
```

The tests build a throwaway repo with known history (Xcode noise, Pods, generated Swift, a bot, a rename, a binary file, a merge, two emails for one person, plus a noise file for every preset pattern) and check exact numbers. CI runs them on Python 3.9 and 3.12. See [docs/DESIGN.md](docs/DESIGN.md) for the design and how it was validated.
</details>

## License

[MIT](LICENSE)
