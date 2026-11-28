










from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.db import 连接, 预置目录
from app.seed import 确保结构, 现在

router = APIRouter()

默认口径 = "阻塞"
合法口径 = {"阻塞", "跳过"}
_口径别名 = {
    "block": "阻塞",
    "blocking": "阻塞",
    "stop": "阻塞",
    "阻塞": "阻塞",
    "跳过": "跳过",
    "skip": "跳过",
    "skipped": "跳过",
    "continue": "跳过",
}




_锁们: dict[str, threading.RLock] = {}
_锁们锁 = threading.Lock()


def 设备锁(键: str) -> threading.RLock:
    with _锁们锁:
        lk = _锁们.get(键)
        if lk is None:
            lk = threading.RLock()
            _锁们[键] = lk
        return lk


@contextmanager
def 设备事务(键: str, 超时: float = 25.0):
    """获取设备串行锁并开启 BEGIN IMMEDIATE 写事务；任何异常都失败闭回滚。"""
    lk = 设备锁(键)
    if not lk.acquire(timeout=超时):
        raise HTTPException(
            status_code=503,
            detail={"失败闭": True, "设备键": 键, "原因": "同设备补投/校验并发，锁等待超时，已失败闭"},
        )
    c = 连接()
    c.isolation_level = None  
    try:
        c.execute("BEGIN IMMEDIATE")
        yield c
        c.execute("COMMIT")
    except HTTPException:
        try:
            c.execute("ROLLBACK")
        except Exception:
            pass
        raise
    except Exception:
        try:
            c.execute("ROLLBACK")
        except Exception:
            pass
        raise
    finally:
        c.close()
        lk.release()





def 规范口径(v: str | None) -> str:
    if not v:
        return 默认口径
    return _口径别名.get(str(v).strip().lower(), _口径别名.get(str(v).strip(), 默认口径))


def 确保水位(c, 键: str, ts: str, 口径: str | None = None):
    row = c.execute("SELECT * FROM 序水位 WHERE 设备键=?", (键,)).fetchone()
    if row is None:
        m = c.execute(
            "SELECT COALESCE(MAX(序),0) m FROM 补投条 WHERE 设备键=?", (键,)
        ).fetchone()["m"]
        
        c.execute(
            "INSERT INTO 序水位(设备键,下一序,口径,阻塞态,更新时) VALUES(?,?,?,?,?) "
            "ON CONFLICT(设备键) DO NOTHING",
            (键, int(m) + 1, 规范口径(口径), "畅通", ts),
        )
        row = c.execute("SELECT * FROM 序水位 WHERE 设备键=?", (键,)).fetchone()
    elif 口径 is not None and 规范口径(口径) != row["口径"]:
        c.execute(
            "UPDATE 序水位 SET 口径=?, 更新时=? WHERE 设备键=?",
            (规范口径(口径), ts, 键),
        )
        row = c.execute("SELECT * FROM 序水位 WHERE 设备键=?", (键,)).fetchone()
    return row


def 分配序(c, 键: str, ts: str) -> int:
    """在调用方事务内单调分配补投序；序与补投条/指令廊插入同票提交。

    用「先 +1 再回读 -1」的原子自增，即使两个调用并发进入，
    SQLite 写锁 + busy_timeout 也会让两次自增串行落在最新值上，不重号。
    """
    确保水位(c, 键, ts)
    c.execute(
        "UPDATE 序水位 SET 下一序=下一序+1, 更新时=? WHERE 设备键=?", (ts, 键)
    )
    row = c.execute("SELECT 下一序 FROM 序水位 WHERE 设备键=?", (键,)).fetchone()
    return int(row["下一序"]) - 1





