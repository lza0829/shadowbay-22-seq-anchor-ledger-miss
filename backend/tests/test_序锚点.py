"""序锚点账 —— 缺口 / 锚点同源、补洞与续补前置读锚、抹锚可区分、补洞票一次性。

运行：
    cd backend
    python -m pytest tests/test_序锚点.py -v
"""
from __future__ import annotations

import sqlite3

import pytest

pytest.importorskip("httpx")

from fastapi.testclient import TestClient

from app import db, seed
from app.main import app


@pytest.fixture()
def cli(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "库路径", tmp_path / "序锚点.db")
    seed.初始化库()
    with TestClient(app) as c:
        yield c


def _离线三令(c: TestClient, key: str):
    assert c.post("/设备册", json={"设备键": key, "别名": key}).status_code == 200
    assert c.post("/设备册/断线", json={"设备键": key}).status_code == 200
    out = []
    for i in range(3):
        r = c.post("/指令廊/下发", json={"设备键": key, "动作": f"令{i + 1}"})
        assert r.status_code == 200, r.text
        out.append(r.json())
    return out


def _锚点(c: TestClient, key: str):
    return c.get("/核证/序锚点", params={"设备键": key}).json()


def test_挖洞落锚点_缺口与锚点哈希同源(cli):
    key = "a-hash"
    _离线三令(cli, key)
    cli.post("/补投序/挖洞", json={"设备键": key, "序": 2, "方式": "隔离"})

    验 = cli.get("/补投序/校验", params={"设备键": key}).json()
    assert 验["全部缺口序列表"] == [2]
    assert 验["缺口列表哈希"]
    assert 验["锚点编号"] is not None
    assert 验["锚点缺口哈希"] == 验["缺口列表哈希"]
    assert 验["锚点有效"] is True
    assert str(验["锚点期望下一序"]) == str(验["期望下一序"])

    核 = _锚点(cli, key)
    for f in ("设备键", "期望下一序", "缺口列表", "补洞票有无", "valid"):
        assert f in 核
    assert 核["设备键"] == key
    assert 核["缺口列表"] == [2]
    assert 核["补洞票有无"] is False
    assert 核["锚点缺口哈希"] == 核["缺口哈希"] == 验["缺口列表哈希"]


def test_缺锚点续补失败闭_更大序不送达_且可区分(cli):
    key = "a-wipe"
    _离线三令(cli, key)
    cli.post("/补投序/挖洞", json={"设备键": key, "序": 2, "方式": "隔离"})
    cli.post("/补投序/口径", json={"设备键": key, "口径": "跳过"})

    # 抹锚点：直接删本设备锚点行（模拟外部抹除）。
    con = sqlite3.connect(db.库路径)
    n = con.execute("DELETE FROM 序锚点账表 WHERE 设备键=?", (key,)).rowcount
    con.commit()
    con.close()
    assert n > 0

    r = cli.post("/设备册/重连补投", json={"设备键": key})
    assert r.status_code == 409, r.text
    d = r.json()["detail"]
    assert d["失败闭"] is True
    assert "锚点" in d["原因"]

    # 缺口仍可查，但更大序未送达，锚点有效为 false。
    验 = cli.get("/补投序/校验", params={"设备键": key}).json()
    assert 验["全部缺口序列表"] == [2]
    assert 验["锚点有效"] is False
    # 三令里只有序 1 可能已补；序 3（更大序）不得送达。
    令 = cli.get("/指令廊", params={"设备键": key}).json()
    序3 = [x for x in 令 if x["序"] == 3][0]
    assert 序3["状态"] != "送达"


def test_抹锚点后补洞整拒_恢复锚点后可补(cli):
    key = "a-fill"
    _离线三令(cli, key)
    cli.post("/补投序/挖洞", json={"设备键": key, "序": 2, "方式": "隔离"})

    con = sqlite3.connect(db.库路径)
    con.execute("DELETE FROM 序锚点账表 WHERE 设备键=?", (key,))
    con.commit()
    con.close()

    r = cli.post("/补投序/补洞", json={"设备键": key, "序": 2})
    assert r.status_code == 409, r.text
    assert "锚点" in r.json()["detail"]["原因"]

    # 校验重扫会为新检测缺口落锚（缺口账已存在，故不自动补写；先经外部删账再验可重落）。
    con = sqlite3.connect(db.库路径)
    con.execute("DELETE FROM 缺口账 WHERE 设备键=? AND 序=2", (key,))
    con.commit()
    con.close()
    assert cli.get("/补投序/校验", params={"设备键": key}).status_code == 200
    # 缺口重新登记并落锚后，补洞放行。
    ok = cli.post("/补投序/补洞", json={"设备键": key, "序": 2})
    assert ok.status_code == 200, ok.text
    v = cli.get("/补投序/校验", params={"设备键": key}).json()
    assert v["缺口序列表"] == [] and v["valid"] is True


def test_邻设备锚点不串用(cli):
    a, b = "a-dev", "b-dev"
    _离线三令(cli, a)
    cli.post("/补投序/挖洞", json={"设备键": a, "序": 2})
    assert _锚点(cli, a)["锚点编号"] is not None

    # B 直接删中间补投条造成缺口，但不经挖洞、不落锚点。
    _离线三令(cli, b)
    con = sqlite3.connect(db.库路径)
    con.execute("DELETE FROM 补投条 WHERE 设备键=? AND 序=2", (b,))
    con.commit()
    con.close()

    r = cli.post("/补投序/补洞", json={"设备键": b, "序": 2})
    assert r.status_code == 409, r.text
    assert "锚点缺失" in r.json()["detail"]["原因"]
    # A 的锚点仍是 A 的，不会被 B 取用。
    ka, kb = _锚点(cli, a), _锚点(cli, b)
    assert ka["锚点编号"] is not None
    assert kb["锚点编号"] is None or kb["设备键"] == b


