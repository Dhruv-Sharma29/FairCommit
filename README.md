# FairCommit

A GitHub Action that writes a contributor table into your README, counting the code people actually wrote in iOS repos instead of the noise Xcode generates.

> **Status:** design stage. Nothing here runs yet. See [docs/DESIGN.md](docs/DESIGN.md).

## Why

Generic contributor stats count every changed line. In an Xcode project that rewards the wrong things:

| Noise source | Why it inflates counts |
|---|---|
| `*.xcodeproj/project.pbxproj` | Rewritten whenever a file is added, moved or renamed |
| `*.storyboard`, `*.xib` | XML; moving one view rewrites dozens of lines |
| `Pods/`, `Package.resolved`, `Podfile.lock` | Vendored or lock files |
| `*.xcassets/**/Contents.json` | Generated asset metadata |
| SwiftGen / R.swift output | Generated Swift |

FairCommit counts **Swift lines added and removed** with that noise filtered out, plus commits and files touched.

## Planned usage

```yaml
# .github/workflows/contributors.yml
name: Contributors
on:
  push:
    branches: [main]
  workflow_dispatch:

permissions:
  contents: write

jobs:
  stats:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0   # required: a shallow clone gives wrong totals
      - uses: <owner>/FairCommit@v1
        with:
          since: "2026-01-01"
          max-rows: 10
```

Put these markers in your README where the table should go:

```markdown
<!-- faircommit:start -->
<!-- faircommit:end -->
```

## Planned inputs

| Input | Default | Meaning |
|---|---|---|
| `exclude` | iOS defaults (table above) | Extra glob patterns to ignore, one per line |
| `since` | *(all history)* | Only count commits after this date |
| `include-merges` | `false` | Count merge commits |
| `max-rows` | `20` | Rows in the table |
| `ignore-authors` | `*[bot]` | Author names or emails to skip |
| `marker-start` / `marker-end` | `faircommit:start` / `faircommit:end` | README marker names |
| `readme` | `README.md` | File to write into |

## Example output

| Contributor | Commits | Swift + | Swift − | Files touched |
|---|---:|---:|---:|---:|
| *(generated)* | | | | |

## Known limits

- Needs `fetch-depth: 0`.
- Branch protection on the default branch can block the bot's push.
- Squash merges collapse a PR into one commit, so commit counts run low for squash-merge teams.
- Identity merging relies on `.mailmap`.

## License

[MIT](LICENSE)
