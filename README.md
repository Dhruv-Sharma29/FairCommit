# FairCommit

A GitHub Action that writes a contributor table into your README, counting the code people actually wrote in iOS repos instead of the noise Xcode generates.

## Why

Generic contributor stats count every changed line. In an Xcode project that rewards the wrong things:

| Noise source | Why it inflates counts |
|---|---|
| `.pdf` vector icons | Git diffs them as text: one person had 142,806 "lines" of icons |
| `.json`, `.strings` | Data files and localization, often tool-generated |
| `*.xcodeproj/project.pbxproj` | Rewritten whenever a file is added, moved or renamed |
| `*.storyboard`, `*.xib` | XML; moving one view rewrites dozens of lines |
| `Pods/`, `Carthage/`, `.build/` | Vendored code, including vendored Swift |
| `Package.resolved`, `Podfile.lock` | Lock files |
| SwiftGen / R.swift output | Generated Swift |

On the public `duckduckgo/iOS` repo (130 contributors, 3,923 commits), only 24% of raw added lines are Swift. 7 of the raw top 10 move three or more places once you count Swift. The biggest drop is raw #10, at 41,902 lines, mostly JSON and YAML, with 20 Swift lines: they land at #55. [Details](docs/DESIGN.md#6-validation-done).

FairCommit measures **Swift written**. It doesn't measure all contribution: some of that JSON may be real work. If your team writes other languages, set `extensions`.

## Usage

```yaml
# .github/workflows/contributors.yml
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
          fetch-depth: 0   # required: FairCommit fails on a shallow clone
      - uses: Dhruv-Sharma29/FairCommit@v1
```

Put these markers in your README where the table should go:

```markdown
<!-- faircommit:start -->
<!-- faircommit:end -->
```

The table is regenerated on each run and committed only if the numbers changed, so the bot's own commit doesn't start an endless loop.

### Example output

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/preview-dark.png">
  <img alt="FairCommit table: avatar, contributor, Swift lines written, share bar, commits and files for three contributors" src="docs/preview-light.png" width="680">
</picture>

Each row links to the person's GitHub profile and shows their avatar. The bar is their share of all Swift lines added. *(From the test fixture, with GitHub's demo account standing in for Alice. Bob also added 1,000 lines of Pods and 50 of generated Swift; Alice added 700 lines of pbxproj and storyboard. None of it counts.)*

## Inputs

| Input | Default | Meaning |
|---|---|---|
| `exclude` | | Extra [git glob patterns](https://git-scm.com/docs/gitglossary) to ignore, one per line |
| `default-excludes` | `true` | Apply the built-in iOS exclude list ([see script](scripts/faircommit.py)) |
| `extensions` | `.swift` | Extensions whose lines count, space-separated. E.g. `.swift .m .h` for Objective-C. Columns read "Code" when changed |
| `since` | *(all history)* | Only count commits from this date, e.g. `2026-01-01` (midnight) |
| `include-merges` | `false` | Count merge commits |
| `ignore-authors` | | Names or emails to skip, one per line. `*[bot]` accounts are always skipped |
| `max-rows` | `20` | Rows in the table |
| `readme` | `README.md` | File to write into |
| `marker-start` / `marker-end` | `faircommit:start` / `faircommit:end` | Marker names |
| `token` | `github.token` | Used to look up GitHub logins for avatars (one API call per row shown). Set `""` to skip avatars |
| `commit` | `true` | Commit and push the change. `false` only edits the file in the workspace |
| `commit-message` | `docs: update contributor stats [skip ci]` | Bot commit message |
| `committer-name` | `FairCommit[bot]` | Name shown on the bot commit |
| `committer-email` | `bot@faircommit.invalid` | Bot commit email. The default can't belong to any GitHub account, so GitHub shows the name above. Commits from it are never counted |

**Output:** `changed` is `"true"` when the table changed.

## How it counts

- **Commits:** non-merge commits per person, across all files.
- **Swift + / −:** lines added and removed in `.swift` files outside excluded paths. Renames count only the lines that changed, not the whole file.
- **Files touched:** distinct non-excluded paths the person changed (any file type).
- **People:** grouped by email, after applying `.mailmap`. Emails are never shown in the table.
- **Avatars:** taken from GitHub `noreply` emails directly, otherwise looked up through the commit API. Someone whose email isn't linked to a GitHub account gets GitHub's grey placeholder avatar and no profile link.
- **Share:** each person's Swift lines added as a share of everyone's.
- **Sorted by** Swift lines added, then commits.

## Same person, several emails

Add a `.mailmap` to your repo root:

```
Alice Smith <alice@company.com> <alice@personal.com>
Alice Smith <alice@company.com> <12345+alice@users.noreply.github.com>
```

## Known limits

- **Branch protection** that requires pull requests blocks the bot's push, and the run fails with a hint. Use `commit: false` and save the change through a PR (for example with another action), or let the Actions bot bypass the rule.
- **Pull requests:** on `pull_request` runs the table is computed (including the PR's commits) but never committed, because a PR's merge ref can't be pushed to. The run passes with a notice.
- **Squash merges** turn a PR into one commit, so commit counts run low. Line counts are unaffected. `Co-authored-by:` trailers are not credited.
- **Lines aren't effort.** A small hard fix and a big refactor look very different here. Use the table as a rough picture, not a grade.
- If another push lands while the job runs, the bot's push is rejected. The next run catches up.

## Run locally

```bash
cd path/to/your/ios/repo
python3 path/to/FairCommit/scripts/faircommit.py
```

Prints the table. Set `FC_README=README.md` to also write it. Needs Python 3.9+, no packages.

## Development

```bash
python3 -m unittest discover tests -v
```

The tests build a throwaway repo with known history (Xcode noise, Pods, generated Swift, a bot, a rename, a binary file, a merge, two emails for one person) and check exact numbers. See [docs/DESIGN.md](docs/DESIGN.md) for the design and how it was validated.

## License

[MIT](LICENSE)
