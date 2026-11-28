
"""补投序缺口 —— 三令积压 / 挖中序 / 重连对照自动化。

运行：
    cd backend
    python -m pytest tests/test_补投序缺口.py -v

断言两条口径「可区分」：
- 阻塞：挖去中间序后重连，只补更小序，更大序令不得送达；校验口 valid=False。
- 跳过：记持久隔离账后续投更大序，但空洞中序令永不被当成已补/送达。
并覆盖：禁止同一序双令、序水位单调不复用、缺口升序持久、并发恰好一次、
校验口五字段契约、对影验可解释未齐、指令廊按序过滤、两个 JSON 预置。
"""
from __future__ import annotations

import concurrent.futures as cf
import sqlite3
import threading

import pytest

pytest.importorskip("httpx")  

from fastapi.testclient import TestClient  

from app import db, seed  
from app.main import app  
from app.modules.补投序缺口 import 重连补投引擎  


@pytest.fixture()
def cli(tmp_path, monkeypatch):
    
    monkeypatch.setattr(db, "库路径", tmp_path / "补投序缺口.db")
    seed.初始化库()
    with TestClient(app) as c:
        yield c


def _入册离线(c: TestClient, key: str):
    assert c.post("/设备册", json={"设备键": key, "别名": key}).status_code == 200
    assert c.post("/设备册/断线", json={"设备键": key}).status_code == 200


def _三令(c: TestClient, key: str):
    ids = []
    for i in range(3):
        r = c.post("/指令廊/下发", json={"设备键": key, "动作": f"令{i+1}"})
        assert r.status_code == 200, r.text
        j = r.json()
        ids.append(j)
    return ids


def test_序分配唯一连续且水位跨批次不复用(cli):
    key = "t-water"
    _入册离线(cli, key)
    seqs = [x["序"] for x in _三令(cli, key)]
    assert seqs == [1, 2, 3]
    
    assert cli.post("/设备册/重连补投", json={"设备键": key}).json()["补投数"] == 3
    cli.post("/设备册/断线", json={"设备键": key})
    more = [
        cli.post("/指令廊/下发", json={"设备键": key, "动作": "再令"}).json()["序"]
        for _ in range(2)
    ]
    assert more == [4, 5]


def test_数据库唯一索引禁止同一序双令(cli):
    key = "t-unique"
    _入册离线(cli, key)
    _三令(cli, key)
    con = sqlite3.connect(db.库路径)
    try:
        with pytest.raises(sqlite3.IntegrityError):
            con.execute(
                "INSERT INTO 补投条(条号,设备键,令号,序,状态,入条时) "
                "VALUES('Q-x','t-unique','CMD-x',2,'积压','t')"
            )
            con.commit()
    finally:
        con.close()


def test_阻塞口径_挖中序_更大序不得送达_校验口契约(cli):
    key = "t-block"
    _入册离线(cli, key)
    cmds = _三令(cli, key)
    mid = cmds[1]
    assert mid["序"] == 2

    
    d = cli.post("/补投序/挖洞", json={"设备键": key, "序": 2, "方式": "隔离"})
    assert d.status_code == 200, d.text

    r = cli.post("/设备册/重连补投", json={"设备键": key})
    assert r.status_code == 200
    body = r.json()
    assert body["阻塞"] is True
    assert body["补投数"] == 1
    assert body["缺口序列表"] == [2]

    
    v = cli.get("/补投序/校验", params={"设备键": key}).json()
    assert set(["设备键", "期望下一序", "缺口序列表", "已补令号", "valid"]).issubset(v)
    assert v["设备键"] == key
    assert v["期望下一序"] == 2
    assert v["缺口序列表"] == [2]
    assert v["valid"] is False
    assert len(v["已补令号"]) == 1

    
    gallery = {x["令号"]: x for x in cli.get("/指令廊", params={"设备键": key}).json()}
    assert gallery[cmds[0]["令号"]]["状态"] == "送达"
    assert gallery[cmds[1]["令号"]]["状态"] != "送达"
    assert gallery[cmds[2]["令号"]]["状态"] != "送达"
    
    again = cli.post("/设备册/重连补投", json={"设备键": key}).json()
    assert again["补投数"] == 0
    g2 = {x["令号"]: x for x in cli.get("/指令廊", params={"设备键": key}).json()}
    assert g2[cmds[2]["令号"]]["状态"] != "送达"
    assert g2[cmds[2]["令号"]]["状态"] == "在途"

    
    dy = [x for x in cli.get("/对影验").json() if x["设备键"] == key][0]
    assert dy["通过"] is False
    assert "缺口" in dy["说明"] and "阻塞" in dy["说明"]


def test_直接删中间补投条_校验口仍识别缺口(cli):
    key = "t-dbdel"
    _入册离线(cli, key)
    _三令(cli, key)
    con = sqlite3.connect(db.库路径)
    con.execute("DELETE FROM 补投条 WHERE 设备键=? AND 序=2", (key,))
    con.commit()
    con.close()
    v = cli.get("/补投序/校验", params={"设备键": key}).json()
    assert v["缺口序列表"] == [2]
    assert v["valid"] is False
    r = cli.post("/设备册/重连补投", json={"设备键": key}).json()
    assert r["阻塞"] is True and r["补投数"] == 1


