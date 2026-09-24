# C16 — Model provenance in the resolution guide

Status: **DONE**
Jira: [RHAIENG-6190 — improve conforma-analyze skill](https://redhat.atlassian.net/browse/RHAIENG-6190)

## Delivered

- `guide_renderers.render_metadata_header()` now renders a separate model provenance line for both the resolution guide and the generated `conforma-analysis.md` artifact.
- Raw model identifiers from the command line or `context.yaml` are preserved and HTML-escaped for safe Markdown rendering.
- Missing model metadata is rendered deterministically as `Unknown (not recorded)`.
- The ambiguous `(LLM: ...)` suffix was removed from the workflow generator identity.

## Validation

- `python -m pytest tests/unit/test_conforma_analyze_generate_resolution_guide.py -q`
- Result: **255 passed**
- Coverage includes standalone rendering, confirmation-display rendering, command-line override, `context.yaml` loading, missing metadata, and unsafe identifier escaping.
