# Website builder

Build, run and verify real websites end to end.

1. tool_check: confirm node/npm (or python for static sites). If missing, tool_install (needs approval).
2. website_build (or project_create with template vite-site / static-site), then write the real files with fs_write/fs_edit.
3. project_install for dependencies (approval), project_start to run the dev server, project_open to open the browser.
4. project_test: HTTP + real browser checks. If anything fails, read the error, fix the files, and test again.
5. Finish only after a passing project_test; report the URL and the evidence.
