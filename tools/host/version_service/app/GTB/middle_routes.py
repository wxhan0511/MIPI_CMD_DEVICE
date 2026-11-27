"""Middle board 1/2 update APIs under the existing authenticated GTB blueprint."""
from flask import jsonify, request
from core.dispatchers._base import ROLES_USER
from web.auth import login_required, roles_allowed
from .routes import gtb_bp
from .middle_board import manager


@gtb_bp.route('/middle/<int:target>/status')
@login_required
def middle_status(target):
    try:
        return jsonify(manager.state(target))
    except ValueError as exc:
        return jsonify(error=str(exc)), 400


@gtb_bp.route('/middle/<int:target>/upload', methods=['POST'])
@login_required
@roles_allowed(ROLES_USER)
def middle_upload(target):
    try:
        if request.content_length and request.content_length > 540000:
            return jsonify(error='上传包过大'), 413
        binary = request.files.get('binary')
        if binary is None:
            raise ValueError('请选择单个BIN固件')
        return jsonify(manager.save_package(target, binary.stream))
    except (ValueError, OSError) as exc:
        return jsonify(error=str(exc)), 400


def begin(target, probe):
    try:
        from web.routes.update import idle_required
        from core.power_board_update import get_power_board_updater
        idle_required()
        if get_power_board_updater().get_state()['running']:
            raise RuntimeError('电源板正在升级，请完成后再操作中间板')
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            raise ValueError('请求必须是JSON对象')
        manager.start(target, body.get('package_id'), probe=probe, mode=body.get('mode', 'app'))
        return jsonify(message='中间板%d%s已启动' % (target, '查询' if probe else '升级')), 202
    except (ValueError, OSError) as exc:
        return jsonify(error=str(exc)), 400
    except RuntimeError as exc:
        return jsonify(error=str(exc)), 409


@gtb_bp.route('/middle/<int:target>/probe', methods=['POST'])
@login_required
@roles_allowed(ROLES_USER)
def middle_probe(target):
    return begin(target, True)


@gtb_bp.route('/middle/<int:target>/start', methods=['POST'])
@login_required
@roles_allowed(ROLES_USER)
def middle_start(target):
    return begin(target, False)
