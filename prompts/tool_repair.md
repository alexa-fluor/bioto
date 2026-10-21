Repair a quarantined tool. Its registry entry, adapter path and its recent failure history
(tools/history.jsonl rows) follow. Diagnose from the errors, fix the adapter or environment,
and re-run its fixture. Do not weaken the fixture or its tolerance to make it pass — if the
tool is genuinely wrong for the inputs it was given, say so. Final message: JSON
{status: repaired|unrepairable, cause, change, fixture_result}. The orchestrator then runs
`registry.py validate <id>`; two failed repairs → human gate.