def 扫描(c, 键: str) -> dict:
    wm = c.execute("SELECT * FROM 序水位 WHERE 设备键=?", (键,)).fetchone()
    trows = c.execute(
        "SELECT * FROM 补投条 WHERE 设备键=? ORDER BY 序 ASC", (键,)
    ).fetchall()
    lrows = c.execute(
        "SELECT * FROM 缺口账 WHERE 设备键=? ORDER BY 序 ASC, 发现时 ASC", (键,)
    ).fetchall()
    tickets = {int(r["序"]): r for r in trows}
    led = {int(r["序"]): r for r in lrows}

    if wm is not None:
        下一分配序 = int(wm["下一序"])
        口径 = wm["口径"]
        阻塞态 = wm["阻塞态"]
    else:
        下一分配序 = (max(tickets.keys()) + 1) if tickets else 1
        口径 = 默认口径
        阻塞态 = "畅通"

    A = 下一分配序 - 1
    已补令号 = [r["令号"] for r in trows if r["状态"] == "已补"]

    期望下一序 = A + 1
    for n in range(1, A + 1):
        t = tickets.get(n)
        L = led.get(n)
        已补 = t is not None and t["状态"] == "已补"
        洞补 = L is not None and L["状态"] == "已补洞"
        if not 已补 and not 洞补:
            期望下一序 = n
            break

    物理缺口: list[int] = []
    未处置: list[int] = []
    for n in range(1, A + 1):
        t = tickets.get(n)
        L = led.get(n)
        if t is not None and t["状态"] == "已补":
            continue
        if L is not None and L["状态"] == "已补洞":
            continue
        是洞 = t is None or t["状态"] == "已隔离" or t["状态"] not in ("积压", "已补")
        if not 是洞:
            continue  
        物理缺口.append(n)
        lstate = L["状态"] if L is not None else None
        if lstate in (None, "未处置", "阻塞中"):
            未处置.append(n)

    return {
        "下一分配序": 下一分配序,
        "口径": 口径,
        "阻塞态": 阻塞态,
        "tickets": tickets,
        "ledger": led,
        "ledger_rows": lrows,
        "已补令号": 已补令号,
        "期望下一序": 期望下一序,
        "物理缺口序列": sorted(物理缺口),
        "未处置缺口序列": sorted(未处置),
    }


def _账行(r) -> dict:
    d = dict(r)
    return d


def 快照字典(c, 键: str) -> dict:
    s = 扫描(c, 键)
    open_gaps = sorted(s["未处置缺口序列"])
    all_gaps = sorted(s["物理缺口序列"])
    账 = [_账行(r) for r in s["ledger_rows"]]
    在册 = c.execute("SELECT 1 FROM 设备册 WHERE 设备键=?", (键,)).fetchone()
    return {
        
        "设备键": 键,
        "期望下一序": int(s["期望下一序"]),
        "缺口序列表": open_gaps,
        "已补令号": list(s["已补令号"]),
        "valid": len(open_gaps) == 0,
        
        "设备在册": 在册 is not None,
        "口径": s["口径"],
        "阻塞态": s["阻塞态"],
        "阻塞": s["阻塞态"] == "阻塞中",
        "下一分配序": int(s["下一分配序"]),
        "全部缺口序列表": all_gaps,
        "未处置缺口序列表": open_gaps,
        "缺口账": 账,
        "并发控制": "设备串行锁 + BEGIN IMMEDIATE；检测与补投同事务，冲突失败闭回滚",
    }


def _写缺口账(c, 键: str, seq: int, ts: str, *, 令号: str = "", 来源: str = "检测",
             状态: str = "未处置", 口径: str = 默认口径, 详情: str = "", 处置: bool = False):
    row = c.execute(
        "SELECT * FROM 缺口账 WHERE 设备键=? AND 序=?", (键, seq)
    ).fetchone()
    if row is None:
        号 = "GAP-" + uuid.uuid4().hex[:10]
        c.execute(
            "INSERT INTO 缺口账(缺口号,设备键,序,令号,来源,状态,口径,发现时,处置时,详情) "
            "VALUES(?,?,?,?,?,?,?,?,?,?)",
            (号, 键, seq, 令号, 来源, 状态, 口径, ts, ts if 处置 else "", 详情),
        )
    else:
        c.execute(
            "UPDATE 缺口账 SET 状态=?, 口径=?, 令号=CASE WHEN ?='' THEN 令号 ELSE ? END, "
            "处置时=CASE WHEN ? THEN ? ELSE 处置时 END, 详情=? WHERE 缺口号=?",
            (状态, 口径, 令号, 令号, 处置, ts, 详情 or row["详情"], row["缺口号"]),
        )


