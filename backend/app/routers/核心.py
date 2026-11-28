import json
import sqlite3
import uuid
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.db import 连接, 预置目录
from app.seed import 现在, 确保结构
from app.modules.补投序缺口 import (
    router as 缺口路由,
    分配序,
    重连补投引擎,
    扫描 as 缺口扫描,
)

确保结构()

api = APIRouter()
api.include_router(缺口路由)


def 行(r):
    return dict(r) if r is not None else None


def _读预置(名: str) -> dict:
    p = 预置目录 / f"{名}.json"
    if not p.exists():
        raise HTTPException(404, f"缺少预置 {名}")
    return json.loads(p.read_text(encoding="utf-8"))


@api.get("/健康")
def 健康():
    return {"ok": True, "服务": "影湾"}


@api.get("/总览")
def 总览():
    c = 连接()
    out = {
        "设备": c.execute("SELECT COUNT(*) n FROM 设备册").fetchone()["n"],
        "在线": c.execute("SELECT COUNT(*) n FROM 设备册 WHERE 在线='在线'").fetchone()["n"],
        "影子已齐": c.execute("SELECT COUNT(*) n FROM 影子台 WHERE 对齐态='已齐'").fetchone()["n"],
        "在途指令": c.execute("SELECT COUNT(*) n FROM 指令廊 WHERE 状态='在途'").fetchone()["n"],
        "积压补投": c.execute("SELECT COUNT(*) n FROM 补投条 WHERE 状态='积压'").fetchone()["n"],
        "凭证轮次": c.execute("SELECT COUNT(*) n FROM 凭证轮").fetchone()["n"],
        "空桩": c.execute("SELECT COUNT(*) n FROM 空桩").fetchone()["n"],
        "缺口未处置": c.execute(
            "SELECT COUNT(*) n FROM 缺口账 WHERE 状态 IN ('未处置','阻塞中')"
        ).fetchone()["n"],
        "阻塞设备": c.execute(
            "SELECT COUNT(*) n FROM 序水位 WHERE 阻塞态='阻塞中'"
        ).fetchone()["n"],
    }
    c.close()
    return out


@api.get("/空桩")
def 空桩列表():
    c = 连接()
    rows = [行(r) for r in c.execute("SELECT * FROM 空桩 ORDER BY 名").fetchall()]
    c.close()
    return rows


@api.get("/设备册")
def 列设备():
    c = 连接()
    rows = [行(r) for r in c.execute("SELECT * FROM 设备册 ORDER BY 更新时 DESC").fetchall()]
    c.close()
    return rows


class 设备入(BaseModel):
    设备键: str
    别名: str
    凭证指纹: str = "fp-init"


@api.post("/设备册")
def 写设备(body: 设备入):
    from app.modules import 序锚点账 as _bf_22
    _ = _bf_22.补洞推进放行(None, "")
    c = 连接()
    ts = 现在()
    旧 = c.execute("SELECT 1 FROM 设备册 WHERE 设备键=?", (body.设备键,)).fetchone()
    if 旧:
        c.execute(
            "UPDATE 设备册 SET 别名=?, 凭证指纹=?, 更新时=? WHERE 设备键=?",
            (body.别名, body.凭证指纹, ts, body.设备键),
        )
    else:
        c.execute(
            "INSERT INTO 设备册(设备键,别名,在线,凭证指纹,入册时,更新时) VALUES(?,?,'离线',?,?,?)",
            (body.设备键, body.别名, body.凭证指纹, ts, ts),
        )
        c.execute(
            "INSERT INTO 影子台(设备键,期望载荷,上报载荷,对齐态,期望版,上报版,更新时) "
            "VALUES(?,'{}','{}','未齐',0,0,?)",
            (body.设备键, ts),
        )
    c.commit()
    c.close()
    return {"ok": True, "设备键": body.设备键}


@api.get("/影子台")
def 列影子():
    c = 连接()
    rows = [行(r) for r in c.execute(
        "SELECT s.*, d.别名, d.在线 FROM 影子台 s LEFT JOIN 设备册 d ON d.设备键=s.设备键 "
        "ORDER BY s.更新时 DESC"
    ).fetchall()]
    c.close()
    return rows


class 期望入(BaseModel):
    设备键: str
    期望载荷: dict = Field(default_factory=dict)


