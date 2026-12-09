"""Shared SKILL.md frontmatter parsing for the repo's gate scripts.

One reader for every script, so the manifest, the version-bump check and the README check agree on what a
value is. It handles the YAML a skill's top-level scalars actually use: plain, single- and double-quoted
values (with their escapes: `\\"`, `\\\\`, `\\n` in double quotes, `''` in single quotes), a trailing ` # comment`
or a bare `key: # comment` (empty value), a scalar continued on indented lines (folded with spaces), and
block scalars (`|` literal, `>` folded, with a `-`, `+` or indentation indicator). Nested keys (`metadata:`,
`dependencies:`) are not read; a block scalar's value is returned trimmed, so a manifest description never
ends in a newline. Not supported: flow collections (`[a, b]`, `{a: b}`), anchors and tags; they come back as
their literal text.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

_KEY = re.compile(r"^([A-Za-z0-9_][\w-]*):(?:[ \t]+(.*))?$")
_BLOCK = re.compile(r"^([|>])[+\-0-9]*[ \t]*(?:#.*)?$")
_DOUBLE = re.compile(r'^"((?:[^"\\]|\\.)*)"[ \t]*(?:#.*)?$')
_SINGLE = re.compile(r"^'((?:[^']|'')*)'[ \t]*(?:#.*)?$")
_COMMENT = re.compile(r"[ \t]+#.*$")


def _frontmatter_lines(text: str) -> list[str] | None:
    if not text.startswith("---"):
        return None
    end = text.find("\n---", 3)
    if end == -1:
        return None
    return text[3:end].lstrip("\r\n").splitlines()


def _scalar(raw: str) -> str:
    raw = raw.strip()
    if raw.startswith("#"):  # `key: # note` has no value
        return ""
    single = _SINGLE.match(raw)
    if single:
        return single.group(1).replace("''", "'")
    double = _DOUBLE.match(raw)
    if double:
        try:
            return json.loads(f'"{double.group(1)}"')  # YAML double-quoted escapes (\" \\ \n \t \uXXXX) are JSON's
        except ValueError:  # a YAML-only escape such as \e: keep the text, decode the common two
            return double.group(1).replace('\\"', '"').replace("\\\\", "\\")
    if raw[:1] in "\"'":  # an unterminated or oddly quoted value: keep the old behaviour (strip a matching pair)
        return raw[1:-1] if raw[-1:] == raw[:1] and len(raw) > 1 else raw
    return _COMMENT.sub("", raw).strip()


def _block(style: str, body: list[str]) -> str:
    indents = [len(line) - len(line.lstrip()) for line in body if line.strip()]
    pad = min(indents) if indents else 0
    lines = [line[pad:].rstrip() for line in body]
    if style == "|":
        return "\n".join(lines).strip()
    paragraphs: list[list[str]] = [[]]  # folded: a blank line is a paragraph break, other newlines become spaces
    for line in lines:
        if line.strip():
            paragraphs[-1].append(line.strip())
        elif paragraphs[-1]:
            paragraphs.append([])
    return "\n".join(" ".join(p) for p in paragraphs if p)


def parse_frontmatter_text(text: str) -> dict[str, str] | None:
    """Top-level scalar fields of the leading frontmatter, or None when there is none."""
    lines = _frontmatter_lines(text)
    if lines is None:
        return None
    fields: dict[str, str] = {}
    i = 0
    while i < len(lines):
        m = _KEY.match(lines[i])
        i += 1
        if not m:
            continue
        key, value = m.group(1), (m.group(2) or "").strip()
        block = _BLOCK.match(value)
        if block:
            body = []
            while i < len(lines) and (not lines[i].strip() or lines[i][:1] in " \t"):
                body.append(lines[i])
                i += 1
            fields[key] = _block(block.group(1), body)
        elif value:
            # a plain or quoted scalar may continue on indented lines; YAML folds them into one line with spaces
            while i < len(lines) and lines[i][:1] in " \t" and lines[i].strip() and not lines[i].strip().startswith("#"):
                value += " " + lines[i].strip()
                i += 1
            fields[key] = _scalar(value)
    return fields


def parse_frontmatter(filepath: Path) -> dict[str, str] | None:
    return parse_frontmatter_text(filepath.read_text(encoding="utf-8"))


def frontmatter_field(text: str, field: str) -> str | None:
    """Return a scalar field from a SKILL.md's leading frontmatter, if present."""
    fields = parse_frontmatter_text(text)
    return fields.get(field) if fields else None


def frontmatter_version(text: str) -> str | None:
    return frontmatter_field(text, "version")


def is_retired(skill_md: Path, repo_root: Path) -> bool:
    """True when a RETIRED marker file sits in the skill's directory or any directory above it below the repo
    root: the skill is kept for reference (a vendored mirror upstream no longer maintains) and is not listed
    as installable in the manifest or the README."""
    return any((d / "RETIRED").is_file() for d in skill_md.parents if d != repo_root and repo_root in d.parents)
