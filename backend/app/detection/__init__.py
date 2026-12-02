from backend.app.detection.copilot import answer_soc_question
from backend.app.detection.correlator import correlate_organization_incidents
from backend.app.detection.investigator import investigate_soc_target

__all__ = [
    "answer_soc_question",
    "correlate_organization_incidents",
    "investigate_soc_target",
]
