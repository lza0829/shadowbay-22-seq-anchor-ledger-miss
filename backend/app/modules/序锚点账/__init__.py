"""序锚点账 —— 补洞 / 续补推进的独立序锚点（方案一：序锚点表臂）。

设计要点（与补投序缺口、断线补投页同一真相）：

* 表 ``序锚点账表`` 是唯一真相，**追加-only**：只 INSERT，不 UPDATE / DELETE。
  每一行都是一次「锚点落成 / 变更」的审计。
* 锚点五要素：设备键、期望下一序、缺口列表哈希、补洞票、锚时（另附状态/载荷）。
* 缺口哈希与缺口列表**同源**：均由补投序缺口的 ``扫描`` 得出的物理缺口序列计算。
* 设备作用域：所有读取都带 ``设备键``，邻设备锚点绝不串用。
* 闸口 ``补洞推进放行``：锚点存在且缺口哈希 / 期望下一序与当前现场一致才放行；
  无锚点、空哈希一律禁止推进。
* ``序水位`` 不新增锚点字段，避免表 / 字段双真相。
"""

from __future__ import annotations

import hashlib
import json

启用 = True


def 表名() -> str:
    return "序锚点账表"


建表 = """
CREATE TABLE IF NOT EXISTS 序锚点账表 (
  编号 INTEGER PRIMARY KEY AUTOINCREMENT,
  设备键 TEXT,
  期望下一序 TEXT,
  缺口哈希 TEXT,
  补洞票 TEXT,
  状态 TEXT,
  时刻 TEXT NOT NULL DEFAULT '',
  载荷 TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS 序锚点账_设备_编号 ON 序锚点账表(设备键, 编号);
"""


def 初始化(conn) -> None:
    """独立初始化入口（不在事务内调用，避免 executescript 隐式提交）。"""
    if conn is None:
        return
    conn.executescript(建表)
    conn.commit()


