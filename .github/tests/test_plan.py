"""Engine validation includes only repositories the checkout token can read."""
import unittest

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

    def test_stale_and_replaced_repository_names_are_absent(self):
        names = {job["project"] for job in plan.matrix(include_private=True)["include"]}
        self.assertNotIn("Home-Assistant-Config-Entry-Lovelace-Card", names)
        self.assertNotIn("hass-medication_tracker-integration", names)
        self.assertIn("hass-medication_monitoring-integration", names)


if __name__ == "__main__":
    unittest.main()
