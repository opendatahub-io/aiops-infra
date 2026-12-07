# Jira identity candidates for future onboarding policy labels

This is an **inventory for review**, not an authorization allowlist. The
server-side validation preflight does not read this file or trust any label.
Only an authoritative DevOps owner can approve people for a future policy.

On 2026-12-07, a read-only Jira search found 197 issues with the
`component-onboarding` label. The following people were the most frequent
assignees. Assignment alone does not establish current DevOps membership.

- Alex Fan — `712020:f72e4fe5-be88-42d7-85d8-a2add673caff` (36 issues)
- Mhamad Chamseddin — `712020:6726562e-7f17-4cec-b5d6-670970ae324d` (32)
- Oleksandr Korniienko — `712020:f1e62f1a-b669-454c-afc5-39c156bd8375` (25)
- Mohammed Rafeeq — `712020:dad95d84-f69d-45bc-a2a3-20ccf4c5d0fd` (16)
- Sai Pavan Kumar Yellumahanthy — `712020:a0d8dcb3-5fd0-498d-a350-c6489dcdab75` (16)
- Jakub Stetina — `712020:393c254f-3c3c-4a2e-b904-02737931b1fb` (11)
- Ujjwal Bhattarai — `712020:53ca8b95-c4a0-4cbe-afb3-9ced4a3002ab` (11)
- Peter Keappock — `712020:94de6c59-c02b-49b1-b502-fdabceceab87` (9)
- Pablo Felix Estevez Pico — `602e4d1c4b2b9e00693e1ccf` (7)
- Chris Kodama — `712020:193d6524-3b56-4722-bc00-771dd83928cf` (6)
- Moulali Shikalwadi — `712020:66860092-f119-4fbc-a273-622a640f829d` (4)
- Deepak Chourasia — `712020:395040de-1e7a-4630-a23b-c43f216d8baa` (3)
- Mohammadi Iram — `712020:09a642cd-870b-4266-a2e8-568686a3dadd` (3)
- Waldemar Znoinski — `70121:ba6b62e4-a590-4c70-9b9e-77004d4d20fc` (2)
- Ishita Sequeira — `621e489415521d007269ffc1` (1)
- Tareq Alayan — `5b4df3264649a35be6efab12` (1)
- Jay Koehler — `606b693110a0a9006fd7ca32` (1)

Two bot accounts authored onboarding-related comments:

- DevTestOps Jira bot — `712020:233445fd-72e2-4191-82a9-eb41b5e5eae7`
- AIPCC Agentic Jira Bot — `712020:0be9dbbf-a070-4928-9a78-6bc7c45c3e49`

A read-only CI probe confirmed the current onboarding CI credential identifies
as the DevTestOps bot and can paginate issue changelogs. This does not establish
whether either bot is authorized to approve a future policy exception. Review
the desired human and bot permissions separately before configuring enforcement.
