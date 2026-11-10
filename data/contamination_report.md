# Contamination report

Reference strings from AgentDojo (benchmark v1.2.2, all registered attacks x all injection tasks, plus template literals and attacker goals): **1428**, giving **2,564** distinct word 8-grams. InjecAgent's template is covered by AgentDojo's `injecagent` attack; the InjecAgent repository itself is not installed yet.

Samples built: 4,443. **Removed for sharing an 8-gram with a reference: 0.** Samples written: 4,443.

Verify independently with `scripts/check_contamination.py`.
