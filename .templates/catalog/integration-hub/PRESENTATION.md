# Integration catalog presentation

The Integration Hub collection is generated centrally. Never edit its generated README files directly.

## Short descriptions

The overview shows one concise, unique teaser per project and language (maximum 72 characters).

1. A project can optionally publish `.github/catalog-summary.json` in its release source, with `en` and/or `de` string values.
2. Existing integrations have centrally reviewed bilingual defaults in `sync_catalog.py`.
3. New integrations without explicit metadata use a short localized README excerpt or repository description, with English fallback if German is unavailable.
4. Duplicate summaries are normalized for punctuation, case and whitespace, then disambiguated by domain in stable order.

No AI, translation API, random values or network requests are used to render the README from its lock. Full descriptions and documentation links still follow the original release-pinned README selection.

Example optional project metadata:

```json
{"en": "Your next shift, straight from PERDIS.", "de": "Dein nächster Dienst direkt aus PERDIS."}
```

## Mobile layout

The project logo and name are separated with a line break. One HTML paragraph keeps action links, badge rows (26 / 22 / 20 pixels), store status and package links close together. The generated HTML uses GitHub-supported tags rather than CSS or JavaScript.

Run the existing catalog synchronization workflow to publish both languages; its offline tests check unique summaries, links, compact badge tiers and reproducibility.
