"""Opt-in metadata inspector, compatible with existing /debug commands."""
from journal_diagnostics import Diagnostics


class EventInspector(Diagnostics):
    def record(self, store, update, received_at):
        # The inherited inspector filters one authorized chat and emits only
        # allowlisted field names, event IDs and presence flags.
        super().record(store, update, received_at)
