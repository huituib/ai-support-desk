# ============================================================
# deps.py —— 依赖注入(dependencies)集中定义
# ------------------------------------------------------------
# FastAPI的核心机制 Depends:把"每个路由都要做的事"抽成一个函数,
# 路由参数里声明一下,框架会在调用路由前自动执行它,并把返回值注入进去。
# 本文件按顺序提供四样东西:
#   1) get_db            数据库会话(每个请求一个 Session)
#   2) reusable_oauth2    从请求头取出 Bearer token
#   3) get_current_user   验 token、查用户、注入"当前用户"
#   4) get_current_active_superuser  在上面的基础上再要求管理员
# 文件末尾那些 XxxDep = Annotated[...] 是"别名":路由里写 SessionDep,
# 比写 Annotated[Session, Depends(get_db)] 短,而且全项目统一。
# ============================================================

from collections.abc import Generator
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from jwt.exceptions import InvalidTokenError
from pydantic import ValidationError
from sqlmodel import Session

from app.core import security
from app.core.config import settings
from app.core.db import engine
from app.models import TokenPayload, User


# OAuth2 密码流的安全方案对象(来自 fastapi.security)。
# 它有两个作用,一个是运行时、一个是文档:
#   1) 运行时:从请求头 "Authorization: Bearer <token>" 中抽出 token 字符串;
#      如果请求头缺失或格式不对,直接返回 401 Not authenticated。
#   2) 文档:在 /docs 页面生成右上角的 Authorize 按钮;
#      tokenUrl 告诉 Swagger 去哪个接口用账号密码换 token。
reusable_oauth2 = OAuth2PasswordBearer(
    tokenUrl=f"{settings.API_V1_STR}/login/access-token"
)


# 数据库会话依赖:每个请求开一个 Session,请求结束自动关闭。
# 用 yield 而不是 return,是因为它是"上下文"而不是"一个值":
#   - yield 之前的代码在请求处理前执行(建立连接);
#   - yield 之后的代码(退出 with 块)在响应返回后执行(关闭/归还连接);
# 即使路由里抛异常,with 也会保证连接被释放,不会泄漏。
def get_db() -> Generator[Session]:
    with Session(engine) as session:
        yield session


# 别名 1:数据库会话。
# 路由里写 session: SessionDep,等价于 session: Session = Depends(get_db)。
SessionDep = Annotated[Session, Depends(get_db)]
# 别名 2:token 字符串。
# 路由里写 token: TokenDep,框架就会自动取 Bearer token(取不到就 401)。
TokenDep = Annotated[str, Depends(reusable_oauth2)]


# 核心依赖:从 token 还原出"当前登录用户"。
# 执行顺序:取 token → 验签 + 验期 → 读出 sub(用户 id)→ 查库 → 检查账号状态。
# 任何一步不过都抛 HTTPException,请求根本到不了路由函数。
def get_current_user(session: SessionDep, token: TokenDep) -> User:
    # 解码 JWT。jwt.decode 内部会做两件事:
    #   1) 用 SECRET_KEY 验证签名 —— 证明 token 没被篡改、确实是本服务签发的;
    #   2) 检查 exp —— 过期就抛 ExpiredSignatureError(InvalidTokenError 的子类)。
    try:
        payload = jwt.decode(
            token, settings.SECRET_KEY, algorithms=[security.ALGORITHM]
        )
        # 把解出来的 payload 装进约定模型。本项目 TokenPayload 只有 sub 一个字段,
        # 值为用户 id。若 payload 结构不符合模型,Pydantic 抛 ValidationError。
        token_data = TokenPayload(**payload)
    except InvalidTokenError, ValidationError:
        # 签名错 / 已过期 / 结构不对,统一返回 403,并且故意不说明具体原因,
        # 避免给攻击者提供"是过期了还是签名错了"的信息。
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Could not validate credentials",
        )
    # 用 sub(用户 id)当主键查用户。
    # 注意:token 本身只证明"这个 id 曾经登录过",不证明"这个用户现在还在",
    # 所以必须回查数据库。
    user = session.get(User, token_data.sub)
    # token 有效但用户已被删除 → 404(这是"人没了,凭证还在"的情况)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    # 用户存在但已被停用 → 400。
    # 这一步是无状态 token 的补丁:token 发出去就收不回来,
    # 只能每次请求回查数据库,让"停用账号"立刻生效,不必等 8 天过期。
    if not user.is_active:
        raise HTTPException(status_code=400, detail="Inactive user")
    return user


# 别名 3:当前用户对象。
# 路由里写 current_user: CurrentUser,拿到的就是 User 实体,
# 认证、解码、查库这些细节全被藏进依赖里,路由只管业务。
CurrentUser = Annotated[User, Depends(get_current_user)]


# 权限依赖:在"已登录"的基础上,再要求必须是超级管理员。
# 依赖可以嵌套:执行它之前,会先执行它参数里的 get_current_user。
def get_current_active_superuser(current_user: CurrentUser) -> User:
    if not current_user.is_superuser:
        # 已认证但没权限 → 403;
        # 注意和 401 的区别:401 = 没带/带错 token,403 = 认得出你但你不许做。
        raise HTTPException(
            status_code=403, detail="The user doesn't have enough privileges"
        )
    return current_user
