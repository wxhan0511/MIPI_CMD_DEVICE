"""电源/万用表硬件控制: /power/* /meter/*."""

from __future__ import annotations

from web.auth import login_required, roles_allowed
from web.routes import api_bp
from web.routes._common import dispatch_json


@api_bp.route("/power/read", methods=["POST"])
@login_required
def power_read():
    """
    Read power value
    ---
    tags:
      - Hardware Control
    parameters:
      - name: body
        in: body
        required: true
        schema:
          type: object
          properties:
            name:
              type: string
            metric:
              type: string
              enum: [voltage, current]
    responses:
      200:
        description: Power value
        schema:
          type: object
          properties:
            name:
              type: string
            metric:
              type: string
            value:
              type: number
    """
    return dispatch_json("power.read")


@api_bp.route('/power/zero_current', methods=['POST'])
@login_required
@roles_allowed(['admin', 'operator'])
def power_zero_current():
    return dispatch_json('power.zero_current', {})


@api_bp.route("/power/read_all", methods=["POST"])
@login_required
def power_read_all():
    """
    Read all power channels
    ---
    tags:
      - Hardware Control
    responses:
      200:
        description: All power values
        schema:
          type: object
          properties:
            data:
              type: object
    """
    return dispatch_json("power.read_all", {})


@api_bp.route("/power/set", methods=["POST"])
@login_required
@roles_allowed(["admin", "operator"])
def power_set():
    """
    Set power configuration
    ---
    tags:
      - Hardware Control
    parameters:
      - name: body
        in: body
        required: true
        schema:
          type: object
          properties:
            name:
              type: string
            enabled:
              type: integer
            voltage:
              type: number
            limit:
              type: number
    responses:
      200:
        description: Set successful
    """
    return dispatch_json("power.set")


@api_bp.route("/meter/read", methods=["POST"])
@login_required
def meter_read():
    """
    Read meter value
    ---
    tags:
      - Hardware Control
    parameters:
      - name: body
        in: body
        required: true
        schema:
          type: object
          properties:
            metric:
              type: string
              enum: [voltage, resistance, diode, freq]
            pin:
              type: string
            pin_p:
              type: string
            pin_n:
              type: string
            ref_vol:
              type: number
              description: Frequency signal high level in mV (threshold is half)
              example: 3300
            te:
              type: integer
              enum: [1, 2]
              description: Frequency input TE1 or TE2
    responses:
      200:
        description: Meter value
        schema:
          type: object
          properties:
            metric:
              type: string
            value:
              type: number
    """
    return dispatch_json("meter.read")


@api_bp.route("/meter/set", methods=["POST"])
@login_required
@roles_allowed(["admin", "operator"])
def meter_set():
    """
    Set meter configuration
    ---
    tags:
      - Hardware Control
    parameters:
      - name: body
        in: body
        required: true
        schema:
          type: object
          properties:
            metric:
              type: string
              enum: [freq]
            value:
              type: number
    responses:
      200:
        description: Set successful
    """
    return dispatch_json("meter.set")
