# Spec: language presets

Status: built 2026-12-12. Decisions and real-repo results are in DESIGN.md sections 3 and 6; this file is kept as the original spec. Read [DESIGN.md](DESIGN.md) first; it explains how counting works today.

## Goal

FairCommit is Swift-only by default and its noise filter only knows Xcode. A user with an Android, web, Python, Go or Rust repo can already set `extensions`, but then `node_modules`, `build/`, lockfiles and generated code count again. That is the inflation FairCommit exists to remove.

Add a `preset` input that picks the right file types **and** the right noise list for an ecosystem. `ios` stays the default, so nobody's table changes unless they opt in.

Success means: for each preset, on a real public repo of that ecosystem, FairCommit's numbers match an independent hand count, and the ranking differs from the raw all-files count in ways you can explain.

## Behaviour

```yaml
- uses: Dhruv-Sharma29/FairCommit@v1
  with:
    preset: android          # or: ios (default), web, python, go, rust
```

| Rule | Detail |
|---|---|
| Default | `ios`. Output must be byte-for-byte what it is today. |
| Several presets | Space-separated, e.g. `preset: ios android` for a Kotlin Multiplatform or React Native repo. Use the union of their extensions and excludes. |
| `extensions` input | If the user sets it, it replaces the preset's extensions. The preset's excludes still apply. |
| `exclude` input | Added on top of the preset's excludes, as today. |
| `default-excludes: false` | Turns off the preset's exclude list and the `.gitattributes` markers. The preset still picks the extensions. |
| Column label | One preset and no `extensions` override: the preset's label (`Swift`, `Kotlin`, `JS/TS`, `Python`, `Go`, `Rust`). Anything else: `Code`. |
| Unknown preset | Fail with `::error::Unknown preset "x". Use one of: ios android web python go rust` and exit 1. Lowercase input before matching. |

## Code changes

All in [scripts/faircommit.py](../scripts/faircommit.py) and [action.yml](../action.yml). Stay stdlib-only and Python 3.9 compatible.

1. Replace the single list with a table, keeping `DEFAULT_EXCLUDES` as a name because the tests import it:

   ```python
   PRESETS = {
       "ios":     {"label": "Swift", "extensions": [".swift"], "excludes": [...]},  # today's list, unchanged
       "android": {"label": "Kotlin", "extensions": [".kt", ".java"], "excludes": [...]},
       ...
   }
   DEFAULT_EXCLUDES = PRESETS["ios"]["excludes"]
   ```

2. In `main()`, read `FC_PRESET` (default `ios`), validate it, then build `extensions`, `excludes` and `label` from the chosen presets plus the user's inputs, following the table above. Keep `collect()` and `render()` unchanged if you can; they already take extensions, excludes and label as arguments.

3. In `action.yml`: add the `preset` input (default `"ios"`) and pass it as `FC_PRESET`. Change the `extensions` default from `".swift"` to `""`, so an empty value means "use the preset". The script already treats empty as the default, so check that `ios` still gives `.swift`.

## Starting noise lists

These are starting points from common project layouts, **not verified**. Part of the job is checking each one on a real repo and changing it where it's wrong. Patterns use git glob syntax (`**/` matches zero or more folders).

| Preset | Extensions | Excludes to start from |
|---|---|---|
| android | `.kt .java` | `**/build/**` `**/.gradle/**` `**/gradle/wrapper/**` `**/gradlew` `**/gradlew.bat` `**/.idea/**` `**/*.iml` `**/generated/**` `**/gradle.lockfile` |
| web | `.js .jsx .ts .tsx .vue .svelte` | `**/node_modules/**` `**/dist/**` `**/build/**` `**/out/**` `**/.next/**` `**/.nuxt/**` `**/coverage/**` `**/vendor/**` `**/*.min.js` `**/*.bundle.js` `**/package-lock.json` `**/yarn.lock` `**/pnpm-lock.yaml` |
| python | `.py` | `**/venv/**` `**/.venv/**` `**/__pycache__/**` `**/site-packages/**` `**/build/**` `**/dist/**` `**/*.egg-info/**` `**/*_pb2.py` `**/*_pb2_grpc.py` `**/poetry.lock` `**/Pipfile.lock` |
| go | `.go` | `**/vendor/**` `**/go.sum` `**/*.pb.go` |
| rust | `.rs` | `**/target/**` `**/Cargo.lock` |

Open questions to settle with evidence, not guesses:

- **Django `migrations/`**: mostly auto-generated, but people do edit them. Exclude or not?
- **TypeScript `*.d.ts`**: sometimes generated, often handwritten. Probably keep counting.
- **Go generated code** is usually marked by a `// Code generated ... DO NOT EDIT.` header, not a path. Pathspecs can't see file contents, so document this as a known limit and point users to `linguist-generated` in `.gitattributes` (already supported).
- **`.kts` Gradle scripts**: build config, not app code. Leave them out of the android extensions unless a real repo shows otherwise.

## Tests

Add to [tests/test_faircommit.py](../tests/test_faircommit.py). Every test must check exact numbers, like the existing ones.

1. All existing tests still pass unchanged. This is the proof that `ios` behaves exactly as before.
2. One small fixture per preset: some real source lines, plus one file for each noise pattern you rely on, with known sizes. Assert the exact `added` per person.
3. `preset: ios android` counts both `.swift` and `.kt`, and applies both exclude lists.
4. `extensions` set by the user overrides the preset's extensions but keeps its excludes.
5. An unknown preset exits non-zero with the `::error::` message (use `run_script`, like `test_missing_markers_fail`).
6. Label: `Kotlin` for `preset: android`, `Code` for two presets or an `extensions` override.

CI runs on Python 3.9 and 3.12; both must pass.

## Real-repo check (required for each preset)

This is what makes a preset trustworthy, and it is how the iOS list was checked (see DESIGN.md section 6).

1. Pick a public repo of that ecosystem with several contributors and real history. Clone it outside this project with full history.
2. Run FairCommit with the preset, and with `default-excludes: false`.
3. Count the same thing independently: `git log --no-merges --numstat` piped through `grep` and `awk`, filtering by extension and the exclude patterns by hand. Totals must match FairCommit exactly. If they don't, find out why before going on.
4. Look at the people whose rank changes most between raw and preset. Open their biggest commits and check that what got dropped really is noise. Anything that's real code means the list is wrong.
5. Record the repo, the date, the totals and what you found in DESIGN.md section 6. Delete the clone afterwards.

## Docs

- README: the `preset` input in the Inputs table, a recipe per preset, and a sentence in "How it counts".
- DESIGN.md: the preset table, the decisions from the open questions, and the real-repo results.
- The README tagline and Marketplace description say "iOS". Changing the positioning is the owner's call, so ask before rewriting them.

## How to deliver

- Small pull requests, each one reviewable on its own: first the mechanism plus `android`, then one PR per extra preset.
- Write the code yourself and commit under your own GitHub account. Don't add credit lines for anyone who didn't write it.
- Each PR description: what changed, the test results, and the real-repo numbers for any preset it adds.

## Done when

- [ ] `preset` input works as in the behaviour table, with `ios` as the default.
- [ ] Existing tests pass unchanged; new tests cover every row of the behaviour table.
- [ ] Each shipped preset has a recorded real-repo check whose totals match a hand count.
- [ ] README and DESIGN.md are updated.
- [ ] CI is green on Python 3.9 and 3.12.