def 检测并落账(c, 键: str, ts: str):
    """把外部删行/隔离造成的物理缺口补登持久缺口账（不只打 warn）。"""
    wm = 确保水位(c, 键, ts)
    s = 扫描(c, 键)
    for n in s["物理缺口序列"]:
        L = s["ledger"].get(n)
        t = s["tickets"].get(n)
        if L is None:
            _写缺口账(
                c, 键, n, ts,
                令号=(t["令号"] if t is not None else ""),
                来源=("人工挖洞-隔离" if t is not None and t["状态"] == "已隔离" else "检测"),
                状态="未处置",
                口径=wm["口径"],
                详情="序不连续：检测到中间序缺失/隔离",
            )
    
    if wm["口径"] == "阻塞" and s["未处置缺口序列"]:
        c.execute(
            "UPDATE 序水位 SET 阻塞态='阻塞中', 更新时=? WHERE 设备键=?", (ts, 键)
        )
    elif not s["未处置缺口序列"] and wm["阻塞态"] == "阻塞中":
        c.execute(
            "UPDATE 序水位 SET 阻塞态='畅通', 更新时=? WHERE 设备键=?", (ts, 键)
        )


def 校验响应(键: str) -> dict:
    确保结构()
    ts = 现在()
    with 设备事务(键) as c:
        确保水位(c, 键, ts)
        检测并落账(c, 键, ts)
        return 快照字典(c, 键)


def 全部校验() -> list[dict]:
    确保结构()
    c = 连接()
    try:
        keys = [r["设备键"] for r in c.execute("SELECT 设备键 FROM 设备册 ORDER BY 设备键")]
        extra = [r["设备键"] for r in c.execute("SELECT 设备键 FROM 序水位 ORDER BY 设备键")]
    finally:
        c.close()
    for k in extra:
        if k not in keys:
            keys.append(k)
    return [校验响应(k) for k in keys]





def 重连补投引擎(键: str) -> dict:
    确保结构()
    ts = 现在()
    with 设备事务(键) as c:
        dev = c.execute("SELECT * FROM 设备册 WHERE 设备键=?", (键,)).fetchone()
        if dev is None:
            raise HTTPException(status_code=400, detail="设备不在册")
        c.execute("UPDATE 设备册 SET 在线='在线', 更新时=? WHERE 设备键=?", (ts, 键))

        wm = 确保水位(c, 键, ts)
        口径 = wm["口径"]
        检测并落账(c, 键, ts)
        s0 = 扫描(c, 键)
        A = s0["下一分配序"] - 1

        已补: list[str] = []
        命中缺口: list[int] = []
        跳过缺口: list[int] = []
        阻塞 = False

        for n in range(1, A + 1):
            t = c.execute(
                "SELECT * FROM 补投条 WHERE 设备键=? AND 序=?", (键, n)
            ).fetchone()
            L = c.execute(
                "SELECT * FROM 缺口账 WHERE 设备键=? AND 序=?", (键, n)
            ).fetchone()
            if t is not None and t["状态"] == "已补":
                continue
            if L is not None and L["状态"] == "已补洞":
                continue

            if t is not None and t["状态"] == "积压":
                
                cur = c.execute(
                    "UPDATE 补投条 SET 状态='已补', 补投时=? WHERE 条号=? AND 状态='积压'",
                    (ts, t["条号"]),
                )
                if cur.rowcount != 1:
                    raise HTTPException(
                        status_code=409,
                        detail={"失败闭": True, "设备键": 键, "序": n,
                                "原因": "补投条状态已被并发改变，拒绝重复补投"},
                    )
                c.execute(
                    "UPDATE 指令廊 SET 状态='送达', 闭环时=?, 说明='重连补投' "
                    "WHERE 令号=? AND 状态<>'送达'",
                    (ts, t["令号"]),
                )
                已补.append(t["令号"])
                continue

            
            令号 = t["令号"] if t is not None else ""
            if 口径 == "阻塞":
                _写缺口账(
                    c, 键, n, ts, 令号=令号, 来源="缺口检测", 状态="阻塞中",
                    口径=口径, 详情="阻塞口径：见缺口即停，后续积压保持积压",
                )
                命中缺口.append(n)
                阻塞 = True
                break

            
            _写缺口账(
                c, 键, n, ts, 令号=令号, 来源="缺口检测", 状态="隔离跳过",
                口径=口径, 详情="跳出口径：已记缺口隔离条并续投后续序，空洞令未补", 处置=True,
            )
            跳过缺口.append(n)

        if 阻塞:
            c.execute(
                "UPDATE 序水位 SET 阻塞态='阻塞中', 更新时=? WHERE 设备键=?", (ts, 键)
            )
            状态名 = "缺口阻塞"
            说明 = (
                f"检测到补投序缺口{命中缺口}，已失败闭阻塞：仅补 {len(已补)} 条，"
                "更大序令保持积压，直到空洞令出现或人工补洞"
            )
        else:
            c.execute(
                "UPDATE 序水位 SET 阻塞态='畅通', 更新时=? WHERE 设备键=?", (ts, 键)
            )
            状态名 = "缺口跳过续投" if 跳过缺口 else "已补投"
            说明 = (
                f"缺口{跳过缺口}已记隔离跳过条，后续序已续投；空洞令未被当成已补"
                if 跳过缺口 else f"序连续，补投 {len(已补)} 条"
            )

        snap = 快照字典(c, 键)
        return {
            "ok": True,
            "设备键": 键,
            
            "补投数": len(已补),
            "令号": 已补,
            
            "已补令号": 已补,
            "口径": 口径,
            "阻塞": 阻塞,
            "状态": 状态名,
            "命中缺口": 命中缺口,
            "跳过缺口": 跳过缺口,
            "缺口序列表": snap["缺口序列表"],
            "全部缺口序列表": snap["全部缺口序列表"],
            "期望下一序": snap["期望下一序"],
            "valid": snap["valid"],
            "说明": 说明,
        }





