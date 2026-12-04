"""Harbor Credit Union loan-desk demo: a tool-using agent supervised by Polisys through its hook interface.

Polisys (the library) never contains the agent. This package holds everything around it: a fake loan system (``backend``),
agents (``agents``), a minimal agent host that calls Polisys's nine hooks (``host``), an independent compliance oracle
(``oracle``), the wiring of a Polisys profile (``wiring``) and the reporting (``report``).
"""
