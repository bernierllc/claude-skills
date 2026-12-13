---
name: diagrams-as-code
description: Use when creating, editing or reviewing software or systems architecture diagrams (C4 context/container views, sequence, state, ER, data-flow, deployment) in a repo, or when a Mermaid or D2 diagram fails to render. Keeps diagrams as Mermaid or D2 source next to the code, compiles every diagram (standalone .mmd/.d2 files and ```mermaid/```d2 fences in Markdown) with the real renderer through scripts/check_diagrams.py, and renders SVGs for hosts that cannot render the source. Never generate architecture diagrams with an image model.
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
2. **Mermaid by default** for Markdown on GitHub/GitLab (rendered natively). **D2** when layout or nesting needs it; GitHub does not render D2, so commit the SVG from `--render-to`.
3. **Compile before you claim done.** Run the check (below) after every diagram edit and before opening a PR. A diagram that does not compile is a broken doc.
4. **Every diagram says what it is:** a title, a scope, labeled and directional arrows (what flows, which protocol), and a legend for any color or line style that carries meaning.
5. **No secret values or customer data** in any diagram; refer to credentials by name. Internal hostnames and IPs only when the audience is cleared for them (the agent's rule 2 owns this).
6. **No image models** (Nano Banana, DALL-E, Midjourney, etc.) for architecture content: they garble labels and invent connections.

## Check

```bash
d=.claude/skills/diagrams-as-code; [ -d "$d" ] || d="$HOME/.claude/skills/diagrams-as-code"   # project install, else global
python3 "$d/scripts/check_diagrams.py"
```

- No arguments: every diagram in the whole repo you are in (files git tracks plus untracked, not-ignored ones), even when run from a subdirectory. The checker skips its own test fixtures. Pass paths (for example `docs`) to narrow it.
- Finds ```` ```mermaid ```` / ```` ```d2 ```` fences in list items and blockquotes too; a fence inside another code block (a Markdown example) is not a diagram.
- `--render-to docs/architecture/rendered` also keeps the SVGs, mirroring each source path (`docs/arch.md-L12.svg`, `deploy.d2.svg`). A D2 diagram with layers, scenarios or steps renders to a directory (`deploy.d2/index.svg` plus one SVG per board).
- Exit 0 all compiled; 1 a diagram failed (`FAIL path:line` with the renderer's parse error); 2 a usage error (a path that does not exist, no path outside a git repo) or a renderer is missing (never a pass).

## Install the renderers

```bash
npm install -g @mermaid-js/mermaid-cli   # mmdc (downloads a headless Chromium)
brew install d2                          # or: curl -fsSL https://d2lang.com/install.sh | sh -s --
```

Install only the one your diagrams need: the check asks for a renderer only when it finds that kind of diagram.

## CI

CI runners do not have your skills installed, so commit a copy of the checker (stdlib only, one file) and point it at the directories that hold diagrams. Re-copy it when the skill's version goes up.

```bash
d=.claude/skills/diagrams-as-code; [ -d "$d" ] || d="$HOME/.claude/skills/diagrams-as-code"
cp "$d/scripts/check_diagrams.py" scripts/check_diagrams.py
```

Then add a job that installs only the renderers your diagrams use and runs it, so a broken diagram fails the PR instead of the docs site:

```yaml
- run: npm install -g @mermaid-js/mermaid-cli
- run: curl -fsSL https://d2lang.com/install.sh | sh -s --
- run: python3 scripts/check_diagrams.py docs
```

## Verify the skill

```bash
d=.claude/skills/diagrams-as-code; [ -d "$d" ] || d="$HOME/.claude/skills/diagrams-as-code"
bash "$d/scripts/selftest.sh"
```

It checks that good fixtures compile (list-item and blockquote fences, D2 imports, D2 layers), each bad fixture fails with exit 1 at its own `file:line`, a fence inside a Markdown example is skipped, `--render-to` writes every expected SVG without name collisions, usage errors exit 2, a no-argument run from a subdirectory scans the whole repo and skips deleted files, and a renderer that fails silently is still a failure. It needs `mmdc` and `d2` installed, so it is not in this repo's CI selftest list.

## Not in this version

- A drift check (services or IaC modules that no diagram mentions).
- PlantUML, Structurizr DSL and Graphviz compilation.
- A pre-commit hook; run the check by hand or in CI.
