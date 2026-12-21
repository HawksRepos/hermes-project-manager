# Status (HawksRepos fork)

Fork-only file. Not meant for upstream.

## Now
- PRs #1 to #3 are merged (right-pane panel, relative ages, faded rows, commit diffs).
- PR on the fork: `feat/t_e5c67737-activity-feed`. New `GET /activity` route and an **Activity** tab in the right pane: one live timeline of the newest commits from every project, type chips, repo filter, fresh-commit highlight, click for the coloured diff. The pane sends the type and repo filters to the server, which applies them before its per-repo cap (review round 1 fix).

## Next
- Jake tries the Activity tab in the real Desktop (the Python backend must be restarted for the new route).
- Possible follow-up: show the same timeline on the full page.

## Waiting on Jake
- Merge decision on the Activity PR.
- Check the row width at the default 360 px pane (the subject gets what is left after chip, repo and age).

## Handover prompt
Work in `/home/dev/projects/hermes-project-manager`. PRs go against the fork's `main` only, never upstream. Desktop plugin is the single uncompiled ESM `desktop/plugin.js`. Tests: from `desktop/` run `HERMES_NODE_MODULES=<node_modules with react, react-dom, jsdom> node test_parity.mjs` and `node test_working_tree.mjs`; backend tests per file with pytest (for example `python -m pytest -q dashboard/test_activity_endpoint.py`). Running the whole `dashboard/` folder in one go pollutes module state and shows failures that are not real. Some older backend test files already fail on `main` in this environment, with the same results on this branch: `test_git_misc_endpoints`, `test_pull_stale_lock` and `test_git_fetch_endpoint` fail because the devbox guard blocks the `git push` their fixtures run (exit 3); `test_worktree_api` fails on a missing `_resolve_dashboard_repo_root` in `worktrees`; `test_branches_endpoint` needs a project called `aisolve.me`.
