#!/usr/bin/env python3
"""FairCommit: contributor stats that count real code and ignore tooling noise (Swift/Xcode by default).

Run from the root of a git repo. Settings come from FC_* environment variables
(the action sets them from its inputs). With FC_README unset it only prints the table.
Python 3.9+ and stdlib only, so it runs on stock GitHub Ubuntu runners.
"""
import html
import json
import os
import re
import subprocess
import sys
import urllib.parse
import urllib.request

# Per ecosystem: which files count and which paths are tooling noise.
# Real-repo checks for each list are in DESIGN.md section 6.
PRESETS = {
    "ios": {"label": "Swift", "extensions": [".swift"], "excludes": [
        "**/*.xcodeproj/**", "**/*.xcworkspace/**", "**/*.storyboard", "**/*.xib", "**/*.xcassets/**",
        "**/Pods/**", "**/Carthage/**", "**/.build/**", "**/SourcePackages/**", "**/Package.resolved",
        "**/Podfile.lock", "**/Generated/**", "**/*.generated.swift"]},
    "android": {"label": "Kotlin/Java", "extensions": [".kt", ".java"], "excludes": [
        "**/build/**", "**/.gradle/**", "**/gradle/wrapper/**", "**/gradlew", "**/gradlew.bat",
        "**/.idea/**", "**/*.iml", "**/generated/**", "**/gradle.lockfile"]},
    "web": {"label": "JS/TS", "extensions": [".js", ".jsx", ".ts", ".tsx", ".vue", ".svelte"], "excludes": [
        "**/node_modules/**", "**/dist/**", "**/build/**", "**/out/**", "**/.next/**", "**/.nuxt/**",
        "**/coverage/**", "**/vendor/**", "**/*.min.js", "**/*.bundle.js",
        "**/package-lock.json", "**/yarn.lock", "**/pnpm-lock.yaml"]},
    "python": {"label": "Python", "extensions": [".py"], "excludes": [
        "**/venv/**", "**/.venv/**", "**/__pycache__/**", "**/site-packages/**", "**/build/**",
        "**/dist/**", "**/*.egg-info/**", "**/*_pb2.py", "**/*_pb2_grpc.py",
        "**/poetry.lock", "**/Pipfile.lock", "**/uv.lock"]},
    "go": {"label": "Go", "extensions": [".go"], "excludes": ["**/vendor/**", "**/go.sum", "**/*.pb.go"]},
    "rust": {"label": "Rust", "extensions": [".rs"], "excludes": ["**/target/**", "**/Cargo.lock"]},
}
DEFAULT_EXCLUDES = PRESETS["ios"]["excludes"]

# Files the repo itself marks as generated or vendored in .gitattributes, the same
# markers GitHub's language bar uses. Both spellings are needed: a bare attribute is
# "set", while "=true" is a value; "=false" matches neither, so it stays counted.
MARKED_EXCLUDES = [f":(exclude,attr:linguist-{kind}{value})"
                   for kind in ("generated", "vendored") for value in ("", "=true")]


def resolve(preset="ios", extensions="", use_defaults=True):
    """(extensions, preset excludes, column label) for space-separated preset names.
    Raises ValueError for an unknown name."""
    names = list(dict.fromkeys(preset.lower().split())) or ["ios"]
    for n in names:
        if n not in PRESETS:
            raise ValueError(f'Unknown preset "{n}". Use one of: {" ".join(PRESETS)}')
    chosen = [PRESETS[n] for n in names]
    exts = extensions.split() or list(dict.fromkeys(e for p in chosen for e in p["extensions"]))
    excludes = list(dict.fromkeys(x for p in chosen for x in p["excludes"])) if use_defaults else []
    # A user list equal to the preset's own (e.g. ".swift" with ios) keeps the preset's label.
    label = chosen[0]["label"] if len(chosen) == 1 and exts == chosen[0]["extensions"] else "Code"
    return exts, excludes, label


def git(*args):
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout


def log_filters(since, include_merges):
    args = ["--use-mailmap"]
    if since:
        # git fills a bare date with the current time of day; users mean midnight.
        if len(since) == 10 and since[4] == since[7] == "-":
            since += " 00:00:00"
        args.append(f"--since={since}")
    if not include_merges:
        args.append("--no-merges")
    return args


def is_bot(name, email, ignored):
    if name.lower().endswith("[bot]") or "[bot]@" in email.lower():
        return True
    return name.lower() in ignored or email.lower() in ignored


TRAILER = re.compile(r"^\s*(.*?)\s*<([^<>\s]+@[^<>\s]+)>\s*$")
CO_AUTHORS = "%(trailers:key=Co-authored-by,valueonly,separator=%x1d)"


def mailmapped(people):
    """Apply .mailmap to "Name <email>" strings, which git log's %aN/%aE don't do for trailers."""
    if not people:
        return {}
    out = git("check-mailmap", *people).splitlines()
    return dict(zip(people, out))


