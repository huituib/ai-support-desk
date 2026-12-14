# ============================================================
# items.py —— Item(工单)资源与嵌套评论的 CRUD 路由
# ------------------------------------------------------------
# 本文件提供 7 个端点:
#   GET    /items/               分页查询列表(支持按 status / priority 组合筛选)
#   GET    /items/{id}           按主键查单条详情(含 404 & 403 防越权)
#   POST   /items/               新建工单(owner_id 由后端从登录态注入)
#   PUT    /items/{id}           局部更新工单(title / description / status / priority)
#   DELETE /items/{id}           删除工单(数据库级联删除其下全部评论)
#   GET    /items/{id}/comments  查某工单下的全部评论对话(按时间正序,附带发言人邮箱)
#   POST   /items/{id}/comments  给某工单发表回复(item_id 来自 URL,author_id 来自 JWT)
#   POST   /items/{id}/ai-reply  调用大模型生成客服建议回复草稿(不自动落库)
#   POST   /items/{id}/ai-triage 调用大模型分析工单并推荐优先级与理由
# 所有接口参数都带 current_user: CurrentUser,因此全部需要登录态(Bearer JWT)。
# 实际完整路径前面还有 /api/v1 前缀,由 main.py 的 include_router 加上。
# ============================================================

import uuid
from typing import Any

from fastapi import APIRouter, HTTPException
from sqlmodel import col, func, select

from app.api.deps import CurrentUser, SessionDep
from app.core import ai
from app.models import (
    AIReplyDraftPublic,
    AITriagePublic,
    Comment,
    CommentCreate,
    CommentPublic,
    CommentsPublic,
    Item,
    ItemCreate,
    ItemPriority,
    ItemPublic,
    ItemsPublic,
    ItemStatus,
    ItemUpdate,
    Message,
    User,
)

# prefix="/items" 会自动拼在本文件所有路由前面,最终路径形如 /api/v1/items/...
# tags=["items"] 控制 Swagger 文档里的分组名称。
router = APIRouter(prefix="/items", tags=["items"])


def _get_authorized_item(
    session: SessionDep, current_user: CurrentUser, id: uuid.UUID
) -> Item:
    """公共安检助手:按主键查工单(404) + 校验行级归属防水平越权(403)。"""
    item = session.get(Item, id)
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")
    if not current_user.is_superuser and (item.owner_id != current_user.id):
        raise HTTPException(status_code=403, detail="Not enough permissions")
    return item


# ── ① 分页查询列表:GET /api/v1/items/?skip=0&limit=100&status=open&priority=high
# * skip / limit / status / priority 均作为 URL"查询参数"接收。
# * 对应 SQL 的 OFFSET、LIMIT 和可选的 WHERE status = ... AND priority = ...。
# * response_model=ItemsPublic:返回 {"data": [...], "count": 总条数},方便前端算页码。
@router.get("/", response_model=ItemsPublic)
def read_items(
    session: SessionDep,
    current_user: CurrentUser,
    skip: int = 0,
    limit: int = 100,
    status: ItemStatus | None = None,
    priority: ItemPriority | None = None,
) -> Any:
    """
    Retrieve items.
    """
    count_statement = select(func.count()).select_from(Item)
    statement = select(Item)

    if not current_user.is_superuser:
        # 普通用户:两句 SQL 都加 WHERE owner_id == current_user.id,实现行级数据隔离
        count_statement = count_statement.where(Item.owner_id == current_user.id)
        statement = statement.where(Item.owner_id == current_user.id)

    if status is not None:
        # 可选按工单状态筛选(例如 ?status=open),总数 count 和当前页数据必须加同一条件
        count_statement = count_statement.where(Item.status == status)
        statement = statement.where(Item.status == status)

    if priority is not None:
        # 可选按优先级筛选(例如 ?priority=high),可与 status 自由组合
        count_statement = count_statement.where(Item.priority == priority)
        statement = statement.where(Item.priority == priority)

    count = session.exec(count_statement).one()
    statement = statement.order_by(col(Item.created_at).desc()).offset(skip).limit(limit)
    items = session.exec(statement).all()

    # 将 ORM 对象列表转换为对外展示的 ItemPublic 列表,再连同总条数 count 一起打包返回
    items_public = [ItemPublic.model_validate(item) for item in items]
    return ItemsPublic(data=items_public, count=count)