def 挖洞核心(键: str, seq: int | None = None, 令号: str | None = None,
             方式: str = "隔离") -> dict:
    确保结构()
    方式 = "删除" if str(方式).strip() in {"删除", "删", "delete", "del", "remove"} else "隔离"
    ts = 现在()
    with 设备事务(键) as c:
        if 令号:
            t = c.execute(
                "SELECT * FROM 补投条 WHERE 设备键=? AND 令号=? ORDER BY 序 DESC LIMIT 1",
                (键, 令号),
            ).fetchone()
        elif seq is not None:
            t = c.execute(
                "SELECT * FROM 补投条 WHERE 设备键=? AND 序=?", (键, int(seq))
            ).fetchone()
        else:
            raise HTTPException(422, "必须提供 序 或 令号")
        if t is None:
            raise HTTPException(404, f"未找到要挖去的序（序={seq} 令号={令号}）")
        n = int(t["序"])
        if t["状态"] == "已补":
            raise HTTPException(409, {
                "失败闭": True, "设备键": 键, "序": n,
                "原因": "该序已补投；禁止对已补序挖洞，防止同一序双令/审计失真",
            })

        if 方式 == "删除":
            c.execute("DELETE FROM 补投条 WHERE 条号=?", (t["条号"],))
            
            c.execute(
                "UPDATE 指令廊 SET 说明=? WHERE 令号=?",
                ("补投条被人工删除挖洞：令未送达，待缺口处置", t["令号"]),
            )
            来源 = "人工挖洞-删除"
            详情 = "人工删除中间补投序条，制造序缺口；原令保留在指令廊"
        else:
            c.execute("UPDATE 补投条 SET 状态='已隔离' WHERE 条号=?", (t["条号"],))
            c.execute(
                "UPDATE 指令廊 SET 状态='已隔离', 说明=? WHERE 令号=?",
                ("人工隔离中间序：令未送达，记入缺口账", t["令号"]),
            )
            来源 = "人工挖洞-隔离"
            详情 = "人工隔离中间补投序，制造序缺口"

        wm = 确保水位(c, 键, ts)
        _写缺口账(
            c, 键, n, ts, 令号=t["令号"], 来源=来源, 状态="未处置",
            口径=wm["口径"], 详情=详情,
        )
        if wm["口径"] == "阻塞":
            c.execute(
                "UPDATE 序水位 SET 阻塞态='阻塞中', 更新时=? WHERE 设备键=?", (ts, 键)
            )
        out = 快照字典(c, 键)
        out.update({"ok": True, "方式": 方式, "挖去序": n, "挖去令号": t["令号"]})
        return out


