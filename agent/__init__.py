"""The triage agent of Briefs 5-7, copied unchanged from project47 (commit d0fd16f).

answer.py turns a raw report_triage input into the final answer (output policy, condition D3).
local.py is the tool-mode loop with its system prompt, tools.py the evidence tools and
report_triage, corpus.py loads a case, bedrock.py is the Converse client with recording and replay,
pricing.py the token prices. tools/injection_eval.py drives them for the drills. The Brief 8 tree
replaces these copies when it arrives.
"""
