# Autonomous Skills Engine

WONBA can find, vet, install, update, roll back and remove Agent Skills (a folder with `SKILL.md`) from GitHub.
Nothing is installed automatically: every remote install or update needs the user's approval.

## Files
- `wonba/skills/discovery.py` - sources and ranking. `wonba/skills/vetting.py` - static vetting.
- `wonba/skills/registry.py` - SQLite tables `skill_registry` and `skill_history`.
- `wonba/skills/manager.py` - lifecycle methods; `wonba/skills/auto.py` - task domains and the tools.

## Sources and settings
Settings (all under `skills_engine.`, defaults in code, no secrets stored):
`github_api` (https://api.github.com), `github_raw` (https://raw.githubusercontent.com), `curated_repos` (["anthropics/skills"]),
`index_enabled` (false), `index_url`, `max_repos` (6), `max_skills_per_repo` (40), `max_files` (60), `max_bytes` (2 MiB), `timeout`.
- GitHub is used unauthenticated. If the environment variable `GITHUB_TOKEN` is set it is sent as a bearer token; it is never written to disk.
  Unauthenticated search is rate limited (HTTP 403/429): the error says so and results from other sources are still returned.
- Search = repository search (task keywords + `SKILL.md`, `agent-skills`) plus the curated repos. The git trees API
  (recursive) lists every `SKILL.md`; the frontmatter is read from raw.githubusercontent.com. Installs pin the exact commit SHA.
- Generic JSON index: a URL returning `[{name, description, repo, path}]` (optional `stars`, `license`, `updated_at`, `url`).
  **skills.sh is not wired in**: no public JSON endpoint could be confirmed (it could not even be reached from the build sandbox), so the index source
  ships disabled. Enable it by setting `index_enabled=true` and `index_url` to any endpoint that returns that shape.
- Ranking: keyword match in name/path (weight 2) or description (1), plus stars (log scale) and recency (2 years). Duplicates of installed skills are
  marked in `duplicate_of` (same name, or token-Jaccard similarity of descriptions >= 0.6).
- Task discovery maps domains to keywords (website, Windows app/WPF/WinUI/Electron, Excel/xlsx, Word/docx, PowerPoint/pptx, Android/kotlin, PDF; Arabic triggers included).

## Vetting (`vet()` -> `{risk, findings[], license, has_code, files, bytes}`)
- Frontmatter: name, description, license, version, test. Limits: 60 files / 2 MiB (over the limit: high, and nothing is downloaded).
- High (install refused): `.exe .dll .so .dylib .bin .msi .bat .cmd .ps1 .vbs .scr` or executable magic bytes, a `tools.py` at the skill root
  (it would be auto-loaded into WONBA), unsafe paths, curl|sh, `iwr | iex`, PowerShell `-EncodedCommand`, reading `~/.ssh`, browser profiles,
  credential stores, environment variables sent over the network, base64 decode then exec, eval/exec of downloaded content, and shell lines that
  `core/risk.analyze_command` classes as credential/destructive/obfuscated/privileged/persistence.
- Medium (approval shows the findings): `os.system`, `subprocess(..., shell=True)`, eval/exec, `.env` reads, shell lines that download/install/delete,
  missing or non-allowlisted license (MIT, Apache-2.0, BSD-2/3-Clause, ISC, MPL-2.0, CC-BY-4.0, Unlicense, 0BSD). The repo license is used when the frontmatter has none.
- Shell scripts are scanned, not blocked. Fenced code blocks in markdown are scanned too. This is pattern-based static analysis, not a guarantee.

## Tools
`skill_search`, `skill_discover`, `skill_inspect` (network, no install), `skill_install_remote` and `skill_update` (install + download + network),
`skill_rollback`, `skill_enable`, `skill_disable` (write), `skill_remove` (delete; moved to the undo trash), `skill_registry` (read).
Network tools are blocked in offline mode. The approval card for install/update is built from the real vetting result; high risk is blocked.

## Install, update, rollback, remove
- Install writes `<data_dir>/skills/<name>/` with the downloaded files and a generated `skill.json` (a remote `skill.json` is ignored), then runs a structural
  test (SKILL.md parses; files referenced by markdown links and `scripts/`, `references/`, `assets/`... paths exist). A failing test removes the install.
  If the frontmatter declares `test:`, the command runs through the terminal module (its own approval); a failing test disables the skill.
- Installed skills are ordinary skills for `SkillManager` (triggers = name; `instructions_for`, enable/disable, files).
- Update compares the upstream commit, re-vets, installs the new version, and keeps the old folder in `<data_dir>/skills_versions/<name>/` (5 kept).
  Pinned skills (`registry.set_pinned`) are skipped unless `force=true`. Rollback restores the latest kept version (or one by commit prefix).
- Remove moves the folder to quarantine and records an undo entry (`skill_remove`) that restores the folder and registry row.

## Limits
Only GitHub-hosted skills are fetched. Only skills with `SKILL.md` at their folder root are supported. Vetting cannot prove code is safe; review medium findings.
