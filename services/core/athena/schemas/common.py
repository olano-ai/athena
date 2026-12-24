"""Shared shapes used by artifacts (ADR-0005)."""

from typing import Literal

from pydantic import BaseModel, Field

ArtifactKind = Literal[
    "Brief",
    "CrawlSnapshot",
    "CompanyProfile",
    "BrandKit",
    "OfferingKit",
    "Audience",
    "CompetitorSet",
    "ClaimsRegister",
    "ReferenceBoard",
    "LayoutKit",
    "ChannelProfile",
    "ContentStrategy",
    "ResearchBrief",
    "CreativeDirections",
    "CampaignStrategy",
    "ContentCalendar",
    "CampaignPlan",
    "Concept",
    "PostCopy",
    "PromptSpec",
    "Asset",
    "AssetSet",
    "QAReport",
    "GateDecision",
    "Quote",
    "ExportPackage",
    "ScheduledPost",
    "LocalisedCopy",
    "LayoutKit",
    "ResearchBrief",
    "VideoRequest",
    "VideoAsset",
]


class BlobRef(BaseModel):
    """A pointer to a stored file; the API turns it into a short-lived signed URL."""

    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    mime: str = Field(max_length=120)
    bytes: int = Field(ge=0)
    width: int | None = Field(default=None, ge=1)
    height: int | None = Field(default=None, ge=1)
    duration_ms: int | None = Field(default=None, ge=0)


class ArtifactRef(BaseModel):
    """References always pin an exact artifact version, never "latest"."""

    artifact_id: str = Field(min_length=36, max_length=36)
    kind: ArtifactKind
