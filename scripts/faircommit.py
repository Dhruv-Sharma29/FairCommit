#!/usr/bin/env python3
"""FairCommit: contributor stats for iOS repos, counting Swift and ignoring Xcode noise.

Run from the root of a git repo. Settings come from FC_* environment variables
(the action sets them from its inputs). With FC_README unset it only prints the table.
Python 3.9+ and stdlib only, so it runs on stock GitHub Ubuntu runners.
"""
import os
import subprocess
import sys

DEFAULT_EXCLUDES = [
    "**/*.xcodeproj/**",
    "**/*.xcworkspace/**",
    "**/*.storyboard",
    "**/*.xib",
    "**/*.xcassets/**",
    "**/Pods/**",
    "**/Carthage/**",
    "**/.build/**",
    "**/SourcePackages/**",
    "**/Package.resolved",
    "**/Podfile.lock",
    "**/Generated/**",
    "**/*.generated.swift",
]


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


def collect(excludes, since="", include_merges=False, ignored=(), extensions=(".swift",)):
    """Return {email: {"name", "commits", "added", "removed", "files"}} for HEAD's history."""
    ignored = {a.lower() for a in ignored}
    extensions = tuple(extensions)
    filters = log_filters(since, include_merges)
    stats = {}

    def person(name, email):
        key = email.lower()
        if key not in stats:  # log is newest first, so the first name seen is the current one
            stats[key] = {"name": name, "commits": 0, "added": 0, "removed": 0, "files": set()}
        return stats[key]

    # Pass 1: commit counts over all files, so a commit that only touches the
    # Xcode project still counts as a commit.
    for line in git("log", *filters, "--format=%aN%x1f%aE").splitlines():
        name, email = line.split("\x1f")
        if not is_bot(name, email, ignored):
            person(name, email)["commits"] += 1

    # Pass 2: line counts, with excluded paths filtered out by git's own glob pathspec.
    pathspec = ["--", "."] + [f":(glob,exclude){p}" for p in excludes]
    out = git("log", *filters, "-M", "--numstat", "-z", "--format=%x1e%aN%x1f%aE", *pathspec)
    for record in out.split("\x1e")[1:]:
        header, _, body = record.partition("\0")
        name, email = header.split("\x1f")
        if is_bot(name, email, ignored):
            continue
        p = person(name, email)
        tokens = iter(body.lstrip("\n").split("\0"))
        for tok in tokens:
            tok = tok.lstrip("\n")
            if not tok:
                continue
            added, removed, path = tok.split("\t", 2)
            if not path:  # rename: "add\tdel\t\0old\0new"
                next(tokens)
                path = next(tokens)
            p["files"].add(path)
            if path.endswith(extensions) and added != "-":  # "-" marks a binary file
                p["added"] += int(added)
                p["removed"] += int(removed)
    return stats


def render(stats, max_rows, label="Swift"):
    rows = sorted(stats.values(), key=lambda s: (-s["added"], -s["commits"], s["name"].lower()))
    lines = [
        f"| Contributor | Commits | {label} + | {label} − | Files touched |",
        "|---|---:|---:|---:|---:|",
    ]
    for s in rows[:max_rows]:
        name = s["name"].replace("|", "\\|")
        lines.append(f"| {name} | {s['commits']} | {s['added']} | {s['removed']} | {len(s['files'])} |")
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

    excludes = DEFAULT_EXCLUDES if env("FC_DEFAULT_EXCLUDES", "true") == "true" else []
    excludes = excludes + [p.strip() for p in env("FC_EXCLUDE", "").splitlines() if p.strip()]
    ignored = [a.strip() for a in env("FC_IGNORE_AUTHORS", "").splitlines() if a.strip()]
    extensions = env("FC_EXTENSIONS", "").split() or [".swift"]
    stats = collect(excludes, env("FC_SINCE", ""), env("FC_INCLUDE_MERGES", "false") == "true",
                    ignored, extensions)
    label = "Swift" if extensions == [".swift"] else "Code"
    table = render(stats, int(env("FC_MAX_ROWS", "20")), label)
    print(table)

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
