# ============================================================
# login.py —— 登录 / 验证 token / 密码重置相关路由
# ------------------------------------------------------------
# 本文件是"认证入口",提供 5 个接口:
#   POST /login/access-token                用邮箱+密码换 JWT(核心)
#   POST /login/test-token                  验证当前 token 是否有效
#   POST /password-recovery/{email}         给用户邮箱发重置密码邮件
#   POST /reset-password/                   用邮件里的 token 重置密码
#   POST /password-recovery-html-content/{email}  管理员预览重置邮件 HTML
# 注意分工:本文件只负责"签发凭证";校验凭证的代码在 api/deps.py。
# 实际完整路径前面还有 /api/v1 前缀,由 main.py 的 include_router 加上。
# ============================================================

from datetime import timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import HTMLResponse
from fastapi.security import OAuth2PasswordRequestForm

from app import crud
from app.api.deps import CurrentUser, SessionDep, get_current_active_superuser
from app.core import security
from app.core.config import settings
from app.models import Message, NewPassword, Token, UserPublic, UserUpdate
from app.utils import (
    generate_password_reset_token,
    generate_reset_password_email,
    send_email,
    verify_password_reset_token,
)

# 每个 routes 文件都建一个 router,最后在 main.py 里统一挂载。
# tags=["login"] 只影响 Swagger 页面的分组标题,不影响路径。
router = APIRouter(tags=["login"])


# ── ① 登录:用邮箱 + 密码换 access token ──────────────────────
# 这是 OAuth2「密码模式」的核心:
#   客户端用表单 POST username/password → 服务端验证 → 返回 access_token。
# 几个关键选择:
#   * 返回注解 -> Token:FastAPI 会把它当响应模型,所以 Swagger 里能看到
#     {access_token, token_type} 的结构;token_type 默认 "bearer"。
#   * 参数用 OAuth2PasswordRequestForm 而不是自定义模型:OAuth2 规范要求
#     登录请求是 application/x-www-form-urlencoded 表单,这个类负责解析,
#     字段固定为 username / password / grant_type 等。
#     规范只认 "username" 这个名字,所以本项目把"邮箱"塞进了它,
#     下面 form_data.username 实际就是邮箱。
@router.post("/login/access-token")
def login_access_token(
    session: SessionDep, form_data: Annotated[OAuth2PasswordRequestForm, Depends()]
) -> Token:
    """
    OAuth2 compatible token login, get an access token for future requests
    """
    # 校验"邮箱 + 明文密码":crud.authenticate 先按邮箱查用户,
    # 再用 pwdlib 比对 bcrypt/argon2 哈希。
    # 返回 None 表示"邮箱不存在"或"密码错误"——两者故意不区分,
    # 否则攻击者能从响应差异判断某个邮箱是否注册过(邮箱枚举)。
    user = crud.authenticate(
        session=session, email=form_data.username, password=form_data.password
    )
    if not user:
        # 用 400 而不是 401:"登录参数不对"属于请求内容问题;
        # 401 留给"请求没带 token",两种失败要能区分开。
        raise HTTPException(status_code=400, detail="Incorrect email or password")
    elif not user.is_active:
        # 已停用的账号不允许登录。注意 deps.py 里每次请求还会再查一次,
        # 这里是"入口拦截",那里是"后续拦截",双保险。
        raise HTTPException(status_code=400, detail="Inactive user")
    # 过期时间取配置:ACCESS_TOKEN_EXPIRE_MINUTES = 60 * 24 * 8 = 8 天
    access_token_expires = timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    # 签发 JWT:payload = {"exp": 过期时间戳, "sub": 用户 id},
    # 用 SECRET_KEY 做 HS256 签名。响应里 token_type 自动为 "bearer"。
    return Token(
        access_token=security.create_access_token(
            user.id, expires_delta=access_token_expires
        )
    )


# ── ② 测试 token:最小可用受保护接口 ─────────────────────────
# 这个函数体几乎什么都没做,但它是理解依赖注入最好的例子:
# 只要参数里有 current_user: CurrentUser,FastAPI 就会先执行 get_current_user。
# token 缺失 → 401;token 无效 → 403;用户不在 → 404;已停用 → 400。
# 能执行到 return,就说明整条认证链都通过了。
# response_model=UserPublic:只输出安全字段,绝不返回 hashed_password。
@router.post("/login/test-token", response_model=UserPublic)
def test_token(current_user: CurrentUser) -> Any:
    """
    Test access token
    """
    return current_user


