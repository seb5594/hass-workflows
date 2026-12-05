"""Find the earliest tested stable Core patch between a known failure and a known pass."""
import os
import json
import re
import sys
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache

from packaging.requirements import Requirement
from packaging.version import Version

import ha_discovery
from ha_matrix import RELEASES, SUPPORT_YEARS, support_line, version_key

PLUGIN = "pytest-homeassistant-custom-component"
# The matching plugin release follows its Core release within weeks.
PLUGIN_WINDOW = timedelta(days=75)
PLUGIN_FALLBACK_WINDOW = timedelta(days=180)


def gap_candidates(failed, passed, published):
    """Every installable stable patch strictly between the two observed endpoints."""
    low, high = version_key(failed), version_key(passed)
    return sorted((v for v in published if low < version_key(v) < high), key=version_key)


def stable_versions(core):
    return [text for text, files in core["releases"].items()
            if re.fullmatch(r"\d+\.\d+\.\d+", text) and files and any(not f.get("yanked") for f in files)]


def upload_time(files):
    return datetime.fromisoformat(min(item["upload_time"] for item in files))


def matching_plugin(version, core, plugin_releases, fetch=ha_discovery.fetch):
    """The nearest published test plugin that pins exactly this Core version."""
    released = upload_time(core["releases"][version])
    window = []
    for text, files in plugin_releases["releases"].items():
        available = [f for f in files if not f.get("yanked")]
        if available:
            uploaded = upload_time(available)
            if released - timedelta(days=2) <= uploaded <= released + PLUGIN_WINDOW:
                window.append((abs(uploaded - released), Version(text), text))
    for _, _, text in sorted(window):
        info = fetch(PLUGIN, text)["info"]
        pins = [Requirement(item) for item in info.get("requires_dist") or []
                if Requirement(item).name == "homeassistant"]
        if pins and str(pins[0].specifier) == f"=={version}":
            return info
    return None


def previous_plugin_fixture(version, core, plugin_releases, fetch=ha_discovery.fetch):
    """Use a recent earlier fixture when PyPI never published one for an exact Core patch."""
    released = upload_time(core["releases"][version])
    candidates = []
    for text, files in plugin_releases["releases"].items():
        available = [item for item in files if not item.get("yanked")]
        if available:
            uploaded = upload_time(available)
            age = released - uploaded
            if timedelta(0) <= age <= PLUGIN_FALLBACK_WINDOW:
                candidates.append((uploaded, Version(text), text))

    for _, _, text in sorted(candidates, reverse=True):
        info = fetch(PLUGIN, text)["info"]
        pins = [Requirement(item) for item in info.get("requires_dist") or []
                if Requirement(item).name == "homeassistant"]
        if pins:
            return info
    return None


# Pins every release before the given one needs: its aiodns breaks with the current pycares.
OLDER_THAN_PINS = (("2026.1.0", ["pycares<5"]),)


def table_pins(version):
    """Dependency pins of the curated release at or below `version`; later ones broke older Cores."""
    table = sorted(json.loads(RELEASES.read_text()), key=lambda item: version_key(item["homeassistant"]))
    below = [item for item in table if version_key(item["homeassistant"]) <= version_key(version)]
    checkpoint = below[-1] if below else table[0]
    pins = list(checkpoint.get("pins", []))
    for pin, expires in checkpoint.get("pin_expires", {}).items():
        if version_key(version) >= version_key(expires):
            pins = [existing for existing in pins if existing != pin]
    if version_key(checkpoint["homeassistant"]) == version_key(version):
        pins.extend(checkpoint.get("exact_pins", []))
    return pins


def build_target(version, core, plugin_releases=None, fetch=ha_discovery.fetch):
    """A matrix target for one exact release, or None when no test plugin matches it."""
    parsed = Version(version)
    if parsed >= ha_discovery.FIRST_OFFICIAL_STABLE:
        official = fetch("pytest-homeassistant")["releases"].get(version, [])
        return ha_discovery.official_target(parsed, any(not f.get("yanked") for f in official), fetch)
    plugin_releases = plugin_releases if plugin_releases is not None else fetch(PLUGIN)
    plugin = matching_plugin(version, core, plugin_releases, fetch)
    override_core = False
    if plugin is None:
        plugin = previous_plugin_fixture(version, core, plugin_releases, fetch)
        override_core = plugin is not None
    if plugin is None:
        return None
    info = fetch("homeassistant", version)["info"]
    target = {"homeassistant": version, "plugin": plugin["version"], "preview": False,
              "python": ha_discovery.python_minor(info["requires_python"], plugin["requires_python"]),
              "note": "boundary search"}
    if override_core:
        target["override_core"] = True
        target["note"] = "historical Core; latest earlier published test fixture"
    pins = table_pins(version) + [pin for before, extra in OLDER_THAN_PINS
                                  if version_key(version) < version_key(before) for pin in extra]
    if pins:
        target["pins"] = pins
    return target


def exact_target(version, fetch=ha_discovery.fetch):
    """A target for exactly `version` (for example a project's declared minimum), or None."""
    core = fetch("homeassistant")
    if version not in stable_versions(core):
        return None
    target = build_target(version, core, fetch=fetch)
    return target and {**target, "note": "declared minimum"}


