name: Compatibility

on:
  push:
    branches: [main, dev]
    paths: ['custom_components/**', '.github/ha_tests/**', 'tests_ha/**', '.github/tests/**', 'tests/**', '.github/workflows/compat.yml', '.github/ha-compatibility.json', 'hacs.json']
  pull_request:
    paths: ['custom_components/**', '.github/ha_tests/**', 'tests_ha/**', '.github/tests/**', 'tests/**', '.github/workflows/compat.yml', '.github/ha-compatibility.json', 'hacs.json']
  schedule:
    - cron: '41 5 * * *' # Daily: discover new stable and alpha/beta/RC packages from PyPI.
  workflow_dispatch:

permissions:
  contents: read

concurrency:
  group: compatibility-${{ github.ref }}
  cancel-in-progress: false

jobs:
  releases:
    # include: fork-guard
    runs-on: ubuntu-latest
    timeout-minutes: 10
    outputs:
      releases: ${{ steps.releases.outputs.releases }}
      engine: ${{ steps.releases.outputs.engine }}
      five_year: ${{ steps.settings.outputs.five_year }}
      probe_backwards: ${{ steps.settings.outputs.probe_backwards }}
    steps:
      # include: checkout-project
      # include: checkout-engine
      - name: Read optional compatibility settings
        id: settings
        shell: bash
        run: |
          python - <<'PY' >> "$GITHUB_OUTPUT"
          import json
          from pathlib import Path

          path = Path(".github/ha-compatibility.json")
          settings = json.loads(path.read_text()) if path.exists() else {}
          if not isinstance(settings, dict):
              raise SystemExit(".github/ha-compatibility.json must contain an object")
          unknown = set(settings) - {"five_year", "probe_backwards"}
          if unknown:
              raise SystemExit(f"Unknown Home Assistant compatibility setting(s): {sorted(unknown)}")
          for name in ("five_year", "probe_backwards"):
              value = settings.get(name, False)
              if not isinstance(value, bool):
                  raise SystemExit(f"{name} must be a boolean")
              print(f"{name}={str(value).lower()}")
          if settings.get("probe_backwards") and not settings.get("five_year"):
              raise SystemExit("probe_backwards requires five_year")
          PY
      - id: releases
        uses: ./.engine/.actions/ha-targets
        with:
          five-year: ${{ steps.settings.outputs.five_year }}

  test:
    needs: releases
    if: needs.releases.outputs.releases != '[]'
    name: Home Assistant ${{ matrix.homeassistant }}${{ matrix.preview && ' (preview)' || '' }}
    runs-on: ubuntu-latest
    timeout-minutes: 30
    env:
      # Core 2022 releases pin lru-dict 1.1.7, which predates the stricter GCC default.
      CFLAGS: ${{ startsWith(matrix.homeassistant, '2022.') && '-Wno-error=incompatible-pointer-types' || '' }}
    strategy:
      fail-fast: false
      matrix:
        include: ${{ fromJSON(needs.releases.outputs.releases) }}
    steps:
      # include: checkout-project
      # include: checkout-frozen-engine
      - uses: ./.engine/.actions/ha-test
        with:
          target: ${{ toJSON(matrix) }}

  minimum:
    # Keep the verified floor when a supported target fails or the matrix is incomplete.
    needs: [releases, test, probe-backwards]
    if: ${{ !cancelled() && needs.releases.result == 'success' && needs.test.result == 'success' && (needs.probe-backwards.result == 'success' || needs.probe-backwards.result == 'skipped') && github.event_name != 'pull_request' && github.ref == format('refs/heads/{0}', github.event.repository.default_branch) }}
    runs-on: ubuntu-latest
    timeout-minutes: 60 # The boundary search builds a few extra environments.
    permissions:
      contents: write
    steps:
      - uses: actions/checkout@v7
      # include: checkout-frozen-engine
      - uses: actions/download-artifact@v8
        with:
          pattern: ha-result-*
          path: ${{ runner.temp }}/ha-results
          merge-multiple: true
      - uses: ./.engine/.actions/ha-minimum
        with:
          results: ${{ runner.temp }}/ha-results
          expected: ${{ needs.probe-backwards.outputs.expected || needs.releases.outputs.releases }}
          refine: 'true'

  probe-backwards:
    needs: [releases, test]
    if: ${{ needs.releases.outputs.probe_backwards == 'true' && needs.releases.result == 'success' && needs.test.result == 'success' && github.event_name != 'pull_request' && github.ref == format('refs/heads/{0}', github.event.repository.default_branch) }}
    name: Probe older releases until the first failure
    runs-on: ubuntu-latest
    timeout-minutes: 360
    outputs:
      expected: ${{ steps.probe.outputs.expected }}
    steps:
      # include: checkout-project
      # include: checkout-frozen-engine
      - uses: ./.engine/.actions/setup-python
        with:
          packages: packaging==26.0 uv==0.13.9
      - name: Probe one month at a time
        id: probe
        env:
          HA_TARGETS: ${{ needs.releases.outputs.releases }}
          HASS_PROBE_RESULT_DIR: ${{ runner.temp }}/ha-result
        run: python .engine/.scripts/ha_matrix.py probe-backwards --matrix-json "$HA_TARGETS"
      - uses: actions/upload-artifact@v7
        if: ${{ !cancelled() }}
        with:
          name: ha-result-backward-probe
          path: ${{ runner.temp }}/ha-result
          if-no-files-found: warn
