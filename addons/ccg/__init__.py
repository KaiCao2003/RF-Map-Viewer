"""Open the CCG utility using the active recording, if available."""

from .window import CrossCorrelogramWindow


def open_tool(application):
    return application.open_crosscorrelogram(CrossCorrelogramWindow)