def ignored_revs(path=".git-blame-ignore-revs"):
    """Commit hashes listed in the repo's blame-ignore file (mass reformats), lowercased."""
    try:
        with open(path, encoding="utf-8") as f:
            revs = {l.split("#")[0].strip().lower() for l in f}
    except OSError:
        return set()
    # Short entries would match many commits by prefix, so require at least 7 hex digits.
    return {r for r in revs if len(r) >= 7 and all(c in "0123456789abcdef" for c in r)}


def collect(excludes, since="", include_merges=False, ignored=(), extensions=(".swift",), skip_marked=True,
            co_authors=False, skip_revs=()):
    """Return {email: {"name", "commits", "added", "removed", "files"}} for HEAD's history.
    With co_authors, each Co-authored-by person also gets the commit and an even share of its lines.
    Commits in skip_revs (full or abbreviated hashes) still count as commits but add no lines or files."""
    ignored = {a.lower() for a in ignored}
    extensions = tuple(extensions)
    filters = log_filters(since, include_merges)
    fmt = "%aN%x1f%aE" + (f"%x1f{CO_AUTHORS}" if co_authors else "")
    stats = {}
    canon = {}

    def person(name, email):
        key = email.lower()
        if key not in stats:  # log is newest first, so the first name seen is the current one
            stats[key] = {"name": name, "commits": 0, "added": 0, "removed": 0, "files": set()}
        return stats[key]

    def authors(header):
        """The commit's people, author first, without bots or duplicates."""
        name, email, *rest = header.split("\x1f")
        people = [(name, email)]
        for raw in (rest[0].split("\x1d") if rest and rest[0] else []):
            m = TRAILER.match(canon.get(raw, raw))
            if m:
                people.append(m.groups())
        seen, keep = set(), []
        for n, e in people:
            if e.lower() not in seen and not is_bot(n, e, ignored):
                seen.add(e.lower())
                keep.append(person(n, e))
        return keep

    # Pass 1: commit counts over all files, so a commit that only touches the
    # Xcode project still counts as a commit.
    # split("\n"), not splitlines(): splitlines also breaks on the \x1d trailer separator.
    lines = git("log", *filters, f"--format={fmt}").split("\n")[:-1]
    if co_authors:
        canon = mailmapped(sorted({t for l in lines for t in l.split("\x1f")[2].split("\x1d") if t}))
    for line in lines:
        for p in authors(line):
            p["commits"] += 1

    # Pass 2: line counts, with excluded paths filtered out by git's own glob pathspec.
    pathspec = ["--", "."] + [f":(glob,exclude){p}" for p in excludes] + (MARKED_EXCLUDES if skip_marked else [])
    skip_revs = tuple(skip_revs)
    out = git("log", *filters, "--full-history", "-M", "--numstat", "-z", f"--format=%x1e%H%x1f{fmt}", *pathspec)
    for record in out.split("\x1e")[1:]:
        header, _, body = record.partition("\0")
        sha, _, header = header.partition("\x1f")
        people = authors(header)
        if not people or (skip_revs and sha.startswith(skip_revs)):
            continue
        added = removed = 0
        files = set()
        tokens = iter(body.lstrip("\n").split("\0"))
        for tok in tokens:
            tok = tok.lstrip("\n")
            if not tok:
                continue
            a, r, path = tok.split("\t", 2)
            if not path:  # rename: "add\tdel\t\0old\0new"
                next(tokens)
                path = next(tokens)
            files.add(path)
            if path.endswith(extensions) and a != "-":  # "-" marks a binary file
                added += int(a)
                removed += int(r)
        # Split evenly; any remainder goes to the first people listed (author first), so totals stay exact.
        k = len(people)
        for i, p in enumerate(people):
            p["files"] |= files
            p["added"] += added // k + (i < added % k)
            p["removed"] += removed // k + (i < removed % k)
    return stats


LOGIN = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")
GHOST = '<img src="https://github.com/ghost.png?size=64" width="32" height="32" alt="">'
NOREPLY = re.compile(r"^(?:\d+\+)?([A-Za-z0-9-]+)@users\.noreply\.github\.com$", re.I)


def ranked(stats):
    """[(email, stats)] sorted by lines added, then commits, then name."""
    return sorted(stats.items(), key=lambda kv: (-kv[1]["added"], -kv[1]["commits"], kv[1]["name"].lower()))


def login_for(email, token="", repo=""):
    """GitHub login for a commit email, or None. Noreply emails need no network."""
    m = NOREPLY.match(email)
    if m:
        return m.group(1)
    if not (token and repo):
        return None
    url = f"https://api.github.com/repos/{repo}/commits?per_page=1&author={urllib.parse.quote(email)}"
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}",
                                               "Accept": "application/vnd.github+json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            commits = json.load(r)
        login = (commits[0].get("author") or {}).get("login") if commits else None
    except (OSError, ValueError, LookupError):  # network, JSON or shape problems: just skip the avatar
        return None
    return login if login and LOGIN.match(login) else None


