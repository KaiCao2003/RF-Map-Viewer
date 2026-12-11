"""Advanced Output workspace for the desktop viewer. See contracts/output-workspaces.md."""


def open_output(request):
    from .studio import FigureExportWindow

    return FigureExportWindow(request)
