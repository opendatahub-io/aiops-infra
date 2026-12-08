# Add the Conforma Slack contact to Jira tickets

## Goal

Ensure Jira tickets created or updated by Conforma skills and scripts identify `@openshift-ai-devops-conforma-guardian` on Slack as the contact for help addressing the reported issues.

## Scope

This work covers the Conforma skills and scripts that create or update Jira tickets. Inventory the creation and update paths before implementation so the change covers both new tickets and existing tickets that Conforma updates. Decide the consistent ticket-content location during implementation.

## Implementation outline

- [ ] Inventory Conforma skill and script Jira creation and update flows.
- [ ] Choose one consistent, user-visible location and wording for the Slack contact.
- [ ] Add the contact to tickets on every creation path and every update path. Existing-ticket updates must preserve other ticket content and avoid adding duplicate contact text on reruns.
- [ ] Add tests for each affected creation and update path, including repeated updates and preservation of existing content.

## Acceptance criteria

- Jira tickets created by Conforma skills or scripts identify `@openshift-ai-devops-conforma-guardian` on Slack as the contact for help addressing the issues.
- Jira tickets updated by Conforma skills or scripts identify the same Slack contact.
- Repeating an update does not duplicate the contact, and existing ticket content is preserved.
