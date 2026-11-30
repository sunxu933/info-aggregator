"""
Application configuration using Pydantic Settings.

Environment variables are loaded from .env file and override default values.
"""

import logging
from functools import lru_cache
from pathlib import Path
from typing import Literal, cast

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger(__name__)

# Resolve .env relative to this file (backend/app/core/config.py -> backend/),
# not relative to the current working directory. Several entry points run with
# a different CWD (Celery workers, scripts), and a CWD-relative env_file
# silently fell back to the defaults there.
_BACKEND_DIR = Path(__file__).resolve().parents[2]
_ENV_FILE = _BACKEND_DIR / ".env"


class Settings(BaseSettings):
    """Application settings."""

    # Application
    app_name: str = Field(default="info-aggregator", description="Application name")
    app_env: Literal["development", "testing", "production"] = Field(
        default="development", description="Application environment"
    )
    debug: bool = Field(default=False, description="Debug mode")
    api_host: str = Field(default="0.0.0.0", description="API host")
    api_port: int = Field(default=8000, description="API port")

    # API docs
    # Exposed independently of `debug`, so a non-debug deployment can still
    # offer Swagger without re-enabling the development-mode relaxations
    # (rate limiting off, admin key bypass, stack traces in responses).
    enable_docs: bool = Field(
        default=False, description="Expose /docs and /redoc"
    )

    # Database
    database_url: str = Field(
        default="postgresql+asyncpg://user:password@localhost:5432/info_aggregator",
        description="Database connection URL",
    )
    database_echo: bool = Field(default=False, description="Echo SQL queries")
    # 托管 PG (Neon 等) 强制 SSL 时置 true: asyncpg 走 ssl=True 而非 URL sslmode
    # (本仓库 SQLAlchemy 版本的 asyncpg 方言不翻译 URL 中的 sslmode 参数)
    database_ssl: bool = Field(default=False, description="Require SSL for database connections")

    # Redis
    redis_url: str = Field(
        default="redis://localhost:6379/0", description="Redis connection URL"
    )

    # Celery
    celery_broker_url: str = Field(
        default="redis://localhost:6379/1", description="Celery broker URL"
    )
    celery_result_backend: str = Field(
        default="redis://localhost:6379/2", description="Celery result backend URL"
    )

    # Security
    secret_key: str = Field(
        default="change-this-secret-key-in-production", description="Secret key for JWT"
    )
    algorithm: str = Field(default="HS256", description="JWT algorithm")
    access_token_expire_minutes: int = Field(
        default=30, description="Access token expiration time in minutes"
    )
    api_key: str = Field(
        default="change-this-api-key-in-production", description="API key for admin endpoints"
    )

    # Rate limiting (slowapi)
    rate_limit_enabled: bool = Field(
        default=True,
        description="Master switch for rate limiting (also disabled when debug=True)",
    )
    rate_limit_default: str = Field(
        default="300/minute",
        description="Default rate limit applied to every route",
    )
    rate_limit_storage_url: str = Field(
        default="",
        description="Redis URL for rate-limit counters (empty = in-memory storage)",
    )

    # Outbound HTTP (SSRF guard)
    outbound_allow_private: bool = Field(
        default=False,
        description=(
            "Allow server-side fetches to private/loopback addresses. "
            "Enable ONLY for trusted corporate-proxy networks."
        ),
    )
    # 精确主机白名单: 自建转换服务(如本机 RSSHub/wewe-rss)用。逗号分隔的
    # 主机名/IP, 命中者跳过私网检查但仍校验 scheme 与封禁清单 —— 比整体
    # 打开 outbound_allow_private 的暴露面小得多。
    outbound_allow_hosts: str = Field(
        default="",
        description="Comma-separated hosts allowed to be private/loopback",
    )

    # OpenAI
    openai_embedding_model: str = Field(
        default="text-embedding-3-small", description="OpenAI embedding model"
    )

    # Scoring (LLM quality scoring provider)
    scoring_provider: str = Field(
        default="deepseek",
        description="LLM provider for quality scoring (deepseek, glm, kimi)",
    )
    scoring_model: str = Field(
        default="",
        description=(
            "评分/翻译/推荐用的模型名 (如 glm-5.3-flash); 留空用提供商默认模型"
        ),
    )
    # 主 LLM 失败 (限流/欠费/网络) 时的备用提供商。留空 = 不启用备用。
    llm_fallback_provider: str = Field(
        default="",
        description="备用 LLM 提供商 (如 minimax); 主提供商请求最终失败时自动切换",
    )
    llm_fallback_model: str = Field(
        default="",
        description="备用 LLM 模型名; 留空用备用提供商的默认模型",
    )
    minimax_api_key: str = Field(default="", description="MiniMax API key (chat)")
    minimax_api_base: str = Field(
        default="https://api.minimax.chat/v1/text/chatcompletion_v2",
        description="MiniMax chat 端点 (domestic; token plan 钥匙按资源包计费)",
    )
    # API keys, one per provider. ``scoring_api_key`` is the shared key for
    # the provider named by ``scoring_provider``; the per-provider keys win
    # when set.
    scoring_api_key: str = Field(default="", description="API key for the scoring provider")
    deepseek_api_key: str = Field(default="", description="DeepSeek API key")
    glm_api_key: str = Field(default="", description="GLM (Zhipu AI) API key")
    glm_api_base: str = Field(
        default="https://open.bigmodel.cn/api/paas/v4/chat/completions",
        description=(
            "GLM chat/completions 端点。coding plan 钥匙必须用 "
            "https://open.bigmodel.cn/api/coding/paas/v4/chat/completions "
            "(通用端点只认钱包余额的普通钥匙, coding 钥匙在那边报余额不足)"
        ),
    )
    kimi_api_key: str = Field(default="", description="Kimi (Moonshot) API key")

    # Celery Beat Schedule
    celery_beat_schedule_enabled: bool = Field(
        default=True, description="Enable Celery beat schedule"
    )

    # Celery execution mode
    # - True (default): tasks run synchronously in-process (single-process dev mode).
    #   Good for unit tests and one-off triggers; no worker/beat needed.
    # - False: tasks go through Redis broker and are consumed by Celery worker.
    #   Required for auto-discovery / auto-fetch / beat-scheduled workflows.
    celery_always_eager: bool = Field(
        default=True,
        description="Run Celery tasks synchronously in-process (dev) vs via worker (prod)",
    )
    celery_eager_propagates: bool = Field(
        default=True,
        description="Re-raise task exceptions to caller when in eager mode",
    )
    # 进程角色标记: Celery worker 进程必须用 NullPool (每个任务独立事件循环,
    # 共享连接池会把连接交给错误的 loop)。由启动器注入 CELERY_WORKER=1。
    celery_worker: bool = Field(
        default=False,
        description="True when running inside a Celery worker process (NullPool)",
    )
    # P0-2 安全网: 事务内空闲超时 (毫秒), 由 asyncpg server_settings 下发。
    db_idle_in_transaction_timeout_ms: int = Field(
        default=1_800_000,
        description=(
            "idle_in_transaction_session_timeout for PostgreSQL (ms). "
            "Sessions idle inside a transaction longer than this are "
            "terminated - a safety net against transactions held across "
            "network IO. 0 disables."
        ),
    )
    # 紧急回滚开关: true 时 fetch 任务秒切回 task 内置 fallback 链路。
    use_legacy_fetcher: bool = Field(
        default=False,
        description="Set true to fall back to the legacy in-task fetch chain",
    )
    # Celery Beat Schedule
    # These three drive the beat crontab (app/tasks/celery_app.py reads them).
    # They used to be decorative: the beat schedule hardcoded the very same
    # values, so editing them in .env silently did nothing.
    source_discovery_interval_hours: int = Field(
        default=6, description="Source discovery interval in hours"
    )
    content_fetch_interval_minutes: int = Field(
        default=15, description="Content fetch interval in minutes"
    )
    quality_score_interval_minutes: int = Field(
        default=30, description="Quality score interval in minutes"
    )

    # Top20 高频刷新（时效敏感域）
    #
    # 默认的 Top20 生成是每天一次（beat: generate-top20-daily, 01:00），
    # 对"及时了解各地房地产新政"这类需求太慢 —— 新政抓进来了，榜单却要
    # 等到第二天才更新。
    #
    # 这里给时效敏感域开一条快车道：每隔 N 分钟重算这些域的最终分并重排
    # Top20。取逗号分隔的域 ID 字符串（不用 int list，避免 .env 里 JSON
    # 引号转义的坑）。为空 = 不启用（其余 6 个域行为不变）。
    top20_fast_track_domain_ids: str = Field(
        default="",
        description="Comma-separated domain IDs to refresh Top20 frequently, e.g. '21'",
    )
    top20_fast_track_interval_minutes: int = Field(
        default=30,
        description="Top20 fast-track refresh interval in minutes (only for listed domains)",
    )

    # 存量文章发布日期回填
    #
    # web_scrape 来源的文章有 78% 缺 published_at（提取逻辑已修好，但存量
    # 文章不会被重新抓取）。这个任务每小时补一批，只抓正文页取日期。
    published_date_backfill_enabled: bool = Field(
        default=True,
        description="Periodically backfill published_at for existing articles",
    )
    published_date_backfill_batch_size: int = Field(
        default=300,
        description="Articles to backfill per run",
    )
    published_date_backfill_retry_days: int = Field(
        default=7,
        description=(
            "Re-attempt an article this many days after a failed date extraction. "
            "Articles whose date could not be extracted are otherwise retried "
            "forever, which starves the queue of articles that still can be fixed."
        ),
    )
    published_date_backfill_max_seconds: int = Field(
        default=300,
        description=(
            "Wall-clock budget for one backfill run. The task shares the 'default' "
            "queue with other periodic work, so it must never hog the worker."
        ),
    )
    published_date_backfill_timeout: int = Field(
        default=12,
        description="Per-article HTTP timeout in seconds while backfilling dates",
    )
    source_min_quality_score: float = Field(
        default=0.3,
        description=(
            "Active sources with quality_score below this are skipped by the "
            "fetch scheduler (NULL/unevaluated sources are NOT skipped, new "
            "sources deserve a chance). Raise to tighten, set 0 to disable."
        ),
    )
    source_frequency_fallback_hours: float = Field(
        default=72.0,
        description=(
            "Prior written to update_frequency when a source has no dated "
            "articles in the last 90 days (confidence 0.0). Keeps the 4th "
            "quality dimension computable instead of permanently NULL; the "
            "measured estimate replaces it as soon as history exists. Set 0 "
            "to disable (missing frequency then keeps quality_score NULL)."
        ),
    )

    # 自动翻译（非中文文章 -> 中文）
    #
    # 实测全库 1514 篇 language=en、1574 篇标题非中文（18.7%）。翻译走
    # 同一个 LLM，但用**独立配额** —— 不能把评分的日配额吃光：评分是功能
    # 链的一环，翻译是增强。
    translation_enabled: bool = Field(
        default=True,
        description="Enable automatic translation of non-Chinese articles",
    )
    translation_daily_limit: int = Field(
        default=500,
        description="Max translations per UTC day (0 = unlimited)",
    )
    translation_batch_size: int = Field(
        default=50,
        description="Articles translated per run",
    )

    # 微信小程序（mp 端登录）
    wechat_appid: str = Field(default="", description="WeChat mini-program appid")
    wechat_secret: str = Field(default="", description="WeChat mini-program secret")
    mp_wx_signup_daily_cap: int = Field(
        default=50,
        description=(
            "每个 UTC 日最多自动新建多少个微信登录账号 (0 = 不限)。"
            "公网访问未关闭时 openid 头可伪造, 这里给刷号设个上限"
        ),
    )

    # Logging
    log_level: str = Field(default="INFO", description="Log level")

    # LLM cost control
    scoring_daily_limit: int = Field(
        default=200,
        description="Max LLM scoring calls per UTC day (set 0 to disable)",
    )
    scoring_daily_limit_per_user: int = Field(
        default=0,
        description="Optional per-user LLM scoring limit per UTC day; 0 = disabled",
    )
    scoring_alert_threshold: float = Field(
        default=0.8,
        ge=0.0, le=1.0,
        description="Fraction of daily_limit at which to emit a warning (0-1)",
    )

    # AI 收录质量门槛 (2026-11-30): 用户要求"质量也要 AI 评估, 只收录高质量
    # 文章"。stage-2 LLM 的 depth 低于 quality_gate_depth_min 的文章打
    # articles.is_low_quality, 从读者侧全部隐藏 —— 企业官网栏目导航页实测
    # p1 相关性 0.85, 只按相关性拦不住。LLM 打分方差 ~0.055, 阈值 0.3 在
    # 真实文章典型区间 (0.45+) 之下 ~5 个方差, 不会误伤正常文章。
    quality_gate_enabled: bool = Field(
        default=True,
        description="Reject articles from reader-facing surfaces when stage-2 depth is below quality_gate_depth_min",
    )
    quality_gate_depth_min: float = Field(
        default=0.3,
        ge=0.0, le=1.0,
        description="Stage-2 depth below this marks the article is_low_quality (hidden from readers)",
    )

    # CORS
    cors_origins: list[str] = Field(
        default=["http://localhost:3000", "http://localhost:8000"],
        description="CORS allowed origins",
    )
    cors_allow_credentials: bool = Field(default=True, description="CORS allow credentials")

    # Embedding Service
    # Read by app/services/embedding/factory.py (single source of truth).
    embedding_provider: str = Field(
        default="jina",
        description="Embedding provider (jina, zhipu, minimax, dashscope, openai)",
    )
    embedding_api_key: str = Field(default="", description="Embedding API key")
    embedding_api_base: str = Field(
        default="",
        description="Embedding API base URL (empty = provider default)",
    )
    embedding_model: str = Field(
        default="jina-embeddings-v2-base-zh", description="Embedding model name"
    )
    embedding_proxy: str = Field(default="", description="Embedding HTTP proxy URL")

    model_config = SettingsConfigDict(
        env_file=str(_ENV_FILE),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    @field_validator("cors_origins", mode="before")
    @classmethod
    def parse_cors_origins(cls, v: str | list[str]) -> list[str]:
        """Parse CORS origins from string or list."""
        if isinstance(v, str):
            # Handle JSON array string format
            if v.startswith("[") and v.endswith("]"):
                import json

                return cast("list[str]", json.loads(v))
            return [origin.strip() for origin in v.split(",")]
        return v

    @model_validator(mode="after")
    def _validate_security_settings(self) -> "Settings":
        """
        Validate security-critical settings at startup.

        Raises ValueError if:
        - secret_key or api_key is still the default placeholder in non-dev modes
        - CORS allows wildcard origin in production mode
        """
        default_secret = "change-this-secret-key-in-production"
        default_api_key = "change-this-api-key-in-production"
        is_dev = self.app_env == "development" or self.debug

        # ── Secret keys must not be defaults outside development ──
        if not is_dev:
            if self.secret_key == default_secret:
                raise ValueError(
                    "SECRET_KEY must be changed from the default value in "
                    "non-development environments. Set SECRET_KEY in .env or "
                    "environment variables."
                )
            if self.api_key == default_api_key:
                raise ValueError(
                    "API_KEY must be changed from the default value in "
                    "non-development environments. Set API_KEY in .env or "
                    "environment variables."
                )

        # ── CORS wildcard is never safe ──
        if "*" in self.cors_origins and not is_dev:
            raise ValueError(
                "CORS allow_origins=['*'] is not allowed in production. "
                "Explicitly list the allowed origins."
            )

        if "*" in self.cors_origins:
            logger.warning(
                "CORS allow_origins=['*'] is insecure. "
                "Use explicit origins in production."
            )

        return self


@lru_cache
def get_settings() -> Settings:
    """Get cached settings instance."""
    return Settings()


# Global settings instance
settings = get_settings()
