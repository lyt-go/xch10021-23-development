"""数据校准领域服务：撤回校准时联动失效系数、查询受影响样品并发出待复校事项。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class DataCalibrationService(BaseModuleService):
    MODULE = "data_calibration"
    ENTITY = "校准记录"
    OPERATION_TERM = "执行校准"
    ACTION_HOLD = None
    LIST_FIELDS = ["仪器编号", "校准项目", "标准值", "实测值", "偏差分析", "校准人", "校准日期", "备注说明"]
    REQUIRED_FIELDS = ["仪器编号", "校准项目", "标准值"]
    STATUS_ORDER = ["待校准", "已校准", "已确认", "不合格"]
    ACTION_RULES = {"执行校准": "已校准", "确认结果": "已确认", "标记不合格": "不合格", "撤回校准": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回校准"]

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        if action == "撤回校准":
            # 同一事务内联动校准系数、样品回执与复校事项，避免中间状态。
            with store.edit(self.MODULE, "calibration_coefficient", "sample_upload", "recalibration_task"):
                return self._withdraw(entry_id)
        return super().run_action(entry_id, action)

    def _withdraw(self, entry_id: int) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if entry.get("status") == "已撤回":
            return None, f"{self.ENTITY} {entry_id} 已撤回，请勿重复操作"
        entry["status"] = "已撤回"
        entry["pending"] = False
        entry["abnormal"] = True

        # 1) 以本记录为来源的系数全部失效。
        coefficients = [
            row for row in store.rows("calibration_coefficient")
            if str(row.get("来源校准记录")) == str(entry_id) and row.get("status") != "已撤回"
        ]
        for row in coefficients:
            row["status"] = "已撤回"
            row["pending"] = False
            row["abnormal"] = True
            row["更正说明"] = f"来源校准记录#{entry_id}已撤回"
        coefficient_ids = {str(row.get("id")) for row in coefficients}

        # 2) 查询用了这些系数、尚未复校的样品回执，转入待复校。
        affected = [
            row for row in store.rows("sample_upload")
            if str(row.get("系数编号")) in coefficient_ids and row.get("status") == "已上传"
        ]

        # 3) 为每笔受影响回执发出待复校事项；事项独立保存，
        #    校准记录后续更新（重新校准、新系数启用）不影响原事项查询。
        tasks = store.rows("recalibration_task")
        open_receipts = {
            str(task.get("受影响回执")) for task in tasks if task.get("status") == "待复校"
        }
        issued = 0
        for upload in affected:
            receipt = str(upload.get("回执号"))
            if receipt in open_receipts:
                continue
            upload["status"] = "待复校"
            upload["pending"] = True
            task_id = max((int(task.get("id", 0)) for task in tasks), default=0) + 1
            tasks.append({
                "id": task_id,
                "status": "待复校",
                "pending": True,
                "abnormal": False,
                "事项编号": f"RECAL-{task_id:04d}",
                "样品编号": upload.get("样品编号"),
                "测项": upload.get("测项"),
                "仪器编号": upload.get("仪器编号"),
                "受影响回执": upload.get("回执号"),
                "原系数值": upload.get("系数值"),
                "原报告值": upload.get("报告值"),
                "撤回校准记录": entry_id,
                "产生原因": f"校准记录#{entry_id}撤回",
                "复校回执": "",
            })
            open_receipts.add(receipt)
            issued += 1
        return entry, (
            f"校准记录已撤回：{len(coefficients)} 份关联系数失效，"
            f"{issued} 份受影响样品回执转入待复校并发出复校事项"
        )
