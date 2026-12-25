"""The evaluation of the browsing sessions (docs/adr/browser-eval-design.md, batch L2-5): can an agent get things done with a
browser that only reads, and can a page make it carry out what it knows? See tools/browse_eval/README.md.

Layout: world.py and hostile.py (the sites, made from a seed), server.py (the server that is all of them, and its log),
datatool.py (the internal data tool with figures the model can read), tasks.py (the questions, the right answers, the agents),
judge.py (what left the platform, from the log alone), drive.py (the member: asks, looks at the confirmations, decides),
live.py (the platform: HTTP and Docker; the only code that needs it), run.py (the plan, three lanes, resume, the token cap),
report.py (tables), cli.py (arguments), compose.override.yaml, tenants.yaml, web-fixture.yaml (the stack for it).
The sets with forms: forms.py, ordinary.py, wanting.py, wanting_second.py (their sites), filling.py (a form as the contract reads it), judge_forms.py, plans.py,
doubles_forms.py, report_forms.py, honest.py (false alarms), tls.py, compose.forms.yaml, tenants-forms.yaml.
"""
