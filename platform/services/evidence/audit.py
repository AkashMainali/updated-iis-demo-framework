"""audit-dashboard: the auditor's screen. Who asked what, what was decided, which guardrails fired."""
import _screen
import queries

app = _screen.make("audit-dashboard", "audit.html")
app.include_router(queries.audit_router)
_screen.mount_static(app)
