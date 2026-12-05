"""Engine validation includes only repositories the checkout token can read."""
from contextlib import nullcontext
from types import SimpleNamespace
import unittest
from urllib.error import HTTPError
from unittest.mock import patch

import support  # noqa: F401

import config
import plan


class ValidationPlan(unittest.TestCase):
    def test_private_projects_are_skipped_without_a_cross_repository_token(self):
        names = {job["project"] for job in plan.matrix()["include"]}
        self.assertTrue(config.PRIVATE_PROJECTS.isdisjoint(names))

    def test_private_projects_are_included_when_a_token_is_available(self):
        names = {job["project"] for job in plan.matrix(include_private=True)["include"]}
        self.assertTrue(config.PRIVATE_PROJECTS <= names)

    def test_only_private_projects_readable_by_token_are_included(self):
        selected = {next(iter(config.PRIVATE_PROJECTS))}
        names = {job["project"] for job in plan.matrix(private_projects=selected)["include"]}
        self.assertTrue(selected <= names)
        self.assertTrue((config.PRIVATE_PROJECTS - selected).isdisjoint(names))

    def test_access_probe_skips_github_not_found_repositories(self):
        projects = sorted(config.PRIVATE_PROJECTS)
        results = [nullcontext(SimpleNamespace(status=200))]
        results.extend(HTTPError("https://api.github.com", 404, "Not Found", {}, None)
                       for _ in projects[1:])

        with patch.object(plan, "urlopen", side_effect=results):
            readable = plan.readable_private_projects("test-token")

        self.assertEqual(readable, {projects[0]})

    def test_stale_and_replaced_repository_names_are_absent(self):
        names = {job["project"] for job in plan.matrix(include_private=True)["include"]}
        self.assertNotIn("Home-Assistant-Config-Entry-Lovelace-Card", names)
        self.assertNotIn("hass-medication_tracker-integration", names)
        self.assertIn("hass-medication_monitoring-integration", names)


if __name__ == "__main__":
    unittest.main()