def window_anchor(today=None, fetch=ha_discovery.fetch):
    """Select a testable release that was already public five calendar years ago."""
    today = today or datetime.now(timezone.utc).date()
    year = today.year - SUPPORT_YEARS
    cutoff = date(year, 2, 28) if (today.month, today.day) == (2, 29) else today.replace(year=year)
    core = fetch("homeassistant")
    curated = {item["homeassistant"]: item for item in json.loads(RELEASES.read_text())}
    for version in sorted(stable_versions(core), key=version_key, reverse=True):
        files = [f for f in core["releases"][version] if not f.get("yanked")]
        if upload_time(files).date() <= cutoff:
            target = curated.get(version) or build_target(version, core, fetch=fetch)
            if target:
                return target
    raise ValueError(f"No testable Home Assistant Core release at or before {cutoff}")


def history_anchors(targets, minimum, fetch=ha_discovery.fetch):
    """Cover half-years that have no curated or declared stable checkpoint."""
    def half(version):
        year, month = version_key(version)[:2]
        return year, (month - 1) // 6

    covered = {half(item["homeassistant"]) for item in targets if not item.get("preview")}
    core = fetch("homeassistant")
    extra = []
    for version in sorted(stable_versions(core), key=version_key, reverse=True):
        period = half(version)
        if period in covered or version_key(version) < version_key(minimum):
            continue
        target = build_target(version, core, fetch=fetch)
        if target:
            extra.append({**target, "note": "historical checkpoint"})
            covered.add(period)
    return extra


def stable_by_month(core):
    """Return the latest published stable Core release for each calendar month."""
    latest = {}
    for version in stable_versions(core):
        series = version_key(version)[:2]
        if series not in latest or version_key(version) > version_key(latest[series]):
            latest[series] = version
    return latest


def _previous_month(series):
    year, month = series
    return (year - 1, 12) if month == 1 else (year, month - 1)


def _next_month(series):
    year, month = series
    return (year + 1, 1) if month == 12 else (year, month + 1)


def _target_for_month(version, core, curated, fetch):
    """Resolve one month's exact HA test environment and historical dependency pins."""
    target = curated.get(version) or build_target(version, core, fetch=fetch)
    if target is None:
        raise ValueError(f"No matching Home Assistant test fixture is published for {version}")
    target = {**target, "required": True, "note": "five-year monthly compatibility"}
    if version_key(version) < version_key("2025.3.0"):
        pins = list(target.get("pins", []))
        if "pyOpenSSL<25" not in pins:
            pins.append("pyOpenSSL<25")
        target["pins"] = pins
    return target


def _report_missing_month(month, context):
    """Explain a month with no published stable Core build in the workflow log and summary."""
    label = f"{month[0]}.{month[1]:02d}"
    message = f"No stable Home Assistant release was published for {label}; skipping that month."
    print(f"::notice::{message}", file=sys.stderr)
    if summary_file := os.environ.get("GITHUB_STEP_SUMMARY"):
        heading = "### Home Assistant release gaps"
        with open(summary_file, "a", encoding="utf-8") as stream:
            if not os.path.exists(summary_file) or os.path.getsize(summary_file) == 0:
                print(heading, file=stream)
            print(f"- {label}: no stable release ({context})", file=stream)


def rolling_monthly_targets(today=None, fetch=ha_discovery.fetch):
    """Build required targets for every released month in the rolling five-year window."""
    today = today or datetime.now(timezone.utc).date()
    core = fetch("homeassistant")
    latest = stable_by_month(core)
    if not latest:
        raise ValueError("PyPI has no published stable Home Assistant releases")

    first_month = support_line(today)
    last_month = max(latest)
    curated = {item["homeassistant"]: item for item in json.loads(RELEASES.read_text())}
    result = []
    month = first_month
    while month <= last_month:
        if month not in latest:
            _report_missing_month(month, "five-year matrix")
        else:
            result.append(_target_for_month(latest[month], core, curated, fetch))
        month = _next_month(month)
    return result


def targets_before_month(first_version, fetch=ha_discovery.fetch):
    """Yield monthly Core targets, newest first, before an already-tested floor month."""
    core = fetch("homeassistant")
    latest = stable_by_month(core)
    curated = {item["homeassistant"]: item for item in json.loads(RELEASES.read_text())}
    month = _previous_month(version_key(first_version)[:2])
    while month >= min(latest):
        if month not in latest:
            _report_missing_month(month, "backward compatibility probe")
            month = _previous_month(month)
            continue
        version = latest[month]
        target = _target_for_month(version, core, curated, fetch)
        target["note"] = "backward monthly compatibility probe"
        target["required"] = False
        yield target
        month = _previous_month(month)


def bisect(candidates, passes):
    """First candidate that passes, assuming everything above it passes too; None if none does.

    `passes` may return None for a candidate that cannot be tested at all (its environment does not
    install); that candidate is dropped instead of counting as a failure.
    """
    candidates = list(candidates)
    low, high = 0, len(candidates)
    while low < high:
        middle = (low + high) // 2
        outcome = passes(candidates[middle])
        if outcome is None:
            del candidates[middle]
            high -= 1
        elif outcome:
            high = middle
        else:
            low = middle + 1
    return candidates[low] if low < len(candidates) else None


def refine(failed, passed, passes, fetch=ha_discovery.fetch):
    """Bisect published patches lazily. Return only an observed passing patch."""
    read = lru_cache(maxsize=None)(fetch)
    core = read("homeassistant")
    candidates = gap_candidates(failed, passed, stable_versions(core))
    if not candidates:
        return passed

    def probe(version):
        target = build_target(version, core, fetch=read)
        return passes(target) if target else None

    return bisect(candidates, probe) or passed
