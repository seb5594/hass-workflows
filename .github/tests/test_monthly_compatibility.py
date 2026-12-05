"""The rolling Core history matrix has one required target per stable month."""

import io
import json
import unittest
from contextlib import redirect_stdout
from datetime import date
from pathlib import Path
from unittest import mock

from support import ENGINE  # noqa: F401
import ha_discovery
import ha_matrix
import ha_refine


def core_payload(versions):
    return {"releases": {version: [{"yanked": False}] for version in versions}}


class MonthlyCompatibility(unittest.TestCase):
    def test_latest_patch_is_selected_for_each_calendar_month(self):
        core = core_payload(
            ["2021.1.0", "2021.1.5", "2021.2.0", "2021.3.1", "2021.3.2"]
        )

        self.assertEqual(
            ha_refine.stable_by_month(core),
            {(2021, 1): "2021.1.5", (2021, 2): "2021.2.0", (2021, 3): "2021.3.2"},
        )

    def test_previous_fixture_is_selected_when_no_exact_monthly_fixture_exists(self):
        core = {"releases": {"2022.11.5": [{"upload_time": "2022-11-30T13:00:00+00:00"}]}}
        plugins = {"releases": {"0.11.12": [{"upload_time": "2022-08-26T05:00:00+00:00", "yanked": False}]}}

        result = ha_refine.previous_plugin_fixture(
            "2022.11.5",
            core,
            plugins,
            fetch=lambda _package, _version: {
                "info": {
                    "version": "0.11.12",
                    "requires_dist": ["homeassistant==2022.8.7"],
                }
            },
        )

        self.assertEqual(result["version"], "0.11.12")

    def test_rolling_matrix_marks_every_month_required(self):
        core = core_payload(["2021.1.0", "2021.1.5", "2021.2.0", "2021.3.2"])

        def target(version, *_args, **_kwargs):
            return {"homeassistant": version, "python": "3.9", "plugin": "0.4.0"}

        with mock.patch.object(ha_refine, "build_target", side_effect=target):
            result = ha_refine.rolling_monthly_targets(
                date(2026, 1, 8), fetch=lambda package, *_: core
            )

        self.assertEqual(
            [item["homeassistant"] for item in result],
            ["2021.1.5", "2021.2.0", "2021.3.2"],
        )
        self.assertTrue(all(item["required"] for item in result))
        self.assertIn("pyOpenSSL<25", result[0]["pins"])

    def test_pyopenssl_25_boundary_does_not_receive_a_conflicting_legacy_pin(self):
        for version in ("2025.2.5", "2025.3.4"):
            with self.subTest(version=version), mock.patch.object(
                ha_refine, "build_target", return_value={"homeassistant": version}
            ):
                target = ha_refine._target_for_month(version, {}, {}, lambda *_: {})
            self.assertEqual("pyOpenSSL<25" in target.get("pins", []), version == "2025.2.5")

    def test_prerelease_aiohasupervisor_pin_is_only_applied_to_its_exact_core_release(self):
        self.assertIn("aiohasupervisor==0.2.2b5", ha_refine.table_pins("2025.1.4"))
        self.assertNotIn("aiohasupervisor==0.2.2b5", ha_refine.table_pins("2025.3.4"))

    def test_josepy_pin_expires_when_home_assistant_requires_version_two(self):
        self.assertIn("josepy<2", ha_refine.table_pins("2025.6.3"))
        for version in ("2025.7.4", "2025.8.3"):
            with self.subTest(version=version):
                self.assertNotIn("josepy<2", ha_refine.table_pins(version))

    def test_yanked_aiohttp_is_an_exact_pin_only_for_the_core_release_that_requires_it(self):
        self.assertIn("aiohttp==3.11.13", ha_refine.table_pins("2025.3.4"))
        self.assertNotIn("aiohttp==3.11.13", ha_refine.table_pins("2025.4.4"))

    def test_rolling_matrix_skips_a_month_without_a_stable_release(self):
        core = core_payload(["2021.1.5", "2021.3.2"])
        with mock.patch.object(
            ha_refine, "build_target", side_effect=lambda version, *_a, **_k: {"homeassistant": version}
        ):
            result = ha_refine.rolling_monthly_targets(
                date(2026, 1, 8), fetch=lambda package, *_: core
            )

        self.assertEqual(
            [item["homeassistant"] for item in result], ["2021.1.5", "2021.3.2"]
        )

    def test_backward_targets_are_ordered_month_by_month(self):
        core = core_payload(["2021.1.5", "2021.3.2"])

        def target(version, *_args, **_kwargs):
            return {"homeassistant": version, "python": "3.9", "plugin": "0.4.0"}

        with mock.patch.object(ha_refine, "build_target", side_effect=target):
            result = list(
                ha_refine.targets_before_month(
                    "2021.3.2", fetch=lambda package, *_: core
                )
            )

        self.assertEqual([item["homeassistant"] for item in result], ["2021.1.5"])
        self.assertTrue(all(not item["required"] for item in result))

    def test_five_year_cli_keeps_monthly_targets_required_with_live_releases(self):
        monthly = [{"homeassistant": "2021.11.5", "required": True, "preview": False}]
        live = [
            {"homeassistant": "2021.11.5", "preview": False},
            {"homeassistant": "2026.12.0b1", "preview": True},
        ]
        output = io.StringIO()
        with mock.patch.object(ha_matrix, "real_tests", return_value=Path(".github/tests")), mock.patch.object(
            ha_refine, "rolling_monthly_targets", return_value=monthly
        ), mock.patch.object(ha_discovery, "discover", return_value=live), redirect_stdout(output):
            result = ha_matrix.main(["list", "--live", "--five-year", "--matrix"])

        targets = json.loads(output.getvalue())
        self.assertEqual(result, 0)
        self.assertTrue(next(item for item in targets if item["homeassistant"] == "2021.11.5")["required"])
        self.assertFalse(next(item for item in targets if item["homeassistant"] == "2026.12.0b1").get("required", False))


if __name__ == "__main__":
    unittest.main()
