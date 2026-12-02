"""Open the ROI editor for the active RF document."""

from .window import ROIAnnotationWindow


def open_tool(application):
    return application.open_roi_annotation(ROIAnnotationWindow)
