# PSCAD Light Agent Plugin

The source archive omits the runtime and Skill mirrors of `src/pscad_light`.
For package-based setup use `uvx --from "git+https://github.com/Hedong3/PSCAD-Light.git" pscad-light setup --agent codex`.
For the portable plugin, use the Codex CLI and Python 3.11+ with `mcp>=2.3,<3`.
Set `$codexHome` to the target client's Codex home and run from the source repository.

```powershell
pwsh -NoProfile -File ./tools/pscad-light-plugin.ps1 -Action install -CodexHome $codexHome
```

Install and upgrade generate and verify the plugin, then register a regular
`review` service for that home.
It runs the installed cache's `bin/serve.cmd` without a fixed working directory.
The plugin provides the Skill. Conflicting or customized registrations are preserved.
Use the same command with `upgrade`, `status` or `uninstall`. A same-version install
does not refresh the cache. Uninstall and reinstall to replace it. Status and
uninstall need no generated files or Python. Uninstall removes only the matching
installer-managed registration along with the plugin and its marketplace.

For manual registration, run `python -B tools/plugin_delivery.py --sync` first.
Use `--check` for read-only verification. Move unexpected files out before syncing.
For offline use, run `python -B tools/plugin_delivery.py --zip ../pscad-light-plugin.zip`
to create a new bundle outside the repository. Extract it with the hidden `.agents`
directory intact and register the extracted root as a local marketplace.

The ZIP needs the same runtime dependencies. Manual registration alone can start
the server in the plugin cache. `serve-project` needs a working directory with
one PSCAD project and provides read-only access to its adjacent experiment records.
Only Codex CLI 0.177.4 was verified to prefer the regular
service and use the thread's working directory. Check the project and jobs in
`notebook` in a new session before querying by `job_id`. For single-note review
use `pscad-light serve <archive> <pin>`.

The marketplace file is local-only metadata. It contains no credentials, real
paths, notes, revisions, or experiment data.
