#!/usr/bin/env python3
"""FairCommit: contributor stats that count real code and ignore tooling noise (Swift/Xcode by default).

Run from the root of a git repo. Settings come from FC_* environment variables
(the action sets them from its inputs). With FC_README unset it only prints the table.
Python 3.9+ and stdlib only, so it runs on stock GitHub Ubuntu runners.
"""
import concurrent.futures
import datetime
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
    "ios-objc": {"label": "Swift/ObjC", "extensions": [".swift", ".m", ".mm", ".h"], "excludes": None},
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
PRESETS["ios-objc"]["excludes"] = PRESETS["ios"]["excludes"]
DEFAULT_EXCLUDES = PRESETS["ios"]["excludes"]

# Where each ecosystem keeps tests, for the optional Tests column.
TEST_GLOBS = {
    "ios": ["**/*Tests/**"], "ios-objc": ["**/*Tests/**"],
    "android": ["**/src/test/**", "**/src/androidTest/**"],
    "web": ["**/*.test.*", "**/*.spec.*", "**/__tests__/**"],
    "python": ["**/tests/**", "**/test_*.py"],
    "go": ["**/*_test.go"],
    "rust": ["**/tests/**"],
}


def test_globs(preset="ios"):
    return list(dict.fromkeys(g for n in (preset.lower().split() or ["ios"]) for g in TEST_GLOBS.get(n, [])))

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


def code_pathspec(excludes, skip_marked, include=(".",)):
    return ["--", *include] + [f":(glob,exclude){p}" for p in excludes] + (MARKED_EXCLUDES if skip_marked else [])


def collect(excludes, since="", include_merges=False, ignored=(), extensions=(".swift",), skip_marked=True,
            co_authors=False, skip_revs=(), tests=(), rev_range=""):
    """Return {email: {"name", "commits", "added", "removed", "files", "tests_added"}} for HEAD's history,
    or for rev_range (e.g. "HEAD^1..HEAD^2", a pull request's own commits).
    files holds only code files (paths ending in one of extensions).
    With co_authors, each Co-authored-by person also gets the commit and an even share of its lines.
    Commits in skip_revs (full or abbreviated hashes) still count as commits but add no lines or files.
    With tests (git globs), tests_added counts lines added in code files under those paths."""
    ignored = {a.lower() for a in ignored}
    extensions = tuple(extensions)
    filters = log_filters(since, include_merges) + ([rev_range] if rev_range else [])
    fmt = "%aN%x1f%aE" + (f"%x1f{CO_AUTHORS}" if co_authors else "")
    stats = {}
    canon = {}
    skip_revs = tuple(skip_revs)

    def person(name, email):
        key = email.lower()
        if key not in stats:  # log is newest first, so the first name seen is the current one
            stats[key] = {"name": name, "commits": 0, "added": 0, "removed": 0, "files": set(), "tests_added": 0}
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

    def numstat(pathspec):
        """Yield (people, code lines added, removed, code files) per commit under pathspec."""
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
                if path.endswith(extensions):
                    files.add(path)
                    if a != "-":  # "-" marks a binary file
                        added += int(a)
                        removed += int(r)
            yield people, added, removed, files

    def share(n, k, i):
        """Person i's part of n split k ways; the remainder goes to the first people (author first)."""
        return n // k + (i < n % k)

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
    for people, added, removed, files in numstat(code_pathspec(excludes, skip_marked)):
        for i, p in enumerate(people):
            p["files"] |= files
            p["added"] += share(added, len(people), i)
            p["removed"] += share(removed, len(people), i)

    # Pass 3 (optional): the same count limited to test paths, so git matches the globs exactly as above.
    if tests:
        spec = code_pathspec(excludes, skip_marked, include=[f":(glob){t}" for t in tests])
        for people, added, _, _ in numstat(spec):
            for i, p in enumerate(people):
                p["tests_added"] += share(added, len(people), i)
    return stats