def test_跳出口径_更大序送达_审计持久_空洞令未补(cli):
    key = "t-skip"
    _入册离线(cli, key)
    assert cli.post("/补投序/口径", json={"设备键": key, "口径": "跳过"}).status_code == 200
    cmds = _三令(cli, key)
    cli.post("/补投序/挖洞", json={"设备键": key, "序": 2, "方式": "隔离"})

    r = cli.post("/设备册/重连补投", json={"设备键": key}).json()
    assert r["阻塞"] is False
    assert sorted(r["已补令号"]) == sorted([cmds[0]["令号"], cmds[2]["令号"]])
    assert r["跳过缺口"] == [2]

    gallery = {x["令号"]: x for x in cli.get("/指令廊", params={"设备键": key}).json()}
    
    assert gallery[cmds[2]["令号"]]["状态"] == "送达"
    assert gallery[cmds[1]["令号"]]["状态"] != "送达"
    tickets = {t["序"]: t for t in cli.get("/补投条").json() if t["设备键"] == key}
    assert tickets[2]["状态"] == "已隔离"
    assert all(tickets[n]["状态"] == "已补" for n in (1, 3))

    
    led = cli.get("/缺口账", params={"设备键": key}).json()
    assert [x["序"] for x in led if x["序"] == 2] == [2]
    assert any(x["序"] == 2 and x["状态"] == "隔离跳过" for x in led)
    v = cli.get("/补投序/校验", params={"设备键": key}).json()
    assert 2 in v["全部缺口序列表"]
    assert v["已补令号"].count(cmds[1]["令号"]) == 0


def test_缺口列表升序稳定_多洞(cli):
    key = "t-multi"
    _入册离线(cli, key)
    for i in range(5):
        cli.post("/指令廊/下发", json={"设备键": key, "动作": f"m{i}"})
    cli.post("/补投序/挖洞", json={"设备键": key, "序": 4, "方式": "删除"})
    cli.post("/补投序/挖洞", json={"设备键": key, "序": 2, "方式": "删除"})
    v = cli.get("/补投序/校验", params={"设备键": key}).json()
    assert v["缺口序列表"] == [2, 4]
    led = cli.get("/缺口账", params={"设备键": key}).json()
    seqs = [x["序"] for x in led]
    assert seqs == sorted(seqs) == [2, 4]


def test_缺口账跨重启持久(cli, monkeypatch, tmp_path):
    key = "t-persist"
    _入册离线(cli, key)
    _三令(cli, key)
    cli.post("/补投序/挖洞", json={"设备键": key, "序": 2})
    cli.post("/设备册/重连补投", json={"设备键": key})
    before = cli.get("/缺口账", params={"设备键": key}).json()
    assert before

    
    seed.初始化库()
    with TestClient(app) as c2:
        after = c2.get("/缺口账", params={"设备键": key}).json()
    assert [(x["序"], x["状态"]) for x in after] == [(x["序"], x["状态"]) for x in before]
    assert after[0]["序"] == 2


def test_补洞后解除阻塞_后续可补齐(cli):
    key = "t-fill"
    _入册离线(cli, key)
    cmds = _三令(cli, key)
    cli.post("/补投序/挖洞", json={"设备键": key, "序": 2})
    cli.post("/设备册/重连补投", json={"设备键": key})
    assert cli.post("/补投序/补洞", json={"设备键": key, "序": 2}).status_code == 200
    r = cli.post("/设备册/重连补投", json={"设备键": key}).json()
    assert cmds[2]["令号"] in r["令号"]
    v = cli.get("/补投序/校验", params={"设备键": key}).json()
    assert v["缺口序列表"] == [] and v["valid"] is True


def test_并发重连恰好一次_无同一序双补(cli):
    key = "t-conc"
    _入册离线(cli, key)
    _三令(cli, key)

    barrier = threading.Barrier(8)

    def worker():
        barrier.wait()
        return 重连补投引擎(key)

    with cf.ThreadPoolExecutor(8) as ex:
        outs = list(ex.map(lambda _: worker(), range(8)))
    assert sum(o["补投数"] for o in outs) == 3
    rows = [
        r for r in cli.get("/补投条").json() if r["设备键"] == key
    ]
    assert sorted(r["状态"] for r in rows) == ["已补", "已补", "已补"]
    
    seen: list[str] = []
    for o in outs:
        for m in o["令号"]:
            assert m not in seen
            seen.append(m)
    assert len(seen) == 3


def test_指令廊按序过滤与分页回翻(cli):
    key = "t-filter"
    _入册离线(cli, key)
    _三令(cli, key)
    only2 = cli.get("/指令廊", params={"序": 2}).json()
    assert len(only2) == 1 and only2[0]["序"] == 2
    pg = cli.get("/指令廊/分页", params={"页": 1, "页大小": 2}).json()
    assert pg["总数"] >= 3 and pg["总页数"] >= 2 and len(pg["行"]) == 2
    pg2 = cli.get("/指令廊/分页", params={"页": 2, "页大小": 2}).json()
    assert pg2["页"] == 2 and pg2["行"] != pg["行"]


def test_两个json预置_阻塞与跳过对照(cli):
    b = cli.post("/演示/挖洞预置", params={"名": "预置挖洞阻塞"}).json()
    assert b["预置"]["口径"] == "阻塞"
    rb = b["运行"]
    assert rb["断言"]["模式可区分"] is True
    assert rb["校验口"]["缺口序列表"] == [2]
    assert rb["校验口"]["valid"] is False

    s = cli.post("/演示/挖洞预置", json={"名": "预置挖洞跳过"}).json()
    rs = s["运行"]
    assert s["预置"]["口径"] == "跳过"
    assert rs["断言"]["模式可区分"] is True
    assert rs["重连"]["补投数"] == 2
    assert any(x["状态"] == "隔离跳过" for x in rs["缺口账"])
