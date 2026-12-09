"""Tests for frontmatter.py: the one SKILL.md reader behind the manifest and the gate scripts.

Run: python3 -m unittest discover -s scripts -p 'test_*.py'
"""
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from frontmatter import (  # noqa: E402
    FrontmatterError, frontmatter_field, frontmatter_version, is_retired, parse_frontmatter, parse_frontmatter_text,
)


def doc(body: str) -> str:
    return f"---\n{body}\n---\n\n# body\n"


class Scalars(unittest.TestCase):
    def test_trailing_yaml_comment_is_not_part_of_the_version(self):
        text = doc("name: time-bomb\nversion: 3.0.0  # standalone repo; renamed from time-bomb-radar (was 2.2.0)")
        self.assertEqual(frontmatter_version(text), "3.0.0")

    def test_comment_after_a_quoted_value(self):
        self.assertEqual(frontmatter_field(doc("version: '4.0.0'  # note"), "version"), "4.0.0")
        self.assertEqual(frontmatter_field(doc('name: "x"   # note'), "name"), "x")

    def test_hash_without_leading_space_and_inside_quotes_is_kept(self):
        self.assertEqual(frontmatter_field(doc("description: see issue#12"), "description"), "see issue#12")
        self.assertEqual(frontmatter_field(doc("description: 'use # for comments'"), "description"), "use # for comments")

    def test_plain_and_quoted_values_as_before(self):
        fm = parse_frontmatter_text(doc("name: a\ndescription: \"Says \\\"hi\\\"\"\nauthor: 'B & C'\nversion: 1.2.3"))
        self.assertEqual((fm["name"], fm["author"], fm["version"]), ("a", "B & C", "1.2.3"))

    def test_nested_keys_are_not_top_level_fields(self):
        text = doc("name: a\nmetadata:\n  version: \"9.9.9\"\nversion: 1.0.0")
        self.assertEqual(frontmatter_version(text), "1.0.0")
        self.assertNotIn("metadata", parse_frontmatter_text(text))

    def test_no_frontmatter(self):
        self.assertIsNone(parse_frontmatter_text("# no frontmatter\n"))
        self.assertIsNone(frontmatter_field("# no frontmatter\n", "name"))


class Escapes(unittest.TestCase):
    def test_bare_comment_after_the_key_is_an_empty_value(self):
        self.assertEqual(parse_frontmatter_text(doc("author: # none\nname: a"))["author"], "")

    def test_double_quoted_escapes_are_decoded(self):
        self.assertEqual(frontmatter_field(doc('description: "Says \\"hi\\" \\\\ ok"'), "description"), 'Says "hi" \\ ok')

    def test_single_quoted_doubled_quote_is_one_quote(self):
        self.assertEqual(frontmatter_field(doc("description: 'it''s fine'"), "description"), "it's fine")

    def test_a_plain_scalar_continued_on_indented_lines_is_folded_not_truncated(self):
        fm = parse_frontmatter_text(doc("description: first part\n  second part\n  third\nname: a"))
        self.assertEqual(fm["description"], "first part second part third")
        self.assertEqual(fm["name"], "a")

    def test_a_quoted_scalar_continued_on_the_next_line(self):
        fm = parse_frontmatter_text(doc("description: 'one\n  two'\nname: a"))
        self.assertEqual(fm["description"], "one two")


class Folding(unittest.TestCase):
    def test_blank_line_in_a_plain_scalar_is_a_newline_not_a_truncation(self):
        fm = parse_frontmatter_text(doc("description: first\n\n  second\nname: a"))
        self.assertEqual((fm["description"], fm["name"]), ("first\nsecond", "a"))

    def test_two_blank_lines_are_two_newlines(self):
        self.assertEqual(parse_frontmatter_text(doc("description: a\n\n\n  b"))["description"], "a\n\nb")

    def test_blank_line_in_quoted_scalars(self):
        self.assertEqual(parse_frontmatter_text(doc("description: 'one\n\n  two'"))["description"], "one\ntwo")
        self.assertEqual(parse_frontmatter_text(doc('description: "one\n\n  two"'))["description"], "one\ntwo")

    def test_trailing_blank_line_before_the_next_key_is_not_swallowed(self):
        fm = parse_frontmatter_text(doc("description: first\n\nname: a"))
        self.assertEqual((fm["description"], fm["name"]), ("first", "a"))

    def test_backslash_newline_joins_without_a_space(self):
        self.assertEqual(parse_frontmatter_text(doc('description: "one\\\n  two"'))["description"], "onetwo")


    def test_backslash_newline_then_a_blank_line_keeps_the_newline_and_no_backslash(self):
        self.assertEqual(parse_frontmatter_text(doc('description: "one\\\n\n  two"'))["description"], "one\ntwo")