def surviving(stats, extensions, excludes, skip_marked=True, ignored=(), skip_revs=(), workers=None):
    """Add "surviving": each person's lines still at HEAD in code files, by git blame (which applies
    .mailmap). Credits commit authors only, never co-authors. People without a row are not added."""
    ignored = {a.lower() for a in ignored}
    files = [f for f in git("ls-files", "-z", *code_pathspec(excludes, skip_marked)).split("\0")
             if f and f.endswith(tuple(extensions))]
    # blame stops with "invalid object name" on any entry it can't resolve, and it rejects abbreviated
    # hashes, so pass only real commits, written out in full.
    revs = [r.stdout.strip() for r in (subprocess.run(["git", "rev-parse", "-q", "--verify", f"{h}^{{commit}}"],
                                                      capture_output=True, text=True) for h in skip_revs)
            if r.returncode == 0]
    ignore_args = []
    if revs:
        path = os.path.join(git("rev-parse", "--git-dir").strip(), "faircommit-ignore-revs")
        with open(path, "w") as f:
            f.write("\n".join(revs) + "\n")
        ignore_args = ["--ignore-revs-file", path]

    def blame(path):
        out = subprocess.run(["git", "blame", "--line-porcelain", "-w", "-M", "-C", *ignore_args, "HEAD", "--", path],
                             capture_output=True, text=True, errors="replace").stdout
        count, name = {}, ""
        for line in out.splitlines():
            if line.startswith("author "):
                name = line[7:]
            elif line.startswith("author-mail "):
                email = line[12:].strip("<>").lower()
                if not is_bot(name, email, ignored):
                    count[email] = count.get(email, 0) + 1
        return count

    for s in stats.values():
        s["surviving"] = 0
    workers = workers or 2 * (os.cpu_count() or 2)  # each worker mostly waits on its git process
    with concurrent.futures.ThreadPoolExecutor(workers) as pool:  # one git process per file
        for count in pool.map(blame, files):
            for email, n in count.items():
                if email in stats:
                    stats[email]["surviving"] += n
    return stats


LOGIN = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")
GHOST = '<img src="https://github.com/ghost.png?size=64" width="32" height="32" alt="">'
NOREPLY = re.compile(r"^(?:\d+\+)?([A-Za-z0-9-]+)@users\.noreply\.github\.com$", re.I)


def ranked(stats):
    """[(email, stats)] sorted by lines added, then commits, then name."""
    return sorted(stats.items(), key=lambda kv: (-kv[1]["added"], -kv[1]["commits"], kv[1]["name"].lower()))


