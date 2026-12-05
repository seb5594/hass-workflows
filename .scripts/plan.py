"""The job matrix of the engine's own validation: every repository it serves, from config.PROJECTS."""
import json
import os
import sys
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import config

KINDS = {"apps": "app", "integrations": "integration", "dashboards": "dashboard"}


def matrix(include_private=False, private_projects=None):
    """List available validation jobs, adding only explicitly readable private repos."""
    projects = [(name, KINDS[group]) for group, names in config.PROJECTS.items() for name in names]
    if private_projects is None:
        private_projects = config.PRIVATE_PROJECTS if include_private else set()
    private_projects = set(private_projects)
    projects = [(name, kind) for name, kind in projects
                if name not in config.PRIVATE_PROJECTS or name in private_projects]
    return {"include": [{"project": name, "kind": kind} for name, kind in projects]}


def readable_private_projects(token):
    """Probe private repo access through GitHub before adding jobs that would fail at checkout."""
    readable = set()
    for project in sorted(config.PRIVATE_PROJECTS):
        request = Request(
            f"https://api.github.com/repos/{config.OWNER}/{project}",
            headers={
                "Accept": "application/vnd.github+json",
                "Authorization": f"Bearer {token}",
                "X-GitHub-Api-Version": "2022-11-28",
            },
        )
        try:
            with urlopen(request, timeout=15) as response:
                if response.status == 200:
                    readable.add(project)
                else:
                    print(
                        f"Private repository {project} returned HTTP {response.status}; skipping it.",
                        file=sys.stderr,
                    )
        except HTTPError as error:
            print(
                f"Private repository {project} is not readable with ORCHESTRATION_PAT "
                f"(HTTP {error.code}); skipping it.",
                file=sys.stderr,
            )
        except (URLError, TimeoutError) as error:
            print(
                f"Could not verify access to private repository {project} ({error}); skipping it.",
                file=sys.stderr,
            )
    return readable


if __name__ == "__main__":
    token = os.environ.get("ORCHESTRATION_PAT")
    private_projects = readable_private_projects(token) if token else set()
    skipped = sorted(config.PRIVATE_PROJECTS - private_projects)
    if skipped:
        print(
            "Private repositories unavailable to this workflow run are skipped: "
            + ", ".join(skipped),
            file=sys.stderr,
        )
    print(json.dumps(matrix(private_projects=private_projects)))
