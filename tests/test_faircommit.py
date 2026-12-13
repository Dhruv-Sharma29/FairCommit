"""Builds a throwaway iOS-shaped repo with known history and checks FairCommit's exact numbers.

Run: python3 -m unittest discover tests
"""
import datetime
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "faircommit.py"
sys.path.insert(0, str(SCRIPT.parent))
import faircommit as fc  # noqa: E402

ALICE = ("Alice", "alice@old.com")
ALICE_NEW = ("Alice A.", "alice@new.com")  # same person, second email; merged by .mailmap
BOB = ("Bob", "bob@x.com")
CAROL = ("Carol", "carol@x.com")
DAVE = ("Dave", "dave@x.com")
BOT = ("dependabot[bot]", "49699333+dependabot[bot]@users.noreply.github.com")


def lines(n, word="x"):
    return "".join(f"{word}{i}\n" for i in range(n))


class Fixture:
    def __init__(self, path):
        self.path = Path(path)
        self.day = 0
        self.run("git", "init", "-q", "-b", "main")
        self.run("git", "config", "user.name", "Setup")
        self.run("git", "config", "user.email", "setup@x.com")

    def run(self, *cmd, env=None):
        return subprocess.run(cmd, cwd=self.path, check=True, capture_output=True, text=True,
                              env={**os.environ, **(env or {})}).stdout

    def author_env(self, who):
        self.day += 1
        date = f"2025-01-{self.day:02d}T12:00:00"
        return {"GIT_AUTHOR_NAME": who[0], "GIT_AUTHOR_EMAIL": who[1],
                "GIT_COMMITTER_NAME": who[0], "GIT_COMMITTER_EMAIL": who[1],
                "GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date}

    def commit(self, who, files=None, msg="change"):
        for rel, content in (files or {}).items():
            p = self.path / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(content) if isinstance(content, bytes) else p.write_text(content)
        self.run("git", "add", "-A")
        self.run("git", "commit", "-q", "-m", msg, env=self.author_env(who))


def build(path):
    """Expected (default settings): Alice 2 commits +12 -1, 1 file; Bob 3 commits +5, 1 file;
    Carol 2 commits +1, 2 files. Bot and the merge commit are not counted."""
    r = Fixture(path)
    # 1. Alice: real Swift plus Xcode noise that must not count.
    r.commit(ALICE, {"App/Main.swift": lines(10),
                     "App.xcodeproj/project.pbxproj": lines(500),
                     "App/Base.lproj/Main.storyboard": lines(200)})
    # 2. Bob: vendored Pods Swift (excluded) plus 5 real lines.
    r.commit(BOB, {"Pods/Lib/Lib.swift": lines(1000), "App/Feature.swift": lines(5, "f")})
    # 3. Alice under her second email: +2 -1 in Main.swift.
    r.commit(ALICE_NEW, {"App/Main.swift": lines(9) + "new1\nnew2\n"})
    # 4. Bot: must vanish entirely.
    r.commit(BOT, {"Package.resolved": lines(30), "App/Bump.swift": lines(3, "b")})
    # 5. Bob: touches only the Xcode project. Counts as a commit, no lines.
    r.commit(BOB, {"App.xcodeproj/project.pbxproj": lines(510)})
    # 6. Carol: rename with one added line. Only the +1 should count.
    (r.path / "App/Feature.swift").rename(r.path / "App/Feat.swift")
    r.commit(CAROL, {"App/Feat.swift": lines(5, "f") + "extra\n"})
    # 7. Carol: a binary file. Touched, no lines.
    r.commit(CAROL, {"assets/logo.png": b"\x89PNG\x00\x01\x02"})
    # 8. Bob: generated Swift (excluded).
    r.commit(BOB, {"App/Generated/Strings.swift": lines(50)})
    # 9. Dave: a merge commit only.
    r.run("git", "checkout", "-q", "-b", "side")
    r.commit(CAROL, {"README.md": "side\n"})
    r.run("git", "checkout", "-q", "main")
    r.run("git", "merge", "-q", "--no-ff", "-m", "merge", "side", env=r.author_env(DAVE))
    # .mailmap left uncommitted: git reads it from the working tree, and it keeps the file out of the counts.
    (r.path / ".mailmap").write_text("Alice <alice@old.com> <alice@new.com>\n")
    return r


class FairCommitTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.repo = build(cls.tmp.name)
        cls.cwd = os.getcwd()
        os.chdir(cls.repo.path)

    @classmethod
    def tearDownClass(cls):
        os.chdir(cls.cwd)
        cls.tmp.cleanup()

    def summary(self, **kw):
        stats = fc.collect(fc.DEFAULT_EXCLUDES, **kw)
        return {s["name"]: (s["commits"], s["added"], s["removed"], len(s["files"])) for s in stats.values()}

    def test_default_counts(self):
        self.assertEqual(self.summary(), {
            # Carol's side-branch README commit is reachable from main, so it counts: 3 commits.
            # Files counts code files only: Carol's PNG and README don't count.
            "Alice": (2, 12, 1, 1),
            "Bob": (3, 5, 0, 1),
            "Carol": (3, 1, 0, 1),
        })

    def test_merges_counted_when_asked(self):
        self.assertEqual(self.summary(include_merges=True)["Dave"], (1, 0, 0, 0))

    def test_since(self):
        # Commits 1-4 are dated Jan 1-4.
        self.assertEqual(self.summary(since="2025-01-05"), {
            "Bob": (2, 0, 0, 0),
            "Carol": (3, 1, 0, 1),
        })

    def test_ignore_authors(self):
        self.assertNotIn("Bob", self.summary(ignored=["BOB@x.com"]))

    def test_without_default_excludes_noise_returns(self):
        stats = fc.collect([])
        bob = next(s for s in stats.values() if s["name"] == "Bob")
        self.assertEqual(bob["added"], 5 + 1000 + 50)  # Pods + Generated Swift now count

    def test_extensions(self):
        stats = fc.collect(fc.DEFAULT_EXCLUDES, extensions=[".swift", ".md"])
        carol = next(s for s in stats.values() if s["name"] == "Carol")
        self.assertEqual(carol["added"], 1 + 1)  # rename's +1 Swift, plus README.md's 1 line

    def test_render_order_rows_and_footer(self):
        # Swift added: Alice 12, Bob 5, Carol 1, total 18.
        lines = fc.render(fc.collect(fc.DEFAULT_EXCLUDES), max_rows=2).splitlines()
        self.assertEqual(lines[0], "| Contributor | Swift written | Share | Commits | Swift files |")
        self.assertEqual(lines[2:4], ["| **Alice** | +12 / −1 | `███████▁▁▁` 67% | 2 | 1 |",
                                      "| **Bob** | +5 / −0 | `███▁▁▁▁▁▁▁` 28% | 3 | 1 |"])
        self.assertIn("3 contributors (1 more not shown) · 18 Swift lines added", lines[-1])

    def test_render_with_avatars(self):
        stats = fc.collect(fc.DEFAULT_EXCLUDES)
        lines = fc.render(stats, max_rows=2, logins={"alice@old.com": "alice-gh"}).splitlines()
        self.assertEqual(lines[1], "|:-:|:--|--:|:--|--:|--:|")
        self.assertTrue(lines[2].startswith(
            '| <a href="https://github.com/alice-gh"><img src="https://github.com/alice-gh.png?size=64" '
            'width="32" height="32" alt=""></a> '
            "| [**Alice**](https://github.com/alice-gh) |"))
        # No login: GitHub's ghost avatar, unlinked, so the column has no gaps.
        self.assertTrue(lines[3].startswith(
            '| <img src="https://github.com/ghost.png?size=64" width="32" height="32" alt=""> | **Bob** |'))

    def test_login_for_noreply_without_network(self):
        self.assertEqual(fc.login_for("12345+octo-cat@users.noreply.github.com"), "octo-cat")
        self.assertEqual(fc.login_for("octo@users.noreply.github.com"), "octo")
        self.assertIsNone(fc.login_for("alice@old.com"))  # no token: no API call, no avatar

    def test_names_are_escaped(self):
        self.assertEqual(fc.md_escape("A|B <img> *x*"), "A\\|B &lt;img&gt; \\*x\\*")

    def test_replace_between(self):
        text = "a\n<!-- s -->\nold\n<!-- e -->\nb\n"
        self.assertEqual(fc.replace_between(text, "s", "e", "T"), "a\n<!-- s -->\nT\n<!-- e -->\nb\n")
        with self.assertRaises(ValueError):
            fc.replace_between("no markers", "s", "e", "T")

    def run_script(self, cwd, **env):
        out = Path(cwd) / "gh_output"
        out.write_text("")
        full = {**os.environ, "GITHUB_OUTPUT": str(out), **env}
        p = subprocess.run([sys.executable, str(SCRIPT)], cwd=cwd, env=full, capture_output=True, text=True)
        return p, out.read_text()

    def test_end_to_end_readme_and_no_op_rerun(self):
        readme = self.repo.path / "STATS.md"
        readme.write_text("# Team\n<!-- faircommit:start -->\n<!-- faircommit:end -->\n")
        p, out = self.run_script(self.repo.path, FC_README="STATS.md")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(out, "changed=true\n")
        self.assertIn("| **Alice** | +12 / −1 |", readme.read_text())
        # Second run: same numbers, so no change and no bot commit (prevents a workflow loop).
        p, out = self.run_script(self.repo.path, FC_README="STATS.md")
        self.assertEqual(out, "changed=false\n")

    def test_own_commits_not_counted(self):
        # The action passes its committer email as FC_SELF_EMAIL; that author must vanish.
        p, _ = self.run_script(self.repo.path, FC_SELF_EMAIL="bob@x.com")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertNotIn("**Bob**", p.stdout)
        self.assertIn("**Alice**", p.stdout)

    def test_missing_markers_fail(self):
        (self.repo.path / "PLAIN.md").write_text("# nothing\n")
        p, _ = self.run_script(self.repo.path, FC_README="PLAIN.md")
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("needs <!-- faircommit:start -->", p.stderr)

    def test_gitattributes_generated_and_vendored_skipped(self):
        with tempfile.TemporaryDirectory() as d:
            r = Fixture(d)
            r.commit(ALICE, {".gitattributes": "SwiftGen/** linguist-generated\n"
                                               "Proto/*.swift linguist-generated=true\n"
                                               "ThirdParty/** linguist-vendored\n"
                                               "Proto/Keep.swift linguist-generated=false\n",
                             "App/Real.swift": lines(4),           # counted
                             "SwiftGen/Assets.swift": lines(100),  # bare attribute: skipped
                             "Proto/Api.swift": lines(200),        # =true: skipped
                             "Proto/Keep.swift": lines(3),         # =false overrides: counted
                             "ThirdParty/Lib.swift": lines(300)})  # vendored: skipped
            marked = self.collect_in(d, [])
            unmarked = self.collect_in(d, [], skip_marked=False)
        self.assertEqual(marked["alice@old.com"]["added"], 4 + 3)
        self.assertEqual(unmarked["alice@old.com"]["added"], 4 + 100 + 200 + 3 + 300)

    @staticmethod
    def run_in(path, fn, *args, **kw):
        cwd = os.getcwd()
        os.chdir(path)
        try:
            return fn(*args, **kw)
        finally:
            os.chdir(cwd)

    def collect_in(self, path, *args, **kw):
        return self.run_in(path, fc.collect, *args, **kw)

    def test_side_branch_hidden_by_history_simplification_still_counts(self):
        # A merge whose tree equals one parent makes `git log -- <paths>` skip the other side.
        # Seen on pallets/click: 9 commits went missing until the lines pass used --full-history.
        with tempfile.TemporaryDirectory() as d:
            r = Fixture(d)
            r.commit(ALICE, {"App/Base.swift": lines(2)})
            r.run("git", "checkout", "-q", "-b", "side")
            r.commit(BOB, {"App/Same.swift": lines(6)})
            r.run("git", "checkout", "-q", "main")
            r.commit(CAROL, {"App/Same.swift": lines(6)})  # same change landed on main too
            r.run("git", "merge", "-q", "--no-edit", "side", env=r.author_env(DAVE))
            stats = self.collect_in(d, fc.DEFAULT_EXCLUDES)
        self.assertEqual(stats["bob@x.com"]["added"], 6)
        self.assertEqual(stats["carol@x.com"]["added"], 6)

    def test_co_authors_split_lines_and_share_commits(self):
        with tempfile.TemporaryDirectory() as d:
            r = Fixture(d)
            (r.path / ".mailmap").write_text("Bob <bob@x.com> <bob@old.com>\n")
            r.commit(ALICE, {"App/A.swift": lines(7)},
                     msg="Pair work\n\nCo-authored-by: Bobby <bob@old.com>\n"      # mailmapped to bob@x.com
                         "Co-authored-by: Alice <alice@old.com>\n"                 # the author again: ignored
                         "Co-authored-by: helper[bot] <1+helper[bot]@users.noreply.github.com>\n")  # bot: ignored
            r.commit(BOB, {"App/B.swift": lines(3)}, msg="Solo")
            off = self.collect_in(d, [])
            on = self.collect_in(d, [], co_authors=True)
        self.assertEqual((off["alice@old.com"]["added"], off["bob@x.com"]["added"]), (7, 3))
        # 7 lines split two ways: 4 to the author (remainder goes first), 3 to Bob. Total stays 10.
        self.assertEqual((on["alice@old.com"]["added"], on["bob@x.com"]["added"]), (4, 3 + 3))
        self.assertEqual((on["alice@old.com"]["commits"], on["bob@x.com"]["commits"]), (1, 2))
        self.assertEqual(on["bob@x.com"]["files"], {"App/A.swift", "App/B.swift"})
        self.assertNotIn("1+helper[bot]@users.noreply.github.com", on)

    def test_blame_ignore_revs_skip_lines_and_summary_shows_table(self):
        with tempfile.TemporaryDirectory() as d:
            r = Fixture(d)
            r.commit(ALICE, {"App/A.swift": lines(5)})
            r.commit(BOB, {"App/A.swift": lines(5, "y")}, msg="Run the formatter")  # rewrites all 5 lines
            sha = r.run("git", "rev-parse", "HEAD").strip()
            (r.path / ".git-blame-ignore-revs").write_text(f"# formatter\n{sha[:12]}  # short hash is fine\nabc\n")
            p, _ = self.run_script(d, GITHUB_STEP_SUMMARY=str(r.path / "summary.md"))
            summary = (r.path / "summary.md").read_text()
            off = self.collect_in(d, [])
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("| **Alice** | +5 / −0 |", p.stdout)
        self.assertIn("| **Bob** | +0 / −0 |", p.stdout)   # still listed: the commit counts, its lines don't
        self.assertTrue(summary.startswith("## Contributors\n\n| Contributor |"))
        self.assertIn("| **Alice** | +5 / −0 |", summary)
        self.assertEqual(off["bob@x.com"]["added"], 5)       # collect() alone doesn't read the file

    def dated_commit(self, r, who, files, days_ago, msg="change"):
        """Commit with author and committer dates set relative to now (Fixture uses fixed 2025 dates)."""
        for rel, content in files.items():
            (r.path / rel).parent.mkdir(parents=True, exist_ok=True)
            (r.path / rel).write_text(content)
        when = (datetime.datetime.now() - datetime.timedelta(days=days_ago)).strftime("%Y-%m-%dT%H:%M:%S")
        r.run("git", "add", "-A")
        r.run("git", "commit", "-q", "-m", msg, env={"GIT_AUTHOR_NAME": who[0], "GIT_AUTHOR_EMAIL": who[1],
              "GIT_COMMITTER_NAME": who[0], "GIT_COMMITTER_EMAIL": who[1],
              "GIT_AUTHOR_DATE": when, "GIT_COMMITTER_DATE": when})

    def test_relative_since(self):
        with tempfile.TemporaryDirectory() as d:
            r = Fixture(d)
            self.dated_commit(r, ALICE, {"App/Old.swift": lines(9)}, days_ago=40)
            self.dated_commit(r, BOB, {"App/New.swift": lines(4)}, days_ago=5)
            stats = self.collect_in(d, [], since="30 days ago")
            cutoff = self.run_in(d, fc.since_cutoff, "30 days ago")
        self.assertEqual({k: v["added"] for k, v in stats.items()}, {"bob@x.com": 4})
        age = datetime.datetime.now(datetime.timezone.utc) - cutoff
        self.assertTrue(datetime.timedelta(days=29, hours=23) < age < datetime.timedelta(days=30, minutes=1))

    def test_files_column_counts_code_files_only(self):
        with tempfile.TemporaryDirectory() as d:
            Fixture(d).commit(ALICE, {"App/A.swift": lines(2), "README.md": lines(5), "icon.png": b"\x89PNG\x00"})
            self.assertEqual(self.collect_in(d, [])["alice@old.com"]["files"], {"App/A.swift"})

    def test_duplicate_identities(self):
        stats = {
            "alice@old.com": {"name": "Alice  Smith", "commits": 5},
            "alice@new.com": {"name": "alice smith", "commits": 9},
            "123+bob@users.noreply.github.com": {"name": "Bob", "commits": 2},
            "bob@users.noreply.github.com": {"name": "Robert", "commits": 1},
            "carol@x.com": {"name": "Carol", "commits": 3},
            "dave@x.com": {"name": "Dave", "commits": 3},
        }
        stats["eddie@work.com"] = {"name": "Edward G", "commits": 4}
        stats["99+rowlando@users.noreply.github.com"] = {"name": "Edward Girling", "commits": 26}
        found = sorted(fc.duplicates(stats, {"eddie@work.com": "Rowlando"}))  # login case differs
        self.assertEqual(found, [
            (["123+bob@users.noreply.github.com", "bob@users.noreply.github.com"],
             "Bob <123+bob@users.noreply.github.com> <bob@users.noreply.github.com>"),
            (["99+rowlando@users.noreply.github.com", "eddie@work.com"],
             "Edward Girling <99+rowlando@users.noreply.github.com> <eddie@work.com>"),
            (["alice@new.com", "alice@old.com"], "alice smith <alice@new.com> <alice@old.com>"),
        ])

    def test_duplicate_warning_and_mailmap_silences_it(self):
        with tempfile.TemporaryDirectory() as d:
            r = Fixture(d)
            r.commit(ALICE, {"App/A.swift": lines(2)})
            r.commit(("Alice", "alice@laptop.com"), {"App/B.swift": lines(1)})
            summary = r.path / "summary.md"
            p, _ = self.run_script(d, GITHUB_STEP_SUMMARY=str(summary))
            self.assertIn("::warning::Possibly one person with several emails", p.stdout)
            self.assertIn("Alice <alice@laptop.com> <alice@old.com>", summary.read_text())
            (r.path / ".mailmap").write_text("Alice <alice@laptop.com> <alice@old.com>\n")
            p, _ = self.run_script(d)
            self.assertNotIn("::warning::", p.stdout)

    def test_tests_column_uses_globs_and_splits_co_authors(self):
        with tempfile.TemporaryDirectory() as d:
            Fixture(d).commit(ALICE, {"App/A.swift": lines(5), "AppTests/ATests.swift": lines(7),
                                      "AppTests/fixture.json": lines(50)},
                              msg="Work\n\nCo-authored-by: Bob <bob@x.com>\n")
            stats = self.collect_in(d, [], tests=fc.test_globs("ios"), co_authors=True)
        self.assertEqual(fc.test_globs("ios android"), ["**/*Tests/**", "**/src/test/**", "**/src/androidTest/**"])
        # 7 test lines split two ways (4 + 3); they stay in the main total (12 split 6 + 6) too.
        self.assertEqual((stats["alice@old.com"]["tests_added"], stats["bob@x.com"]["tests_added"]), (4, 3))
        self.assertEqual((stats["alice@old.com"]["added"], stats["bob@x.com"]["added"]), (6, 6))

    def test_render_extra_columns(self):
        stats = {"a@x.com": {"name": "A", "commits": 2, "added": 10, "removed": 1, "files": {"x.swift"},
                             "tests_added": 3, "surviving": 8, "prs": 1, "reviews": 4}}
        out = fc.render(stats, 5, columns=["tests_added", "surviving", "prs", "reviews"]).splitlines()
        self.assertEqual(out[0], "| Contributor | Swift written | Share | Commits | Swift files | Tests |"
                                 " Still in code | PRs merged | Reviews |")
        self.assertEqual(out[1], "|:--|--:|:--|--:|--:|--:|--:|--:|--:|")
        self.assertTrue(out[2].endswith("| 2 | 1 | 3 | 8 | 1 | 4 |"))

    def test_json_output(self):
        with tempfile.TemporaryDirectory() as d:
            r = Fixture(d)
            r.commit(ALICE, {"App/A.swift": lines(3), "AppTests/T.swift": lines(2)})
            out = r.path / "stats.json"
            p, gh = self.run_script(d, FC_JSON_FILE=str(out), FC_SHOW_TESTS="true")
            doc = json.loads(out.read_text())
            p2, _ = self.run_script(d, FC_JSON_FILE=str(out), FC_JSON_EMAILS="true")
            with_emails = json.loads(out.read_text())
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual((doc["schema"], doc["label"], doc["presets"], doc["since"]), (1, "Swift", ["ios"], None))
        self.assertEqual(doc["totals"], {"contributors": 1, "commits": 1, "added": 5, "removed": 0})
        self.assertEqual(doc["contributors"], [{"name": "Alice", "login": None, "commits": 1, "added": 5,
                                                "removed": 0, "files": 2, "tests_added": 2}])
        self.assertNotIn("alice@old.com", json.dumps(doc))
        self.assertEqual(with_emails["contributors"][0]["email"], "alice@old.com")
        self.assertIn("json=" + json.dumps(doc, separators=(",", ":"), ensure_ascii=False).split('"generated_at"')[0],
                      gh)

    def test_rev_range_counts_only_the_pull_request(self):
        with tempfile.TemporaryDirectory() as d:
            r = Fixture(d)
            r.commit(ALICE, {"App/Base.swift": lines(20)})
            r.run("git", "checkout", "-q", "-b", "feature")
            r.commit(BOB, {"App/Feature.swift": lines(6)})
            r.commit(CAROL, {"App/Feature.swift": lines(8)})
            r.run("git", "checkout", "-q", "main")
            r.commit(DAVE, {"App/Other.swift": lines(3)})                 # on the base branch, not in the PR
            r.run("git", "merge", "-q", "--no-ff", "--no-edit", "feature", env=r.author_env(DAVE))  # like refs/pull/N/merge
            stats = self.collect_in(d, [], rev_range="HEAD^1..HEAD^2")
        self.assertEqual({k: (v["commits"], v["added"]) for k, v in stats.items()},
                         {"bob@x.com": (1, 6), "carol@x.com": (1, 2)})

    def test_surviving_lines_by_blame(self):
        with tempfile.TemporaryDirectory() as d:
            r = Fixture(d)
            (r.path / ".mailmap").write_text("Alice <alice@new.com> <alice@old.com>\n")
            r.commit(ALICE, {"App/A.swift": lines(10), "Pods/P.swift": lines(100), "README.md": lines(30)})
            r.commit(BOB, {"App/A.swift": lines(6) + "b1\nb2\n"})          # replaces Alice's last 4 lines with 2
            r.commit(CAROL, {"App/A.swift": lines(6, "y") + "b1\nb2\n"},  # a reformat of Alice's 6 lines
                     msg="Format")
            fmt = r.run("git", "rev-parse", "HEAD").strip()
            (r.path / ".git-blame-ignore-revs").write_text(f"{fmt[:10]}\nabc\n0000000000000000\n")
            stats = self.collect_in(d, fc.DEFAULT_EXCLUDES)
            plain = self.run_in(d, fc.surviving, {k: dict(v) for k, v in stats.items()}, [".swift"],
                                fc.DEFAULT_EXCLUDES)
            ignoring = self.run_in(d, lambda: fc.surviving(stats, [".swift"], fc.DEFAULT_EXCLUDES,
                                                           skip_revs=fc.ignored_revs()))
        # Pods and README don't count; Bob's 2 lines survive, the reformat owns the other 6.
        self.assertEqual({k: v["surviving"] for k, v in plain.items()},
                         {"alice@new.com": 0, "bob@x.com": 2, "carol@x.com": 6})
        # With the reformat ignored (short hash resolved, bad entries dropped), blame passes the
        # 6 lines back to Alice, under her .mailmap email like her row.
        self.assertEqual({k: v["surviving"] for k, v in ignoring.items()},
                         {"alice@new.com": 6, "bob@x.com": 2, "carol@x.com": 0})

    def test_count_reviews_from_recorded_pages(self):
        def pr(merged, author, reviews, updated=None):
            return {"mergedAt": merged, "updatedAt": updated or merged, "author": author,
                    "reviews": {"nodes": [{"state": s, "author": a} for a, s in reviews]}}
        u = lambda login: {"__typename": "User", "login": login}
        bot = {"__typename": "Bot", "login": "dependabot"}
        pages = [{"nodes": [
            pr("2026-12-01T10:00:00Z", u("alice"), [(u("bob"), "APPROVED"), (u("bob"), "COMMENTED"),
                                                    (u("alice"), "COMMENTED"), (u("carol"), "PENDING")]),
            pr("2026-11-20T10:00:00Z", bot, [(u("bob"), "APPROVED")]),
            pr("2026-11-10T10:00:00Z", u("bob"), [(u("carol"), "CHANGES_REQUESTED"), (bot, "COMMENTED")]),
        ], "pageInfo": {"hasNextPage": False}},
            {"nodes": [pr("2025-01-01T10:00:00Z", u("alice"), [(u("bob"), "APPROVED")])],
             "pageInfo": {"hasNextPage": False}}]
        cutoff = datetime.datetime(2026, 1, 1, tzinfo=datetime.timezone.utc)
        prs, reviews = fc.count_reviews(pages, cutoff)
        self.assertEqual(prs, {"alice": 1, "bob": 1})        # the bot's PR and the 2025 PR don't count
        self.assertEqual(reviews, {"bob": 2, "carol": 1})    # bob once per PR; self-review and pending skipped
        stats = {"alice@x.com": {"name": "Alice", "commits": 3, "added": 9, "removed": 0, "files": set(),
                                 "tests_added": 0}}
        logins = {"alice@x.com": "alice"}
        fc.add_reviews(stats, logins, prs, reviews)
        self.assertEqual((stats["alice@x.com"]["prs"], stats["alice@x.com"]["reviews"]), (1, 0))
        self.assertEqual((stats["@bob"]["name"], stats["@bob"]["prs"], stats["@bob"]["reviews"]), ("bob", 1, 2))
        self.assertEqual(logins["@carol"], "carol")

    def test_pr_comment_updates_one_comment(self):
        calls, comments = [], []
        def fake_api(url, token, data=None, method=None):
            calls.append((method or "GET", url.split("/repos/o/r")[1]))
            if method == "POST":
                comments.append({"id": 7, "body": data["body"], "user": {"type": "Bot"}})
                return {"html_url": "u/7"}
            if method == "PATCH":
                comments[0]["body"] = data["body"]
                return {"html_url": "u/7"}
            pasted = {"id": 2, "body": fc.PR_MARKER + "\ncopied by a person", "user": {"type": "User"}}
            return [{"id": 1, "body": "unrelated", "user": {"type": "User"}}, pasted] + comments
        real, fc.api = fc.api, fake_api
        try:
            fc.upsert_comment("t", "o/r", 5, fc.PR_MARKER + "\nfirst")
            fc.upsert_comment("t", "o/r", 5, fc.PR_MARKER + "\nsecond")
        finally:
            fc.api = real
        self.assertEqual(calls, [("GET", "/issues/5/comments?per_page=100&page=1"), ("POST", "/issues/5/comments"),
                                 ("GET", "/issues/5/comments?per_page=100&page=1"), ("PATCH", "/issues/comments/7")])
        self.assertEqual([c["body"] for c in comments], [fc.PR_MARKER + "\nsecond"])

    def test_pr_comment_turns_off_repo_wide_columns(self):
        with tempfile.TemporaryDirectory() as d:
            r = Fixture(d)
            r.commit(ALICE, {"App/Base.swift": lines(5)})
            r.run("git", "checkout", "-q", "-b", "feature")
            r.commit(BOB, {"App/F.swift": lines(3)})
            r.run("git", "checkout", "-q", "main")
            r.run("git", "merge", "-q", "--no-ff", "--no-edit", "feature", env=r.author_env(DAVE))
            event = r.path / "event.json"
            event.write_text('{"pull_request": {"number": 1}}')
            p, _ = self.run_script(d, GITHUB_EVENT_NAME="pull_request", GITHUB_EVENT_PATH=str(event),
                                   FC_PR_COMMENT="true", FC_REVIEWS="true", FC_SURVIVING="true", FC_TOKEN="")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("so surviving and reviews are turned off for this run", p.stdout)
        self.assertIn("| **Bob** | +3 / −0 |", p.stdout)          # only the PR's commits
        self.assertNotIn("Alice", p.stdout)
        self.assertNotIn("Still in code", p.stdout)
        self.assertNotIn("Reviews", p.stdout)
        self.assertIn("pr-comment needs a token", p.stdout)        # no token: no network call, summary only

    def test_failed_login_lookups_are_counted(self):
        def failing(url, token, data=None, method=None):
            raise OSError("rate limited")
        real, fc.api = fc.api, failing
        before = fc.lookup_failures
        try:
            self.assertIsNone(fc.login_for("a@x.com", "t", "o/r"))   # failed lookup
            self.assertEqual(fc.login_for("5+amy@users.noreply.github.com", "t", "o/r"), "amy")  # no network
        finally:
            fc.api = real
        self.assertEqual(fc.lookup_failures - before, 1)

    def test_each_preset_counts_source_and_skips_its_noise(self):
        for name in fc.PRESETS:
            with self.subTest(preset=name), tempfile.TemporaryDirectory() as d:
                exts, excludes, _ = fc.resolve(name)
                ext = exts[0]
                files = {f"src/Real{ext}": lines(7)}
                for pat in excludes:  # one 50-line file inside every noise pattern, e.g. sub/build/x.kt
                    path = pat.replace("**/", "sub/", 1)
                    path = (path[:-3] + "/x" + ext if path.endswith("/**") else path).replace("*", "f")
                    files[path] = lines(50)
                Fixture(d).commit(ALICE, files)
                kept = self.collect_in(d, excludes, extensions=exts)["alice@old.com"]
                raw = self.collect_in(d, [], extensions=exts)["alice@old.com"]
                every = self.collect_in(d, [], extensions=("",))["alice@old.com"]  # "" matches any path
                self.assertEqual((kept["added"], len(kept["files"])), (7, 1))
                self.assertEqual(len(every["files"]), 1 + len(excludes))  # every noise file was really there
                self.assertGreater(raw["added"], 7)

    def test_resolve_presets(self):
        self.assertEqual(fc.resolve(), ([".swift"], fc.DEFAULT_EXCLUDES, "Swift"))
        self.assertEqual(fc.resolve("ios", ".swift")[2], "Swift")  # old explicit default keeps its label
        self.assertEqual(fc.resolve(" Android ")[::2], ([".kt", ".java"], "Kotlin/Java"))
        exts, excludes, label = fc.resolve("ios android")
        self.assertEqual((exts, label), ([".swift", ".kt", ".java"], "Code"))
        self.assertEqual(excludes, fc.DEFAULT_EXCLUDES + fc.PRESETS["android"]["excludes"])
        self.assertEqual(fc.resolve("android", ".kt"), ([".kt"], fc.PRESETS["android"]["excludes"], "Code"))
        self.assertEqual(fc.resolve("python", use_defaults=False), ([".py"], [], "Python"))
        with self.assertRaises(ValueError):
            fc.resolve("ios cobol")

    def test_mixed_presets_and_extensions_override(self):
        with tempfile.TemporaryDirectory() as d:
            Fixture(d).commit(ALICE, {"App/A.swift": lines(3), "app/B.kt": lines(4), "app/C.java": lines(5),
                                      "Pods/P.swift": lines(100), "app/build/G.kt": lines(100)})
            exts, excludes, _ = fc.resolve("ios android")
            self.assertEqual(self.collect_in(d, excludes, extensions=exts)["alice@old.com"]["added"], 3 + 4 + 5)
            exts, excludes, _ = fc.resolve("android", ".kt")
            self.assertEqual(self.collect_in(d, excludes, extensions=exts)["alice@old.com"]["added"], 4)

    def test_unknown_preset_fails(self):
        p, _ = self.run_script(self.repo.path, FC_PRESET="cobol")
        self.assertNotEqual(p.returncode, 0)
        self.assertIn('::error::Unknown preset "cobol". Use one of: ios ios-objc android web python go rust', p.stderr)

    def test_shallow_clone_fails(self):
        with tempfile.TemporaryDirectory() as d:
            subprocess.run(["git", "clone", "-q", "--depth", "1", f"file://{self.repo.path}", d], check=True)
            p, _ = self.run_script(d)
            self.assertNotEqual(p.returncode, 0)
            self.assertIn("fetch-depth: 0", p.stderr)


if __name__ == "__main__":
    unittest.main()
