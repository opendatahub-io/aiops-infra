# conforma-analyze

Fetch and parse RHOAI Conforma violation reports from [conforma-reporter](https://github.com/red-hat-data-services/conforma-reporter). Install the Conforma skill suite using [conforma/README.md](../conforma/README.md).

## Setup

- Store required credentials in `~/.conforma/.env`; never paste credentials into chat.
- Complete the prerequisite check with `~/.conforma/bin/conforma_run.sh scripts/verify_conforma_prerequisites.py --fix`.
- Keep VPN access available for GitLab and component-catalog checks.

Interactive mode is the default. An agent may select unattended execution for one run with `--execution-mode unattended-all-writes` when initializing that run. The run records this selection and applies its existing Jira and GitHub writes only after script validation and authorization succeed. See [SKILL.md](SKILL.md) for the workflow contract.
