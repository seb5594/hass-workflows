"""Validate the checked-in public catalog and its presentation."""

import html
import json
import re
import unittest
from pathlib import Path

from scripts.sync_catalog import (
    TEASERS,
    localized_readme,
    project_anchor,
    render_readme,
    select_teasers,
    source_teasers,
    teaser_key,
)

ROOT = Path(__file__).resolve().parents[1]


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.items = json.loads((ROOT / "custom_components/seb5594_integration_catalog/catalog.json").read_text("utf-8"))

    def test_readme_is_reproducible_and_uses_friendly_names(self):
        rendered = render_readme(self.items)
        self.assertEqual(rendered, (ROOT / "README.md").read_text("utf-8"))
        german = render_readme(self.items, language="de")
        self.assertEqual(german, (ROOT / "README.de.md").read_text("utf-8"))
        self.assertIn("| :--- | :---: | :---: | ---: |", rendered)
        self.assertIn("| :--- | :---: | :---: | ---: |", german)
        for page in (rendered, german):
            self.assertEqual(page.count('<a name="catalog-overview"></a>'), 1)
            for item in self.items:
                anchor = project_anchor(item)
                self.assertEqual(page.count(f'<a name="{anchor}"></a>'), 1)
                row = next(line for line in page.splitlines() if line.startswith("| ") and f'href="#{anchor}"' in line)
                self.assertEqual(row.count(f'href="#{anchor}"'), 4)
                self.assertEqual(row.count("|"), 5)
                self.assertIn("<sub>", row)
            self.assertEqual(page.count('height="26"'), sum(1 + bool(item["homeassistant"]) for item in self.items))
            self.assertEqual(page.count('height="22"'), sum(bool(item["ci"]) + bool(item["tests"]) for item in self.items))
            self.assertGreaterEqual(page.count('height="20"'), 2 * len(self.items))
            self.assertNotRegex(page, r'height="(?:26|22)">(?:</a>)?\n\n(?:<a |<img )')
            self.assertEqual(page.count("](#catalog-overview)"), len(self.items))
        self.assertIn("README.de.md", rendered)
        self.assertIn("README.md", german)
        for item in self.items:
            self.assertIn(f'height="48" alt=""><br>{html.escape(item["name"], quote=False)}', rendered)
            self.assertNotIn(f"### [{item['domain']}]", rendered)
            self.assertTrue((ROOT / item["logo"]).is_file())

    def test_marketplace_and_download_totals_use_the_snapshot(self):
        items = self.items[:2]
        statistics = {
            "date": "2026-11-20",
            "catalog_commit": "a" * 40,
            "repositories": {
                items[0]["repository"]: {"marketplace": True, "downloads": 1200},
                items[1]["repository"]: {"marketplace": False, "downloads": 34},
            },
        }
        rendered = render_readme(items, statistics)
        self.assertIn("Marketplace listed", rendered)
        self.assertIn("Custom repository", rendered)
        self.assertIn("**1 / 2 Marketplace**", rendered)
        self.assertIn("**Total downloads: 1,234**", rendered)
        self.assertIn("Downloads gesamt: 1.234", render_readme(items, statistics, "de"))
        self.assertIn("2026-11-20", rendered)

    def test_missing_statistics_are_unknown_instead_of_zero(self):
        rendered = render_readme(self.items[:1], {})
        self.assertIn("Marketplace status unknown", rendered)
        self.assertIn("**Total downloads: —**", rendered)

    def test_language_selection(self):
        files = {"README.md": b"# English\n\nEnglish summary.",
                 "README.de.md": "# Deutsch\n\nDeutsche Beschreibung.".encode()}
        self.assertEqual(localized_readme(files, "fallback", "de"),
                         {"description": "Deutsche Beschreibung.", "path": "README.de.md"})
        self.assertEqual(localized_readme(files, "fallback", "en")["path"], "README.md")
        files.pop("README.de.md")
        self.assertEqual(localized_readme(files, "fallback", "de"),
                         {"description": "English summary.", "path": "README.md"})
        self.assertEqual(localized_readme({}, "fallback", "de")["description"], "fallback")

    def test_teasers_are_short_unique_and_order_independent(self):
        for language in ("en", "de"):
            teasers = select_teasers(self.items, language)
            self.assertEqual(teasers, select_teasers(list(reversed(self.items)), language))
            self.assertEqual(len(teasers), len(self.items))
            self.assertTrue(all(4 <= len(value) <= 72 for value in teasers.values()))
            self.assertEqual(len({teaser_key(value) for value in teasers.values()}), len(teasers))
            for item in self.items:
                if item["domain"] in TEASERS and not item.get("teasers", {}).get(language):
                    self.assertEqual(teasers[item["domain"]], TEASERS[item["domain"]][language == "de"])

    def test_new_projects_can_supply_metadata_and_duplicates_are_resolved(self):
        first = {"domain": "new_one", "name": "First", "description": "Same useful summary."}
        second = {"domain": "new_two", "name": "Second", "description": "same useful summary!"}
        supplied = {"domain": "new_three", "name": "Third", "description": "Ignored",
                    "teasers": {"de": "Ein eigener kurzer Text."}}
        items = [first, second, supplied]
        result = select_teasers(items, "de")
        self.assertEqual(result, select_teasers(list(reversed(items)), "de"))
        self.assertEqual(result["new_three"], "Ein eigener kurzer Text.")
        self.assertEqual(len({teaser_key(value) for value in result.values()}), 3)
        self.assertTrue(all(len(value) <= 72 for value in result.values()))

    def test_source_teasers_are_validated(self):
        path = ".github/catalog-summary.json"
        self.assertEqual(source_teasers({path: b'{"en":"Useful text","de":"Kurzer Text"}'}),
                         {"en": "Useful text", "de": "Kurzer Text"})
        self.assertEqual(source_teasers({path: b'{"en":12,"de":""}'}), {})
        self.assertEqual(source_teasers({path: b'not json'}), {})
        self.assertEqual(source_teasers({}), {})

    def test_lock_and_gitmodules_agree(self):
        legacy = json.loads((ROOT / ".github/catalog.json").read_text("utf-8"))
        self.assertEqual(legacy, [{"repository": x["repository"], "commit": x["commit"]} for x in self.items])
        modules = (ROOT / ".gitmodules").read_text("utf-8")
        self.assertEqual(modules.count("[submodule "), len(self.items))
        for item in self.items:
            self.assertIn(f"path = integrations/{item['domain']}", modules)
            self.assertIn(f"url = https://github.com/{item['repository']}.git", modules)
            self.assertRegex(item["commit"], r"^[0-9a-f]{40}$")
            self.assertTrue(item["name"])
            self.assertTrue(re.fullmatch(r"[0-9a-f]{64}", item["package"]["sha256"]))

    def test_hacs_layout_is_one_integration(self):
        manifests = list((ROOT / "custom_components").glob("*/manifest.json"))
        self.assertEqual([path.parent.name for path in manifests], ["seb5594_integration_catalog"])
        manifest = json.loads(manifests[0].read_text("utf-8"))
        self.assertEqual(manifest["domain"], "seb5594_integration_catalog")
        hacs = json.loads((ROOT / "hacs.json").read_text("utf-8"))
        self.assertEqual(hacs["filename"], manifest["domain"] + ".zip")
        self.assertTrue(manifest["config_flow"])
        self.assertTrue((manifests[0].parent / "brand/icon.png").exists())

    def test_public_discovery_feed_matches_pinned_metadata(self):
        feed = json.loads((ROOT / "catalog-feed.json").read_text("utf-8"))
        self.assertEqual(feed["schema_version"], 2)
        self.assertEqual(feed["integrations"], [
            {key: item[key] for key in ("repository", "domain", "name", "version", "release_tag", "release_url", "package_url")}
            for item in self.items
        ])
        for item in self.items:
            self.assertEqual(item["release_tag"].removeprefix("v"), item["version"])
            self.assertIn(f"/releases/download/{item['release_tag']}/", item["package_url"])
            self.assertRegex(item["package"]["sha256"], r"^[a-f0-9]{64}$")
