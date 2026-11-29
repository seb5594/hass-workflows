#!/usr/bin/env python3
"""Discover published integration releases; generate metadata and gitlinks.

Generated from hass-workflows; the mirrored files support offline validation. All generated metadata and file hashes
come from an immutable source commit. A failed discovery never prunes entries.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import html
import json
import os
import re
import stat
import subprocess
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote, unquote
from urllib.request import Request, urlopen
from zipfile import ZipFile

if __package__:
    from .catalog_excerpt import first_paragraph
else:
    from catalog_excerpt import first_paragraph

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "custom_components/seb5594_integration_catalog"
OWNER = "seb5594"
HUB = f"{OWNER}/Home-Assistant-Integrations"
REPO_PATTERN = re.compile(r"^(hass-.+-integration|Home-Assistant-.+-Integration)$", re.I)
BRAND_SOURCES = {
    "pulseaudio_loopback": (
        "https://raw.githubusercontent.com/home-assistant/brands/"
        "2448af4760063a885f173080eb5381323b7ae9a4/core_integrations/pulseaudio_loopback/icon.png"
    ),
}


def fetch(url, *, api=False):
    headers = {"User-Agent": "Home-Assistant-Integration-Catalog"}
    if api and os.environ.get("GH_TOKEN"):
        headers["Authorization"] = f"Bearer {os.environ['GH_TOKEN']}"
    with urlopen(Request(url, headers=headers), timeout=60) as response:
        return response.read()


def api(path):
    return json.loads(fetch(f"https://api.github.com/{path}", api=True))


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", "utf-8")


def write_public_feed(items):
    """Small polling feed pointing to the latest published release packages."""
    write_json(ROOT / "catalog-feed.json", {
        "schema_version": 2,
        "integrations": [
            {key: item[key] for key in ("repository", "domain", "name", "version", "release_tag", "release_url", "package_url")}
            for item in items
        ],
    })


def localized_readme(files, fallback, language):
    """Select a release-pinned README and return its first usable prose paragraph."""
    names = ("README.de.md", "README.md") if language == "de" else ("README.md",)
    for name in names:
        if name not in files:
            continue
        markdown = files[name].decode("utf-8", errors="replace")
        # Managed project headers contain HTML headings and badge navigation, not prose.
        markdown = re.sub(r"<!--\s*header:begin\b.*?<!--\s*header:end\b.*?-->", "", markdown, flags=re.S)
        summary = first_paragraph(markdown, 500, "")
        if summary != "See the source repository for details.":
            return {"description": summary, "path": name}
    # Keep the documentation link valid even if the README is empty.
    path = next((name for name in names if name in files), "")
    return {"description": html.escape(fallback, quote=False), "path": path}


TEASERS = {
    "car_tires_season": ("Know when it's time to change tires.", "Den richtigen Zeitpunkt für den Reifenwechsel finden."),
    "ubpet_cat_litter_hub": ("Smart litter boxes and visit statistics.", "Smarte Katzenklos und ihre Besuchsstatistik im Blick."),
    "cigarette_vending_finder": ("Locate nearby mapped cigarette vending machines.", "Erfasste Zigarettenautomaten in der Nähe finden."),
    "config_entry_panel": ("Give regular users access to integration settings.", "Integrationseinstellungen auch für normale Nutzer."),
    "custom_integration_translator": ("Edit HACS translations, phrase by phrase.", "HACS-Übersetzungen Phrase für Phrase bearbeiten."),
    "deepl_translator": ("Translate texts and documents with DeepL.", "Texte und Dokumente mit DeepL übersetzen."),
    "escpos_printer": ("Print receipts, labels and QR codes from automations.", "Belege, Etiketten und QR-Codes per Automation drucken."),
    "escpos_designer": ("Design thermal print layouts right in your browser.", "Thermodruck-Layouts direkt im Browser gestalten."),
    "google_translator": ("Google Translate for automations, even without an account.", "Google-Übersetzungen auch ohne Konto."),
    "medication_monitoring": ("Track medication schedules and missed doses locally.", "Medikamente und verpasste Einnahmen lokal im Blick."),
    "ninebot_e_scooters": ("Connect your Ninebot or Xiaomi scooter locally.", "Ninebot- und Xiaomi-E-Scooter lokal anbinden."),
    "perdis_roster": ("Your next shift, straight from PERDIS.", "Dein nächster Dienst direkt aus PERDIS."),
    "pulseaudio_loopback": ("Fine-tune PulseAudio loopback routing.", "PulseAudio-Loopback und Audio-Routing feinjustieren."),
    "pwa_app_studio": ("Turn dashboards into your own web apps.", "Aus Dashboards eigene Web-Apps machen."),
    "rockstar_companion": ("Track GTA VI progress and play sessions.", "GTA-VI-Fortschritt und Spielzeiten erfassen."),
    "vacuum_mapguard": ("Clean room by room without losing your saved map.", "Raum für Raum reinigen, ohne die Karte zu verlieren."),
}


TEASER_LIMIT = 72


def clean_teaser(value):
    """Normalize Markdown prose before testing length or uniqueness."""
    value = html.unescape(value)
    value = re.sub(r"!?\[([^\]]+)\]\([^)]*\)", r"\1", value)
    value = re.sub(r"<[^>]*>|[*\x60~]", "", value)
    return " ".join(value.split())


def teaser_key(value):
    """Ignore case, punctuation and whitespace when detecting duplicate teasers."""
    return "".join(c for c in clean_teaser(value).casefold() if c.isalnum())


def compact_teaser(value, limit=TEASER_LIMIT):
    """Prefer a complete short sentence, otherwise keep a useful word-boundary excerpt."""
    value = clean_teaser(value)
    if len(value) <= limit:
        return value
    first = re.split(r"(?<=[.!?])\s+", value, maxsplit=1)[0]
    if 12 <= len(first) <= limit:
        return first
    prefix = value[:limit - 1]
    return (prefix.rsplit(" ", 1)[0] if " " in prefix else prefix) + "…"


def source_teasers(files):
    """Optional author-written summaries from the same immutable release archive."""
    raw = files.get(".github/catalog-summary.json")
    if raw is None:
        return {}
    try:
        data = json.loads(raw)
    except (UnicodeError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {
        language: clean_teaser(value)
        for language, value in data.items()
        if language in {"en", "de"} and isinstance(value, str)
        and 4 <= len(clean_teaser(value)) <= TEASER_LIMIT and teaser_key(value)
    }


def select_teasers(items, language):
    """Use explicit summaries first, then metadata; resolve duplicates in stable domain order."""
    chosen, used = {}, set()
    candidates = []
    for item in items:
        domain = item["domain"]
        supplied = item.get("teasers", {})
        curated = TEASERS.get(domain)
        doc = item.get("readmes", {}).get(language, {})
        metadata = item.get("description", "")
        fallback = item.get("name", domain)
        if supplied.get(language):
            priority, value = 0, supplied[language]
        elif curated:
            priority, value = 1, curated[language == "de"]
        elif language == "de" and supplied.get("en") and doc.get("path") != "README.de.md":
            priority, value = 2, supplied["en"]
        else:
            priority = 3
            # A short localized introduction is preferable to an English repository description.
            prose = clean_teaser(doc.get("description", ""))
            metadata = clean_teaser(metadata)
            if prose and len(prose) <= TEASER_LIMIT:
                value = prose
            elif language == "de" and doc.get("path") == "README.de.md" and prose:
                value = prose
            else:
                value = metadata or prose or fallback
        candidates.append((priority, domain, compact_teaser(value) or compact_teaser(fallback)))
    for _, domain, value in sorted(candidates):
        key = teaser_key(value)
        if not key or key in used:
            # A domain suffix is meaningful and independent of discovery order.
            suffix = " · " + domain.replace("_", " ")
            if len(suffix) > 32:
                suffix = " · " + domain[:15] + "-" + hashlib.sha256(domain.encode()).hexdigest()[:8]
            stem = compact_teaser(value, TEASER_LIMIT - len(suffix)).rstrip("… ")
            value = stem + suffix
            key = teaser_key(value)
            serial = 0
            while not key or key in used:
                serial += 1
                suffix = " · " + hashlib.sha256(f"{domain}:{serial}".encode()).hexdigest()[:12]
                value = compact_teaser(stem, TEASER_LIMIT - len(suffix)).rstrip("… ") + suffix
                key = teaser_key(value)
        chosen[domain] = value
        used.add(key)
    return chosen


def inspect_repository(repo):
    repository = repo["full_name"]
    try:
        release = api(f"repos/{repository}/releases/latest")
    except HTTPError as err:
        if err.code == 404:
            print(f"Skipping {repository}: no published stable release", flush=True)
            return None
        raise
    if release.get("draft") or release.get("prerelease") or not release.get("published_at"):
        return None
    tag = release["tag_name"]
    # Resolve the tag itself: target_commitish can be a moving branch name.
    commit = api(f"repos/{repository}/commits/{quote(tag, safe='')}")["sha"]
    archive = ZipFile(BytesIO(fetch(f"https://codeload.github.com/{repository}/zip/{commit}")))
    root = archive.namelist()[0].split("/")[0] + "/"
    files = {name[len(root):]: archive.read(name) for name in archive.namelist()
             if name.startswith(root) and not name.endswith("/")}
    manifests = sorted(path for path in files if re.fullmatch(
        r"custom_components/[^/]+/manifest.json", path
    ))
    if not manifests:
        return None
    if len(manifests) != 1:
        raise ValueError(f"{repository}: expected exactly one integration")
    manifest_path = manifests[0]
    source_manifest = json.loads(files[manifest_path])
    domain = source_manifest["domain"]
    if manifest_path != f"custom_components/{domain}/manifest.json":
        raise ValueError(f"{repository}: manifest domain does not match its directory")
    if not re.fullmatch(r"[a-z][a-z0-9_]*", domain) or domain in {"hacs", "homeassistant", "seb5594_integration_catalog"}:
        raise ValueError(f"{repository}: unsafe domain {domain}")
    hacs = json.loads(files.get("hacs.json", b"{}"))
    filename = hacs.get("filename") or f"{domain}.zip"
    asset = next((asset for asset in release.get("assets", [])
                  if asset["name"] == filename and asset.get("state") == "uploaded"), None)
    if asset is None:
        print(f"Skipping {repository}: latest release has no uploaded {filename}", flush=True)
        return None
    package_url = f"https://github.com/{repository}/releases/download/{quote(tag, safe='')}/{quote(filename, safe='')}"
    if asset["browser_download_url"] != package_url:
        raise ValueError(f"{repository}: unexpected release package URL")
    package_data = fetch(package_url)
    package_hash = hashlib.sha256(package_data).hexdigest()
    if asset.get("digest") and asset["digest"] != f"sha256:{package_hash}":
        raise ValueError(f"{repository}: release package digest mismatch")
    package_files = read_package(package_data)
    package_manifests = [path for path in package_files if path == "manifest.json" or path.endswith("/manifest.json")]
    if len(package_manifests) != 1:
        raise ValueError(f"{repository}: release package must contain exactly one manifest")
    package_manifest_path = package_manifests[0]
    package_prefix = package_manifest_path.removesuffix("manifest.json")
    manifest = json.loads(package_files[package_manifest_path])
    if manifest.get("domain") != domain or tag.removeprefix("v") != manifest.get("version"):
        raise ValueError(f"{repository}: release tag and packaged manifest disagree")
    readme = html.unescape(files.get("README.md", b"").decode("utf-8"))
    test_match = re.search(r"label=tests&message=([^&\s)\"]+)", readme)
    item = {
        "repository": repository, "commit": commit, "domain": domain,
        "name": manifest["name"], "version": manifest["version"],
        "release_tag": tag,
        "release_url": f"https://github.com/{repository}/releases/tag/{quote(tag, safe='')}",
        "published_at": release["published_at"],
        "package_url": package_url,
        "package": {"name": filename, "url": package_url, "sha256": package_hash},
        "homeassistant": hacs.get("homeassistant", ""),
        "description": repo.get("description") or manifest["name"],
        "readmes": {
            language: localized_readme(files, repo.get("description") or manifest["name"], language)
            for language in ("en", "de")
        },
        "teasers": source_teasers(files),
        "changelog": next((p for p in ("CHANGELOG.md", "CHANGES.md") if p in files), ""),
        "ci": next((p.split("/")[-1] for p in (
            ".github/workflows/ci.yml", ".github/workflows/test.yml"
        ) if p in files), ""),
        "tests": unquote(test_match[1]) if test_match else "",
        "logo": "assets/catalog.svg",
        "logo_source": "Original catalog fallback symbol; not a source project brand asset.",
    }
    for logo in ("brand/logo.png", "brand/icon.png", "logo.png", "icon.png"):
        if package_prefix + logo in package_files:
            asset = f"assets/brands/{domain}.png"
            (ROOT / asset).parent.mkdir(parents=True, exist_ok=True)
            (ROOT / asset).write_bytes(package_files[package_prefix + logo])
            item["logo"] = asset
            item["logo_source"] = f"{item['release_url']} ({filename}: {logo})"
            break
    if item["logo"] == "assets/catalog.svg" and domain in BRAND_SOURCES:
        asset = f"assets/brands/{domain}.png"
        (ROOT / asset).write_bytes(fetch(BRAND_SOURCES[domain]))
        item["logo"] = asset
        item["logo_source"] = BRAND_SOURCES[domain]
    return item


def read_package(data):
    """Read release metadata and branding without extracting source files to disk."""
    if len(data) > 64 * 1024 * 1024:
        raise ValueError("Release package exceeds download limit")
    with ZipFile(BytesIO(data)) as archive:
        infos = archive.infolist()
        if sum(info.file_size for info in infos) > 128 * 1024 * 1024:
            raise ValueError("Release package exceeds expanded size limit")
        if len({info.filename for info in infos}) != len(infos):
            raise ValueError("Duplicate release package entries")
        for info in infos:
            name = info.filename.rstrip("/")
            if any(part in {"", ".", ".."} or "\\" in part or ":" in part for part in name.split("/")):
                raise ValueError("Unsafe release package path")
            if stat.S_ISLNK(info.external_attr >> 16):
                raise ValueError("Release package contains a symbolic link")
        return {info.filename: archive.read(info) for info in infos if not info.is_dir()}


def collect_statistics(items):
    """Snapshot catalog membership and all published release asset downloads."""
    commit = api("repos/hacs/default/commits/master")["sha"]
    listing = api(f"repos/hacs/default/contents/integration?ref={commit}")
    defaults = {name.casefold() for name in json.loads(base64.b64decode(listing["content"]))}
    repositories = {}
    for item in items:
        repository = item["repository"]
        total = 0
        for page in range(1, 10000):
            releases = api(f"repos/{repository}/releases?per_page=100&page={page}")
            for release in releases:
                if release["draft"]:
                    continue
                assets = release["assets"]
                if len(assets) >= 30:
                    assets = []
                    asset_page = 1
                    while True:
                        batch = api(
                            f"repos/{repository}/releases/{release['id']}/assets"
                            f"?per_page=100&page={asset_page}"
                        )
                        assets.extend(batch)
                        if len(batch) < 100:
                            break
                        asset_page += 1
                total += sum(asset["download_count"] for asset in assets)
            if len(releases) < 100:
                break
        repositories[repository] = {
            "marketplace": repository.casefold() in defaults,
            "downloads": total,
        }
    return {
        "date": datetime.now(timezone.utc).date().isoformat(),
        "catalog_commit": commit,
        "repositories": repositories,
    }


def read_statistics():
    """Use the checked-in snapshot when rendering without network access."""
    path = ROOT / ".github/catalog-statistics.json"
    return json.loads(path.read_text("utf-8")) if path.exists() else {}



def html_link(label, url):
    """Escape both the visible label and the destination of a GitHub-safe link."""
    return f'<a href="{html.escape(url, quote=True)}">{label}</a>'


def badge_image(label, src, height, url=""):
    """Render a badge at its tier height; GitHub Mobile preserves the image attributes."""
    image = (f'<img src="{html.escape(src, quote=True)}" '
             f'alt="{html.escape(label, quote=True)}" height="{height}">')
    return html_link(image, url) if url else image


def badge(label, message, color="1877A5", url="", height=24):
    src = f"https://img.shields.io/static/v1?label={quote(label)}&message={quote(message)}&color={color}&style=flat"
    return badge_image(f"{label}: {message}", src, height, url)


LABELS = {
    "en": {
        "release": "release", "checks": "release checks", "tests": "tests", "downloads": "downloads",
        "issues": "issues", "install": "Open in HACS", "package": "Release package",
        "docs": "Documentation", "changelog": "Changelog", "details": "Release and source details",
        "published": "Published release", "source": "Source", "pinned": "Pinned commit",
        "listed": "Marketplace listed", "custom": "Custom repository", "unknown": "Marketplace status unknown",
        "total": "Total downloads", "integration": "integrations", "minimum": "See documentation",
        "fallback": "English documentation", "submodule": "Git submodule",
        "stats": "Downloads count release asset downloads across all published GitHub releases, including pre-releases. GitHub-generated source archives are excluded. Repeat downloads count again, so these figures do not measure unique users or active installations.",
        "updated": "Data checked on {date} (UTC), refreshed by the hourly catalog sync.",
        "official": "Official HACS / Marketplace catalog",
        "overview_project": "🧩 Integration", "overview_version": "📦 Release / HA",
        "overview_marketplace": "Store", "overview_downloads": "⬇ Downloads",
        "back": "Back to overview", "repository": "GitHub repository",
        "legend": "✅ Listed in the official store · ➕ Add as a custom repository · ❔ Unknown. Click any linked value to jump to the project.",
    },
    "de": {
        "release": "Version", "checks": "Release-Prüfungen", "tests": "Tests", "downloads": "Downloads",
        "issues": "Issues", "install": "In HACS öffnen", "package": "Release-Paket",
        "docs": "Dokumentation", "changelog": "Änderungen", "details": "Release- und Quellcodedetails",
        "published": "Veröffentlichter Release", "source": "Quellcode", "pinned": "Fixierter Commit",
        "listed": "Im Marketplace gelistet", "custom": "Benutzerdefiniertes Repository",
        "unknown": "Marketplace-Status unbekannt", "total": "Downloads gesamt", "integration": "Integrationen",
        "minimum": "Siehe Dokumentation", "fallback": "Englische Dokumentation", "submodule": "Git-Submodul",
        "stats": "Gezählt werden Downloads von Release-Dateien aller veröffentlichten GitHub-Releases einschließlich Vorabversionen. Automatisch erzeugte Quellcodearchive sind ausgeschlossen. Mehrfachdownloads werden mitgezählt; die Zahlen entsprechen weder eindeutigen Nutzern noch aktiven Installationen.",
        "updated": "Datenstand: {date} (UTC), stündliche Aktualisierung durch den Katalog-Sync.",
        "official": "Offizieller HACS-/Marketplace-Katalog",
        "overview_project": "🧩 Integration", "overview_version": "📦 Release / HA",
        "overview_marketplace": "Store", "overview_downloads": "⬇ Downloads",
        "back": "Zurück zur Übersicht", "repository": "GitHub-Repository",
        "legend": "✅ Im offiziellen Store gelistet · ➕ Als benutzerdefiniertes Repository hinzufügen · ❔ Unbekannt. Klicke auf einen verlinkten Wert, um direkt zur Integration zu springen.",
    },
}


def project_anchor(item):
    """Keep same-page links independent of translated names and GitHub heading slugs."""
    return "integration-" + item["domain"].replace("_", "-")


def overview_text(value, limit=None):
    """Plain text for compact HTML links inside Markdown table cells."""
    value = html.unescape(value)
    value = re.sub(r"[*\x60~]", "", value)
    value = " ".join(value.split())
    if limit and len(value) > limit:
        shortened = value[:limit - 1]
        value = (shortened.rsplit(" ", 1)[0] if " " in shortened else shortened) + "…"
    return html.escape(value, quote=True).replace("|", "&#124;")


def overview_row(item, description, membership, count_text, labels):
    """All four cells lead to the same detail section; GitHub strips row click handlers."""
    target = "#" + project_anchor(item)
    logo = html.escape(item["logo"], quote=True)
    name = overview_text(item["name"])
    summary = overview_text(description)
    version = overview_text(item["release_tag"])
    minimum = overview_text(item["homeassistant"]) if item["homeassistant"] else "—"
    icon = {True: "✅", False: "➕", None: "❔"}[membership]
    status = labels[{True: "listed", False: "custom", None: "unknown"}[membership]]
    cells = (
        f'<img src="{logo}" height="28" alt=""> <strong>{name}</strong><br><sub>{summary}</sub>',
        f'{version}<br><sub>HA ≥ {minimum}</sub>' if minimum != "—" else f'{version}<br><sub>HA —</sub>',
        f'<span title="{html.escape(status, quote=True)}">{icon}</span>',
        count_text,
    )
    return "| " + " | ".join(f'<a href="{target}">{cell}</a>' for cell in cells) + " |"


def render_readme(items, statistics=None, language="en"):
    """Render the same release snapshot in either language, without network access."""
    labels = LABELS[language]
    template = "README.de.md" if language == "de" else "README.md"
    body = (ROOT / "templates" / template).read_text("utf-8")
    statistics = read_statistics() if statistics is None else statistics
    repository_statistics = statistics.get("repositories", {})
    overview = [
        "| " + " | ".join(labels[key] for key in ("overview_project", "overview_version", "overview_marketplace", "overview_downloads")) + " |",
        "| :--- | :---: | :---: | ---: |",
    ]
    cards = []
    teasers = select_teasers(items, language)
    totals, listed = [], 0
    memberships_known = 0
    for item in items:
        repo = item["repository"]
        url = f"https://github.com/{repo}"
        hacs = f"https://my.home-assistant.io/redirect/hacs_repository/?owner={OWNER}&repository={repo.split('/')[1]}&category=integration"
        stats = repository_statistics.get(repo, {})
        membership = stats.get("marketplace")
        marketplace = labels[{True: "listed", False: "custom", None: "unknown"}[membership]]
        memberships_known += membership is not None
        count = stats.get("downloads")
        count_text = format_count(count, language) if count is not None else "—"
        if count is not None:
            totals.append(count)
        listed += membership is True
        name = html.escape(item["name"], quote=False)
        version = badge(labels["release"], item["release_tag"], url=item["release_url"], height=26)
        minimum = badge("Home Assistant", "≥ " + item["homeassistant"], height=26) if item["homeassistant"] else ""
        checks = (badge_image(labels["checks"],
                              f"https://img.shields.io/github/check-runs/{repo}/{item['commit']}?label={quote(labels['checks'])}",
                              22, f"{url}/commit/{item['commit']}/checks") if item["ci"] else "")
        test_value = item["tests"].replace(" passed", " bestanden") if language == "de" else item["tests"]
        tests = badge(labels["tests"], test_value, "2F855A", height=22) if test_value else ""
        downloads = badge_image(labels["downloads"],
                                f"https://img.shields.io/github/downloads/{repo}/{quote(item['release_tag'], safe='')}/total?label={quote(labels['downloads'])}",
                                20, item["package_url"])
        issues = badge_image(labels["issues"],
                             f"https://img.shields.io/github/issues/{repo}?label={quote(labels['issues'])}",
                             20, f"{url}/issues")
        changelog = (" · " + html_link(html.escape(labels["changelog"]),
                     f"{url}/blob/{item['commit']}/{item['changelog']}")) if item["changelog"] else ""
        doc = item.get("readmes", {}).get(language, {})
        description = doc.get("description") or html.escape(item["description"], quote=False)
        overview.append(overview_row(item, teasers[item["domain"]], membership, count_text, labels))
        anchor = project_anchor(item)
        doc_path = doc.get("path", "")
        doc_url = f"{url}/blob/{item['commit']}/{doc_path}" if doc_path else f"{url}/tree/{item['commit']}"
        doc_label = labels["fallback"] if language == "de" and doc_path == "README.md" else labels["docs"]
        rows = [
            "📲 " + html_link(f"<strong>{html.escape(labels['install'])}</strong>", hacs)
            + " · 📖 " + html_link(html.escape(doc_label), doc_url),
            " ".join(filter(None, (version, minimum))),
            " ".join(filter(None, (checks, tests))),
            f"{downloads} {issues}",
            f"<strong>{html.escape(marketplace)}</strong> · ⬇ "
            + html_link(f"{html.escape(labels['total'])}: {count_text}", f"{url}/releases"),
            "📦 " + html_link(html.escape(labels["package"]), item["package_url"]) + changelog
            + " · " + html_link(html.escape(labels["repository"]), url),
        ]
        # GitHub Mobile adds margins between Markdown paragraphs. One HTML paragraph
        # with line breaks keeps the badge tiers and their links visually connected.
        facts = "<p>\n  " + "<br>\n  ".join(row for row in rows if row) + "\n</p>"
        cards.append(
            f'<a name="{anchor}"></a>\n\n'
            f"### <img src=\"{item['logo']}\" height=\"48\" alt=\"\"><br>{name}\n\n"
            f"{description}\n\n"
            f"{facts}\n\n"
            f"<details>\n<summary>{labels['details']}</summary>\n\n"
            f"- Domain: " + chr(96) + item["domain"] + chr(96) + "\n"
            f"- {labels['published']}: [{item['release_tag']}]({item['release_url']})\n"
            f"- {labels['source']}: [" + chr(96) + f"integrations/{item['domain']}" + chr(96) + f"](integrations/{item['domain']}) ({labels['submodule']})\n"
            f"- {labels['pinned']}: [" + chr(96) + item["commit"][:7] + chr(96) + f"]({url}/commit/{item['commit']})\n\n"
            f"</details>\n\n[⬆ {labels['back']}](#catalog-overview)\n"
        )
    source = statistics.get("catalog_commit", "master")
    membership_total = f"{listed} / {len(items)}" if memberships_known == len(items) else "—"
    download_total = format_count(sum(totals), language) if len(totals) == len(items) else "—"
    summary = (
        f"🧩 **{len(items)} {labels['integration']}** · "
        f"✅ **{membership_total} Marketplace** · ⬇ **{labels['total']}: {download_total}**\n\n"
        f"[{labels['official']}](https://github.com/hacs/default/blob/{source}/integration). "
        f"{labels['stats']}"
    )
    if statistics.get("date"):
        summary += " " + labels["updated"].format(date=statistics["date"])
    body = body.replace("{{STATISTICS}}", summary)
    body = body.replace("{{COUNT}}", str(len(items)))
    body = body.replace("{{OVERVIEW}}", "\n".join(overview) + "\n\n" + labels["legend"])
    return body.replace("{{INTEGRATIONS}}", "\n---\n\n".join(cards))


def format_count(count, language):
    """Format download counts without depending on the runner's installed locales."""
    formatted = f"{count:,}"
    return formatted.replace(",", ".") if language == "de" else formatted


