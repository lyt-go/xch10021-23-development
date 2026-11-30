"""水样上传领域服务。

上传时按仪器、测项、有效区间匹配「生效中」且来源校准记录已确认的系数；
回执（本记录）保存原始值、实际使用的系数和报告值，交付后这三项快照不再改写，
后续系数更正、校准撤回或复校只会产生新记录或流转状态。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.shared import fmt_num, in_range, to_float, to_int
from app.store import store

# 回执快照字段：交付后任何调整都不得改写。
RECEIPT_FIELDS = ("原始值", "系数值", "报告值", "回执号", "系数编号", "来源校准记录")


class SampleUploadService(BaseModuleService):
    MODULE = "sample_upload"
    ENTITY = "水样上传"
    OPERATION_TERM = "上传水样"
    ACTION_HOLD = None
    LIST_FIELDS = ["样品编号", "仪器编号", "测项", "原始值", "系数值", "报告值",
                   "回执号", "系数编号", "来源校准记录", "原回执号", "备注说明"]
    REQUIRED_FIELDS = ["样品编号", "仪器编号", "测项", "原始值"]
    STATUS_ORDER = ["已上传", "待复校", "已复校"]
    ACTION_RULES: dict[str, str] = {}
    NEGATIVE_ACTIONS: list[str] = []

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        # 同一事务内：读取系数与校准记录做匹配，复校时回写原回执状态与复校事项。
        with store.edit(self.MODULE, "calibration_coefficient", "data_calibration", "recalibration_task"):
            return self._create_entry(values)

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        missing = [
            field for field in self.REQUIRED_FIELDS
            if not str(values.get(field) or "").strip()
        ]
        if missing:
            return None, [f"缺少必填字段：{'、'.join(missing)}"]
        raw = to_float(values.get("原始值"))
        if raw is None:
            return None, ["原始值须为数字"]
        coefficient, problem = self._applicable_coefficient(values, raw)
        if problem:
            return None, [problem]
        reported = fmt_num(round(raw * float(coefficient["系数值"]), 6))

        rows = store.rows(self.MODULE)
        new_id = max((int(row.get("id", 0)) for row in rows), default=0) + 1
        entry = {
            "id": new_id,
            "样品编号": str(values.get("样品编号")).strip(),
            "仪器编号": str(values.get("仪器编号")).strip(),
            "测项": str(values.get("测项")).strip(),
            "原始值": fmt_num(raw),
            "系数值": coefficient["系数值"],
            "报告值": reported,
            "回执号": f"RCPT-{new_id:04d}",
            "系数编号": coefficient["id"],
            "来源校准记录": coefficient.get("来源校准记录"),
            "原回执号": str(values.get("原回执号") or "").strip(),
            "备注说明": str(values.get("备注说明") or "").strip(),
            "status": "已上传",
            "pending": False,
            "abnormal": False,
        }
        if entry["原回执号"]:
            problem = self._close_recalibration(entry, rows)
            if problem:
                return None, [problem]
        rows.append(entry)
        return entry, []

    def _applicable_coefficient(
        self, values: dict[str, Any], raw: float
    ) -> tuple[dict[str, Any] | None, str | None]:
        """按仪器、测项、有效区间和已确认校准记录挑选生效中的系数。"""
        instrument = str(values.get("仪器编号")).strip()
        item = str(values.get("测项")).strip()
        candidates = []
        for row in store.rows("calibration_coefficient"):
            if row.get("status") != "生效中":
                continue
            if str(row.get("仪器编号")) != instrument or str(row.get("测项")) != item:
                continue
            if not in_range(raw, row):
                continue
            record = store.find("data_calibration", to_int(row.get("来源校准记录")))
            if record is None or record.get("status") != "已确认":
                continue
            candidates.append(row)
        specified = str(values.get("指定系数") or "").strip()
        if specified:
            specified_id = to_int(specified)
            match = next((row for row in candidates if row.get("id") == specified_id), None)
            if match is None:
                return None, (
                    f"指定系数#{specified}不适用于本笔上传"
                    "（仪器/测项/有效区间不符、未生效或来源校准记录未确认）"
                )
            return match, None
        if not candidates:
            return None, (
                "无适用的校准系数：需存在生效中、仪器与测项一致、"
                "有效区间覆盖原始值且来源校准记录已确认的系数"
            )
        candidates.sort(key=lambda row: int(row.get("id", 0)), reverse=True)
        return candidates[0], None

    def _close_recalibration(self, entry: dict[str, Any], rows: list[dict[str, Any]]) -> str | None:
        """复校上传：核对原回执后流转其状态并销掉对应待复校事项。

        只改状态与事项，原回执的原始值、系数值、报告值等快照保持不动。
        """
        original = next(
            (row for row in rows if str(row.get("回执号")) == entry["原回执号"]), None
        )
        if original is None:
            return f"原回执号 {entry['原回执号']} 不存在，无法复校"
        if original.get("status") == "已复校":
            return f"原回执 {entry['原回执号']} 已完成复校，请引用最新回执"
        if str(original.get("样品编号")) != entry["样品编号"] or str(original.get("测项")) != entry["测项"]:
            return "复校上传的样品编号与测项须与原回执一致"
        original["status"] = "已复校"
        original["pending"] = False
        for task in store.rows("recalibration_task"):
            if str(task.get("受影响回执")) == entry["原回执号"] and task.get("status") == "待复校":
                task["status"] = "已复校"
                task["pending"] = False
                task["复校回执"] = entry["回执号"]
        return None