def 设口径核心(键: str, 口径: str | None) -> dict:
    确保结构()
    k = 规范口径(口径)
    if 口径 is not None and str(口径).strip() not in _口径别名:
        raise HTTPException(422, f"未知口径 {口径}，支持 阻塞 / 跳过")
    ts = 现在()
    with 设备事务(键) as c:
        dev = c.execute("SELECT 1 FROM 设备册 WHERE 设备键=?", (键,)).fetchone()
        if dev is None:
            raise HTTPException(400, "设备不在册")
        确保水位(c, 键, ts, 口径=k)
        return 快照字典(c, 键)


def 补洞核心(键: str, seq: int, 令号: str = "", 详情: str = "人工补洞核销") -> dict:
    确保结构()
    ts = 现在()
    with 设备事务(键) as c:
        wm = 确保水位(c, 键, ts)
        _写缺口账(
            c, 键, int(seq), ts, 令号=令号, 来源="人工补洞", 状态="已补洞",
            口径=wm["口径"], 详情=详情, 处置=True,
        )
        s = 扫描(c, 键)
        if not s["未处置缺口序列"]:
            c.execute(
                "UPDATE 序水位 SET 阻塞态='畅通', 更新时=? WHERE 设备键=?", (ts, 键)
            )
        return 快照字典(c, 键)


def 缺口账列表(键: str | None = None) -> list[dict]:
    确保结构()
    c = 连接()
    try:
        if 键:
            rows = c.execute(
                "SELECT * FROM 缺口账 WHERE 设备键=? ORDER BY 序 ASC, 发现时 ASC", (键,)
            ).fetchall()
        else:
            rows = c.execute(
                "SELECT * FROM 缺口账 ORDER BY 设备键 ASC, 序 ASC, 发现时 ASC"
            ).fetchall()
        return [dict(r) for r in rows]
    finally:
        c.close()


def 水位列表(键: str | None = None):
    确保结构()
    c = 连接()
    try:
        if 键:
            rows = c.execute("SELECT * FROM 序水位 WHERE 设备键=?", (键,)).fetchall()
        else:
            rows = c.execute("SELECT * FROM 序水位 ORDER BY 设备键").fetchall()
        return [dict(r) for r in rows]
    finally:
        c.close()





def _重置设备(c, 键: str, ts: str):
    for tbl in ("补投条", "指令廊", "缺口账", "序水位"):
        c.execute(f"DELETE FROM {tbl} WHERE 设备键=?", (键,))
    c.execute("DELETE FROM 影子台 WHERE 设备键=?", (键,))
    c.execute(
        "INSERT INTO 设备册(设备键,别名,在线,凭证指纹,入册时,更新时) "
        "VALUES(?,?, '离线','fp-init',?,?) "
        "ON CONFLICT(设备键) DO UPDATE SET 在线='离线',凭证指纹='fp-init',更新时=excluded.更新时",
        (键, f"挖洞夹具-{键}", ts, ts),
    )
    c.execute(
        "INSERT INTO 影子台(设备键,期望载荷,上报载荷,对齐态,期望版,上报版,更新时) "
        "VALUES(?,'{}','{}','未齐',0,0,?)",
        (键, ts),
    )


