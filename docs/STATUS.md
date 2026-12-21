# Status (HawksRepos fork)

Fork-only file. Not meant for upstream.

## Now
- PRs #1 to #3 are merged (right-pane panel, relative ages, faded rows, commit diffs).
- PR on the fork: `feat/t_e5c67737-activity-feed`. New `GET /activity` route and an **Activity** tab in the right pane: one live timeline of the newest commits from every project, type chips, repo filter, fresh-commit highlight, click for the coloured diff.

## Next
- Jake tries the Activity tab in the real Desktop (the Python backend must be restarted for the new route).
- Possible follow-up: show the same timeline on the full page.

## Waiting on Jake
- Merge decision on the Activity PR.
- Check the row width at the default 360 px pane (the subject gets what is left after chip, repo and age).

## Handover prompt
Work in `/home/dev/projects/hermes-project-manager`. PRs go against the fork's `main` only, never upstream. Desktop plugin is the single uncompiled ESM `desktop/plugin.js`. Tests: from `desktop/` run `HERMES_NODE_MODULES=<node_modules with react, react-dom, jsdom> node test_parity.mjs` and `node test_working_tree.mjs`; backend tests per file with pytest (for example `python -m pytest -q dashboard/test_activity_endpoint.py`). Running the whole `dashboard/` folder in one go pollutes module state and shows failures that are not real. Some older backend test files (`test_git_misc_endpoints`, `test_pull_stale_lock`, `test_git_fetch_endpoint`, `test_worktree_api`) already fail on a new FastAPI/pytest; they fail the same way on `main`.
