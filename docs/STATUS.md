# Status (HawksRepos fork)

Fork-only file. Not meant for upstream.

## Now
- PR on the fork: `fix/t_d56cbb8d-relative-age`. Real relative commit ages (own PR, upstream candidate).
- PR on the fork: `feat/t_d56cbb8d-right-pane-polish`. Everything together: right-pane panel (PR #1, `cdef670`), the age fix, single-line faded rows, commit diffs in the right pane.

## Next
- Jake tests `feat/t_d56cbb8d-right-pane-polish` in the real Desktop.
- Decide per PR: offer upstream, or keep in the fork.

## Waiting on Jake
- Install and try the polish branch (needs the Python backend restarted for the new commit diff route).
- Merge decisions.

## Handover prompt
Work in `/home/dev/projects/hermes-project-manager`. PRs go against the fork's `main` only, never upstream. Desktop plugin is the single uncompiled ESM `desktop/plugin.js`. Tests: from `desktop/` run `HERMES_NODE_MODULES=<node_modules with react, react-dom, jsdom> node test_parity.mjs` and `node test_working_tree.mjs`; backend tests per file with pytest (for example `python -m pytest -q dashboard/test_git_commit_diff_endpoint.py`). Running the whole `dashboard/` folder in one go pollutes module state and shows failures that are not real.
