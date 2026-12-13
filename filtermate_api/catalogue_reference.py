"""The earlier dataset named when acquiring a catalogue replacement."""
from typing import Annotated, Optional

from pydantic import BaseModel, ConfigDict, Field


class CatalogueReference(BaseModel):
    model_config = ConfigDict(extra="forbid")

    platform: str = Field(min_length=1, max_length=200)
    id: str = Field(min_length=1, max_length=300)
    bbox: Optional[Annotated[list[float], Field(min_length=4, max_length=4)]] = None