class DoubleQuotedEscapes(unittest.TestCase):
    def test_unicode_separator_escapes(self):
        self.assertEqual(self.field(r'"a\Nb\_c\Ld\Pe"'), "a\u0085b\u00a0c\u2028d\u2029e")

    def test_surrogates_are_rejected_in_every_hex_form(self):
        for esc in (r"\uD800", r"\uDFFF", r"\U0000D800"):
            with self.subTest(esc=esc), self.assertRaisesRegex(ValueError, "surrogate"):
                self.field(f'"{esc}"')

    def test_the_unknown_escape_message_shows_the_character_not_its_repr(self):
        with self.assertRaises(ValueError) as ctx:
            self.field(r'"bad \q"')
        self.assertIn("unknown escape \\q in", str(ctx.exception))

    def test_the_error_names_the_source_file(self):
        with self.assertRaisesRegex(FrontmatterError, r"^skills/x/SKILL\.md: frontmatter key 'description'"):
            parse_frontmatter_text(doc(r'description: "\q"'), "skills/x/SKILL.md")

    def field(self, quoted: str) -> str:
        return parse_frontmatter_text(doc(f"description: {quoted}"))["description"]

    def test_each_escape_decodes_on_its_own(self):
        self.assertEqual(self.field(r'"bell\a and \x41 and \n"'), "bell\a and A and \n")

    def test_the_full_escape_set(self):
        self.assertEqual(self.field(r'"\0\a\b\e\f\n\r\t\v\/\"\\\ "'), '\0\a\b\x1b\f\n\r\t\v/"\\ ')
        self.assertEqual(self.field(r'"é \U0001F600"'), "é \U0001F600")

    def test_an_unknown_escape_raises_and_names_the_key(self):
        with self.assertRaisesRegex(ValueError, r"description.*unknown escape"):
            self.field(r'"bad \q escape"')

    def test_a_malformed_hex_escape_raises(self):
        with self.assertRaises(ValueError):
            self.field(r'"\UFFFFFFFF"')

    def test_short_or_non_hex_escapes_say_malformed_not_unknown(self):
        for esc, digits in ((r"\xZZ", 2), (r"\x4", 2), (r"\u12", 4), (r"\U1234", 8)):
            with self.subTest(esc=esc), self.assertRaises(ValueError) as ctx:
                self.field(f'"{esc}"')
            self.assertIn(f"malformed \\{esc[1]} escape", str(ctx.exception))
            self.assertIn(f"needs {digits} hex digits", str(ctx.exception))
            self.assertNotIn("unknown escape", str(ctx.exception))

    def test_parse_frontmatter_names_the_given_source_else_the_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "SKILL.md"
            path.write_text(doc(r'description: "\q"'))
            with self.assertRaisesRegex(FrontmatterError, r"^rel/SKILL\.md: "):
                parse_frontmatter(path, "rel/SKILL.md")
            with self.assertRaisesRegex(FrontmatterError, "^" + re.escape(str(path)) + ": "):
                parse_frontmatter(path)


class BlockScalars(unittest.TestCase):
    def test_folded_scalar_joins_lines_with_spaces(self):
        text = doc("name: a\ndescription: >-\n  Read-only security audit of a repo\n  BEFORE running its install.\nauthor: x")
        fm = parse_frontmatter_text(text)
        self.assertEqual(fm["description"], "Read-only security audit of a repo BEFORE running its install.")
        self.assertEqual(fm["author"], "x")

    def test_literal_scalar_keeps_line_breaks_and_drops_the_trailing_newline(self):
        text = doc("name: a\ndescription: |\n  First line.\n    indented\n  Last line.\nversion: 2.16.0")
        fm = parse_frontmatter_text(text)
        self.assertEqual(fm["description"], "First line.\n  indented\nLast line.")
        self.assertEqual(fm["version"], "2.16.0")

    def test_folded_blank_line_is_a_paragraph_break(self):
        fm = parse_frontmatter_text(doc("description: >\n  one\n  two\n\n  three"))
        self.assertEqual(fm["description"], "one two\nthree")

    def test_block_scalar_stops_at_the_next_top_level_key(self):
        fm = parse_frontmatter_text(doc("description: >-\n  text\nname: after"))
        self.assertEqual((fm["description"], fm["name"]), ("text", "after"))


class Retired(unittest.TestCase):
    def test_marker_in_any_directory_below_the_repo_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            skill = root / "suite/skills/old/SKILL.md"
            skill.parent.mkdir(parents=True)
            skill.write_text(doc("name: old"))
            self.assertFalse(is_retired(skill, root))
            (root / "suite/RETIRED").write_text("kept for reference\n")
            self.assertTrue(is_retired(skill, root))

    def test_a_marker_at_the_repo_root_does_not_retire_everything(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            skill = root / "a/SKILL.md"
            skill.parent.mkdir()
            skill.write_text(doc("name: a"))
            (root / "RETIRED").write_text("x\n")
            self.assertFalse(is_retired(skill, root))


if __name__ == "__main__":
    unittest.main()
