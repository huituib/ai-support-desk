# ============================================================
# models.py —— 本项目的数据模型总表
# ------------------------------------------------------------
# 每个业务对象在这里通常有 5 个类,分工是固定的:
#   XxxBase    公共字段,供下面几个继承,避免重复定义
#   XxxCreate  创建接口接收的字段
#   XxxUpdate  更新接口接收的字段(全部可选 = 支持部分更新)
#   Xxx        数据库表(table=True),字段即表的列
#   XxxPublic  返回给前端的字段(不含密码等敏感信息)
# 框架:SQLModel = Pydantic(校验/序列化) + SQLAlchemy(ORM/建表) 的合体,
# 所以同一套字段既能校验请求 JSON,又能映射成数据库表。
# ============================================================

import uuid
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Literal

import sqlalchemy as sa
from pydantic import EmailStr
from sqlmodel import Field, Relationship, SQLModel


# 工具函数:返回"带时区的 UTC 当前时间"。
# 用作字段的 default_factory,让时间由服务端生成,客户端无法伪造。
def get_datetime_utc() -> datetime:
    return datetime.now(UTC)


# User 的公共字段:User 表、创建模型、返回模型都继承它,只写一次。
class UserBase(SQLModel):
    # 邮箱:唯一 + 建索引(登录要按它查),最长 255
    email: EmailStr = Field(unique=True, index=True, max_length=255)
    # 是否启用:默认启用;停用账号不删数据,只是不让登录
    is_active: bool = True
    # 是否超级管理员:默认否;决定能不能调用管理员接口
    is_superuser: bool = False
    # 姓名:可为空
    full_name: str | None = Field(default=None, max_length=255)


# 创建用户(管理员建号)时接收的字段 = 公共字段 + 明文密码。
# 明文只在这里出现,落库前会被 bcrypt 哈希成 hashed_password。
class UserCreate(UserBase):
    password: str = Field(min_length=8, max_length=128)


# 公开注册(/signup)接收的字段。
# 单独定义而不复用 UserCreate:注册者不能自己指定 is_active / is_superuser,
# 否则任何人都能把自己注册成管理员(提权漏洞)。
class UserRegister(SQLModel):
    email: EmailStr = Field(max_length=255)
    password: str = Field(min_length=8, max_length=128)
    full_name: str | None = Field(default=None, max_length=255)


# 管理员更新用户时接收的字段:全部可选,只传要改的那个(部分更新)。
class UserUpdate(SQLModel):
    email: EmailStr | None = Field(default=None, max_length=255)
    is_active: bool | None = None
    is_superuser: bool | None = None
    full_name: str | None = Field(default=None, max_length=255)
    password: str | None = Field(default=None, min_length=8, max_length=128)


# 普通用户改自己资料时接收的字段。
# 故意不含 is_active / is_superuser:自己不能给自己提权。
class UserUpdateMe(SQLModel):
    full_name: str | None = Field(default=None, max_length=255)
    email: EmailStr | None = Field(default=None, max_length=255)


