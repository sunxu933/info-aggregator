"""
Source CRUD service.

Provides high-level service methods for source management operations.
"""

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.source import Source
from app.services.source_management.link_analyzer import LinkAnalyzer
from app.services.source_management.manager import SourceManager
from app.utils.logger import get_logger

logger = get_logger(__name__)


class SourceService:
    """
    High-level service for source management.

    Combines CRUD operations with quality evaluation and link analysis.
    """

    def __init__(self, db_session: AsyncSession) -> None:
        """
        Initialize the source service.

        Args:
            db_session: Async database session
        """
        self.session = db_session
        self._logger = logger
        self._manager = SourceManager(db_session)
        self._link_analyzer = LinkAnalyzer(db_session)

    async def create_source(self, source_data: dict[str, Any]) -> Source:
        """
        Create a new information source.

        Args:
            source_data: Source creation data

        Returns:
            Created Source instance
        """
        source = await self._manager.add_source(source_data)
        await self.session.commit()
        await self.session.refresh(source)

        self._logger.info(f"Created source: {source.name} (ID: {source.id})")
        return source

    async def get_source(self, source_id: int) -> Source | None:
        """
        Get a source by ID.

        Args:
            source_id: Source ID

        Returns:
            Source instance or None
        """
        return await self._manager.get_by_id(source_id)

    async def update_source(
        self, source_id: int, updates: dict[str, Any]
    ) -> Source | None:
        """
        Update a source.

        Args:
            source_id: Source ID
            updates: Fields to update

        Returns:
            Updated Source instance or None
        """
        try:
            source = await self._manager.update_source(source_id, updates)
            await self.session.commit()
            await self.session.refresh(source)

            self._logger.info(f"Updated source {source_id}")
            return source
        except ValueError as e:
            self._logger.error(f"Failed to update source {source_id}: {e}")
            return None

    async def delete_source(self, source_id: int) -> bool:
        """
        Delete a source (soft delete by setting status).

        Args:
            source_id: Source ID

        Returns:
            True if deleted successfully
        """
        try:
            result = await self.session.execute(
                select(Source).where(Source.id == source_id)
            )
            source = result.scalar_one_or_none()

            if not source:
                return False

            # Soft delete
            source.status = "deleted"
            source.is_active = False

            await self.session.commit()

            self._logger.info(f"Deleted source {source_id}")
            return True

        except Exception as e:
            self._logger.error(f"Failed to delete source {source_id}: {e}")
            await self.session.rollback()
            return False

    async def list_sources(
        self,
        domain_id: int | None = None,
        status: str | None = None,
        is_active: bool | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> tuple[list[Source], int]:
        """
        List sources with optional filters.

        Args:
            domain_id: Filter by domain
            status: Filter by status
            is_active: Filter by active status
            limit: Maximum results
            offset: Result offset for pagination

        Returns:
            Tuple of (sources list, total count)
        """
        from sqlalchemy import func

        query = select(Source)

        # Apply filters
        if domain_id:
            query = query.where(Source.domain_id == domain_id)

        if status:
            query = query.where(Source.status == status)

        if is_active is not None:
            query = query.where(Source.is_active == is_active)

        # Get total count
        count_query = select(func.count(Source.id))
        if domain_id:
            count_query = count_query.where(Source.domain_id == domain_id)
        if status:
            count_query = count_query.where(Source.status == status)
        if is_active is not None:
            count_query = count_query.where(Source.is_active == is_active)

        count_result = await self.session.execute(count_query)
        total = count_result.scalar() or 0

        # Get paginated results
        query = query.order_by(Source.quality_score.desc()).offset(offset).limit(limit)

        result = await self.session.execute(query)
        sources = list(result.scalars().all())

        return sources, total

    async def activate_source(self, source_id: int) -> bool:
        """
        Activate a source for crawling.

        Args:
            source_id: Source ID

        Returns:
            True if activated successfully
        """
        result = await self.session.execute(
            select(Source).where(Source.id == source_id)
        )
        source = result.scalar_one_or_none()

        if not source:
            return False

        source.is_active = True
        source.status = "active"
        source.consecutive_failures = 0

        await self.session.commit()

        self._logger.info(f"Activated source {source_id}")
        return True

    async def deactivate_source(self, source_id: int) -> bool:
        """
        Deactivate a source from crawling.

        Args:
            source_id: Source ID

        Returns:
            True if deactivated successfully
        """
        success = await self._manager.deactivate_source(source_id)

        if success:
            await self.session.commit()

        return success

    async def evaluate_source_quality(self, source_id: int) -> dict[str, Any]:
        """
        Evaluate and update quality metrics for a source.

        Args:
            source_id: Source ID

        Returns:
            Dictionary with evaluation results
        """
        from app.services.source_management.evaluators import (
            AuthorityEvaluator,
            FrequencyEvaluator,
            InfluenceEvaluator,
            OriginalityEvaluator,
        )

        source = await self.get_source(source_id)
        if not source:
            raise ValueError(f"Source {source_id} not found")

        # 结束读事务再去发网络请求。
        #
        # 下面的 evaluator 会发 HTTP（RDAP 查询、/author 与 /about 探测、
        # schema.org 抓取，每次 10 秒超时）。等待期间如果事务一直开着，
        # `sources` / `articles` 上的锁就一直不释放 —— ALTER TABLE 要
        # ACCESS EXCLUSIVE，会被整个挡住。这正是"alembic upgrade 一直
        # 卡住"的真实成因（实测一次评估任务把迁移堵了 16 分钟）。
        await self.session.commit()

        # 值混合了 float（各项分数）与 str（各项 error 信息），统一 Any
        results: dict[str, Any] = {}

        # Evaluate each component
        authority_eval = AuthorityEvaluator(self.session)
        originality_eval = OriginalityEvaluator(self.session)
        influence_eval = InfluenceEvaluator(self.session)

        try:
            authority = await authority_eval.calculate_authority_score(source)
            results["authority_score"] = authority

            source.authority_score = authority * 100
            source.authority_samples += 1

        except Exception as e:
            self._logger.error(f"Authority evaluation failed: {e}")
            results["authority_error"] = str(e)

        # 每个 evaluator 之后提交一次：网络等待不持有事务。
        await self.session.commit()

        try:
            originality = await originality_eval.calculate_originality_score(source)
            results["originality_score"] = originality

            source.originality_score = originality

        except Exception as e:
            self._logger.error(f"Originality evaluation failed: {e}")
            results["originality_error"] = str(e)

        await self.session.commit()

        try:
            influence = await influence_eval.calculate_influence_score(source)
            results["influence_score"] = influence

            source.impact_score = influence

        except Exception as e:
            self._logger.error(f"Influence evaluation failed: {e}")
            results["influence_error"] = str(e)

        # 第 4 维:更新频率。不补这一步,calculate_quality_score() 会永远
        # 因缺维返回 None,质量门槛形同虚设(2026-11-05 事故的结构性根因:
        # 每日评估任务走的是本方法,而写 update_frequency 的只有 manager
        # 路径,任务从不经过 —— 全库 1729 源 0 个非 NULL)。
        try:
            frequency_eval = FrequencyEvaluator(self.session)
            await frequency_eval.update_source_frequency(source)
        except Exception as e:
            self._logger.error(f"Frequency evaluation failed: {e}")
            results["frequency_error"] = str(e)

        # Calculate overall quality
        try:
            overall_quality = source.calculate_quality_score()
            source.quality_score = overall_quality
            results["quality_score"] = overall_quality

        except Exception as e:
            self._logger.error(f"Quality calculation failed: {e}")
            results["quality_error"] = str(e)

        await self.session.commit()
        await self.session.refresh(source)
        # refresh() 自己会开一个事务（一次 SELECT）。不关掉它的话，连接会
        # 以 idle in transaction 的状态挂在池里 —— 下一个源还没开始就已经
        # 挡住 DDL 了。
        await self.session.commit()

        return results

    async def get_source_stats(self, source_id: int) -> dict[str, Any]:
        """
        Get statistics for a source.

        Args:
            source_id: Source ID

        Returns:
            Dictionary with source statistics
        """
        source = await self.get_source(source_id)
        if not source:
            return {}

        from sqlalchemy import func

        from app.models.article import Article

        # Article counts
        article_stats = await self.session.execute(
            select(
                func.count(Article.id).label("total"),
                func.sum(
                    func.case(
                        (Article.processing_status == "completed", 1),
                        else_=0,
                    )
                ).label("processed"),
            ).where(Article.source_id == source_id)
        )

        article_row = article_stats.one()

        # Link stats
        from app.models.source_link import SourceLink

        link_stats = await self.session.execute(
            select(
                func.count(SourceLink.id).label("outbound"),
                func.sum(
                    func.case((SourceLink.target_source_id.isnot(None), 1), else_=0)
                ).label("to_sources"),
            ).where(SourceLink.source_id == source_id)
        )

        link_row = link_stats.one()

        # Citation stats (inbound)
        citation_stats = await self.session.execute(
            select(func.count(func.distinct(SourceLink.source_id))).where(
                SourceLink.target_source_id == source_id
            )
        )
        inbound_count = citation_stats.scalar() or 0

        return {
            "source_id": source.id,
            "name": source.name,
            "url": source.url,
            "status": source.status,
            "is_active": source.is_active,
            "quality_score": source.quality_score,
            "authority_score": source.authority_score,
            "originality_score": source.originality_score,
            "impact_score": source.impact_score,
            "consecutive_failures": source.consecutive_failures,
            "crawl_success_rate": source.crawl_success_rate,
            "last_crawl_at": source.last_crawl_at.isoformat()
            if source.last_crawl_at
            else None,
            "articles": {
                "total": article_row.total or 0,
                "processed": article_row.processed or 0,
            },
            "links": {
                "outbound": link_row.outbound or 0,
                "to_other_sources": link_row.to_sources or 0,
                "inbound_citations": inbound_count,
            },
        }

    async def bulk_evaluate_domain(self, domain_id: int) -> dict[str, Any]:
        """
        Evaluate quality for all sources in a domain.

        Args:
            domain_id: Domain ID

        Returns:
            Dictionary with evaluation statistics
        """
        stats = await self._manager.calculate_all_quality_scores(domain_id)

        await self.session.commit()

        return stats

    async def get_influence_metrics(self, source_id: int) -> dict[str, Any]:
        """
        Get network influence metrics for a source.

        Args:
            source_id: Source ID

        Returns:
            Dictionary with influence metrics
        """
        return await self._link_analyzer.get_influence_metrics(source_id)

    async def get_network_overview(self, domain_id: int | None = None) -> dict[str, Any]:
        """
        Get overview of the citation network.

        Args:
            domain_id: Optional domain filter

        Returns:
            Dictionary with network statistics
        """
        return await self._link_analyzer.get_network_stats(domain_id)