# ── ③ 找回密码:发送重置邮件 ────────────────────────────────
# 流程:用户输入邮箱 → 生成一次性 token → 发一封带链接的邮件。
# 安全要点:无论邮箱是否存在,都返回同一句话。
# 否则攻击者可以拿一批邮箱逐个请求,靠"是否报错"探测哪些注册过。
# 细节:{email} 是路径参数(不是查询参数),类型写 str 就表示不做邮箱格式校验。
@router.post("/password-recovery/{email}")
def recover_password(email: str, session: SessionDep) -> Message:
    """
    Password Recovery
    """
    user = crud.get_user_by_email(session=session, email=email)

    # Always return the same response to prevent email enumeration attacks
    # Only send email if user actually exists
    if user:
        # 生成重置 token:JWT,payload = {exp, nbf, sub=邮箱},有效期 48 小时。
        # 注意它和登录 token 用同一把密钥,但 sub 存的是邮箱而不是用户 id,
        # 所以两种 token 不能互相冒用。
        password_reset_token = generate_password_reset_token(email=email)
        # 渲染邮件模板,链接形如 http://localhost:5173/reset-password?token=...
        # 这是"前端"路由,不是本文件里的 POST /reset-password/。
        email_data = generate_reset_password_email(
            email_to=user.email, email=email, token=password_reset_token
        )
        # 真正发 SMTP 邮件。需要 .env 里配 SMTP_HOST 等,
        # 否则 send_email 里的 assert settings.emails_enabled 会失败。
        send_email(
            email_to=user.email,
            subject=email_data.subject,
            html_content=email_data.html_content,
        )
    # 用户存在与否,对外都是这一句,看不出差别。
    return Message(
        message="If that email is registered, we sent a password recovery link"
    )


# ── ④ 重置密码:用邮件里的 token 设置新密码 ─────────────────
# 这是"公开接口"(不带 CurrentUser),因为用户忘了密码,登录不进不来。
# 它唯一的凭证就是邮件里那个一次性 JWT。
# 注意路径结尾的斜杠:/reset-password/ 与 /reset-password 在 FastAPI 里
# 会被当成不同路径,缺了斜杠会触发 307 重定向。
@router.post("/reset-password/")
def reset_password(session: SessionDep, body: NewPassword) -> Message:
    """
    Reset password
    """
    # 解码重置 token,取出 sub(邮箱)。
    # token 被篡改、过期、或不是本服务签发,都会返回 None。
    email = verify_password_reset_token(token=body.token)
    if not email:
        raise HTTPException(status_code=400, detail="Invalid token")
    user = crud.get_user_by_email(session=session, email=email)
    if not user:
        # 故意和"token 无效"用同样的文案,不暴露"这个邮箱到底存不存在"。
        raise HTTPException(status_code=400, detail="Invalid token")
    elif not user.is_active:
        # 停用账号连重置密码都不允许
        raise HTTPException(status_code=400, detail="Inactive user")
    # 只传 password 一个字段,属于"部分更新":
    # UserUpdate 里其他字段默认 None,crud.update_user 用 exclude_unset 只改传了的。
    # 新密码会在 crud 层被重新哈希,不会明文落库。
    user_in_update = UserUpdate(password=body.new_password)
    crud.update_user(
        session=session,
        db_user=user,
        user_in=user_in_update,
    )
    return Message(message="Password updated successfully")


# ── ⑤ 管理员预览重置邮件 HTML ──────────────────────────────
# 用途:开发/运营想看模板长什么样,又不想真发一封邮件。
# 权限:dependencies=[Depends(get_current_active_superuser)] 表示
# "先执行这个依赖",不是管理员直接 403,函数体根本不会执行。
# 这是路由级依赖:它不接收返回值,只做校验。
# response_class=HTMLResponse 让 Swagger 知道返回 HTML 而不是 JSON。
@router.post(
    "/password-recovery-html-content/{email}",
    dependencies=[Depends(get_current_active_superuser)],
    response_class=HTMLResponse,
)
def recover_password_html_content(email: str, session: SessionDep) -> Any:
    """
    HTML Content for Password Recovery
    """
    user = crud.get_user_by_email(session=session, email=email)

    # 与 ③ 不同,这里可以放心返回 404:
    # 调用者已经是管理员,不存在"被外人拿来枚举邮箱"的问题。
    if not user:
        raise HTTPException(
            status_code=404,
            detail="The user with this username does not exist in the system.",
        )
    password_reset_token = generate_password_reset_token(email=email)
    email_data = generate_reset_password_email(
        email_to=user.email, email=email, token=password_reset_token
    )

    # 直接把渲染好的 HTML 返回,浏览器/Swagger 里能预览邮件效果。
    # 小瑕疵:headers 的键写成了 "subject:"(引号里多了个冒号),
    # 标准写法应是 "subject"。不影响功能,但严格说是个笔误。
    return HTMLResponse(
        content=email_data.html_content, headers={"subject:": email_data.subject}
    )
