#!/usr/bin/env python3
"""
Regression tests for apply.py's autolink contamination airlock.

Verifies that self-referential markdown autolinks -- the shape a chat renderer
produces from a bare www-prefixed host between the compiler and the model --
are refused before disk mutation on non-.md targets, while the deliberate .md
exemption is preserved.

Every forbidden signature is assembled at runtime from fragments so this file
never contains the literal shape apply.py refuses. Otherwise the patch that
creates this file would be refused by the very airlock it tests.
"""
import io
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

import apply


def _make_autolink_www(domain="probe.invalid", scheme="https"):
    prefix = "www."
    host = prefix + domain
    return f"[{host}]({scheme}://{host})"


def _make_autolink_scheme(domain="probe.invalid", scheme="https"):
    url = f"{scheme}://{domain}"
    return f"[{url}]({url})"


def _make_autolink_bare(label="YouTube.com/MikeLevin/live", target=None, scheme="https"):
    href_body = label.lower() if target is None else target
    return f"[{label}]({scheme}://{href_body})"


def _build_search_replace_payload(target, search, replace):
    s_tag = "[" * 3 + "SEARCH" + "]" * 3
    d_tag = "[" * 3 + "DIVIDER" + "]" * 3
    r_tag = "[" * 3 + "REPLACE" + "]" * 3
    return f"Target: {target}\n{s_tag}\n{search}\n{d_tag}\n{replace}\n{r_tag}\n"


def _build_write_file_payload(target, content):
    w_tag = "[" * 3 + "WRITE_FILE" + "]" * 3
    e_tag = "[" * 3 + "END_WRITE_FILE" + "]" * 3
    return f"Target: {target}\n{w_tag}\n{content}\n{e_tag}\n"


