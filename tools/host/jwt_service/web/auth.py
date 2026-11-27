import time
from functools import wraps

from flask import request, jsonify, redirect
from werkzeug.security import generate_password_hash, check_password_hash

from config import config

# 必须用 PyJWT（pip install PyJWT）。PyPI 上另有名为 jwt 的包，会抢占同名模块，
# 没有 encode/decode/ExpiredSignatureError，except jwt.ExpiredSignatureError 会再抛 AttributeError。
try:
    import jwt
    from jwt.exceptions import ExpiredSignatureError, InvalidTokenError
except ImportError as exc:
    raise ImportError(
        "鉴权需要 PyJWT。若误装了名为 jwt 的包，请执行: "
        "pip uninstall jwt && pip install PyJWT==2.11.0"
    ) from exc

if not callable(getattr(jwt, "encode", None)) or not callable(getattr(jwt, "decode", None)):
    raise ImportError(
        "jwt 模块不是 PyJWT。请执行: pip uninstall jwt && pip install PyJWT==2.11.0"
    )


def generate_token(username, role):
    payload = {
        "username": username,
        "role": role,
    }
    if config.JWT_ACCESS_TOKEN_EXPIRES is not None:
        payload["exp"] = int(time.time()) + config.JWT_ACCESS_TOKEN_EXPIRES
    return jwt.encode(payload, config.JWT_SECRET_KEY, algorithm="HS256")

def decode_token(token):
    try:
        return jwt.decode(token, config.JWT_SECRET_KEY, algorithms=["HS256"])
    except (ExpiredSignatureError, InvalidTokenError):
        return None
    except Exception:
        # 错误 jwt 包或缺异常类型时，按无效 token 处理，避免变成 500
        return None

def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        # 1. Try to get token from Authorization header
        token = request.headers.get("Authorization")
        
        # 2. If not in header, try to get from Cookie (for browser page loads)
        if not token:
            token = request.cookies.get("gcv5_token")
        
        is_html_request = "text/html" in request.headers.get("Accept", "")

        if not token:
            if is_html_request:
                return redirect("/login_page")
            return jsonify({"error": "Missing token"}), 401
        
        # Remove "Bearer " prefix if present
        if token.startswith("Bearer "):
            token = token[7:]
            
        payload = decode_token(token)
        if not payload:
            if is_html_request:
                return redirect("/login_page")
            return jsonify({"error": "Invalid or expired token"}), 401
            
        request.user = payload
        return f(*args, **kwargs)
    return decorated

def roles_allowed(roles):
    def decorator(f):
        @wraps(f)
        def decorated(*args, **kwargs):
            if not hasattr(request, 'user'):
                return jsonify({"error": "Login required"}), 401
            
            if request.user.get('role') not in roles:
                return jsonify({"error": f"Permission denied. Required roles: {roles}"}), 403
                
            return f(*args, **kwargs)
        return decorated
    return decorator
