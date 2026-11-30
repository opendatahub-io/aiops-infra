## References (load these before executing)

No additional references needed.

---

# Regenerate Guide Workflow

Regenerate the resolution guide and TODO/DONE preview for the **active conforma run** from the data already present in its run directory. This is a rendering workflow; it does not fetch data or repeat analysis.

The execution mode is read from the active run's `context.yaml`. Do not infer unattended mode from the current request or another run. An active run explicitly marked `unattended_all_writes` may publish its validated guide without user authorization or confirmation; scripts still validate the active run and exact guide preview. An interactive run keeps its publication question.

## Preconditions

The active run must have completed inputs and a `steps.resolution_guide` entry. If the active run or required inputs are missing, stop and direct the user to the full analysis workflow. Do not start another run, choose a different run, or reconstruct inputs manually.

## Steps

1. Regenerate the guide:

   ```bash
   ~/.conforma/bin/conforma_run.sh skills/conforma-analyze/scripts/generate_resolution_guide.py
   ```

   The script reads the active context and its recorded mode. It rejects missing or failed required stages. On failure, report the exact script error and stop.

2. Present the complete report preview:

   ```bash
   ~/.conforma/bin/conforma_run.sh skills/conforma-analyze/scripts/present_conforma_output.py todo-done
   ```

   Relay the complete content between `BEGIN_VERBATIM_TODO_AND_DONE` and `END_VERBATIM_TODO_AND_DONE` verbatim. The presenter also emits either an interactive submission question or an unattended action. Do not reconstruct or summarize the generated report.

3. Preview and, if authorized, publish the guide:

   ```bash
   ~/.conforma/bin/conforma_run.sh skills/conforma-analyze/scripts/submit_resolution_guide.py
   ```

   This command is read-only by default. In interactive mode, relay its exact question and wait for a positive response. In unattended mode, publish when the active run and presenter both emit continuation; no user authorization is required. If authorized, run:

   ```bash
   ~/.conforma/bin/conforma_run.sh skills/conforma-analyze/scripts/submit_resolution_guide.py --submit
   ```

   The script verifies the current run's guide, release, environment, metadata, preview fingerprint, and write authorization before publishing. Its existing cleanup and follow-up Jira comments run only after successful publication. If publication fails, report the deterministic result and do not use an alternate write path.

4. Persist and present the final run result:

   ```bash
   ~/.conforma/bin/conforma_run.sh skills/conforma-analyze/scripts/present_conforma_output.py workflow-result
   ```

   Relay the JSON verbatim. It records the execution mode, stage status, write outcomes, warnings, and artifact paths. A failed or incomplete write cannot be reported as completed.