class TestApplyAutolinkAirlock(unittest.TestCase):
    def _apply(self, payload):
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            return apply.apply_search_replace_patch(payload)

    def test_ordinary_search_replace_succeeds(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            target = Path(temp_dir) / "module.py"
            target.write_text("x = 1\n", encoding="utf-8")
            payload = _build_search_replace_payload(target, "x = 1", "x = 2")
            self.assertTrue(self._apply(payload))
            self.assertEqual(target.read_text(encoding="utf-8"), "x = 2\n")

    def test_contaminated_search_replace_refuses_and_preserves_bytes(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            target = Path(temp_dir) / "module.py"
            target.write_text("y = 3\n", encoding="utf-8")
            bad_link = _make_autolink_www("airlock-test.invalid")
            payload = _build_search_replace_payload(
                target, "y = 3", f"# {bad_link}\ny = 4"
            )
            self.assertFalse(self._apply(payload))
            self.assertEqual(target.read_text(encoding="utf-8"), "y = 3\n")

    def test_clean_write_file_creation_succeeds(self):
        # POSITIVE CONTROL for the WRITE_FILE lane. Without it, the two
        # contaminated-WRITE_FILE tests below go green both when the airlock
        # refuses AND when WRITE_FILE parsing silently breaks -- the
        # no-blocks-found path also returns False and writes nothing. This
        # test fails independently if the WRITE_FILE lane stops parsing, which
        # is what lets the refusals below indict the airlock rather than a
        # parse miss. Sibling of the constitution's SUCCESS-ONLY WITNESS: the
        # WRITE_FILE success branch was otherwise unobserved.
        with tempfile.TemporaryDirectory() as temp_dir:
            target = Path(temp_dir) / "fresh_module.py"
            payload = _build_write_file_payload(target, "created = True\n")
            self.assertTrue(self._apply(payload))
            self.assertTrue(target.exists())
            self.assertEqual(target.read_text(encoding="utf-8"), "created = True\n")

    def test_contaminated_write_file_creation_refuses_and_creates_no_target(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            target = Path(temp_dir) / "new_module.py"
            bad_link = _make_autolink_www("airlock-create.invalid")
            payload = _build_write_file_payload(target, f"# {bad_link}\nz = 10\n")
            self.assertFalse(self._apply(payload))
            self.assertFalse(target.exists())

    def test_contaminated_write_file_overwrite_refuses_and_preserves_bytes(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            target = Path(temp_dir) / "existing_module.py"
            target.write_text("status = 'unmodified'\n", encoding="utf-8")
            bad_link = _make_autolink_www("airlock-overwrite.invalid")
            payload = _build_write_file_payload(
                target, f"# {bad_link}\nstatus = 'corrupted'\n"
            )
            self.assertFalse(self._apply(payload))
            self.assertEqual(
                target.read_text(encoding="utf-8"), "status = 'unmodified'\n"
            )

    def test_both_regex_alternatives_are_refused(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            target_www = Path(temp_dir) / "alt_www.py"
            target_www.write_text("val = 100\n", encoding="utf-8")
            link_www = _make_autolink_www("branch-one.invalid")
            payload_www = _build_search_replace_payload(
                target_www, "val = 100", f"# {link_www}\nval = 101"
            )

            target_scheme = Path(temp_dir) / "alt_scheme.py"
            target_scheme.write_text("val = 200\n", encoding="utf-8")
            link_scheme = _make_autolink_scheme("branch-two.invalid")
            payload_scheme = _build_search_replace_payload(
                target_scheme, "val = 200", f"# {link_scheme}\nval = 201"
            )

            self.assertFalse(self._apply(payload_www))
            self.assertFalse(self._apply(payload_scheme))
            self.assertEqual(target_www.read_text(encoding="utf-8"), "val = 100\n")
            self.assertEqual(target_scheme.read_text(encoding="utf-8"), "val = 200\n")

    def test_markdown_files_are_deliberately_exempt(self):
        # The .md exemption is intentional: self-referential markdown links are
        # legitimate in articles and documentation, so a blanket refusal there
        # would make normal .md files uneditable. A green here requires the
        # airlock to SKIP the check for .md, so the exemption is witnessed, not
        # merely assumed.
        with tempfile.TemporaryDirectory() as temp_dir:
            target = Path(temp_dir) / "document.md"
            target.write_text("# Documentation\n\nOriginal draft.\n", encoding="utf-8")
            link_md = _make_autolink_www("doc-reference.invalid")
            payload = _build_search_replace_payload(
                target, "Original draft.", f"Updated draft with reference: {link_md}"
            )
            self.assertTrue(self._apply(payload))
            self.assertIn(link_md, target.read_text(encoding="utf-8"))


    def test_inner_code_fences_survive_search_replace(self):
        f3, f4 = "`" * 3, "`" * 4
        with tempfile.TemporaryDirectory() as temp_dir:
            target = Path(temp_dir) / "notes.md"
            target.write_text("hello\n", encoding="utf-8")
            inner = f"hello\n{f3}bash\necho 1\n{f3}"
            raw = _build_search_replace_payload(target, "hello", inner)
            wrapped = f"{f4}text\n{raw}{f4}\n"
            self.assertTrue(self._apply(wrapped))
            self.assertEqual(target.read_text(encoding="utf-8"), f"{inner}\n")

    def test_multi_block_failure_rolls_back_atomically(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            a = Path(temp_dir) / "a.py"
            a.write_text("x = 1\ny = 2\n", encoding="utf-8")
            p1 = _build_search_replace_payload(a, "x = 1", "")
            p2 = _build_search_replace_payload(a, "MISSING_ANCHOR", "z = 3")
            self.assertFalse(self._apply(p1 + p2))
            self.assertEqual(a.read_text(encoding="utf-8"), "x = 1\ny = 2\n")
            p_ok = p1 + _build_search_replace_payload(a, "y = 2", "y = 20")
            self.assertTrue(self._apply(p_ok))
            self.assertEqual(a.read_text(encoding="utf-8"), "\ny = 20\n")

    def test_write_file_nix_airlock_and_line_governor(self):
        import os
        import shutil
        with tempfile.TemporaryDirectory() as temp_dir:
            if shutil.which("nix-instantiate"):
                nx = Path(temp_dir) / "bad.nix"
                self.assertFalse(self._apply(_build_write_file_payload(nx, "{ broken =\n")))
                self.assertFalse(nx.exists())
            big = Path(temp_dir) / "big.py"
            body = "\n".join(f"v_{i} = {i}" for i in range(230))
            self.assertFalse(self._apply(_build_write_file_payload(big, body)))
            self.assertFalse(big.exists())
            old_env = os.environ.get("PIPULATE_DEEP_CAR")
            os.environ["PIPULATE_DEEP_CAR"] = "1"
            try:
                self.assertTrue(self._apply(_build_write_file_payload(big, body)))
                self.assertTrue(big.exists())
            finally:
                if old_env is None:
                    os.environ.pop("PIPULATE_DEEP_CAR", None)
                else:
                    os.environ["PIPULATE_DEEP_CAR"] = old_env

    def test_mid_payload_orphan_marker_refuses_atomically(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            a = Path(temp_dir) / "a.py"
            a.write_text("x = 1\n", encoding="utf-8")
            orphan = "[" * 3 + "SEARCH" + "]" * 3
            p1 = _build_search_replace_payload(a, "x = 1", "x = 2")
            p2 = _build_search_replace_payload(a, "x = 2", "x = 3")
            self.assertFalse(self._apply(f"{p1}\n{orphan}\n{p2}"))
            self.assertEqual(a.read_text(encoding="utf-8"), "x = 1\n")

    def test_autolinked_search_unwraps_uniquely_while_write_guard_holds(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            hook = Path(temp_dir) / "hook.py"
            scheme_url = "https" + "://unwrap-scheme.invalid/tip/"
            www_host = "www." + "unwrap-www.invalid"
            hook.write_text(
                f"a = '{scheme_url}{{tid}}'\nb = '{www_host}'   \nkeep = 1\n",
                encoding="utf-8",
            )
            auto_scheme = _make_autolink_scheme("unwrap-scheme.invalid/tip/") + "{tid}"
            auto_www = _make_autolink_www("unwrap-www.invalid")
            p_exact = _build_search_replace_payload(
                hook, f"a = '{auto_scheme}'", "a = 'clean'"
            )
            self.assertTrue(self._apply(p_exact))
            p_ws = _build_search_replace_payload(
                hook, f"a = 'clean'\nb = '{auto_www}'\nkeep = 1", "keep = 1"
            )
            self.assertTrue(self._apply(p_ws))
            self.assertEqual(hook.read_text(encoding="utf-8"), "keep = 1\n")
            p_bad_replace = _build_search_replace_payload(
                hook, "keep = 1", f"bad = '{auto_scheme}'"
            )
            self.assertFalse(self._apply(p_bad_replace))
            self.assertEqual(hook.read_text(encoding="utf-8"), "keep = 1\n")
            dup = Path(temp_dir) / "dup.py"
            dup.write_text(f"u = '{www_host}'\nu = '{www_host}'\n", encoding="utf-8")
            p_ambig = _build_search_replace_payload(dup, f"u = '{auto_www}'", "u = ''")
            self.assertFalse(self._apply(p_ambig))

    def test_bare_domain_mixed_case_autolink_unwraps_search_and_refuses_writes(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            mod = Path(temp_dir) / "bare.py"
            mod.write_text("u = 'YouTube.com/MikeLevin/live'\nkeep = 1\n", encoding="utf-8")
            auto_yt = _make_autolink_bare("YouTube.com/MikeLevin/live")
            auto_slash = _make_autolink_bare("sunpug.io", target="sunpug.io/")
            self.assertTrue(
                self._apply(_build_search_replace_payload(mod, f"u = '{auto_yt}'", "u = 'clean'"))
            )
            self.assertEqual(mod.read_text(encoding="utf-8"), "u = 'clean'\nkeep = 1\n")
            self.assertFalse(
                self._apply(_build_search_replace_payload(mod, "keep = 1", f"keep = '{auto_yt}'"))
            )
            self.assertEqual(mod.read_text(encoding="utf-8"), "u = 'clean'\nkeep = 1\n")
            fresh = Path(temp_dir) / "fresh_bare.py"
            self.assertFalse(self._apply(_build_write_file_payload(fresh, f"s = '{auto_slash}'\n")))
            self.assertFalse(fresh.exists())
            doc = Path(temp_dir) / "notes.md"
            doc.write_text("Link:\n", encoding="utf-8")
            self.assertTrue(self._apply(_build_search_replace_payload(doc, "Link:", f"Link: {auto_yt}")))

    def test_sanitizer_unwraps_single_backtick_bare_autolinks_only(self):
        from scripts.articles import sanitizer

        bt = chr(96)
        f2, f3 = bt * 2, bt * 3
        auto_yt = _make_autolink_bare("YouTube.com/MikeLevin/live")
        auto_tip = _make_autolink_bare("mikelev.in/tip")
        sample = (
            f"Inline {bt}{auto_yt}{bt} and bold **visit {bt}{auto_tip}**{bt} "
            f"vs prose {auto_tip} vs meta {f2} {bt}{auto_yt}{bt} {f2}\n"
            f"{f3}text\n{bt}{auto_yt}{bt}\n{f3}\n"
        )
        cleaned = sanitizer.neutralize_inception_artifacts(sample)
        self.assertIn(f"Inline {bt}YouTube.com/MikeLevin/live{bt}", cleaned)
        self.assertIn(f"bold **visit {bt}mikelev.in/tip{bt}**", cleaned)
        self.assertIn(f"vs prose {auto_tip}", cleaned)
        self.assertIn(f"vs meta {f2} {bt}{auto_yt}{bt} {f2}", cleaned)
        self.assertIn(f"\n{bt}{auto_yt}{bt}\n", cleaned)


if __name__ == "__main__":
    unittest.main()
