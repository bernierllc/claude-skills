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

- No arguments: every diagram in the files git tracks (plus untracked, not-ignored files) in the current repo. Pass paths to narrow it.
- `--render-to docs/architecture/rendered` also keeps one SVG per diagram.
- Exit 0 all compiled; 1 a diagram failed (`FAIL path:line` with the renderer's parse error); 2 a renderer is missing (never a pass).

## Install the renderers

```bash
npm install -g @mermaid-js/mermaid-cli   # mmdc (downloads a headless Chromium)
brew install d2                          # or: curl -fsSL https://d2lang.com/install.sh | sh -s --
```

Install only the one your diagrams need: the check asks for a renderer only when it finds that kind of diagram.

## CI

Add a job that installs the renderers your diagrams use and runs the same script, so a broken diagram fails the PR instead of the docs site:

```yaml
- run: npm install -g @mermaid-js/mermaid-cli
- run: curl -fsSL https://d2lang.com/install.sh | sh -s --
- run: python3 .claude/skills/diagrams-as-code/scripts/check_diagrams.py
```

## Verify the skill

```bash
d=.claude/skills/diagrams-as-code; [ -d "$d" ] || d="$HOME/.claude/skills/diagrams-as-code"
bash "$d/scripts/selftest.sh"
```

Good fixtures must compile, each bad fixture must fail, and `--render-to` must write one SVG per diagram. It needs `mmdc` and `d2` installed, so it is not in this repo's CI selftest list.

## Not in this version

- A drift check (services or IaC modules that no diagram mentions).
- PlantUML, Structurizr DSL and Graphviz compilation.
- A pre-commit hook; run the check by hand or in CI.