# ── ② 按 ID 查单条详情:GET /api/v1/items/{id} ─────────────────
# * {id} 与参数 id: uuid.UUID 同名,属于"路径参数";若传的不是合法 UUID 直接返 422。
# * 复用 _get_authorized_item 完成"查 404 → 防越权 403"两段式安检。
@router.get("/{id}", response_model=ItemPublic)
def read_item(session: SessionDep, current_user: CurrentUser, id: uuid.UUID) -> Any:
    """
    Get item by ID.
    """
    return _get_authorized_item(session, current_user, id)


# ── ③ 新建记录:POST /api/v1/items/ ────────────────────────────
# * item_in: ItemCreate 是 SQLModel 类,FastAPI 自动从 JSON 请求体解析并做字段校验。
# * 参数列表开头的 * 是 Python 语法,要求后面参数只能按关键字传(不影响 HTTP 请求)。
# * 注意:POST 不幂等,连续发送两次会插入两条独立记录。
@router.post("/", response_model=ItemPublic)
def create_item(
    *, session: SessionDep, current_user: CurrentUser, item_in: ItemCreate
) -> Any:
    """
    Create new item.
    """
    # 安全关键:owner_id 由后端直接从登录态 current_user.id 注入,
    # 绝不信任前端传入的 owner_id,防止伪造"帮别人建数据"。
    item = Item.model_validate(item_in, update={"owner_id": current_user.id})
    # ORM 写入三连:加入会话 → commit 发出 INSERT 落库 → refresh 拉回数据库生成的默认值(如 id/created_at)
    session.add(item)
    session.commit()
    session.refresh(item)
    return item


# ── ④ 更新记录:PUT /api/v1/items/{id} ─────────────────────────
# * 同时用到路径参数 id(定位改哪条)和 JSON 请求体 item_in(传要修改的字段)。
# * 虽然装饰器写的是 PUT,但内部用了 exclude_unset=True 只改传了的字段,
#   实际行为属于局部更新(语义上更接近 PATCH)。
@router.put("/{id}", response_model=ItemPublic)
def update_item(
    *,
    session: SessionDep,
    current_user: CurrentUser,
    id: uuid.UUID,
    item_in: ItemUpdate,
) -> Any:
    """
    Update an item.
    """
    item = _get_authorized_item(session, current_user, id)
    # exclude_unset=True:只导出客户端明确传了值的字段,没传的字段保持原值不被清空
    update_dict = item_in.model_dump(exclude_unset=True)
    # 将变更合并到 ORM 对象上,随后提交发出 UPDATE item SET ... WHERE id = ...
    item.sqlmodel_update(update_dict)
    session.add(item)
    session.commit()
    session.refresh(item)
    return item


# ── ⑤ 删除记录:DELETE /api/v1/items/{id} ──────────────────────
# * 同样走"先查 404 → 再防越权 403 → 执行删除"三步。
# * 返回通用 Message({"message": "Item deleted successfully"})。
@router.delete("/{id}")
def delete_item(
    session: SessionDep, current_user: CurrentUser, id: uuid.UUID
) -> Message:
    """
    Delete an item.
    """
    item = _get_authorized_item(session, current_user, id)
    # 标记删除并 commit 发出 DELETE FROM item WHERE id = ...(外键 CASCADE 自动清理旗下评论)
    session.delete(item)
    session.commit()
    return Message(message="Item deleted successfully")


