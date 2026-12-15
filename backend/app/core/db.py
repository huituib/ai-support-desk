from sqlmodel import Session, create_engine, select

from app import crud
from app.core.config import settings
from app.models import User, UserCreate

# 数据库连接池高并发调优(Iter 8 压测两轮定位并根治 100 并发瓶颈):
#   第 1 轮问题: 默认 QueuePool(5+10=15) < AnyIO 默认 40 线程池,100 并发触发饥饿死锁(错误率 100%);
#   第 2 轮问题: 调到 20+25=45 后死锁解除(错误率降至 3.74%),但 HTTP/1.1 Keep-Alive 在 4 个 Worker
#                间分配不均时,单 Worker 瞬时并发可能超 45 触发 pool_timeout=10s(P95≈10.2s)。
# 最终调优为每 Worker 最多 65 连接(pool_size=25 + max_overflow=40, 4×65=260 < Postgres 300),
# 既抗住单 Worker 65% 的 Keep-Alive 倾斜峰值,又避免撑爆 PostgreSQL 最大连接数。
engine = create_engine(
    str(settings.DATABASE_URL),
    pool_pre_ping=True,
    pool_size=25,
    max_overflow=40,
    pool_timeout=10,
    pool_recycle=1800,
)


# make sure all SQLModel models are imported (app.models) before initializing DB
# otherwise, SQLModel might fail to initialize relationships properly
# for more details: https://github.com/fastapi/full-stack-fastapi-template/issues/28


def init_db(session: Session) -> None:
    # Tables should be created with Alembic migrations
    # But if you don't want to use migrations, create
    # the tables un-commenting the next lines
    # from sqlmodel import SQLModel

    # This works because the models are already imported and registered from app.models
    # SQLModel.metadata.create_all(engine)

    user = session.exec(
        select(User).where(User.email == settings.FIRST_SUPERUSER)
    ).first()
    if not user:
        user_in = UserCreate(
            email=settings.FIRST_SUPERUSER,
            password=settings.FIRST_SUPERUSER_PASSWORD,
            is_superuser=True,
        )
        user = crud.create_user(session=session, user_create=user_in)