# 修改密码专用请求体:必须同时提供旧密码和新密码,
# 防止 token 被盗后能直接改密码(还得知道旧密码)。
class UpdatePassword(SQLModel):
    current_password: str = Field(min_length=8, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


# 数据库表模型:table=True 让 SQLModel 按类名生成 user 表。
# 继承 UserBase 拿到公共字段,再补上表独有的列和关系。
class User(UserBase, table=True):
    # 主键:UUID,插入时由 default_factory 自动生成
    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    # 只存 bcrypt 哈希,永远不存明文(库泄露也还原不出密码)
    hashed_password: str
    # 创建时间:服务端自动填
    created_at: datetime | None = Field(default_factory=get_datetime_utc)
    # ORM 关系:一个用户对多个 item / comment;
    # cascade_delete=True 删除用户时连带删除他的 items 与 comments,不留孤儿数据
    items: list[Item] = Relationship(back_populates="owner", cascade_delete=True)
    comments: list[Comment] = Relationship(back_populates="author", cascade_delete=True)


# 返回给前端的用户:必须带 id,且不包含 hashed_password。
# 响应里看不到密码不是前端隐藏,而是后端压根不返回。
class UserPublic(UserBase):
    id: uuid.UUID
    created_at: datetime | None = None


# 用户列表的分页响应:data 是当前页数据,count 是总数。
class UsersPublic(SQLModel):
    data: list[UserPublic]
    count: int


# 工单状态枚举:继承 StrEnum 后,成员既是枚举又是字符串(JSON 自动序列化为 "open" 等)。
# FastAPI 会据此自动在 Swagger 里生成下拉框,传非法值(如 "abc")直接返回 422。
class ItemStatus(StrEnum):
    OPEN = "open"
    IN_PROGRESS = "in_progress"
    RESOLVED = "resolved"
    CLOSED = "closed"


# 工单优先级枚举:同样继承 StrEnum,Swagger 自动显示下拉框,非法值直接返 422。
class ItemPriority(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    URGENT = "urgent"


# Item 的公共字段:title 必填,description 可选,status 默认 open,priority 默认 medium。
class ItemBase(SQLModel):
    title: str = Field(min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=255)
    status: ItemStatus = Field(default=ItemStatus.OPEN)
    priority: ItemPriority = Field(default=ItemPriority.MEDIUM)


# 创建 item 时接收的字段:直接继承公共字段,不传时默认 status="open"、priority="medium"。
class ItemCreate(ItemBase):
    pass


# 更新 item 时接收的字段:全部可选。
# 这里必须重新定义而不能继承 ItemBase——继承会把 title 的"必填"也带过来。
class ItemUpdate(SQLModel):
    title: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=255)
    status: ItemStatus | None = None
    priority: ItemPriority | None = None


# 数据库表模型:按类名生成 item 表。
class Item(ItemBase, table=True):
    # 主键:UUID,插入时自动生成
    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    # 覆盖 status 列定义:
    # * 用 VARCHAR(32) 存字符串,避免 PG 原生 ENUM 后续增改枚举值踩坑
    # * server_default="open" 保证数据库里已有的旧记录在迁移时自动填上 "open",不会报 NOT NULL 错误
    # * index=True 建索引,方便列表按状态筛选(?status=open)
    status: ItemStatus = Field(
        default=ItemStatus.OPEN,
        sa_column=sa.Column(
            sa.String(32),
            nullable=False,
            server_default="open",
            index=True,
        ),
    )
    # 覆盖 priority 列定义:与 status 同理,用 VARCHAR(16) + 索引 + server_default="medium" 回填旧行
    priority: ItemPriority = Field(
        default=ItemPriority.MEDIUM,
        sa_column=sa.Column(
            sa.String(16),
            nullable=False,
            server_default="medium",
            index=True,
        ),
    )
    # 创建时间:服务端自动填
    created_at: datetime | None = Field(default_factory=get_datetime_utc)
    # 外键:指向 user.id;nullable=False 表示必须有归属;
    # ondelete="CASCADE" 是数据库层面的级联——删用户,数据库直接删他的 items
    owner_id: uuid.UUID = Field(
        foreign_key="user.id", nullable=False, ondelete="CASCADE"
    )
    # 反向关系:指向所属用户,与 User.items 一一对应
    owner: User | None = Relationship(back_populates="items")
    # 一对多关系:一张工单下有多条回复评论;删工单时级联删除所有评论
    comments: list[Comment] = Relationship(back_populates="item", cascade_delete=True)


# 返回给前端的 item:带 id / owner_id / created_at,
# 前端据此判断"这条是不是我的"。
class ItemPublic(ItemBase):
    id: uuid.UUID
    owner_id: uuid.UUID
    created_at: datetime | None = None


# item 列表的分页响应结构。
class ItemsPublic(SQLModel):
    data: list[ItemPublic]
    count: int


# ── 工单回复评论(Comment)模型 ─────────────────────────────────
# 公共字段:评论正文必填,最长 2000 字。
class CommentBase(SQLModel):
    content: str = Field(min_length=1, max_length=2000)


# 发表评论时接收的请求体:只需传 content(item_id 来自 URL,author_id 来自 JWT)。
class CommentCreate(CommentBase):
    pass


# 数据库表模型:按类名生成 comment 表,通过两个外键分别关联 item 和 user。
class Comment(CommentBase, table=True):
    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    created_at: datetime | None = Field(default_factory=get_datetime_utc)
    # 归属工单外键:删工单时数据库自动级联删掉旗下评论,加索引加速按工单查评论
    item_id: uuid.UUID = Field(
        foreign_key="item.id", nullable=False, ondelete="CASCADE", index=True
    )
    # 评论作者外键:记录是谁发的这条回复(用户或管理员),删用户时级联删除
    author_id: uuid.UUID = Field(
        foreign_key="user.id", nullable=False, ondelete="CASCADE", index=True
    )
    item: Item | None = Relationship(back_populates="comments")
    author: User | None = Relationship(back_populates="comments")


# 返回给前端的单条评论:额外带上 author_email,前端对话列表可直接显示发言人邮箱。
class CommentPublic(CommentBase):
    id: uuid.UUID
    item_id: uuid.UUID
    author_id: uuid.UUID
    author_email: str | None = None
    created_at: datetime | None = None


# 评论列表响应结构。
class CommentsPublic(SQLModel):
    data: list[CommentPublic]
    count: int


# AI 生成的建议回复草稿响应(仅返回草稿给前端填入输入框,由人工审核后再发送)。
class AIReplyDraftPublic(SQLModel):
    draft: str


# AI 智能分诊响应:推荐优先级 + 一句话理由(由人工决定是否一键采纳)。
class AITriagePublic(SQLModel):
    suggested_priority: ItemPriority
    reason: str


# ── Iter 6: 工单 Agent(方案 B)请求与响应模型 ───────────────────
class AgentRunRequest(SQLModel):
    prompt: str = Field(min_length=1, max_length=2000)
    ticket_id: uuid.UUID | None = None
    max_steps: int = Field(default=5, ge=1, le=8)


class AgentToolStep(SQLModel):
    step: int
    tool: str
    mode: Literal["read", "write_proposed", "unknown"]
    arguments: dict[str, Any]
    status: Literal["ok", "pending_confirmation", "error"]
    result_preview: str
    duration_ms: int


class AgentPendingAction(SQLModel):
    tool: Literal["update_priority", "update_status", "add_comment"]
    arguments: dict[str, Any]
    summary: str


class AgentRunResponse(SQLModel):
    summary: str
    steps: list[AgentToolStep]
    pending_actions: list[AgentPendingAction]
    reached_max_steps: bool = False


class AgentExecuteRequest(SQLModel):
    actions: list[AgentPendingAction] = Field(min_length=1, max_length=10)


class AgentActionResult(SQLModel):
    tool: str
    arguments: dict[str, Any]
    success: bool
    detail: str


class AgentExecuteResponse(SQLModel):
    results: list[AgentActionResult]


# 通用消息体:{"message": "..."},用于删除成功这类只需一句提示的接口。
class Message(SQLModel):
    message: str


# 登录成功后返回的 token:访问令牌 + 令牌类型(bearer)。
class Token(SQLModel):
    access_token: str
    token_type: str = "bearer"


# JWT 解出来的载荷:sub 是"主体",本项目里存用户 id。
class TokenPayload(SQLModel):
    sub: str | None = None


# 重置密码请求体:邮件里带回来的 token + 新密码。
class NewPassword(SQLModel):
    token: str
    new_password: str = Field(min_length=8, max_length=128)