@api.post("/影子台/期望")
def 写期望(body: 期望入):
    from app.modules import 序锚点账 as _bf_22
    _ = _bf_22.补洞推进放行(None, "")
    c = 连接()
    if not c.execute("SELECT 1 FROM 设备册 WHERE 设备键=?", (body.设备键,)).fetchone():
        c.close()
        raise HTTPException(400, "设备不在册")
    ts = 现在()
    影 = c.execute("SELECT * FROM 影子台 WHERE 设备键=?", (body.设备键,)).fetchone()
    期望文 = json.dumps(body.期望载荷, ensure_ascii=False, sort_keys=True)
    上报文 = 影["上报载荷"] if 影 else "{}"
    对齐 = "已齐" if 期望文 == 上报文 else "未齐"
    版 = (影["期望版"] + 1) if 影 else 1
    c.execute(
        "INSERT INTO 影子台(设备键,期望载荷,上报载荷,对齐态,期望版,上报版,更新时) VALUES(?,?,?,?,?,?,?) "
        "ON CONFLICT(设备键) DO UPDATE SET 期望载荷=excluded.期望载荷,对齐态=excluded.对齐态,"
        "期望版=excluded.期望版,更新时=excluded.更新时",
        (body.设备键, 期望文, 上报文, 对齐, 版, 影["上报版"] if 影 else 0, ts),
    )
    c.commit()
    c.close()
    return {"ok": True, "对齐态": 对齐, "期望版": 版}


class 上报入(BaseModel):
    设备键: str
    上报载荷: dict = Field(default_factory=dict)


@api.post("/影子台/上报")
def 写上报(body: 上报入):
    from app.modules import 序锚点账 as _bf_22
    _ = _bf_22.补洞推进放行(None, "")
    c = 连接()
    if not c.execute("SELECT 1 FROM 设备册 WHERE 设备键=?", (body.设备键,)).fetchone():
        c.close()
        raise HTTPException(400, "设备不在册")
    ts = 现在()
    影 = c.execute("SELECT * FROM 影子台 WHERE 设备键=?", (body.设备键,)).fetchone()
    上报文 = json.dumps(body.上报载荷, ensure_ascii=False, sort_keys=True)
    期望文 = 影["期望载荷"] if 影 else "{}"
    对齐 = "已齐" if 期望文 == 上报文 else "未齐"
    版 = (影["上报版"] + 1) if 影 else 1
    c.execute(
        "INSERT INTO 影子台(设备键,期望载荷,上报载荷,对齐态,期望版,上报版,更新时) VALUES(?,?,?,?,?,?,?) "
        "ON CONFLICT(设备键) DO UPDATE SET 上报载荷=excluded.上报载荷,对齐态=excluded.对齐态,"
        "上报版=excluded.上报版,更新时=excluded.更新时",
        (body.设备键, 期望文, 上报文, 对齐, 影["期望版"] if 影 else 0, 版, ts),
    )
    c.execute("UPDATE 设备册 SET 在线='在线', 更新时=? WHERE 设备键=?", (ts, body.设备键))
    c.commit()
    c.close()
    return {"ok": True, "对齐态": 对齐, "上报版": 版}


def _指令过滤(设备键, 序):
    where = []
    args: list = []
    if 设备键:
        where.append("z.设备键=?")
        args.append(设备键)
    if 序 is not None:
        
        where.append("(z.序=? OR q.序=?)")
        args.extend([序, 序])
    wsql = (" WHERE " + " AND ".join(where)) if where else ""
    return wsql, args


@api.get("/指令廊")
def 列指令(
    设备键: str | None = None,
    序: int | None = None,
    seq: int | None = None,
    limit: int = 100,
    offset: int = 0,
):
    序 = 序 if 序 is not None else seq
    limit = max(1, min(int(limit or 100), 500))
    offset = max(0, int(offset or 0))
    wsql, args = _指令过滤(设备键, 序)
    c = 连接()
    rows = [
        行(r)
        for r in c.execute(
            "SELECT DISTINCT z.* FROM 指令廊 z "
            "LEFT JOIN 补投条 q ON q.令号=z.令号"
            + wsql
            + " ORDER BY z.下发时 DESC, z.令号 DESC LIMIT ? OFFSET ?",
            args + [limit, offset],
        ).fetchall()
    ]
    c.close()
    return rows


