"""Bilingual, deterministic presentation of the app collection."""
import html
import json
import re
from urllib.parse import quote

import badgekit
import brand
import excerpt
import metrics

TEASERS = {
    "assist_ai_router": ("Connect Assist to multiple AI providers.", "Mehrere KI-Anbieter für Assist bündeln."),
    "caddy-forge": ("Build Caddy with the plugins you choose.", "Caddy mit deinen Wunsch-Plugins bauen."),
    "docker-socket-proxy": ("Read-only access to the Docker API.", "Lesezugriff auf die Docker-API."),
    "git-exporter": ("Export your HA configuration to Git.", "HA-Konfiguration in Git sichern."),
    "gitea_mcp_server": ("Connect MCP clients to your Gitea.", "MCP-Clients mit Gitea verbinden."),
    "gitea_mirror": ("Mirror Git repositories into your Gitea.", "Git-Repositorys automatisch nach Gitea spiegeln."),
    "gitea_runner": ("Run Gitea Actions in an isolated app.", "Gitea Actions in einer isolierten App ausführen."),
    "mail_forwarder": ("Forward mail from your own domains.", "E-Mails eigener Domains weiterleiten."),
    "npmplus": ("Reverse proxy with TLS and HTTP/3.", "Reverse Proxy mit TLS und HTTP/3."),
    "sony_playstation_vr_camera_loader": ("Reuse your PlayStation camera for Assist.", "Deine PlayStation-Kamera für Assist nutzen."),
    "renovate": ("Keep repository dependencies up to date.", "Repository-Abhängigkeiten aktuell halten."),
    "rsync-local": ("Back up HA files to a local USB drive.", "HA-Dateien lokal auf USB sichern."),
    "tuya_breaker": ("A workspace for compatible Tuya devices.", "Eine Toolbox für kompatible Tuya-Geräte."),
    "untuyaos3": ("Flash compatible Tuya devices with open firmware.", "Kompatible Tuya-Geräte mit offener Firmware flashen."),
    "wifi_drone": ("View local drone video and snapshots.", "Drohnen-Livebild und Schnappschüsse lokal abrufen."),
    "wifi_helper": ("Share an idle Wi-Fi adapter with isolated apps.", "Freien WLAN-Adapter isolierten Apps bereitstellen."),
}

LIMIT = 72
LABELS = {
    "en": {"app": "📦 App / Add-on", "version": "Version / HA", "arch": "Architecture", "pulls": "⬇ Pulls",
           "docs": "Source & documentation", "changelog": "Changelog", "pin": "Pinned commit",
           "details": "Build, image and repository details", "back": "Back to overview", "unknown": "Unknown",
           "english": "English documentation", "image": "Container image", "summary": "Apps · known image pulls",
           "empty": "No matching apps are currently available."},
    "de": {"app": "📦 App / Add-on", "version": "Version / HA", "arch": "Architektur", "pulls": "⬇ Pulls",
           "docs": "Quellcode & Dokumentation", "changelog": "Änderungen", "pin": "Fixierter Commit",
           "details": "Build-, Image- und Repository-Details", "back": "Zurück zur Übersicht", "unknown": "Unbekannt",
           "english": "Englische Dokumentation", "image": "Container-Image", "summary": "Apps · bekannte Image-Pulls",
           "empty": "Aktuell sind keine passenden Apps verfügbar."},
}
BADGE_LABELS = {"home assistant": "Home Assistant", "app version": "App-Version", "image pulls": "Image-Pulls",
                "stage": "Status", "arch": "Architektur", "arch & size": "Architektur & Größe",
                "mounts": "Mounts", "checks": "Prüfungen", "runtime tests": "Laufzeittests", "issues": "Issues"}


def link(label, url):
    return f'<a href="{html.escape(url, quote=True)}">{label}</a>'


def safe(value):
    return html.escape(str(value), quote=True).replace("|", "&#124;")


def clean(value):
    return " ".join(re.sub(r"<[^>]*>|[*\x60~]", "", html.unescape(value)).split())


def compact(value, limit=LIMIT):
    value = clean(value)
    if len(value) <= limit:
        return value
    first = re.split(r"(?<=[.!?])\s+", value, maxsplit=1)[0]
    if 12 <= len(first) <= limit:
        return first
    prefix = value[:limit - 1]
    return (prefix.rsplit(" ", 1)[0] if " " in prefix else prefix) + "…"


