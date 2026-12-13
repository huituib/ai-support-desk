# ============================================================
# items.py —— Item 资源的增删改查(CRUD)路由
# ------------------------------------------------------------
# 本文件演示标准 REST 资源接口,提供 5 个端点:
#   GET    /items/       分页查询列表(管理员看全部,普通用户只看自己的)
#   GET    /items/{id}   按主键查单条详情(含 404 & 403 防越权)
#   POST   /items/       新建记录(owner_id 由后端从登录态注入)
#   PUT    /items/{id}   更新记录(名义 PUT,实际用 exclude_unset 做局部更新)
#   DELETE /items/{id}   删除记录(含 404 & 403 防越权)
# 所有接口参数都带 current_user: CurrentUser,因此全部需要登录态(Bearer JWT)。
# 实际完整路径前面还有 /api/v1 前缀,由 main.py 的 include_router 加上。
# ============================================================

import uuid
from typing import Any

from fastapi import APIRouter, HTTPException
from sqlmodel import col, func, select

from app.api.deps import CurrentUser, SessionDep
from app.models import (
    Item,
    ItemCreate,
    ItemPublic,
    ItemsPublic,
    ItemStatus,
    ItemUpdate,
    Message,
)

# prefix="/items" 会自动拼在本文件所有路由前面,最终路径形如 /api/v1/items/...
# tags=["items"] 控制 Swagger 文档里的分组名称。
router = APIRouter(prefix="/items", tags=["items"])


# ── ① 分页查询列表:GET /api/v1/items/?skip=0&limit=100&status=open
# * skip / limit / status 都不在路径花括号里,也不是请求体模型,所以 FastAPI 自动把它们当"查询参数"。
# * 对应 SQL 的 OFFSET(跳过前几条)、LIMIT(本页最多拿几条)和可选的 WHERE status = ...。
# * response_model=ItemsPublic:返回 {"data": [...], "count": 总条数},方便前端算页码。
@router.get("/", response_model=ItemsPublic)
def read_items(
    session: SessionDep,
    current_user: CurrentUser,
    skip: int = 0,
    limit: int = 100,
    status: ItemStatus | None = None,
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

    count = session.exec(count_statement).one()
    statement = statement.order_by(col(Item.created_at).desc()).offset(skip).limit(limit)
    items = session.exec(statement).all()

    # 将 ORM 对象列表转换为对外展示的 ItemPublic 列表,再连同总条数 count 一起打包返回
    items_public = [ItemPublic.model_validate(item) for item in items]
    return ItemsPublic(data=items_public, count=count)


# ── ② 按 ID 查单条详情:GET /api/v1/items/{id} ─────────────────
# * {id} 与参数 id: uuid.UUID 同名,属于"路径参数";若传的不是合法 UUID 直接返 422。
# * 经典两段式安检:先判存在(404),再判归属防水平越权(403)。
@router.get("/{id}", response_model=ItemPublic)
def read_item(session: SessionDep, current_user: CurrentUser, id: uuid.UUID) -> Any:
    """
    Get item by ID.
    """
    # session.get 按主键精确查一行(等价于 SELECT * FROM item WHERE id = ...)
    item = session.get(Item, id)
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")
    # 非管理员且不是这条记录的拥有者 → 拒绝访问(防止拿别人的 id 偷看数据)
    if not current_user.is_superuser and (item.owner_id != current_user.id):
        raise HTTPException(status_code=403, detail="Not enough permissions")
    return item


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
    item = session.get(Item, id)
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")
    # 同样做行级归属检查,防止普通用户篡改别人的记录
    if not current_user.is_superuser and (item.owner_id != current_user.id):
        raise HTTPException(status_code=403, detail="Not enough permissions")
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
    item = session.get(Item, id)
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")
    if not current_user.is_superuser and (item.owner_id != current_user.id):
        raise HTTPException(status_code=403, detail="Not enough permissions")
    # 标记删除并 commit 发出 DELETE FROM item WHERE id = ...
    session.delete(item)
    session.commit()
    return Message(message="Item deleted successfully")