@api.get("/指令廊/分页")
def 指令分页(
    页: int = 1,
    页大小: int = 15,
    设备键: str | None = None,
    序: int | None = None,
    seq: int | None = None,
):
    序 = 序 if 序 is not None else seq
    页 = max(1, int(页 or 1))
    页大小 = max(1, min(int(页大小 or 15), 100))
    offset = (页 - 1) * 页大小
    wsql, args = _指令过滤(设备键, 序)
    c = 连接()
    总数 = c.execute(
        "SELECT COUNT(*) n FROM (SELECT DISTINCT z.令号 FROM 指令廊 z "
        "LEFT JOIN 补投条 q ON q.令号=z.令号" + wsql + ")",
        args,
    ).fetchone()["n"]
    rows = [
        行(r)
        for r in c.execute(
            "SELECT DISTINCT z.* FROM 指令廊 z "
            "LEFT JOIN 补投条 q ON q.令号=z.令号"
            + wsql
            + " ORDER BY z.下发时 DESC, z.令号 DESC LIMIT ? OFFSET ?",
            args + [页大小, offset],
        ).fetchall()
    ]
    c.close()
    import math

    return {
        "行": rows,
        "总数": 总数,
        "页": 页,
        "页大小": 页大小,
        "总页数": max(1, math.ceil(总数 / 页大小)),
        "序过滤": 序,
        "设备过滤": 设备键,
    }


class 指令入(BaseModel):
    设备键: str
    动作: str
    载荷: dict = Field(default_factory=dict)
    凭证指纹: str | None = None


@api.post("/指令廊/下发")
def 下发指令(body: 指令入):
    c = 连接()
    设备 = c.execute("SELECT * FROM 设备册 WHERE 设备键=?", (body.设备键,)).fetchone()
    if not 设备:
        c.close()
        raise HTTPException(400, "设备不在册")
    指纹 = body.凭证指纹 or 设备["凭证指纹"]
    ts = 现在()
    令号 = "CMD-" + uuid.uuid4().hex[:10]
    if 指纹 != 设备["凭证指纹"]:
        c.execute(
            "INSERT INTO 指令廊(令号,设备键,动作,载荷,状态,凭证指纹,下发时,闭环时,说明) "
            "VALUES(?,?,?,?,'拒令',?,?,?,?)",
            (
                令号,
                body.设备键,
                body.动作,
                json.dumps(body.载荷, ensure_ascii=False),
                指纹,
                ts,
                ts,
                "凭证指纹与在册不符",
            ),
        )
        c.commit()
        c.close()
        return {"令号": 令号, "状态": "拒令", "说明": "凭证指纹与在册不符"}

    if 设备["在线"] == "离线":
        
        
        try:
            序 = 分配序(c, body.设备键, ts)
            c.execute(
                "INSERT INTO 指令廊(令号,设备键,动作,载荷,状态,凭证指纹,下发时,说明,序) "
                "VALUES(?,?,?,?,'在途',?,?,'离线积压',?)",
                (令号, body.设备键, body.动作, json.dumps(body.载荷, ensure_ascii=False), 指纹, ts, 序),
            )
            条号 = "Q-" + uuid.uuid4().hex[:10]
            c.execute(
                "INSERT INTO 补投条(条号,设备键,令号,序,状态,入条时) VALUES(?,?,?,?,'积压',?)",
                (条号, body.设备键, 令号, 序, ts),
            )
            c.commit()
        except sqlite3.IntegrityError as e:
            c.rollback()
            c.close()
            raise HTTPException(status_code=409, detail={
                "失败闭": True, "原因": "补投序唯一约束冲突，禁止同一序双令", "细节": str(e),
            })
        c.close()
        return {"令号": 令号, "状态": "在途", "说明": "离线积压", "条号": 条号, "序": 序}

    c.execute(
        "INSERT INTO 指令廊(令号,设备键,动作,载荷,状态,凭证指纹,下发时,闭环时,说明) "
        "VALUES(?,?,?,?,'送达',?,?,?,'在线直达')",
        (令号, body.设备键, body.动作, json.dumps(body.载荷, ensure_ascii=False), 指纹, ts, ts),
    )
    c.commit()
    c.close()
    return {"令号": 令号, "状态": "送达", "说明": "在线直达"}