def key(value):
    return "".join(c for c in clean(value).casefold() if c.isalnum())


def select_teasers(entries, language):
    """Prefer project-authored summaries and reviewed defaults, never duplicate a visible teaser."""
    candidates = []
    for entry in entries:
        for item in entry["items"]:
            slug = item["slug"]
            supplied = item.get("teasers", {})
            doc = item.get("readmes", {}).get(language, {})
            if supplied.get(language):
                priority, value = 0, supplied[language]
            elif slug in TEASERS:
                priority, value = 1, TEASERS[slug][language == "de"]
            elif language == "de" and doc.get("language") == "de":
                priority, value = 2, doc["description"]
            else:
                priority, value = 3, item.get("description") or doc.get("description") or item["name"]
            candidates.append((priority, slug, compact(value) or compact(item["name"])))
    chosen, used = {}, set()
    for _, slug, value in sorted(candidates):
        if not key(value) or key(value) in used:
            suffix = " · " + slug.replace("_", " ")
            if len(suffix) > 35:
                suffix = " · " + slug[:20]
            stem = compact(value, LIMIT - len(suffix)).rstrip("… ")
            value = stem + suffix
            number = 1
            while not key(value) or key(value) in used:
                tail = f" · {slug[:20]} {number}"
                value = compact(stem, LIMIT - len(tail)).rstrip("… ") + tail
                number += 1
        chosen[slug] = value
        used.add(key(value))
    return chosen


def localized_readmes(root, folder, fallback, bundled):
    """Read only pinned project files, preferring app-level docs over shared bundle docs."""
    result = {}
    folders = (folder,) if bundled else tuple(dict.fromkeys((folder, root)))
    for language in ("en", "de"):
        names = ("README.de.md", "README.md") if language == "de" else ("README.md",)
        selected = None
        for name in names:
            for directory in folders:
                path = next((p for p in sorted(directory.iterdir())
                             if p.is_file() and not p.is_symlink() and p.name.casefold() == name.casefold()), None)
                if path is None:
                    continue
                markdown = path.read_text(encoding="utf-8", errors="replace")
                markdown = re.sub(r"<!--\s*header:begin\b.*?<!--\s*header:end\b.*?-->", "", markdown, flags=re.S)
                prose = excerpt.first_paragraph(markdown, 500, "")
                if prose != "See the source repository for details.":
                    selected = {"description": prose, "path": path.relative_to(root).as_posix(),
                                "language": "de" if name == "README.de.md" else "en"}
                    break
            if selected:
                break
        result[language] = selected or {"description": html.escape(fallback), "path": "", "language": "en"}
    return result


def source_teasers(root, folder, bundled):
    for directory in ((folder,) if bundled else tuple(dict.fromkeys((folder, root)))):
        path = directory / ".github/catalog-summary.json"
        if not path.is_file() or path.is_symlink():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict):
            return {k: clean(v) for k, v in data.items() if k in {"en", "de"} and isinstance(v, str)
                    and 4 <= len(clean(v)) <= LIMIT and key(v)}
    return {}


def package_name(item, owner):
    """Count only the collection owner's actual GHCR image, not an unrelated upstream package."""
    image = item.get("image") or item.get("built_image", "")
    prefix = f"ghcr.io/{owner.lower()}/"
    if isinstance(image, str) and image.startswith(prefix):
        name = image[len(prefix):]
        if re.fullmatch(r"[a-z0-9][a-z0-9._-]*", name):
            return name
    return None


def measurements(entry, item):
    """Prefer per-app measurements; a bundle must never inherit another app's pull count."""
    result = dict(entry.get("metrics", {})) if len(entry["items"]) == 1 else {}
    result.update(item.get("metrics", {}))
    return result


def refresh_pulls(entries, owner):
    """Refresh once per image, falling back to the pinned pipeline measurement on failure."""
    cache = {}
    for entry in entries:
        for item in entry["items"]:
            snapshot = measurements(entry, item)
            package = package_name(item, owner)
            if package:
                if package not in cache:
                    cache[package] = metrics.package_pulls(owner, package)
                if cache[package] is not None:
                    snapshot["image_pulls"] = cache[package]
            item["metrics"] = snapshot
            item["image_package"] = package


def count_text(value, language):
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        return "—"
    value = f"{value:,}"
    return value.replace(",", ".") if language == "de" else value


def icon(entry, item, height):
    path = item.get("icon")
    if not path:
        return ""
    src = brand.raw_url(entry["repository"], path, ref=entry["commit"])
    return f'<img src="{safe(src)}" height="{height}" alt="">'


