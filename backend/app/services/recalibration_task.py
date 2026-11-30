"""复校事项领域服务：事项由校准撤回时服务端自动发出，不接受手工登记与流转。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService


class RecalibrationTaskService(BaseModuleService):
    MODULE = "recalibration_task"
    ENTITY = "复校事项"
    OPERATION_TERM = "复校"
    ACTION_HOLD = None
    LIST_FIELDS = ["事项编号", "样品编号", "测项", "仪器编号", "受影响回执",
                   "原系数值", "原报告值", "撤回校准记录", "产生原因", "复校回执"]
    REQUIRED_FIELDS: list[str] = []
    STATUS_ORDER = ["待复校", "已复校"]
    ACTION_RULES: dict[str, str] = {}
    NEGATIVE_ACTIONS: list[str] = []

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        return None, ["复校事项由数据校准撤回时自动发出，不接受手工登记"]
