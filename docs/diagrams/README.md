# Diagrams

| File | What it shows | How it is made |
|---|---|---|
| [`architecture.excalidraw`](architecture.excalidraw) | The full request path: MCP client → `mcp` container → `bridge` container → Proton servers, plus the optional ntfy notification path. | Generated from [`src/architecture.diagram.json`](src/architecture.diagram.json) with `tools/spec-to-diagram.mjs`. |

## Regenerating

```bash
node docs/diagrams/tools/spec-to-diagram.mjs docs/diagrams/src/architecture.diagram.json
node docs/diagrams/tools/validate.mjs docs/diagrams/architecture.excalidraw
npx -y @excalidraw/cli@1.4.0 render docs/diagrams/architecture.excalidraw --out docs/diagrams/architecture.svg
npx -y @excalidraw/cli@1.4.0 check docs/diagrams/architecture.excalidraw
```

The `.excalidraw` file is generated — edit the spec in `src/`, not the JSON. The rendered
`.svg` is what the README embeds (GitHub markdown cannot display `.excalidraw`).

## Viewing locally

The diagram can be opened in a local Excalidraw instance:

```bash
node ~/.config/opencode/skills/excalidraw-diagrams/scripts/local.mjs open docs/diagrams/architecture.excalidraw --launch
```

## Tooling

`tools/` holds vendored copies of the `excalidraw-diagrams` skill scripts
(`excalidraw.mjs`, `spec-to-diagram.mjs`, `describe.mjs`, `validate.mjs`). Re-copy them
after a skill update.