def _get_item_comments_with_email(
    session: SessionDep, item_id: uuid.UUID
) -> list[tuple[Comment, str | None]]:
    """联查某工单下的所有评论与作者邮箱,按时间正序返回(列表查询与 AI 上下文共用)。"""
    statement = (
        select(Comment, User.email)
        .join(User, col(Comment.author_id) == col(User.id))
        .where(Comment.item_id == item_id)
        .order_by(col(Comment.created_at).asc())
    )
    return list(session.exec(statement).all())


# ── ⑥ 查某工单的全部回复:GET /api/v1/items/{id}/comments ──────
# * 嵌套 REST 路由:明确表达"评论是隶属于某一张工单的子资源"。
# * 先做 _get_authorized_item 安检,防止普通用户偷看别人工单下的对话记录。
# * 用 JOIN 一次把评论和作者邮箱查出来(避免循环里逐条查库造成 N+1 问题),按时间正序排列。
@router.get("/{id}/comments", response_model=CommentsPublic)
def read_item_comments(
    session: SessionDep, current_user: CurrentUser, id: uuid.UUID
) -> Any:
    """
    Retrieve comments for an item.
    """
    _get_authorized_item(session, current_user, id)
    rows = _get_item_comments_with_email(session, id)
    comments_public = [
        CommentPublic.model_validate(comment, update={"author_email": author_email})
        for comment, author_email in rows
    ]
    return CommentsPublic(data=comments_public, count=len(comments_public))


# ── ⑦ 给工单发表回复:POST /api/v1/items/{id}/comments ─────────
# * item_id 由 URL 路径参数确定,author_id 由后端从 JWT 登录态注入,前端只需传 content。
@router.post("/{id}/comments", response_model=CommentPublic)
def create_item_comment(
    *,
    session: SessionDep,
    current_user: CurrentUser,
    id: uuid.UUID,
    comment_in: CommentCreate,
) -> Any:
    """
    Create a new comment on an item.
    """
    item = _get_authorized_item(session, current_user, id)
    comment = Comment.model_validate(
        comment_in,
        update={"item_id": item.id, "author_id": current_user.id},
    )
    session.add(comment)
    session.commit()
    session.refresh(comment)
    return CommentPublic.model_validate(
        comment, update={"author_email": current_user.email}
    )


# ── ⑧ AI 生成客服建议回复草稿:POST /api/v1/items/{id}/ai-reply ─
# * 只返回建议草稿给前端填入输入框,不直接写入数据库(人在回路:人工审核后再发)。
# * 未配 AI_API_KEY 返 503;上游大模型报错/超时返 502。
@router.post("/{id}/ai-reply", response_model=AIReplyDraftPublic)
def generate_item_ai_reply(
    session: SessionDep, current_user: CurrentUser, id: uuid.UUID
) -> Any:
    """
    Generate an AI-suggested reply draft for an item.
    """
    item = _get_authorized_item(session, current_user, id)
    rows = _get_item_comments_with_email(session, id)
    try:
        draft = ai.generate_reply_draft(item, rows)
    except ai.AINotConfiguredError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except ai.AIServiceError as exc:
        raise HTTPException(status_code=502, detail=str(exc))
    return AIReplyDraftPublic(draft=draft)


# ── ⑨ AI 智能分诊推荐优先级:POST /api/v1/items/{id}/ai-triage ──
# * 分析工单内容与对话,返回推荐优先级和一句话理由,供客服一键采纳。
@router.post("/{id}/ai-triage", response_model=AITriagePublic)
def triage_item_priority(
    session: SessionDep, current_user: CurrentUser, id: uuid.UUID
) -> Any:
    """
    Use AI to recommend a priority level and reason for an item.
    """
    item = _get_authorized_item(session, current_user, id)
    rows = _get_item_comments_with_email(session, id)
    try:
        suggested_priority, reason = ai.triage_ticket_priority(item, rows)
    except ai.AINotConfiguredError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except ai.AIServiceError as exc:
        raise HTTPException(status_code=502, detail=str(exc))
    return AITriagePublic(suggested_priority=suggested_priority, reason=reason)
