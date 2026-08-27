# FINDINGS_LOG — omp18 / agy1.21 verification run (2026-08-26)

## Round 0 — in-house (ZCode/GLM, the implementer)

Live evidence gathered on the latest harnesses (OMP 18.0.6, agy 1.1.21, gemini-3.7-flash-high):
- agy 1.1.21 hooks END-TO-END PASS: HOOKTEST-K7QM42 quoted by the real model, 3 turns
  (injectSteps+force_continue fired), fetch-marks-read verified (9→5 unread, system msgs held).
- OMP 18.0.6: extension auto-discovery ALIVE (canary marker file); MCP registration WORKS
  (model listed 12 link_* tools); **every api.sendMessage variant silently dropped**
  (steer/plain/customType, ±triggerTurn, alone/batched — 5 probes, model never saw content);
  session_stop {continue, additionalContext} DELIVERS (model quoted STOPTOKEN-6HQ1).
- Original-verification contract was steer+triggerTurn (OMP 17.3.5). On 18.x that contract
  silently destroys messages (fetch-then-drop). ROOT FIX applied: template now delivers via
  session_stop ONLY; sendMessage paths, message renderer, and before_agent_start/tool_result
  fetchers removed; wake loop holds (logs, does not fetch). Contract test re-pinned.
- Full suite on fixed branch: 574 passed, 22 skipped (environmental), 0 failed.
- open-computer-use verified byte-identical across both installs and re-install.
- BLOCKED (infrastructure, not code): full OMP end-to-end token delivery through the live
  git channel — the OMP home daemon spent the window in a push-race storm against the live
  WSL2 peer (shared channel branch), wedging its restart; rejoin read-cursor/decryption of
  the rekeyed room also suspect. Channel-mechanism delivery proven by canary v3 (stop-continue
  delivers to the real model) and by the AG-side end-to-end.

## Round 1 — independent verifier: agy 1.1.21, gemini-3.7-flash-high, high thinking

Invocation lessons: `-p=` attachment required (bare `-p` misparses on 1.1.21); default
--print-timeout 5m too small for heavy review work (two runs died: 1 ERROR, 1 'timeout
waiting for response' at 298s); with `--print-timeout 12m` + explicit work budget: SUCCESS
in 98s, one turn. Verifier read the real files (METHOD cites file:// paths) and ran the
targeted suite itself (48 passed in 0.38s).

RESULT: **OVERALL: GO** — all four concerns GO, findings: none.
- C1 steer fix: GO (read template + hook_notify; SPAWN_TIMEOUT_MS 4s vs ~1.8s worst case OK)
- C2 regression test: GO (ran it; caveat: pins structure, not a live OMP spawn)
- C3 rebase resolution: GO (inspected fccbc7e; omp/agy ports baked elsewhere — correct)
- C4 merge safety: GO (edit_json/backup_once analysis + passing tests)

Tally by component: omp_extension_template.ts 0C/0H; test_install_hosts.py 0C/0H;
install.py 0C/0H. No recurrence. Loop closed at GO in round 1.
