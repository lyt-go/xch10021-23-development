#!/usr/bin/env python3
"""校准系数采样追溯的端到端核对脚本（仅依赖标准库，对运行中的服务发请求）。

核对场景：
1. 系数对应仪器、测项、有效区间和已确认的校准记录；
2. S7 原值 20 同一测项两次上传，系数从 1.02 更正为 1.08，
   回执分别给出 20.4 与 21.6，且第一笔回执不被改写；
3. 另一测项录同样值、区间外取值、指定不适用系数都被拦截；
4. 撤回校准记录后服务端查出受影响样品并发出待复校事项；
5. 校准记录更新（新记录 + 新系数）后原事项仍可查；
6. 复校上传引用原回执，事项转已复校，原回执快照不变。

用法：python3 tests/traceability_check.py [base_url]
"""
from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8010"

FAILURES: list[str] = []
CHECKS = [0]


def call(method: str, path: str, payload: dict | None = None) -> dict:
    body = json.dumps(payload).encode() if payload is not None else None
    request = urllib.request.Request(
        BASE + path, data=body, method=method,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as error:
        return json.loads(error.read())


def check(label: str, condition: bool, detail: str = "") -> None:
    CHECKS[0] += 1
    if condition:
        print(f"  PASS {label}")
    else:
        print(f"  FAIL {label} {detail}")
        FAILURES.append(label)


def create(module: str, values: dict) -> dict:
    return call("POST", f"/api/{module}", {"values": values})


def action(module: str, entry_id: int, name: str) -> dict:
    return call("POST", f"/api/{module}/{entry_id}/actions", {"action": name})


def get(module: str, entry_id: int) -> dict:
    return call("GET", f"/api/{module}/{entry_id}")


def list_all(module: str) -> list[dict]:
    return call("GET", f"/api/{module}?size=200")["items"]


print("== 0. 服务健康 ==")
health = call("GET", "/api/health")
check("服务健康", health.get("ok") is True, str(health))

print("== 1. 建立已确认校准记录（系数凭据来源） ==")
cal = create("data_calibration", {
    "仪器编号": "INST-01", "校准项目": "溶解氧", "标准值": "10",
    "实测值": "9.8", "偏差分析": "偏差2%", "校准人": "张三", "校准日期": "2026-11-01",
})
cal_id = cal["entry"]["id"]
check("校准记录登记", cal["ok"] is True)
check("执行校准", action("data_calibration", cal_id, "执行校准")["ok"] is True)
check("确认结果", action("data_calibration", cal_id, "确认结果")["ok"] is True)
check("校准记录已确认", get("data_calibration", cal_id)["status"] == "已确认")

print("== 2. 系数必须对应已确认校准记录与一致仪器/测项 ==")
bad_item = create("calibration_coefficient", {
    "仪器编号": "INST-01", "测项": "盐度", "系数值": "1.02",
    "有效下限": "0", "有效上限": "100", "来源校准记录": str(cal_id),
})
check("测项与校准记录不一致被拒", bad_item["ok"] is False, bad_item["message"])
bad_ref = create("calibration_coefficient", {
    "仪器编号": "INST-01", "测项": "溶解氧", "系数值": "1.02",
    "有效下限": "0", "有效上限": "100", "来源校准记录": "9999",
})
check("来源校准记录不存在被拒", bad_ref["ok"] is False, bad_ref["message"])
seed_pending = action("calibration_coefficient", 2, "启用系数")
check("来源记录未确认不得启用", seed_pending["ok"] is False and "未确认" in seed_pending["message"],
      seed_pending["message"])

print("== 3. 系数 1.02 生效，S7 第一笔上传 ==")
coef_a = create("calibration_coefficient", {
    "仪器编号": "INST-01", "测项": "溶解氧", "系数值": "1.02",
    "有效下限": "0", "有效上限": "100", "来源校准记录": str(cal_id),
})
coef_a_id = coef_a["entry"]["id"]
check("系数1.02登记", coef_a["ok"] is True, coef_a["message"])
early_upload = create("sample_upload", {
    "样品编号": "S7", "仪器编号": "INST-01", "测项": "溶解氧", "原始值": "20",
})
check("系数未启用时上传被拒", early_upload["ok"] is False, early_upload["message"])
check("启用系数1.02", action("calibration_coefficient", coef_a_id, "启用系数")["ok"] is True)

up1 = create("sample_upload", {
    "样品编号": "S7", "仪器编号": "INST-01", "测项": "溶解氧", "原始值": "20",
})
check("S7第一笔上传成功", up1["ok"] is True, up1["message"])
r1 = up1["entry"]
check("回执1系数1.02", r1["系数值"] == 1.02, str(r1))
check("回执1报告值20.4", r1["报告值"] == 20.4, str(r1))
check("回执1带来源校准记录", r1["来源校准记录"] == cal_id, str(r1))
check("回执1带系数编号", r1["系数编号"] == coef_a_id, str(r1))
receipt1 = r1["回执号"]

print("== 4. 系数更正 1.02 -> 1.08，S7 第二笔上传 ==")
coef_b = create("calibration_coefficient", {
    "仪器编号": "INST-01", "测项": "溶解氧", "系数值": "1.08",
    "有效下限": "0", "有效上限": "100", "来源校准记录": str(cal_id),
})
coef_b_id = coef_b["entry"]["id"]
enable_b = action("calibration_coefficient", coef_b_id, "启用系数")
check("启用系数1.08", enable_b["ok"] is True, enable_b["message"])
old_coef = get("calibration_coefficient", coef_a_id)
check("旧系数转已更正", old_coef["status"] == "已更正", str(old_coef))
check("旧系数值仍1.02", old_coef["系数值"] == 1.02, str(old_coef))

up2 = create("sample_upload", {
    "样品编号": "S7", "仪器编号": "INST-01", "测项": "溶解氧", "原始值": "20",
})
r2 = up2["entry"]
check("回执2系数1.08", r2["系数值"] == 1.08, str(r2))
check("回执2报告值21.6", r2["报告值"] == 21.6, str(r2))
receipt2 = r2["回执号"]

print("== 5. 已交付回执不被改写（重开第一次上传） ==")
again1 = get("sample_upload", r1["id"])
check("回执1仍是1.02", again1["系数值"] == 1.02, str(again1))
check("回执1仍是20.4", again1["报告值"] == 20.4, str(again1))
check("回执1原始值仍是20", again1["原始值"] == 20, str(again1))

print("== 6. 不符合适用范围的系数不会误入 ==")
other_item = create("sample_upload", {
    "样品编号": "S7", "仪器编号": "INST-01", "测项": "盐度", "原始值": "20",
})
check("另一测项录同样值被拒", other_item["ok"] is False and "无适用" in other_item["message"],
      other_item["message"])
out_of_range = create("sample_upload", {
    "样品编号": "S7", "仪器编号": "INST-01", "测项": "溶解氧", "原始值": "150",
})
check("超出有效区间被拒", out_of_range["ok"] is False, out_of_range["message"])
wrong_coef = create("sample_upload", {
    "样品编号": "S7", "仪器编号": "INST-01", "测项": "溶解氧", "原始值": "20",
    "指定系数": "1",
})
check("指定他测项系数被拒", wrong_coef["ok"] is False and "不适用" in wrong_coef["message"],
      wrong_coef["message"])
right_coef = create("sample_upload", {
    "样品编号": "S8", "仪器编号": "INST-01", "测项": "溶解氧", "原始值": "20",
    "指定系数": str(coef_b_id),
})
check("指定适用系数可上传", right_coef["ok"] is True and right_coef["entry"]["报告值"] == 21.6,
      str(right_coef))
receipt3 = right_coef["entry"]["回执号"]
reopened = get("sample_upload", r1["id"])
check("重开回执1仍未被改写", reopened["系数值"] == 1.02 and reopened["报告值"] == 20.4, str(reopened))

print("== 7. 撤回校准记录：关联样品转待复校并发出事项 ==")
withdraw = action("data_calibration", cal_id, "撤回校准")
check("撤回校准成功", withdraw["ok"] is True, withdraw["message"])
check("撤回后状态", get("data_calibration", cal_id)["status"] == "已撤回")
check("系数A已撤回", get("calibration_coefficient", coef_a_id)["status"] == "已撤回")
check("系数B已撤回", get("calibration_coefficient", coef_b_id)["status"] == "已撤回")
check("回执1转待复校", get("sample_upload", r1["id"])["status"] == "待复校")
check("回执2转待复校", get("sample_upload", r2["id"])["status"] == "待复校")
check("回执2快照仍21.6", get("sample_upload", r2["id"])["报告值"] == 21.6)
tasks = list_all("recalibration_task")
mine = [t for t in tasks if t["撤回校准记录"] == cal_id]
check("发出3项待复校事项（S7两笔+S8一笔）", len(mine) == 3 and all(t["status"] == "待复校" for t in mine), str(mine))
check("事项记录原系数与原报告值",
      {t["受影响回执"]: (t["原系数值"], t["原报告值"]) for t in mine}
      == {receipt1: (1.02, 20.4), receipt2: (1.08, 21.6), receipt3: (1.08, 21.6)}, str(mine))
check("重复撤回被拒", action("data_calibration", cal_id, "撤回校准")["ok"] is False)
no_coef_now = create("sample_upload", {
    "样品编号": "S7", "仪器编号": "INST-01", "测项": "溶解氧", "原始值": "20",
})
check("撤回后无适用系数上传被拒", no_coef_now["ok"] is False, no_coef_now["message"])

print("== 8. 校准记录更新后原事项仍可查 ==")
cal2 = create("data_calibration", {
    "仪器编号": "INST-01", "校准项目": "溶解氧", "标准值": "10",
    "实测值": "9.9", "校准人": "李四", "校准日期": "2026-11-15",
})
cal2_id = cal2["entry"]["id"]
action("data_calibration", cal2_id, "执行校准")
action("data_calibration", cal2_id, "确认结果")
coef_c = create("calibration_coefficient", {
    "仪器编号": "INST-01", "测项": "溶解氧", "系数值": "1.05",
    "有效下限": "0", "有效上限": "100", "来源校准记录": str(cal2_id),
})
coef_c_id = coef_c["entry"]["id"]
check("新系数1.05启用", action("calibration_coefficient", coef_c_id, "启用系数")["ok"] is True)
tasks_after = list_all("recalibration_task")
mine_after = [t for t in tasks_after if t["撤回校准记录"] == cal_id]
check("原事项仍可查且仍待复校",
      len(mine_after) == 3 and all(t["status"] == "待复校" for t in mine_after), str(mine_after))

print("== 9. 复校：引用原回执另开新回执 ==")
re_do = create("sample_upload", {
    "样品编号": "S7", "仪器编号": "INST-01", "测项": "溶解氧", "原始值": "20",
    "原回执号": receipt1,
})
check("复校上传成功", re_do["ok"] is True, re_do["message"])
r3 = re_do["entry"]
check("复校回执用新系数1.05", r3["系数值"] == 1.05, str(r3))
check("复校报告值21", r3["报告值"] == 21, str(r3))
check("复校回执记录原回执号", r3["原回执号"] == receipt1, str(r3))
done1 = get("sample_upload", r1["id"])
check("原回执转已复校", done1["status"] == "已复校", str(done1))
check("原回执快照仍1.02/20.4", done1["系数值"] == 1.02 and done1["报告值"] == 20.4, str(done1))
task1 = next(t for t in list_all("recalibration_task") if t["受影响回执"] == receipt1)
check("事项转已复校并记复校回执", task1["status"] == "已复校" and task1["复校回执"] == r3["回执号"],
      str(task1))
task2 = next(t for t in list_all("recalibration_task") if t["受影响回执"] == receipt2)
check("另一事项仍待复校", task2["status"] == "待复校", str(task2))
again = create("sample_upload", {
    "样品编号": "S7", "仪器编号": "INST-01", "测项": "溶解氧", "原始值": "20",
    "原回执号": receipt1,
})
check("重复复校同一回执被拒", again["ok"] is False, again["message"])
mismatch = create("sample_upload", {
    "样品编号": "S7X", "仪器编号": "INST-01", "测项": "溶解氧", "原始值": "20",
    "原回执号": receipt2,
})
check("复校样品编号不一致被拒", mismatch["ok"] is False, mismatch["message"])

print("== 10. 列表接口可查 ==")
check("系数列表", len(list_all("calibration_coefficient")) >= 3)
check("上传列表", len(list_all("sample_upload")) >= 4)
check("事项列表", len(list_all("recalibration_task")) == 3)

print(f"\n共 {CHECKS[0]} 项核对，失败 {len(FAILURES)} 项")
if FAILURES:
    print("失败项：", "；".join(FAILURES))
    sys.exit(1)
print("全部通过")