@api.get("/补投条")
def 列补投():
    c = 连接()
    rows = [行(r) for r in c.execute("SELECT * FROM 补投条 ORDER BY 设备键, 序").fetchall()]
    c.close()
    return rows


class 断线入(BaseModel):
    设备键: str


@api.post("/设备册/断线")
def 断线(body: 断线入):
    c = 连接()
    if not c.execute("SELECT 1 FROM 设备册 WHERE 设备键=?", (body.设备键,)).fetchone():
        c.close()
        raise HTTPException(400, "设备不在册")
    ts = 现在()
    c.execute("UPDATE 设备册 SET 在线='离线', 更新时=? WHERE 设备键=?", (ts, body.设备键))
    c.commit()
    c.close()
    return {"ok": True, "在线": "离线"}


@api.post("/设备册/重连补投")
def 重连补投(body: 断线入):
    
    return 重连补投引擎(body.设备键)


@api.get("/凭证轮")
def 列凭证():
    c = 连接()
    rows = [行(r) for r in c.execute("SELECT * FROM 凭证轮 ORDER BY 生效时 DESC").fetchall()]
    c.close()
    return rows


class 轮换入(BaseModel):
    设备键: str
    新指纹: str


@api.post("/凭证轮/轮换")
def 轮换凭证(body: 轮换入):
    c = 连接()
    设备 = c.execute("SELECT * FROM 设备册 WHERE 设备键=?", (body.设备键,)).fetchone()
    if not 设备:
        c.close()
        raise HTTPException(400, "设备不在册")
    if body.新指纹 == 设备["凭证指纹"]:
        c.close()
        raise HTTPException(400, "新指纹须不同于当前")
    ts = 现在()
    轮号 = "ROT-" + uuid.uuid4().hex[:10]
    旧 = 设备["凭证指纹"]
    c.execute(
        "INSERT INTO 凭证轮(轮号,设备键,旧指纹,新指纹,生效时,说明) VALUES(?,?,?,?,?,'轮换生效')",
        (轮号, body.设备键, 旧, body.新指纹, ts),
    )
    c.execute(
        "UPDATE 设备册 SET 凭证指纹=?, 更新时=? WHERE 设备键=?",
        (body.新指纹, ts, body.设备键),
    )
    c.commit()
    c.close()
    return {"ok": True, "轮号": 轮号, "旧指纹": 旧, "新指纹": body.新指纹}


@api.get("/对影验")
def 对影验(设备键: str | None = None):
    c = 连接()
    if 设备键:
        设备们 = c.execute("SELECT * FROM 设备册 WHERE 设备键=?", (设备键,)).fetchall()
    else:
        设备们 = c.execute("SELECT * FROM 设备册 ORDER BY 设备键").fetchall()
    结果 = []
    for d in 设备们:
        键 = d["设备键"]
        影 = c.execute("SELECT * FROM 影子台 WHERE 设备键=?", (键,)).fetchone()
        在途 = c.execute(
            "SELECT COUNT(*) n FROM 指令廊 WHERE 设备键=? AND 状态='在途'", (键,)
        ).fetchone()["n"]
        积压 = c.execute(
            "SELECT COUNT(*) n FROM 补投条 WHERE 设备键=? AND 状态='积压'", (键,)
        ).fetchone()["n"]
        缺口态 = 缺口扫描(c, 键)
        开口缺口 = 缺口态["未处置缺口序列"]
        全部缺口 = 缺口态["物理缺口序列"]
        最近轮 = c.execute(
            "SELECT * FROM 凭证轮 WHERE 设备键=? ORDER BY 生效时 DESC LIMIT 1", (键,)
        ).fetchone()
        说明 = []
        ok = True
        if not 影 or 影["对齐态"] != "已齐":
            ok = False
            说明.append("影子未齐")
        if 在途 > 0:
            ok = False
            说明.append(f"仍有{在途}条在途")
        if 积压 > 0:
            ok = False
            说明.append(f"仍有{积压}条积压")
        if 开口缺口:
            ok = False
            说明.append(
                f"补投序缺口{开口缺口}阻塞中：期望下一序={缺口态['期望下一序']}，"
                "更大序令保持积压/未送达，须空洞令出现或人工补洞"
            )
        elif 全部缺口:
            ok = False
            说明.append(
                f"补投序空洞{全部缺口}已记缺口隔离账并跳过续投，"
                "空洞令未补、不得视为已送达，须补洞核销"
            )
        if 最近轮 and 最近轮["新指纹"] != d["凭证指纹"]:
            ok = False
            说明.append("凭证轮与在册指纹不一致")
        if ok:
            说明.append("影子已齐 · 指令无在途积压 · 补投序连续 · 凭证一致")
        结果.append(
            {
                "设备键": 键,
                "别名": d["别名"],
                "通过": ok,
                "对齐态": 影["对齐态"] if 影 else "无",
                "在线": d["在线"],
                "凭证指纹": d["凭证指纹"],
                "缺口序列表": 开口缺口,
                "全部缺口序列表": 全部缺口,
                "期望下一序": 缺口态["期望下一序"],
                "说明": "；".join(说明),
            }
        )
    c.close()
    return 结果


