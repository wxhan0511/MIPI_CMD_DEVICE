"""鉴权路由: /login /logout."""

from __future__ import annotations

from flask import jsonify, make_response, request

from config import config
from core.logger import logger
from web.auth import (
    check_password_hash,
    generate_password_hash,
    generate_token,
)
from web.extensions import get_dispatcher
from web.routes import api_bp


@api_bp.route("/login", methods=["POST"])
def login():
    """
    User login
    ---
    tags:
      - Auth
    parameters:
      - name: body
        in: body
        required: true
        schema:
          type: object
          properties:
            username:
              type: string
            password:
              type: string
    responses:
      200:
        description: Login successful
        schema:
          type: object
          properties:
            token:
              type: string
            user:
              type: object
      401:
        description: Invalid credentials
    """
    try:
        body = request.get_json()
        username = body.get("username")
        password = body.get("password")

        if not username or not password:
            return jsonify({"error": "Missing username or password"}), 400

        dispatcher = get_dispatcher()
        user = dispatcher.lua_engine.persistence.get_user(username)

        # 首次启动且无用户时, admin/admin 自动创建默认 admin
        if not user and username == "admin" and password == "admin":
            hashed = generate_password_hash("admin")
            dispatcher.lua_engine.persistence.add_user("admin", hashed, "admin")
            user = dispatcher.lua_engine.persistence.get_user("admin")

        if not user or not check_password_hash(user["password_hash"], password):
            return jsonify({"error": "Invalid username or password"}), 401

        token = generate_token(user["username"], user["role"])

        resp = make_response(jsonify({
            "token": token,
            "user": {
                "username": user["username"],
                "role": user["role"],
            },
        }))
        # Browsers require a finite cookie lifetime even for non-expiring JWTs.
        cookie_age = config.JWT_ACCESS_TOKEN_EXPIRES
        if cookie_age is None:
            cookie_age = 400 * 24 * 60 * 60
        resp.set_cookie("gcv5_token", token, httponly=True, max_age=cookie_age)
        return resp
    except Exception as e:
        logger.exception("Login failed")
        return jsonify({"error": str(e)}), 500


@api_bp.route("/logout", methods=["POST"])
def logout():
    """
    User logout
    ---
    tags:
      - Auth
    responses:
      200:
        description: Logout successful
    """
    resp = make_response(jsonify({"success": True}))
    resp.delete_cookie("gcv5_token")
    return resp