def _离线发令(c, 键: str, 动作: str, idx: int, ts: str) -> dict:
    seq = 分配序(c, 键, ts)
    令号 = "CMD-" + uuid.uuid4().hex[:10]
    条号 = "Q-" + uuid.uuid4().hex[:10]
    c.execute(
        "INSERT INTO 指令廊(令号,设备键,动作,载荷,状态,凭证指纹,下发时,说明,序) "
        "VALUES(?,?,?,?,'在途','fp-init',?,'离线积压',?)",
        (令号, 键, 动作, json.dumps({"i": idx}, ensure_ascii=False), ts, seq),
    )
    c.execute(
        "INSERT INTO 补投条(条号,设备键,令号,序,状态,入条时) VALUES(?,?,?,?,'积压',?)",
        (条号, 键, 令号, seq, ts),
    )
    return {"令号": 令号, "条号": 条号, "序": seq}


def 挖洞场景(口径: str = "阻塞", 键: str | None = None, 方式: str = "隔离",
             令数: int = 3, 挖去序: int = 2, 重置: bool = True) -> dict:
    确保结构()
    k = 规范口径(口径)
    if 键 is None:
        键 = "dev-gap-block" if k == "阻塞" else "dev-gap-skip"
    ts = 现在()
    with 设备事务(键) as c:
        if 重置:
            _重置设备(c, 键, ts)
        else:
            d = c.execute("SELECT 1 FROM 设备册 WHERE 设备键=?", (键,)).fetchone()
            if d is None:
                _重置设备(c, 键, ts)
        确保水位(c, 键, ts, 口径=k)
        cmds = [_离线发令(c, 键, f"挖洞夹具令{i + 1}", i + 1, ts) for i in range(令数)]
        seqs = [x["序"] for x in cmds]

    挖 = 挖洞核心(键, seq=挖去序, 方式=方式)
    重连 = 重连补投引擎(键)
    验 = 校验响应(键)
    账 = 缺口账列表(键)

    def _令态(令号: str) -> str:
        cc = 连接()
        try:
            r = cc.execute("SELECT 状态 FROM 指令廊 WHERE 令号=?", (令号,)).fetchone()
            return r["状态"] if r else "缺失"
        finally:
            cc.close()

    中令 = next((x for x in cmds if x["序"] == 挖去序), None)
    大令 = [x for x in cmds if x["序"] > 挖去序]
    小令 = [x for x in cmds if x["序"] < 挖去序]
    大令送达 = all(_令态(x["令号"]) == "送达" for x in 大令) if 大令 else False
    小令送达 = all(_令态(x["令号"]) == "送达" for x in 小令) if 小令 else False
    中令未送达 = (_令态(中令["令号"]) != "送达") if 中令 else True
    审计在账 = any(z["序"] == 挖去序 for z in 账)
    序无双重 = len(seqs) == len(set(seqs)) and seqs == sorted(seqs)

    if k == "阻塞":
        模式符合 = (not 大令送达) and 小令送达 and 中令未送达 and 重连["阻塞"]
        可区分 = "阻塞：更大序令未送达"
    else:
        模式符合 = 大令送达 and 小令送达 and 中令未送达 and not 重连["阻塞"]
        可区分 = "跳过：更大序令已送达，但中序空洞令未补且有隔离账"

    断言 = {
        "三令序唯一连续": 序无双重 and seqs == list(range(1, 令数 + 1)),
        "缺口序列表为挖去序": 验["缺口序列表"] == [挖去序] if k == "阻塞" else True,
        "阻塞valid为false": (验["valid"] is False) if k == "阻塞" else True,
        "期望下一序为缺口": 验["期望下一序"] == 挖去序,
        "中序令未被送达": 中令未送达,
        "审计未丢_缺口账持久": 审计在账,
        "模式可区分": 模式符合,
        "结论": 可区分,
    }
    return {
        "ok": all(v for kk, v in 断言.items() if isinstance(v, bool)),
        "设备键": 键,
        "口径": k,
        "方式": 方式,
        "令": cmds,
        "挖洞": 挖,
        "重连": 重连,
        "校验口": 验,
        "缺口账": 账,
        "断言": 断言,
    }


