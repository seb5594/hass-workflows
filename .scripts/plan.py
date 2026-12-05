"""The job matrix of the engine's own validation: every repository it serves, from config.PROJECTS."""
import json
import os

import config

KINDS = {"apps": "app", "integrations": "integration", "dashboards": "dashboard"}


def matrix(include_private=False):
    """List available validation jobs, adding private repos only with an explicit read token."""
    projects = [(name, KINDS[group]) for group, names in config.PROJECTS.items() for name in names]
    if not include_private:
        projects = [(name, kind) for name, kind in projects if name not in config.PRIVATE_PROJECTS]
    return {"include": [{"project": name, "kind": kind} for name, kind in projects]}


if __name__ == "__main__":
    include_private = bool(os.environ.get("ORCHESTRATION_PAT"))
    if not include_private and config.PRIVATE_PROJECTS:
        print("::notice::Private repositories are skipped in engine validation; "
              "set the ORCHESTRATION_PAT Actions secret to include them.")
    print(json.dumps(matrix(include_private=include_private)))
