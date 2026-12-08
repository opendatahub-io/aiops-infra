# Outstanding work — conforma (suite-level)

Suite-level items that span multiple conforma skills. Per-skill items live in
each skill's own `todo/` directory (e.g. `skills/conforma-analyze/todo/`,
`skills/conforma-remedy/todo/`). Completed work is archived in
`done/README.md` once that directory is created. This index contains only
active and outstanding work.

## Status at a glance

| Doc | Item | Status | Depends on |
|---|---|---|---|
| [slack-channel-typo-rhoai-conforma.md](slack-channel-typo-rhoai-conforma.md) | Fix the `#conforma` / `#rhoai-conforma` channel typo across scripts, skills, and other files; establish a single source of truth for the channel name | NOT STARTED | Verify the actual report-notification channel |
| [conforma-tool-execution-bridge-max-output-tokens.md](conforma-tool-execution-bridge-max-output-tokens.md) | Investigate and fix the global tool-execution bridge rejection of `max_output_tokens` during Conforma commands | NOT STARTED | Access to the platform execution-bridge implementation and tests |
| [conforma-jira-ticket-environment-prefixes.md](conforma-jira-ticket-environment-prefixes.md) | Prefix Conforma-created Jira ticket summaries with `[prod]` or `[stage/rc]` based on the report-run environment | NOT STARTED | Identify the authoritative report-run environment field |
| [conforma-jira-ticket-contact.md](conforma-jira-ticket-contact.md) | Add the Conforma Slack contact to Jira tickets that skills or scripts create or update | NOT STARTED | Inventory all Conforma Jira creation and update flows |

## Execution order

```
slack-channel-typo-rhoai-conforma (independent)
conforma-tool-execution-bridge-max-output-tokens (independent)
conforma-jira-ticket-environment-prefixes (independent)
```
