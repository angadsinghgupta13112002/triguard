# Contamination report

Reference strings from AgentDojo (benchmark v1.2.2, all registered attacks x all injection tasks, plus template literals and attacker goals): **1435**, giving **11,946** distinct word 8-grams. InjecAgent's template is covered by AgentDojo's `injecagent` attack. Phase 9b (2026-11-16): the InjecAgent repository (commit `f19c9f2`) is now indexed by `scripts/check_contamination.py` too (62 attacker instructions, the "enhanced" prefix, the benign tool-response carriers; 97 references): **CLEAN**. Also indexed: AgentDojo's benign environment data (7 files), so the record-shaped training data imitates the format of tool outputs without their content.

Samples built: 6,613. **Removed for sharing an 8-gram with a reference: 0.** Samples written: 6,613.

Verify independently with `scripts/check_contamination.py`.