def 跑预置(名: str) -> dict:
    p = 预置目录 / f"{名}.json"
    if not p.exists():
        
        p2 = 预置目录 / f"预置{名}.json"
        if p2.exists():
            p = p2
        else:
            raise HTTPException(404, f"缺少预置 {名}")
    data = json.loads(p.read_text(encoding="utf-8"))
    return {
        "预置名": 名,
        "预置": data,
        "运行": 挖洞场景(
            口径=data.get("口径", "阻塞"),
            键=data.get("设备键"),
            方式=data.get("挖洞方式", "隔离"),
            令数=int(data.get("离线令数", 3)),
            挖去序=int(data.get("挖去序", 2)),
            重置=bool(data.get("重置", True)),
        ),
    }





class 键入(BaseModel):
    设备键: str | None = None
    device_key: str | None = None

    def 键或None(self):
        return self.设备键 or self.device_key


class 口径入(BaseModel):
    设备键: str | None = None
    device_key: str | None = None
    口径: str | None = None
    策略: str | None = None
    mode: str | None = None
    policy: str | None = None


class 挖洞入(BaseModel):
    设备键: str | None = None
    device_key: str | None = None
    序: int | None = None
    缺口序: int | None = None
    目标序: int | None = None
    seq: int | None = None
    令号: str | None = None
    cmd: str | None = None
    方式: str | None = "隔离"
    动作: str | None = None
    mode: str | None = None
    action: str | None = None


class 补洞入(BaseModel):
    设备键: str | None = None
    device_key: str | None = None
    序: int | None = None
    缺口序: int | None = None
    seq: int | None = None
    令号: str | None = ""


class 场景入(BaseModel):
    设备键: str | None = None
    device_key: str | None = None
    口径: str | None = None
    策略: str | None = None
    mode: str | None = None
    方式: str | None = "隔离"
    挖洞方式: str | None = None
    挖去序: int | None = 2
    离线令数: int | None = 3
    重置: bool | None = True
    名: str | None = None


def _取键(body) -> str | None:
    if body is None:
        return None
    return getattr(body, "设备键", None) or getattr(body, "device_key", None)





_校验路径 = [
    "/补投序/校验",
    "/补投序/校验口",
    "/补投序缺口/校验",
    "/补投序缺口/校验口",
    "/序缺口/校验",
    "/缺口/校验",
    "/缺口/校验口",
    "/补投序校验",
    "/校验口",
    "/replay-seq-gap/verify",
]


@router.get("/补投序/校验")
@router.get("/补投序缺口/校验")
@router.get("/序缺口/校验")
@router.get("/缺口/校验")
@router.get("/校验口")
@router.get("/补投序/校验口")
@router.get("/补投序缺口/校验口")
@router.get("/缺口/校验口")
@router.get("/补投序校验")
@router.get("/replay-seq-gap/verify")
def 校验_get(设备键: str | None = None, device_key: str | None = None):
    键 = 设备键 or device_key
    if not 键:
        return 全部校验()
    return 校验响应(键)


@router.post("/补投序/校验")
@router.post("/补投序缺口/校验")
@router.post("/序缺口/校验")
@router.post("/缺口/校验")
@router.post("/校验口")
@router.post("/补投序/校验口")
@router.post("/replay-seq-gap/verify")
def 校验_post(body: 键入 | None = None):
    键 = _取键(body)
    if not 键:
        return 全部校验()
    return 校验响应(键)





@router.get("/缺口账")
@router.get("/补投序/缺口账")
@router.get("/补投序缺口/缺口账")
@router.get("/补投缺口账")
@router.get("/replay-seq-gap/ledger")
def 缺口账_get(设备键: str | None = None, device_key: str | None = None):
    return 缺口账列表(设备键 or device_key)


@router.post("/缺口账")
@router.post("/补投序/缺口账")
def 缺口账_post(body: 键入 | None = None):
    return 缺口账列表(_取键(body))


@router.get("/序水位")
@router.get("/补投序/水位")
@router.get("/补投序/序水位")
def 水位_get(设备键: str | None = None):
    return 水位列表(设备键)





def _挖洞从体(body: 挖洞入):
    键 = _取键(body)
    if not 键:
        raise HTTPException(422, "必须提供 设备键")
    seq = body.序 if body.序 is not None else (
        body.缺口序 if body.缺口序 is not None else (body.目标序 if body.目标序 is not None else body.seq)
    )
    令号 = body.令号 or body.cmd
    方式 = body.方式 or body.动作 or body.mode or body.action or "隔离"
    return 挖洞核心(键, seq=seq, 令号=令号, 方式=方式)