def md_escape(text):
    """Make a git author name safe inside a Markdown table cell."""
    return re.sub(r"([\\`*_\[\]|])", r"\\\1", html.escape(text, quote=False))


def bar(share, width=10):
    filled = round(share * width)
    return "█" * filled + "▁" * (width - filled)  # ▁ track reads cleaner than ░ in both themes


def render(stats, max_rows, label="Swift", logins=None):
    logins = logins or {}
    rows = ranked(stats)
    total = sum(s["added"] for s in stats.values())
    show_avatars = any(logins.get(email) for email, _ in rows[:max_rows])
    head = (["|   "] if show_avatars else []) + [f"| Contributor | {label} written | Share | Commits | Files |"]
    align = ([":-:|"] if show_avatars else []) + [":--|--:|:--|--:|--:|"]
    lines = ["".join(head), "|" + "".join(align)]
    for email, s in rows[:max_rows]:
        name, login = md_escape(s["name"]), logins.get(email)
        who = f"[**{name}**](https://github.com/{login})" if login else f"**{name}**"
        # Our own profile link; a bare <img> gets auto-linked to the image file by GitHub.
        # No linked account: GitHub's neutral "ghost" avatar, so the column never has gaps.
        avatar = (f'| <a href="https://github.com/{login}"><img src="https://github.com/{login}.png?size=64" '
                  'width="32" height="32" alt=""></a> '
                  if login else f"| {GHOST} ") if show_avatars else ""
        share = s["added"] / total if total else 0
        lines.append(f"{avatar}| {who} | +{s['added']:,} / −{s['removed']:,} | `{bar(share)}` {share:.0%} "
                     f"| {s['commits']:,} | {len(s['files']):,} |")
    people = len(rows)
    more = f" ({people - max_rows} more not shown)" if people > max_rows else ""
    lines += ["", f"<sub>{people} contributor{'s' if people != 1 else ''}{more} · {total:,} {label} lines added · "
                  "counted by [FairCommit](https://github.com/marketplace/actions/faircommit)</sub>"]
    return "\n".join(lines)


def replace_between(text, start, end, table):
    """Put table between the two markers. Raises ValueError if the markers are missing."""
    start_tag, end_tag = f"<!-- {start} -->", f"<!-- {end} -->"
    i, j = text.find(start_tag), text.find(end_tag)
    if i == -1 or j == -1 or j < i:
        raise ValueError(f"README needs {start_tag} followed by {end_tag}")
    return text[: i + len(start_tag)] + "\n" + table + "\n" + text[j:]


def main():
    env = os.environ.get
    if git("rev-parse", "--is-shallow-repository").strip() == "true":
        sys.exit("::error::Shallow clone: totals would be wrong. Set fetch-depth: 0 on actions/checkout.")

    use_defaults = env("FC_DEFAULT_EXCLUDES", "true") == "true"
    try:
        extensions, excludes, label = resolve(env("FC_PRESET", "ios"), env("FC_EXTENSIONS", ""), use_defaults)
    except ValueError as e:
        sys.exit(f"::error::{e}")
    excludes += [p.strip() for p in env("FC_EXCLUDE", "").splitlines() if p.strip()]
    ignored = [a.strip() for a in env("FC_IGNORE_AUTHORS", "").splitlines() if a.strip()]
    ignored += [env("FC_SELF_EMAIL")] if env("FC_SELF_EMAIL") else []  # the action's own commits
    stats = collect(excludes, env("FC_SINCE", ""), env("FC_INCLUDE_MERGES", "false") == "true",
                    ignored, extensions, skip_marked=use_defaults, co_authors=env("FC_CO_AUTHORS", "false") == "true",
                    skip_revs=ignored_revs() if use_defaults else ())
    max_rows = int(env("FC_MAX_ROWS", "20"))
    token, repo = env("FC_TOKEN", ""), env("GITHUB_REPOSITORY", "")
    logins = {email: login_for(email, token, repo) for email, _ in ranked(stats)[:max_rows]}
    table = render(stats, max_rows, label, logins)
    print(table)
    if env("GITHUB_STEP_SUMMARY"):  # the run's summary page, so PR and dry runs still show the table
        with open(env("GITHUB_STEP_SUMMARY"), "a", encoding="utf-8") as f:
            f.write(f"## Contributors\n\n{table}\n")

    readme = env("FC_README", "")
    changed = False
    if readme:
        with open(readme, encoding="utf-8") as f:
            old = f.read()
        try:
            new = replace_between(old, env("FC_MARKER_START", "faircommit:start"),
                                  env("FC_MARKER_END", "faircommit:end"), table)
        except ValueError as e:
            sys.exit(f"::error::{e}")
        changed = new != old
        if changed:
            with open(readme, "w", encoding="utf-8") as f:
                f.write(new)

    if env("GITHUB_OUTPUT"):
        with open(env("GITHUB_OUTPUT"), "a") as f:
            f.write(f"changed={str(changed).lower()}\n")


if __name__ == "__main__":
    main()