def sync_submodules(items):
    lines = []
    existing = subprocess.check_output(["git", "ls-files", "--stage", "integrations/"], cwd=ROOT, text=True)
    desired = {f"integrations/{item['domain']}" for item in items}
    for line in existing.splitlines():
        mode_sha, path = line.split("\t", 1)
        if mode_sha.startswith("160000 ") and path not in desired:
            subprocess.run(["git", "update-index", "--force-remove", "--", path], cwd=ROOT, check=True)
    for item in items:
        path = f"integrations/{item['domain']}"
        (ROOT / path).mkdir(parents=True, exist_ok=True)
        lines.extend([f'[submodule "{item["domain"]}"]', f"\tpath = {path}",
                      f"\turl = https://github.com/{item['repository']}.git"])
        subprocess.run(["git", "update-index", "--add", "--cacheinfo",
                        f"160000,{item['commit']},{path}"], cwd=ROOT, check=True)
    (ROOT / ".gitmodules").write_text("\n".join(lines) + "\n", "utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from-lock", action="store_true", help="Render README from the existing lock, without network or index changes")
    args = parser.parse_args()
    if args.from_lock:
        items = json.loads((COMPONENT / "catalog.json").read_text("utf-8"))
    else:
        repositories = []
        for page in range(1, 100):
            batch = api(f"users/{OWNER}/repos?per_page=100&page={page}")
            repositories.extend(batch)
            if len(batch) < 100:
                break
        items = []
        for repo in sorted(repositories, key=lambda r: r["name"].lower()):
            if repo.get("private") or repo.get("archived") or repo.get("disabled") or not REPO_PATTERN.fullmatch(repo["name"]):
                continue
            print(f"Inspecting {repo['full_name']}", flush=True)
            item = inspect_repository(repo)
            if item:
                items.append(item)
        if not items or len({item["domain"] for item in items}) != len(items):
            raise ValueError("Discovery returned no integrations or duplicate domains; refusing to replace catalog")
        items.sort(key=lambda item: item["name"].casefold())
        statistics = collect_statistics(items)
        sync_submodules(items)
        write_json(ROOT / ".github/catalog-statistics.json", statistics)
        write_json(COMPONENT / "catalog.json", items)
        write_json(ROOT / ".github/catalog.json", [
            {"repository": item["repository"], "commit": item["commit"]} for item in items
        ])
        # Catalog metadata travels through the live feed. Only deliberate hub
        # changes receive a new manifest version and a HACS release.
    write_public_feed(items)
    (ROOT / "README.md").write_text(render_readme(items), "utf-8")
    (ROOT / "README.de.md").write_text(render_readme(items, language="de"), "utf-8")
    sources = "# Brand assets\n\nSource graphics retain their original rights and licenses.\n\n" + "\n".join(
        f"- **{item['name']}** (`{item['logo']}`): {item['logo_source']}" for item in items
    )
    (ROOT / "assets/brands/README.md").write_text(sources + "\n", "utf-8")
    print(f"Catalog: {len(items)} integrations")


if __name__ == "__main__":
    main()
