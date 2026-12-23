# PSCAD Light Agent Plugin

This directory is the portable Agent Plugin bundle for PSCAD Light. The
canonical Skill source is
`src/pscad_light/skills/pscad-sdk-edit/SKILL.md`. Run
`python -B tools/plugin_delivery.py --sync` to refresh the generated Skill and
runtime mirrors, or `python -B tools/plugin_delivery.py --check` to verify them.

The plugin exposes a local stdio MCP server through `bin/serve.cmd`. The server
uses the session working directory to locate one PSCAD project and reads the
reviewable cases under its adjacent `.pscad-light` directory. `notebook` lists
those cases and the other tools select one by `job_id`. It does not scan outside
the current project. The fixed `pscad-light serve <archive> <pin>` command
remains available for standalone single-note review.

The marketplace file is local-only metadata. It contains no credentials, real
paths, notes, revisions, or experiment data.