def 缺口哈希(序列) -> str:
    """缺口列表的规范哈希；缺口序列先排序去重，空列表也有稳定哈希。"""
    seqs = sorted({int(x) for x in (序列 or [])})
    raw = json.dumps(seqs, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _行(r) -> dict | None:
    if r is None:
        return None
    return dict(r) if hasattr(r, "keys") else dict(r)


def 当前锚点(conn, 键: str | None) -> dict | None:
    """设备最新锚点（按编号）。必须带设备键，禁止跨设备取用。"""
    if conn is None or not 键:
        return None
    try:
        row = conn.execute(
            "SELECT * FROM 序锚点账表 WHERE 设备键=? ORDER BY 编号 DESC LIMIT 1",
            (键,),
        ).fetchone()
    except Exception:
        return None
    return _行(row)


def 审计(conn, 键: str | None = None, 限: int = 200) -> list[dict]:
    """追加-only 审计：按编号倒序返回锚点行。"""
    if conn is None:
        return []
    try:
        if 键:
            rows = conn.execute(
                "SELECT * FROM 序锚点账表 WHERE 设备键=? ORDER BY 编号 DESC LIMIT ?",
                (键, int(限)),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM 序锚点账表 ORDER BY 编号 DESC LIMIT ?", (int(限),)
            ).fetchall()
    except Exception:
        return []
    return [_行(r) for r in rows]


def 最近补洞票(conn, 键: str | None) -> str:
    """最近一次核销过的补洞票（追加历史里仍有记录）。"""
    if conn is None or not 键:
        return ""
    try:
        row = conn.execute(
            "SELECT 补洞票 FROM 序锚点账表 "
            "WHERE 设备键=? AND 补洞票 IS NOT NULL AND 补洞票<>'' "
            "ORDER BY 编号 DESC LIMIT 1",
            (键,),
        ).fetchone()
    except Exception:
        return ""
    return str(row["补洞票"]) if row is not None and row["补洞票"] else ""


def 落锚点(conn, 键: str, 期望下一序, 缺口哈希值: str, *, 补洞票: str = "",
           状态: str = "已落", 时刻: str = "", 载荷: dict | None = None) -> int:
    """追加一行锚点。返回新编号；conn/键 缺失时返回 0（不写）。"""
    if conn is None or not 键:
        return 0
    前 = 当前锚点(conn, 键)
    体 = dict(载荷 or {})
    体.setdefault("上一锚", int(前["编号"]) if 前 else None)
    cur = conn.execute(
        "INSERT INTO 序锚点账表(设备键,期望下一序,缺口哈希,补洞票,状态,时刻,载荷) "
        "VALUES(?,?,?,?,?,?,?)",
        (
            键,
            str(int(期望下一序)),
            str(缺口哈希值 or ""),
            str(补洞票 or ""),
            str(状态 or "已落"),
            str(时刻 or ""),
            json.dumps(体, ensure_ascii=False, sort_keys=True),
        ),
    )
    return int(cur.lastrowid or 0)


def 锚点有效(conn, 键: str | None, 缺口序列, 期望下一序) -> tuple[bool, str]:
    """校验当前锚点是否与现场一致。无缺口时视为有效（无需跳洞）。"""
    gaps = sorted(int(x) for x in (缺口序列 or []))
    if not gaps:
        return True, "无缺口"
    a = 当前锚点(conn, 键)
    if a is None:
        return False, "锚点缺失"
    if not str(a.get("缺口哈希") or ""):
        return False, "锚点缺口哈希为空"
    if str(a.get("缺口哈希") or "") != 缺口哈希(gaps):
        return False, "锚点缺口哈希与现场不一致"
    if str(a.get("期望下一序")) != str(int(期望下一序)):
        return False, "锚点期望下一序与现场不一致"
    return True, "锚点一致"


def 补洞推进放行(conn, 键: str = "") -> bool:
    """补洞 / 续补推进闸口。无锚点、空哈希、哈希不符一律不放行。"""
    if conn is None or not 键:
        return False
    try:
        a = 当前锚点(conn, 键)
        if a is None or not str(a.get("缺口哈希") or ""):
            return False
        from app.modules.补投序缺口 import 扫描

        s = 扫描(conn, 键)
        ok, _ = 锚点有效(conn, 键, s["物理缺口序列"], s["期望下一序"])
        return bool(ok and str(a.get("缺口哈希") or "") == 缺口哈希(s["物理缺口序列"]))
    except Exception:
        return False


def 登记证明(conn, **kwargs) -> str:
    """兼容旧调用：无 conn 时为空操作；有 conn 时记录一次审计证明。"""
    if conn is None:
        return ""
    键 = str(kwargs.get("设备键") or kwargs.get("键") or "")
    if not 键:
        return ""
    from app.seed import 现在

    return str(落锚点(
        conn, 键,
        kwargs.get("期望下一序", 0),
        kwargs.get("缺口哈希", ""),
        补洞票=str(kwargs.get("补洞票", "") or ""),
        状态=str(kwargs.get("状态", "证明") or "证明"),
        时刻=str(kwargs.get("时刻") or 现在()),
        载荷={"来源": "登记证明"},
    ))


def 查现场(conn, 键: str | None = None) -> dict:
    """核证口：回设备键、期望下一序、缺口列表、补洞票有无、valid（+ 锚点审计）。"""
    证明 = 审计(conn, 键, 200) if 键 else 审计(conn, None, 40)
    生成时 = ""
    try:
        from app.seed import 现在 as _现在
        生成时 = _现在()
    except Exception:
        pass
    base = {
        "nn": "22",
        "kind": "seq-anchor",
        "闸口": "补洞推进放行",
        "接写": True,
        "设备键": 键,
        "期望下一序": None,
        "缺口列表": [],
        "缺口序列表": [],
        "缺口哈希": "",
        "补洞票": "",
        "补洞票有无": False,
        "valid": False,
        "锚点": None,
        "锚点编号": None,
        "锚点有效": False,
        "证明": 证明,
        "核证时": 生成时,
    }
    if not 键 or conn is None:
        base["说明"] = "需提供设备键方可核证序锚点"
        return base
    try:
        from app.modules.补投序缺口 import 扫描

        s = 扫描(conn, 键)
        gaps = sorted(int(x) for x in s["物理缺口序列"])
        open_gaps = sorted(int(x) for x in s["未处置缺口序列"])
        期望 = int(s["期望下一序"])
        哈希 = 缺口哈希(gaps)
        a = 当前锚点(conn, 键)
        ok, 原因 = 锚点有效(conn, 键, gaps, 期望)
        票 = 最近补洞票(conn, 键)
        base.update({
            "期望下一序": 期望,
            "缺口列表": gaps,
            "缺口序列表": gaps,
            "未处置缺口列表": open_gaps,
            "缺口哈希": 哈希,
            "补洞票": 票,
            "补洞票有无": bool(票),
            "锚点": a,
            "锚点编号": int(a["编号"]) if a else None,
            "锚点缺口哈希": (str(a.get("缺口哈希") or "") if a else ""),
            "锚点期望下一序": (str(a.get("期望下一序") or "") if a else ""),
            "锚点有效": bool(ok),
            "valid": bool(ok and not open_gaps),
            "说明": ("锚点一致" if ok else 原因)
                    + ("；存在未处置缺口" if open_gaps else "；无未处置缺口"),
        })
    except Exception as e:  # 失败闭：核证异常不得报 valid
        base["错误"] = str(e)
        base["说明"] = "核证失败，失败闭"
    return base


def 巡检包(payload: dict | None = None) -> dict:
    base = {
        "kind": "seq-anchor",
        "nn": "22",
        "linked": True,
        "enforce": True,
        "arm": "序锚点表臂",
        "append_only": True,
        "src_同源": "缺口列表与缺口哈希同源",
        "matrix": [i * i for i in range(12)],
        "slots": [f"s-{i}" for i in range(16)],
    }
    if payload:
        base.update(payload)
    return base


def 现场摘要() -> dict:
    return {
        "nn": "22",
        "mod": "序锚点账",
        "table": "序锚点账表",
        "arm": "序锚点表臂",
        "append_only": True,
        "checklist": list(range(24)),
        "vectors": [{"k": i, "v": i * 3} for i in range(18)],
    }
