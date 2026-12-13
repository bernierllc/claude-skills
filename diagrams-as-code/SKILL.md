---
name: diagrams-as-code
description: Use when creating, editing or reviewing software or systems architecture diagrams (C4 context/container views, sequence, state, ER, data-flow, deployment) in a repo, or when a Mermaid or D2 diagram fails to render. Keeps diagrams as Mermaid or D2 source next to the code, compiles every diagram (standalone .mmd/.d2 files and ```mermaid/```d2 fences in Markdown) with the real renderer through scripts/check_diagrams.py, and shows how to render SVGs with the renderers for hosts that cannot render the source. Never generate architecture diagrams with an image model.
version: 1.0.0
author: Bernier LLC
---

# Diagrams as code

Architecture diagrams are text and relationships. Keep them as source that diffs in a PR, and prove
they compile before anyone reads them. The judgment (which question a diagram answers, which view,
what evidence backs each box) belongs to the **Software Architecture Diagrammer** agent in
bernierllc/agency-agents (`engineering/engineering-architecture-diagrammer.md`); this skill is the
mechanical half that agents forget: render, check, ship. The agent checks for this skill and asks for
`aec install skill diagrams-as-code` when it is missing.

## Rules

1. **Source, not screenshots.** Diagrams live as `.mmd`, `.d2`, or fenced ` ```mermaid ` / ` ```d2 ` blocks in Markdown, beside the docs that use them (for example `docs/architecture/`). Never hand-edit a rendered SVG/PNG.
2. **Mermaid by default** for Markdown on GitHub/GitLab (rendered natively). **D2** when layout or nesting needs it; GitHub does not render D2, so commit an SVG rendered beside it (see Render).
3. **Compile before you claim done.** Run the check (below) after every diagram edit and before opening a PR. A diagram that does not compile is a broken doc.
4. **Every diagram says what it is:** a title, a scope, labeled and directional arrows (what flows, which protocol), and a legend for any color or line style that carries meaning.
5. **No secret values or customer data** in any diagram; refer to credentials by name. Internal hostnames and IPs only when the audience is cleared for them (the agent's rule 2 owns this).
6. **No image models** (Nano Banana, DALL-E, Midjourney, etc.) for architecture content: they garble labels and invent connections.

## Check

```bash
d="$(git rev-parse --show-toplevel 2>/dev/null)/.claude/skills/diagrams-as-code"; [ -d "$d" ] || d="$HOME/.claude/skills/diagrams-as-code"   # project install, else global
uv run -q "$d/scripts/check_diagrams.py"   # or: pipx run "$d/scripts/check_diagrams.py"
```

- No arguments: every diagram in the whole repo you are in (files git tracks plus untracked, not-ignored ones), even when run from a subdirectory. The checker skips its own test fixtures. Pass paths (for example `docs`) to narrow it.
- Markdown is parsed as CommonMark (markdown-it-py, which `uv run`/`pipx run` installs from the script's inline metadata), so fences in list items and blockquotes count, and a fence inside another code block, an indented code block or an HTML comment does not. An unclosed diagram fence is a failure, even where CommonMark would close it at the end of a list item or blockquote: the check is stricter than CommonMark there.
- The check renders into a temporary directory and keeps nothing; it never writes into the repo.
- Exit 0 all compiled; 1 a diagram failed (`FAIL path:line` with the renderer's parse error); 2 a usage error (a path that does not exist, no path outside a git repo, markdown-it-py missing) or a renderer is missing (never a pass).

## Render

For a host that cannot render the source (D2 anywhere, Mermaid outside GitHub/GitLab), render with the renderer and commit the SVG beside the source:

```bash
d2 docs/architecture/deploy.d2 docs/architecture/deploy.svg
mmdc -i docs/architecture/seq.mmd -o docs/architecture/seq.svg
```

For a diagram fenced in Markdown: `mmdc` takes the Markdown file itself (`mmdc -i docs/architecture.md -o docs/architecture.out.md` writes one SVG per backtick Mermaid fence and a copy of the Markdown that links them); it skips `~~~mermaid` fences, so copy those into a `.mmd` file and render that. For D2, copy the fence body into a `.d2` file in the same directory as the Markdown, so relative imports still resolve, and render that.

A D2 file with layers, scenarios or steps writes a directory with one SVG per board. Re-render whenever the source changes.

## Install the renderers

```bash
npm install -g @mermaid-js/mermaid-cli   # mmdc (downloads a headless Chromium)
brew install d2                          # or: curl -fsSL https://d2lang.com/install.sh | sh -s --
```

Install only the one your diagrams need: the check asks for a renderer only when it finds that kind of diagram.

## CI

CI runners do not have your skills installed, so commit a copy of the checker (one file; its only dependency, markdown-it-py, is declared inline and installed by `pipx run`) and point it at the directories that hold diagrams. Re-copy it when the skill's version goes up.

```bash
d="$(git rev-parse --show-toplevel 2>/dev/null)/.claude/skills/diagrams-as-code"; [ -d "$d" ] || d="$HOME/.claude/skills/diagrams-as-code"
root="$(git rev-parse --show-toplevel)" &&
mkdir -p "$root/scripts" && cp "$d/scripts/check_diagrams.py" "$root/scripts/check_diagrams.py"
```

Then add a job that installs only the renderers your diagrams use and runs it, so a broken diagram fails the PR instead of the docs site:

```yaml
- run: npm install -g @mermaid-js/mermaid-cli
- run: curl -fsSL https://d2lang.com/install.sh | sh -s --
- run: pipx run scripts/check_diagrams.py docs   # pipx ships on GitHub-hosted runners
```

## Verify the skill

```bash
d="$(git rev-parse --show-toplevel 2>/dev/null)/.claude/skills/diagrams-as-code"; [ -d "$d" ] || d="$HOME/.claude/skills/diagrams-as-code"
bash "$d/scripts/selftest.sh"
```

It checks that good fixtures compile (list-item and blockquote fences, D2 imports, D2 boards with and without a root board), each bad fixture fails with exit 1 at its own `file:line` (including a top-level fence after a list that closes an example), fences inside an example, an HTML comment or an indented code block are skipped, an unclosed fence fails, usage errors exit 2, a no-argument run from a subdirectory scans the whole repo (whose path ends in a space) and skips deleted files, and a renderer that fails silently or writes no SVG is still a failure. It needs `mmdc`, `d2` and `uv` or `pipx` installed, so it is not in this repo's CI selftest list.

## Not in this version

- A drift check (services or IaC modules that no diagram mentions).
- PlantUML, Structurizr DSL and Graphviz compilation.
- A pre-commit hook; run the check by hand or in CI.