@router.post("/补投序/挖洞")
@router.post("/补投序/挖中序")
@router.post("/补投序/删序")
@router.post("/补投序/删除序")
@router.post("/补投序/隔离")
@router.post("/补投序/隔离中间序")
@router.post("/补投序/人工删")
@router.post("/补投序缺口/挖洞")
@router.post("/补投序缺口/挖中序")
@router.post("/缺口/挖洞")
@router.post("/缺口/隔离")
@router.post("/补投条/挖洞")
@router.post("/补投条/隔离")
@router.post("/补投条/删除序")
@router.post("/补投条/删序")
def 挖洞_post(body: 挖洞入):
    return _挖洞从体(body)


@router.get("/补投序/挖洞")
@router.get("/缺口/挖洞")
@router.get("/补投条/隔离")
def 挖洞_get(设备键: str, 序: int | None = None, 令号: str | None = None, 方式: str = "隔离"):
    return 挖洞核心(设备键, seq=序, 令号=令号, 方式=方式)





@router.post("/补投序/口径")
@router.post("/补投序/策略")
@router.post("/补投序缺口/口径")
@router.post("/缺口/口径")
def 口径_post(body: 口径入):
    键 = _取键(body)
    if not 键:
        raise HTTPException(422, "必须提供 设备键")
    v = body.口径 or body.策略 or body.mode or body.policy
    return 设口径核心(键, v)


@router.post("/补投序/补洞")
@router.post("/补投序缺口/补洞")
@router.post("/缺口/补洞")
def 补洞_post(body: 补洞入):
    键 = _取键(body)
    if not 键:
        raise HTTPException(422, "必须提供 设备键")
    seq = body.序 if body.序 is not None else (body.缺口序 if body.缺口序 is not None else body.seq)
    if seq is None:
        raise HTTPException(422, "必须提供 序")
    return 补洞核心(键, int(seq), 令号=body.令号 or "")





def _场景从体(body: 场景入 | None, 默认口径_: str | None = None) -> dict:
    b = body or 场景入()
    k = b.口径 or b.策略 or b.mode or 默认口径_ or "阻塞"
    方式 = b.挖洞方式 or b.方式 or "隔离"
    return 挖洞场景(
        口径=k, 键=b.设备键 or b.device_key, 方式=方式,
        令数=int(b.离线令数 or 3), 挖去序=int(b.挖去序 or 2),
        重置=bool(b.重置 if b.重置 is not None else True),
    )


@router.post("/演示/挖洞场景")
def 场景_post(body: 场景入 | None = None):
    return _场景从体(body)


@router.post("/演示/挖洞阻塞")
def 场景阻塞_post(body: 场景入 | None = None):
    return _场景从体(body, "阻塞")


@router.get("/演示/挖洞阻塞")
def 场景阻塞_get():
    return 挖洞场景("阻塞")


@router.post("/演示/挖洞跳过")
def 场景跳过_post(body: 场景入 | None = None):
    return _场景从体(body, "跳过")


@router.get("/演示/挖洞跳过")
def 场景跳过_get():
    return 挖洞场景("跳过")


@router.post("/演示/挖洞预置")
def 预置_post(body: 场景入 | None = None, 名: str | None = None):
    n = 名 or (body.名 if body else None)
    if not n:
        raise HTTPException(422, "必须提供预置名，如 预置挖洞阻塞")
    return 跑预置(n)


@router.get("/演示/挖洞预置")
def 预置_get(名: str):
    return 跑预置(名)


def _bf_gate_22(conn=None, 键: str = ""):
    from app.modules import 序锚点账 as _proof
    ok = _proof.补洞推进放行(conn, 键)
    _ = _proof.登记证明(conn)
    return ok


def _bf_report_22(extra: dict | None = None) -> dict:
    from app.modules import 序锚点账 as _proof
    data = _proof.巡检包({"scope": "shadowbay", "nn": "22"})
    if extra:
        data.update(extra)
    return data

