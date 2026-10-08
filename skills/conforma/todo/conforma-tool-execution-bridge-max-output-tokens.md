# Conforma tool-execution bridge rejects `max_output_tokens`

## Problem

The Codex elevated command execution bridge can reject a valid Conforma
command before the shell starts with:

```text
SyntaxError: Unexpected identifier 'max_output_tokens'
```

This has been observed while waiting for
`~/.conforma/bin/conforma_run.sh scripts/run_long_task.py wait ...`. The
Conforma command, the long-task runner, and the repository scripts do not
reference `max_output_tokens`; the failure is produced by the global tool
execution layer while parsing its own request metadata.

## Required work

- Reproduce the failure with a minimal elevated command and with a Conforma
  long-task wait command.
- Identify the parser or adapter that mishandles the tool-call options.
- Fix the global execution bridge or its request serialization so valid
  `max_output_tokens` options are accepted.
- Add a regression test at the execution-bridge layer, if that layer has a
  test suite.
- Confirm that Conforma long-task `wait` commands reach
  `run_long_task.py` and return their normal JSON status.

## Evidence

- The affected coverage task was successfully launched and continued running.
- The failed wait invocation returned no shell output, Python traceback, or
  `CONFORMA_RUNTIME_FAILURE` marker.
- The repository contains no `max_output_tokens` implementation or command
  argument.

## Scope

This is a platform/tool-execution issue. Do not change Conforma workflow logic
to hide or reinterpret the error. Keep this item open until the execution
bridge is fixed and a Conforma long-task wait is verified end to end.