def api(url, token, data=None, method=None):
    """JSON from the GitHub API. Raises urllib.error.HTTPError / OSError on failure."""
    req = urllib.request.Request(url, data=json.dumps(data).encode() if data is not None else None, method=method,
                                 headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                                          "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)


lookup_failures = 0  # login lookups that failed (network, rate limit), as opposed to "no account"


def login_for(email, token="", repo=""):
    """GitHub login for a commit email, or None. Noreply emails need no network."""
    global lookup_failures
    m = NOREPLY.match(email)
    if m:
        return m.group(1)
    if not (token and repo):
        return None
    url = f"https://api.github.com/repos/{repo}/commits?per_page=1&author={urllib.parse.quote(email)}"
    try:
        commits = api(url, token)
        login = (commits[0].get("author") or {}).get("login") if commits else None
    except (OSError, ValueError, LookupError):  # network, JSON or shape problems: just skip the avatar
        lookup_failures += 1
        return None
    return login if login and LOGIN.match(login) else None


def duplicates(stats, logins=None):
    """Rows that look like one person under several emails: same name (casefolded, spaces collapsed)
    or the same GitHub login (from a noreply email or looked up). Returns [(rows sorted by commits,
    mailmap line)]. Never merges, since two people can share a name."""
    logins = logins or {}
    groups = {}
    for email, s in stats.items():
        keys = {"name:" + " ".join(s["name"].casefold().split())}
        m = NOREPLY.match(email)
        login = m.group(1) if m else logins.get(email)
        if login:
            keys.add("login:" + login.lower())
        for k in keys:
            groups.setdefault(k, set()).add(email)
    merged = []  # groups that share an email are one person, e.g. matched by name and by login
    for emails in groups.values():
        for m in [m for m in merged if m & emails]:
            merged.remove(m)
            emails = emails | m
        merged.append(emails)
    found = []
    for emails in merged:
        if len(emails) < 2:
            continue
        rows = sorted(emails, key=lambda e: (-stats[e]["commits"], e))
        keep = rows[0]
        line = "\n".join(f"{stats[keep]['name']} <{keep}> <{e}>" for e in rows[1:])
        found.append((rows, line))
    return found


# GraphQL cost is about PRs x reviews requested / 100, so reviews(first: 50) is ~0.5 points per PR:
# about 2,000 PRs per hour on GITHUB_TOKEN's 1,000 points. (latestReviews is cheaper but undercounted
# reviewers on pallets/click.) ponytail: a PR with more than 50 reviews loses the later reviewers.
GRAPHQL = """query($owner: String!, $name: String!, $cursor: String) {
  repository(owner: $owner, name: $name) {
    pullRequests(states: MERGED, first: 100, after: $cursor, orderBy: {field: UPDATED_AT, direction: DESC}) {
      pageInfo { hasNextPage endCursor }
      nodes { mergedAt updatedAt author { __typename login }
              reviews(first: 50) { nodes { state author { __typename login } } } }
    }
  }
}"""


def since_cutoff(since):
    """The since value as a UTC datetime, parsed by git itself (so "30 days ago" works), or None."""
    if not since:
        return None
    out = git("rev-parse", log_filters(since, True)[1]).strip()  # prints --max-age=<unix time>
    return datetime.datetime.fromtimestamp(int(out.split("=", 1)[1]), datetime.timezone.utc)


def count_reviews(pages, cutoff=None):
    """({login: merged PRs}, {login: PRs reviewed}) from GraphQL pullRequests pages, newest updated first.
    A person counts once per PR they reviewed; self-reviews, bots and pending reviews are skipped."""
    prs, reviews = {}, {}
    human = lambda a: a and a.get("__typename") != "Bot" and not a["login"].endswith("[bot]")
    for page in pages:
        for pr in page["nodes"]:
            if cutoff and pr["mergedAt"] < cutoff.strftime("%Y-%m-%dT%H:%M:%SZ"):
                continue
            author = pr["author"]["login"] if human(pr["author"]) else None
            if author:
                prs[author] = prs.get(author, 0) + 1
            reviewers = {r["author"]["login"] for r in pr["reviews"]["nodes"]
                         if human(r["author"]) and r["state"] != "PENDING"} - {author}
            for login in reviewers:
                reviews[login] = reviews.get(login, 0) + 1
    return prs, reviews


def review_pages(token, repo, cutoff=None):
    """Yield pullRequests pages until PRs were last updated before cutoff (they can't be merged after it)."""
    owner, name = repo.split("/", 1)
    cursor = None
    while True:
        data = api("https://api.github.com/graphql", token,
                   {"query": GRAPHQL, "variables": {"owner": owner, "name": name, "cursor": cursor}})
        if data.get("errors"):
            raise ValueError(data["errors"][0].get("message", "GraphQL error"))
        page = data["data"]["repository"]["pullRequests"]
        yield page
        stale = cutoff and page["nodes"] and page["nodes"][-1]["updatedAt"] < cutoff.strftime("%Y-%m-%dT%H:%M:%SZ")
        if not page["pageInfo"]["hasNextPage"] or stale:
            return
        cursor = page["pageInfo"]["endCursor"]


def add_reviews(stats, logins, prs, reviews):
    """Add "prs" and "reviews" to rows matched by login. People who only review get a row of their own."""
    by_login = {login.lower(): email for email, login in logins.items() if login}
    for s in stats.values():
        s["prs"] = s["reviews"] = 0
    for counts, key in ((prs, "prs"), (reviews, "reviews")):
        for login, n in counts.items():
            email = by_login.get(login.lower())
            if email is None:
                email = by_login[login.lower()] = f"@{login.lower()}"
                stats[email] = {"name": login, "commits": 0, "added": 0, "removed": 0, "files": set(),
                                "tests_added": 0, "prs": 0, "reviews": 0}
                if any("surviving" in s for s in stats.values()):
                    stats[email]["surviving"] = 0
                logins[email] = login
            stats[email][key] += n
    return stats


def md_escape(text):
    """Make a git author name safe inside a Markdown table cell."""
    return re.sub(r"([\\`*_\[\]|])", r"\\\1", html.escape(text, quote=False))


def bar(share, width=10):
    filled = round(share * width)
    return "█" * filled + "▁" * (width - filled)  # ▁ track reads cleaner than ░ in both themes


# Optional columns: (stats key, header).
EXTRA = [("tests_added", "Tests"), ("surviving", "Still in code"), ("prs", "PRs merged"), ("reviews", "Reviews")]


def render(stats, max_rows, label="Swift", logins=None, columns=()):
    logins = logins or {}
    extra = [(k, h) for k, h in EXTRA if k in columns]
    rows = ranked(stats)
    total = sum(s["added"] for s in stats.values())
    show_avatars = any(logins.get(email) for email, _ in rows[:max_rows])
    head = (["|   "] if show_avatars else []) + [f"| Contributor | {label} written | Share | Commits | {label} files |"]
    head += [f" {h} |" for _, h in extra]
    align = ([":-:|"] if show_avatars else []) + [":--|--:|:--|--:|--:|"] + ["--:|"] * len(extra)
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
                     f"| {s['commits']:,} | {len(s['files']):,} |" + "".join(f" {s[k]:,} |" for k, _ in extra))
    people = len(rows)
    more = f" ({people - max_rows} more not shown)" if people > max_rows else ""
    lines += ["", f"<sub>{people} contributor{'s' if people != 1 else ''}{more} · {total:,} {label} lines added · "
                  "counted by [FairCommit](https://github.com/marketplace/actions/faircommit)</sub>"]
    return "\n".join(lines)