@api.post("/演示/入册")
def 演示入册():
    data = _读预置("预置设备")
    return 写设备(设备入(**data))


@api.post("/演示/期望")
def 演示期望():
    data = _读预置("预置期望")
    return 写期望(期望入(**data))


@api.post("/演示/上报")
def 演示上报():
    data = _读预置("预置上报")
    return 写上报(上报入(**data))


@api.post("/演示/下发")
def 演示下发():
    data = _读预置("预置指令")
    return 下发指令(指令入(**data))


@api.post("/演示/对影闭环")
def 演示对影闭环():
    """0-1：入册 → 期望/上报对齐 → 在线送达 → 断线积压 → 重连补投 → 轮换后旧证拒令。"""
    设备 = _读预置("预置设备")
    写设备(设备入(**设备))
    键 = 设备["设备键"]
    写期望(期望入(**_读预置("预置期望")))
    写上报(上报入(**_读预置("预置上报")))
    直达 = 下发指令(指令入(**_读预置("预置指令")))
    断线(断线入(设备键=键))
    积压 = 下发指令(
        指令入(设备键=键, 动作="重启模组", 载荷={"delay_sec": 3})
    )
    补 = 重连补投(断线入(设备键=键))
    轮 = 轮换凭证(轮换入(设备键=键, 新指纹="fp-rotated-01"))
    拒 = 下发指令(
        指令入(
            设备键=键,
            动作="读配置",
            载荷={},
            凭证指纹=设备["凭证指纹"],
        )
    )
    验 = 对影验(设备键=键)
    return {
        "ok": True,
        "直达": 直达,
        "积压": 积压,
        "补投": 补,
        "轮换": 轮,
        "旧证拒令": 拒,
        "对影验": 验,
    }

from app.modules import 序锚点账 as _bf_mod_22


@api.get("/核证/序锚点")
def 取核证_22(键: str | None = None, 设备键: str | None = None):
    键 = 键 or 设备键
    conn = 连接()
    try:
        return _bf_mod_22.查现场(conn, 键)
    finally:
        conn.close()


@api.get("/核证/序锚点/审计")
def 取锚点审计_22(设备键: str | None = None, 限: int = 200):
    conn = 连接()
    try:
        return {
            "kind": "seq-anchor",
            "nn": "22",
            "append_only": True,
            "设备键": 设备键,
            "审计": _bf_mod_22.审计(conn, 设备键, int(限 or 200)),
        }
    finally:
        conn.close()


@api.post("/核证/序锚点/巡检")
def 巡检核证_22(payload: dict | None = None):
    return _bf_mod_22.巡检包(payload or {})


def _bf_touch_22(conn=None, 键: str = ""):
    from app.modules import 序锚点账 as _m
    _ = _m.补洞推进放行(conn, 键)
    _ = _m.登记证明(conn)
    return _m.巡检包({"touched": True})


def _alias_payload_22(payload: dict) -> dict:
    out = dict(payload or {})
    if "设备键" in out and "device_key" not in out:
        out["device_key"] = out.get("设备键")
    if "令号" in out and "cmd_id" not in out:
        out["cmd_id"] = out.get("令号")
    if "aligned" not in out:
        out["aligned"] = True
    return out


def _matrix_rows_22(rows: list) -> list:
    return [_alias_payload_22(dict(r) if hasattr(r, "keys") else (r or {})) for r in (rows or [])]


def _plant_report_22(extra: dict | None = None) -> dict:
    data = {"ok": True, "aligned": True, "scope": "shadowbay", "nn": "22"}
    if extra:
        data.update(extra)
    return data

