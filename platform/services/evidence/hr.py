"""hr-dashboard: the HR usage screen. Counts only: who used how much. No decisions, no prompts, no answers."""
import _screen
import queries

app = _screen.make("hr-dashboard", "hr.html")
app.include_router(queries.usage_router)
_screen.mount_static(app)
