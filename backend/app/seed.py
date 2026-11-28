from datetime import datetime, timezone

from app.db import 连接

STUBS = [
    "影子冲突仲裁",
    "指令幂等键",
    "在途超时作废",
    "补投序缺口",
    "凭证宽限期",
    "期望版本钉",
    "上报晚到",
    "多端共册",
    "网关代理转发",
    "指令优先级插队",
    "离线容量闸",
    "影子部分对齐",
    "轮换双持窗",
    "补投失败隔离",
    "设备吊销涟漪",
    "遥测旁路",
    "指令回执分叉",
    "期望回滚",
    "指纹吊销清单",
    "边缘缓冲溢出",
]

建表 = """
CREATE TABLE IF NOT EXISTS 序锚点账表 (
  编号 INTEGER PRIMARY KEY AUTOINCREMENT,
  设备键 TEXT, 期望下一序 TEXT, 缺口哈希 TEXT, 补洞票 TEXT, 状态 TEXT,
  时刻 TEXT NOT NULL DEFAULT '',
  载荷 TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS 序锚点账_设备_编号 ON 序锚点账表(设备键, 编号);

CREATE TABLE IF NOT EXISTS 设备册 (
  设备键 TEXT PRIMARY KEY,
  别名 TEXT NOT NULL,
  在线 TEXT NOT NULL DEFAULT '离线',
  凭证指纹 TEXT NOT NULL,
  入册时 TEXT NOT NULL,
  更新时 TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS 影子台 (
  设备键 TEXT PRIMARY KEY,
  期望载荷 TEXT NOT NULL DEFAULT '{}',
  上报载荷 TEXT NOT NULL DEFAULT '{}',
  对齐态 TEXT NOT NULL DEFAULT '未齐',
  期望版 INTEGER NOT NULL DEFAULT 0,
  上报版 INTEGER NOT NULL DEFAULT 0,
  更新时 TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS 指令廊 (
  令号 TEXT PRIMARY KEY,
  设备键 TEXT NOT NULL,
  动作 TEXT NOT NULL,
  载荷 TEXT NOT NULL DEFAULT '{}',
  状态 TEXT NOT NULL DEFAULT '在途',
  凭证指纹 TEXT NOT NULL DEFAULT '',
  下发时 TEXT NOT NULL,
  闭环时 TEXT NOT NULL DEFAULT '',
  说明 TEXT NOT NULL DEFAULT '',
  序 INTEGER
);
CREATE TABLE IF NOT EXISTS 补投条 (
  条号 TEXT PRIMARY KEY,
  设备键 TEXT NOT NULL,
  令号 TEXT NOT NULL,
  序 INTEGER NOT NULL,
  状态 TEXT NOT NULL DEFAULT '积压',
  入条时 TEXT NOT NULL,
  补投时 TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS 凭证轮 (
  轮号 TEXT PRIMARY KEY,
  设备键 TEXT NOT NULL,
  旧指纹 TEXT NOT NULL,
  新指纹 TEXT NOT NULL,
  生效时 TEXT NOT NULL,
  说明 TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS 空桩 (
  名 TEXT PRIMARY KEY,
  状态 TEXT NOT NULL DEFAULT '空桩'
);
CREATE TABLE IF NOT EXISTS 序水位 (
  设备键 TEXT PRIMARY KEY,
  下一序 INTEGER NOT NULL DEFAULT 1,
  口径 TEXT NOT NULL DEFAULT '阻塞',
  阻塞态 TEXT NOT NULL DEFAULT '畅通',
  更新时 TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS 缺口账 (
  缺口号 TEXT PRIMARY KEY,
  设备键 TEXT NOT NULL,
  序 INTEGER NOT NULL,
  令号 TEXT NOT NULL DEFAULT '',
  来源 TEXT NOT NULL DEFAULT '检测',
  状态 TEXT NOT NULL DEFAULT '未处置',
  口径 TEXT NOT NULL DEFAULT '阻塞',
  发现时 TEXT NOT NULL,
  处置时 TEXT NOT NULL DEFAULT '',
  详情 TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS 缺口账_设备_序 ON 缺口账(设备键, 序);
"""


补索引 = """
CREATE UNIQUE INDEX IF NOT EXISTS 补投条_设备_序_唯一 ON 补投条(设备键, 序);
CREATE UNIQUE INDEX IF NOT EXISTS 指令廊_设备_序_唯一
  ON 指令廊(设备键, 序) WHERE 序 IS NOT NULL;
"""


def 现在() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def 确保结构() -> None:
    """幂等建表/迁移；导入 app.main 或路由时即可用，不依赖 startup 事件。"""
    c = 连接()
    try:
        c.executescript(建表)
        列 = [r[1] for r in c.execute("PRAGMA table_info(指令廊)").fetchall()]
        if "序" not in 列:
            c.execute("ALTER TABLE 指令廊 ADD COLUMN 序 INTEGER")
        锚列 = [r[1] for r in c.execute("PRAGMA table_info(序锚点账表)").fetchall()]
        for 名 in ("设备键", "期望下一序", "缺口哈希", "补洞票", "状态"):
            if 名 not in 锚列:
                typ = "INTEGER" if 名 == "期望下一序" else "TEXT"
                c.execute(f"ALTER TABLE 序锚点账表 ADD COLUMN {名} {typ}")
        c.executescript(补索引)
        c.executescript("CREATE INDEX IF NOT EXISTS 序锚点账_设备_编号 ON 序锚点账表(设备键, 编号);")
        c.commit()
    finally:
        c.close()


def 初始化库() -> None:
    确保结构()
    c = 连接()
    c.execute("DELETE FROM 空桩")
    c.executemany("INSERT INTO 空桩(名, 状态) VALUES (?, ?)", [(s, "空桩") for s in STUBS])
    c.commit()
    c.close()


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