def to_json(stats, label, presets, since, logins, columns=(), emails=False):
    """Schema 1, one line. Emails only on request, since the file may be committed to a public repo."""
    people = []
    for email, s in ranked(stats):
        row = {"name": s["name"], "login": logins.get(email), "commits": s["commits"], "added": s["added"],
               "removed": s["removed"], "files": len(s["files"])}
        row.update({k: s[k] for k, _ in EXTRA if k in columns})
        if emails and not email.startswith("@"):
            row["email"] = email
        people.append(row)
    totals = {"contributors": len(people), "commits": sum(p["commits"] for p in people),
              "added": sum(p["added"] for p in people), "removed": sum(p["removed"] for p in people)}
    doc = {"schema": 1, "label": label, "presets": presets, "since": since or None,
           "generated_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "totals": totals, "contributors": people}
    return json.dumps(doc, ensure_ascii=False, separators=(",", ":"))


def replace_between(text, start, end, table):
    """Put table between the two markers. Raises ValueError if the markers are missing."""
    start_tag, end_tag = f"<!-- {start} -->", f"<!-- {end} -->"
    i, j = text.find(start_tag), text.find(end_tag)
    if i == -1 or j == -1 or j < i:
        raise ValueError(f"README needs {start_tag} followed by {end_tag}")
    return text[: i + len(start_tag)] + "\n" + table + "\n" + text[j:]


PR_MARKER = "<!-- faircommit:pr -->"


def pr_number():
    """The pull request number from the event payload, or None."""
    try:
        with open(os.environ["GITHUB_EVENT_PATH"], encoding="utf-8") as f:
            return json.load(f)["pull_request"]["number"]
    except (KeyError, OSError, ValueError, TypeError):
        return None


def upsert_comment(token, repo, number, body):
    """Update this PR's FairCommit comment (found by its hidden marker) or create one. Returns its URL."""
    base = f"https://api.github.com/repos/{repo}/issues"
    page = 1
    while True:
        comments = api(f"{base}/{number}/comments?per_page=100&page={page}", token)
        for c in comments:
            # Only a bot's comment: a person who pasted the table must not have theirs edited (and can't be).
            if (c.get("user") or {}).get("type") == "Bot" and c.get("body", "").startswith(PR_MARKER):
                return api(f"{base}/comments/{c['id']}", token, {"body": body}, "PATCH")["html_url"]
        if len(comments) < 100:
            return api(f"{base}/{number}/comments", token, {"body": body}, "POST")["html_url"]
        page += 1


def main():
    env = os.environ.get
    summary_file = env("GITHUB_STEP_SUMMARY")

    def summary(text):  # the run's summary page, so PR and dry runs still show the table
        if summary_file:
            with open(summary_file, "a", encoding="utf-8") as f:
                f.write(text)

    if git("rev-parse", "--is-shallow-repository").strip() == "true":
        sys.exit("::error::Shallow clone: totals would be wrong. Set fetch-depth: 0 on actions/checkout.")

    preset = env("FC_PRESET", "ios")
    use_defaults = env("FC_DEFAULT_EXCLUDES", "true") == "true"
    try:
        extensions, excludes, label = resolve(preset, env("FC_EXTENSIONS", ""), use_defaults)
    except ValueError as e:
        sys.exit(f"::error::{e}")
    excludes += [p.strip() for p in env("FC_EXCLUDE", "").splitlines() if p.strip()]
    ignored = [a.strip() for a in env("FC_IGNORE_AUTHORS", "").splitlines() if a.strip()]
    ignored += [env("FC_SELF_EMAIL")] if env("FC_SELF_EMAIL") else []  # the action's own commits
    since = env("FC_SINCE", "")
    skip_revs = ignored_revs() if use_defaults else set()
    flag = lambda name: env(name, "false") == "true"
    columns = []
    tests = []
    if flag("FC_SHOW_TESTS"):
        tests = [t.strip() for t in env("FC_TESTS", "").splitlines() if t.strip()] or test_globs(preset)
        columns.append("tests_added")

    pr_mode = flag("FC_PR_COMMENT")
    rev_range = ""
    if pr_mode:
        if env("GITHUB_EVENT_NAME") not in ("pull_request",):
            pr_mode = False
            print("::notice::pr-comment only runs on pull_request events; using the normal table.")
        elif subprocess.run(["git", "rev-parse", "-q", "--verify", "HEAD^2"], capture_output=True).returncode:
            sys.exit("::error::pr-comment needs the PR merge commit that actions/checkout checks out by default.")
        else:
            rev_range = "HEAD^1..HEAD^2"  # refs/pull/N/merge: base is the first parent, the PR head the second
            # Both columns cover the whole repo (blame at HEAD, every merged PR), not this PR's commits.
            off = [name for var, name in (("FC_SURVIVING", "surviving"), ("FC_REVIEWS", "reviews")) if flag(var)]
            if off:
                print(f"::notice::pr-comment counts only this PR's commits, so {' and '.join(off)} "
                      f"{'is' if len(off) == 1 else 'are'} turned off for this run.")

    stats = collect(excludes, since, flag("FC_INCLUDE_MERGES"), ignored, extensions, skip_marked=use_defaults,
                    co_authors=flag("FC_CO_AUTHORS"), skip_revs=skip_revs, tests=tests, rev_range=rev_range)
    if flag("FC_SURVIVING") and not pr_mode:
        surviving(stats, extensions, excludes, use_defaults, ignored, skip_revs)
        columns.append("surviving")

    max_rows = int(env("FC_MAX_ROWS", "20"))
    token, repo = env("FC_TOKEN", ""), env("GITHUB_REPOSITORY", "")
    want_reviews = flag("FC_REVIEWS") and not pr_mode
    # Reviews are matched by login, so every row needs one; otherwise only the rows shown.
    lookup = ranked(stats) if want_reviews else ranked(stats)[:max_rows]
    logins = {email: login_for(email, token, repo) for email, _ in lookup}
    if want_reviews:
        if not (token and repo):
            print("::notice::reviews needs a token and GITHUB_REPOSITORY; skipping the PRs merged and Reviews columns.")
        else:
            try:
                prs, reviews = count_reviews(review_pages(token, repo, since_cutoff(since)), since_cutoff(since))
                add_reviews(stats, logins, prs, reviews)
                columns += ["prs", "reviews"]
            except (OSError, ValueError, LookupError, TypeError) as e:  # rate limit, permissions, network
                print(f"::notice::Could not read pull requests ({e}); skipping the PRs merged and Reviews columns.")
    logins.update({email: login_for(email) for email in stats if email not in logins})  # noreply only, no network
    if lookup_failures:
        print(f"::notice::{lookup_failures} GitHub login lookup{'s' if lookup_failures != 1 else ''} failed "
              "(network or rate limit). Those people show no avatar"
              + (", and their reviews land on a separate @login row." if want_reviews else "."))

    table = render(stats, max_rows, label, logins, columns)
    print(table)
    summary(f"## Contributors\n\n{table}\n")

    dups = duplicates({e: s for e, s in stats.items() if not e.startswith("@")}, logins)
    if dups:
        lines = []
        for rows, mailmap in dups:
            who = ", ".join(f"{stats[e]['name']} <{e}> ({stats[e]['commits']} commits)" for e in rows)
            print(f"::warning::Possibly one person with several emails: {who}. Add to .mailmap: {mailmap!r}")
            lines.append(f"- {who}\n\n  ```\n  " + mailmap.replace("\n", "\n  ") + "\n  ```")
        summary("\n### Possible duplicates\n\nThese rows may be one person. If so, add the lines to `.mailmap`:\n\n"
                + "\n".join(lines) + "\n")

    if env("FC_JSON_FILE") or env("GITHUB_OUTPUT"):
        doc = to_json(stats, label, preset.lower().split() or ["ios"], since, logins, columns, flag("FC_JSON_EMAILS"))
        if env("FC_JSON_FILE"):
            with open(env("FC_JSON_FILE"), "w", encoding="utf-8") as f:
                f.write(doc + "\n")

    changed = False
    if pr_mode and not (token and repo):
        print("::notice::pr-comment needs a token and GITHUB_REPOSITORY; the table is in the job summary.")
    elif pr_mode:
        number = pr_number()
        # The comment's author is whoever owns the token (github-actions for GITHUB_TOKEN), so name it here.
        body = f"{PR_MARKER}\n### FairCommit: contributors in this pull request\n\n{table}\n"
        try:
            print(f"Comment: {upsert_comment(token, repo, number, body)}")
        except (OSError, ValueError, LookupError, TypeError) as e:
            # Fork PRs get a read-only token, so commenting fails there. The table is still in the summary.
            print(f"::notice::Could not comment on the pull request ({e}). Pull requests from forks get a "
                  "read-only token; the table is in this run's job summary instead.")
    else:
        readme = env("FC_README", "")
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
            if env("FC_JSON_FILE"):
                f.write(f"json={doc}\n")


if __name__ == "__main__":
    main()