def render_contents(entries, language, anchor):
    labels = LABELS[language]
    teasers = select_teasers(entries, language)
    rows = ["| " + " | ".join(labels[k] for k in ("app", "version", "arch", "pulls")) + " |",
            "| :--- | :---: | :---: | ---: |"]
    total, known, seen_packages = 0, 0, set()
    for entry in entries:
        for item in entry["items"]:
            target = "#" + anchor(entry, item)
            count = measurements(entry, item).get("image_pulls")
            package = item.get("image_package") or (entry["repository"], item["slug"])
            if count_text(count, language) != "—" and package not in seen_packages:
                total += count
                known += 1
                seen_packages.add(package)
            minimum = f'<br><sub>HA ≥ {safe(item["homeassistant"])}</sub>' if item.get("homeassistant") else ""
            cells = (f'{icon(entry, item, 24)} <strong>{safe(item["name"])}</strong><br><sub>{safe(teasers[item["slug"]])}</sub>',
                     safe(item["version"]) + minimum,
                     "<br>".join(safe(arch) for arch in sorted(item["arch"], key=badgekit.architecture_rank)),
                     count_text(count, language))
            rows.append("| " + " | ".join(link(cell, target) for cell in cells) + " |")
    count = sum(len(entry["items"]) for entry in entries)
    summary = f"📦 **{count} {labels['summary'].split(' · ')[0]}** · ⬇ **{count_text(total, language) if known else '—'} {labels['summary'].split(' · ')[1]}**"
    return summary + "\n\n" + "\n".join(rows)


def localize_badge(badge, language):
    if language == "en":
        return badge
    from dataclasses import replace
    params = dict(badge.params)
    label = params.get("label")
    if label in BADGE_LABELS:
        params["label"] = BADGE_LABELS[label]
    if isinstance(params.get("message"), str):
        params["message"] = params["message"].replace(" passed", " bestanden")
    return replace(badge, alt=BADGE_LABELS.get(badge.alt, badge.alt), params=params)


def render_entry(entry, item, language, anchor):
    labels = LABELS[language]
    name = safe(item["name"])
    base = entry["url"]
    commit = entry["commit"]
    folder = item["path"].strip("/")
    doc = item.get("readmes", {}).get(language, {})
    source = f"{base}/tree/{commit}" + (f"/{quote(folder)}" if folder and folder != "." else "")
    docs = f"{base}/blob/{commit}/{quote(doc['path'])}" if doc.get("path") else source
    doc_label = labels["english"] if language == "de" and doc.get("language") == "en" else labels["docs"]
    change = f"{base}/blob/{entry.get('branch', 'main')}/{folder}/CHANGELOG.md"
    snapshot = measurements(entry, item)
    rows = badgekit.app_rows(item, entry["repository"], standalone=False, live=entry.get("live"),
                             measured_values=snapshot, branch=entry.get("branch"))
    heights = (26, 26, 22, 20, 20, 20)
    facts = ["📖 " + link(safe(doc_label), docs) + " · " + link(safe(labels["changelog"]), change)]
    for index, row in enumerate(rows):
        if row.badges:
            tier = badgekit.Tier("flat", heights[index])
            facts.append(" ".join(localize_badge(b, language).html(tier) for b in row.badges))
    if item.get("image_package"):
        package = item["image_package"]
        owner = entry["repository"].split("/")[0]
        facts.append("📦 " + link(safe(labels["image"]), metrics.PACKAGE_PAGE.format(owner=owner, package=package)))
    description = doc.get("description") or item.get("excerpt") or safe(item["description"])
    heading = (icon(entry, item, 48) + "<br>" if item.get("icon") else "") + name
    pin = f"[{labels['pin']} {commit[:7]}]({base}/commit/{commit})"
    return "\n".join([
        f'<a name="{anchor(entry, item)}"></a>', "", f"### {heading}", "", description, "",
        "<p>\n  " + "<br>\n  ".join(facts) + "\n</p>", "",
        "<details>", f"<summary>{labels['details']}</summary>", "", pin, "", "</details>", "",
        f"[⬆ {labels['back']}](#catalog-overview)", "",
    ])


def render_catalog(entries, language, anchor):
    return "\n---\n\n".join(render_entry(entry, item, language, anchor)
                            for entry in entries for item in entry["items"]).strip() or LABELS[language]["empty"]
