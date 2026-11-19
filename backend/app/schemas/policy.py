"""政策查询接口的响应结构。

政策域的答案不应该是"分数最高的 20 篇"，而是"**哪些城市、什么时候、出台了什么
文件**"。所以这里单独一套结构：每条都是一份政策文件，带机构、地区、文号、
文种、生效日期，可以按这些维度筛。
"""
from datetime import date, datetime

from pydantic import BaseModel, Field, field_serializer

from app.utils.timeutils import isoformat_utc


class PolicyDocumentItem(BaseModel):
    """一份政策文件。"""

    id: int = Field(..., description="Article ID")
    title: str = Field(..., description="政策标题")
    url: str = Field(..., description="原文链接")
    source_name: str | None = Field(None, description="来源信源名")
    domain_id: int | None = Field(None, description="所属领域")
    published_at: datetime | None = Field(None, description="发布日期")
    published_at_estimated: bool = Field(
        default=False,
        description="True 表示 published_at 是收录时间而非发布日期",
    )
    doc_issuing_authority: str | None = Field(None, description="发文机关")
    doc_region: str | None = Field(None, description="适用地区")
    doc_number: str | None = Field(None, description="文号")
    doc_type: str | None = Field(None, description="文种：通知/办法/意见/条例…")
    doc_effective_date: date | None = Field(None, description="生效日期")
    final_score: float | None = Field(None, description="综合得分")
    excerpt: str | None = Field(None, description="摘要")

    @field_serializer("published_at", when_used="json")
    def serialize_published_at(self, value: datetime | None) -> str | None:
        return isoformat_utc(value)


class PolicyDocumentListResponse(BaseModel):
    """政策文件列表。"""

    items: list[PolicyDocumentItem] = Field(default_factory=list)
    total: int = Field(0, description="符合条件的总数")
    page: int = Field(1, description="页码")
    page_size: int = Field(50, description="每页条数")
    pages: int = Field(0, description="总页数")
    generated_at: datetime = Field(..., description="生成时间")

    @field_serializer("generated_at", when_used="json")
    def serialize_generated_at(self, value: datetime) -> str:
        return isoformat_utc(value) or ""


class PolicyDomainFacet(BaseModel):
    """可按领域筛选。"""

    id: int
    name: str
    count: int = Field(0, description="该领域下的政策文件数")


class PolicyFacetsResponse(BaseModel):
    """筛选器的可选值。"""

    regions: list[str] = Field(default_factory=list, description="适用地区")
    doc_types: list[str] = Field(default_factory=list, description="文种")
    authorities: list[str] = Field(default_factory=list, description="发文机关")
    domains: list[PolicyDomainFacet] = Field(default_factory=list, description="领域")
