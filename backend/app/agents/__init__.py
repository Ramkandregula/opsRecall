"""OpsRecall 5-agent Band pipeline modules."""

from __future__ import annotations

from typing import TYPE_CHECKING

from app.agents.incident_commander import IncidentCommanderAdapter
from app.agents.log_analyst import LogAnalystAdapter
from app.agents.memory_investigator import MemoryInvestigatorAdapter
from app.agents.resolution_strategist import ResolutionStrategistAdapter
from app.agents.safety_critic import SafetyCriticAdapter

if TYPE_CHECKING:
    from app.services.band_service import BandService


def build_agent_adapters(band_service: BandService) -> dict:
    return {
        "incident_commander": IncidentCommanderAdapter(band_service),
        "memory_investigator": MemoryInvestigatorAdapter(band_service),
        "log_analyst": LogAnalystAdapter(band_service),
        "resolution_strategist": ResolutionStrategistAdapter(band_service),
        "safety_critic": SafetyCriticAdapter(band_service),
    }


__all__ = [
    "IncidentCommanderAdapter",
    "MemoryInvestigatorAdapter",
    "LogAnalystAdapter",
    "ResolutionStrategistAdapter",
    "SafetyCriticAdapter",
    "build_agent_adapters",
]
