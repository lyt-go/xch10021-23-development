"""校准系数领域服务。

系数必须对应仪器、测项、有效区间和一条已确认的校准记录；
启用新系数时，同仪器同测项且有效区间重叠的旧系数自动转入「已更正」，
已交付的样品回执仍保留当时实际使用的系数快照，不被改写。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.shared import fmt_num, ranges_overlap, to_float, to_int
from app.store import store


class CalibrationCoefficientService(BaseModuleService):
    MODULE = "calibration_coefficient"
    ENTITY = "校准系数"
    OPERATION_TERM = "启用系数"
    ACTION_HOLD = None
    LIST_FIELDS = ["仪器编号", "测项", "系数值", "有效下限", "有效上限", "来源校准记录", "更正说明"]
    REQUIRED_FIELDS = ["仪器编号", "测项", "系数值", "来源校准记录"]
    STATUS_ORDER = ["待启用", "生效中", "已更正", "已撤回"]
    ACTION_RULES = {"启用系数": "生效中"}
    NEGATIVE_ACTIONS = []

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        # 同一事务里读取来源校准记录做一致性校验。
        with store.edit(self.MODULE, "data_calibration"):
            return self._create_entry(values)

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        problems = self._validate(values)
        if problems:
            return None, problems
        normalized = {
            "仪器编号": str(values.get("仪器编号")).strip(),
            "测项": str(values.get("测项")).strip(),
            "系数值": fmt_num(to_float(values.get("系数值"))),
            "有效下限": self._bound(values.get("有效下限")),
            "有效上限": self._bound(values.get("有效上限")),
            "来源校准记录": to_int(values.get("来源校准记录")),
            "更正说明": str(values.get("更正说明") or "").strip(),
        }
        entry, _ = super()._create_entry(normalized)
        return entry, []

    @staticmethod
    def _bound(value: Any) -> Any:
        number = to_float(value)
        return fmt_num(number) if number is not None else ""

    def _validate(self, values: dict[str, Any]) -> list[str]:
        missing = [
            field for field in self.REQUIRED_FIELDS
            if not str(values.get(field) or "").strip()
        ]
        if missing:
            return [f"缺少必填字段：{'、'.join(missing)}"]
        problems: list[str] = []
        coefficient = to_float(values.get("系数值"))
        if coefficient is None or coefficient <= 0:
            problems.append("系数值须为正数")
        lo = to_float(values.get("有效下限"))
        hi = to_float(values.get("有效上限"))
        if str(values.get("有效下限") or "").strip() and lo is None:
            problems.append("有效下限须为数字")
        if str(values.get("有效上限") or "").strip() and hi is None:
            problems.append("有效上限须为数字")
        if lo is not None and hi is not None and lo > hi:
            problems.append("有效区间下限不能大于上限")
        record_id = to_int(values.get("来源校准记录"))
        record = store.find("data_calibration", record_id) if record_id is not None else None
        if record is None:
            problems.append("来源校准记录不存在或编号无效")
        else:
            if str(record.get("仪器编号")) != str(values.get("仪器编号")).strip():
                problems.append("系数仪器编号须与来源校准记录一致")
            if str(record.get("校准项目")) != str(values.get("测项")).strip():
                problems.append("系数测项须与来源校准记录的校准项目一致")
        return problems

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        if action == "启用系数":
            # 同一事务里核对来源校准记录并更正旧系数。
            with store.edit(self.MODULE, "data_calibration"):
                return self._enable(entry_id)
        return super().run_action(entry_id, action)

    def _enable(self, entry_id: int) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if entry.get("status") != "待启用":
            return None, f"仅待启用状态的系数可启用（当前：{entry.get('status')}）"
        record_id = to_int(entry.get("来源校准记录"))
        record = store.find("data_calibration", record_id) if record_id is not None else None
        if record is None:
            return None, "来源校准记录不存在，系数不得启用"
        if record.get("status") != "已确认":
            return None, f"来源校准记录#{record_id}未确认（当前：{record.get('status')}），系数不得启用"
        if str(record.get("仪器编号")) != str(entry.get("仪器编号")):
            return None, "系数仪器编号与来源校准记录不一致，系数不得启用"
        if str(record.get("校准项目")) != str(entry.get("测项")):
            return None, "系数测项与来源校准记录的校准项目不一致，系数不得启用"
        lo, hi = to_float(entry.get("有效下限")), to_float(entry.get("有效上限"))
        if lo is not None and hi is not None and lo > hi:
            return None, "有效区间下限不能大于上限，系数不得启用"

        # 同仪器同测项且有效区间重叠的生效中系数被本系数更正。
        superseded = 0
        for other in store.rows(self.MODULE):
            if other.get("id") == entry_id or other.get("status") != "生效中":
                continue
            if str(other.get("仪器编号")) != str(entry.get("仪器编号")):
                continue
            if str(other.get("测项")) != str(entry.get("测项")):
                continue
            if not ranges_overlap(entry, other):
                continue
            other["status"] = "已更正"
            other["pending"] = False
            other["更正说明"] = f"被系数#{entry_id}（{entry.get('系数值')}）更正"
            superseded += 1

        entry["status"] = "生效中"
        entry["pending"] = False
        entry["abnormal"] = False
        message = f"{self.ENTITY}已启用系数"
        if superseded:
            message += f"，{superseded} 份旧系数已标记更正"
        return entry, message