def test_补洞票核销后不得二次使用(cli):
    key = "a-ticket"
    _离线三令(cli, key)
    # 制造两个洞：序 2 隔离、序 3 隔离（均在册，剩余序 1）。
    cli.post("/补投序/挖洞", json={"设备键": key, "序": 2, "方式": "隔离"})
    cli.post("/补投序/挖洞", json={"设备键": key, "序": 3, "方式": "隔离"})

    票 = "T-ONCE-001"
    r1 = cli.post("/补投序/补洞", json={"设备键": key, "序": 2, "补洞票": 票})
    assert r1.status_code == 200, r1.text
    assert r1.json()["补洞票"] == 票

    r2 = cli.post("/补投序/补洞", json={"设备键": key, "序": 3, "补洞票": 票})
    assert r2.status_code == 409, r2.text
    assert "补洞票" in r2.json()["detail"]["原因"]

    # 新票可核销另一缺口；核证口显示「补洞票有无」。
    r3 = cli.post("/补投序/补洞", json={"设备键": key, "序": 3, "补洞票": "T-ONCE-002"})
    assert r3.status_code == 200, r3.text
    核 = _锚点(cli, key)
    assert 核["补洞票有无"] is True
    assert 核["补洞票"] == "T-ONCE-002"


def test_缺锚点凭空补洞整拒_缺口哈希不符整拒(cli):
    key = "a-reject"
    _离线三令(cli, key)
    cli.post("/补投序/挖洞", json={"设备键": key, "序": 2})

    # 错误哈希整拒。
    bad = cli.post("/补投序/补洞", json={"设备键": key, "序": 2, "期望缺口哈希": "deadbeef"})
    assert bad.status_code == 409
    assert "哈希" in bad.json()["detail"]["原因"]

    # 序不在缺口列表整拒。
    off = cli.post("/补投序/补洞", json={"设备键": key, "序": 1})
    assert off.status_code == 409


def test_锚点审计追加_only(cli):
    key = "a-audit"
    _离线三令(cli, key)
    cli.post("/补投序/挖洞", json={"设备键": key, "序": 2})
    cli.post("/设备册/重连补投", json={"设备键": key})

    before = cli.get("/核证/序锚点/审计", params={"设备键": key}).json()["审计"]
    行数 = len(before)
    assert 行数 >= 1
    编号集 = {r["编号"] for r in before}

    # 校验不会删除或改写锚点；既有行逐字段不变。
    cli.get("/补投序/校验", params={"设备键": key})
    after = cli.get("/核证/序锚点/审计", params={"设备键": key}).json()["审计"]
    assert {r["编号"] for r in before}.issubset({r["编号"] for r in after})
    old = {r["编号"]: r for r in after if r["编号"] in 编号集}
    for r in before:
        assert old[r["编号"]] == r
    assert len(after) >= 行数


def test_抹锚点再续补场景_可区分(cli):
    r = cli.post("/演示/抹锚点再续补", json={"口径": "跳过"})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["ok"] is True, j["断言"]
    assert j["断言"]["更大序送达可区分"] is True
    assert j["基线"]["更大序送达"] is True
    assert j["抹锚点"]["更大序送达"] is False
    assert j["抹锚点"]["续补失败闭"] is True
    assert j["抹锚点"]["补洞整拒"] is True
    assert j["抹锚点"]["校验口"]["锚点有效"] is False
    assert j["抹锚点"]["校验口"]["全部缺口序列表"]


def test_指令廊按序过滤与期望下一序一致(cli):
    key = "a-gallery"
    _离线三令(cli, key)
    cli.post("/补投序/挖洞", json={"设备键": key, "序": 2})
    验 = cli.get("/补投序/校验", params={"设备键": key}).json()
    exp = 验["期望下一序"]
    rows = cli.get("/指令廊", params={"设备键": key, "序": exp}).json()
    assert len(rows) == 1 and rows[0]["序"] == exp
    # 过滤到的正是缺口/期望下一序所在令，且未被送达。
    assert rows[0]["状态"] != "送达"


def test_空洞令不得静默标已补_跳过与阻塞均失败闭(cli):
    """缺口账里的空洞序，其令在任何口径下都不得被重连/续补静默标成「已补/送达」。"""
    for 口 in ("阻塞", "跳过"):
        key = f"a-hollow-{口}"
        _离线三令(cli, key)
        cli.post("/补投序/口径", json={"设备键": key, "口径": 口})
        cli.post("/补投序/挖洞", json={"设备键": key, "序": 2, "方式": "隔离"})
        # 多跑几轮重连，空洞令始终不得被当成已补。
        for _ in range(3):
            cli.post("/设备册/重连补投", json={"设备键": key})
        空洞 = [x for x in cli.get("/指令廊", params={"设备键": key}).json() if x["序"] == 2][0]
        assert 空洞["状态"] != "送达", (口, 空洞)
        ticket = [t for t in cli.get("/补投条").json() if t["设备键"] == key and t["序"] == 2][0]
        assert ticket["状态"] == "已隔离", (口, ticket)
        账 = [g for g in cli.get("/缺口账", params={"设备键": key}).json() if g["序"] == 2]
        assert 账 and all(g["状态"] != "已补" for g in 账), (口, 账)
        # 校验口的已补令号里也绝不能出现空洞令。
        验 = cli.get("/补投序/校验", params={"设备键": key}).json()
        assert 空洞["令号"] not in 验["已补令号"]
