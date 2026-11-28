

"""补投序缺口 · 三令积压挖中序再重连 —— 阻塞/跳过可区分对照自动化。

零第三方依赖（仅标准库）。两种运行方式：

1) 针对已启动服务（默认探测 http://127.0.0.1:12100 ）：
       python3 自动化/补投序缺口_自动化.py
       基址=http://127.0.0.1:12100 python3 自动化/补投序缺口_自动化.py
       python3 自动化/补投序缺口_自动化.py --base-url http://127.0.0.1:7100 --prefix /api

2) 自拉起一次性 uvicorn（临时库，自动销毁）：
       python3 自动化/补投序缺口_自动化.py --spawn

退出码 0 表示全部断言通过；非 0 表示有断言失败。
脚本同时是「挖洞阻塞 / 挖洞跳过」两个 JSON 预置的可执行对照。
"""
from __future__ import annotations

import argparse
import atexit
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

根 = Path(__file__).resolve().parent.parent
后端 = 根 / "backend"
夹具 = 根 / "fixtures"

失败: list[str] = []
通过: list[str] = []


def 记录(ok: bool, 名: str, 细节: str = ""):
    (通过 if ok else 失败).append(名)
    print(f"  [{'PASS' if ok else 'FAIL'}] {名}" + (f" — {细节}" if 细节 else ""))


class 客:
    def __init__(self, base: str, prefix: str = ""):
        self.base = base.rstrip("/")
        self.prefix = prefix.rstrip("/")

    def _url(self, path: str, params: str = "") -> str:
        raw = self.base + self.prefix + path + (("?" + params) if params else "")
        
        
        p = urllib.parse.urlsplit(raw)
        return urllib.parse.urlunsplit((
            p.scheme,
            p.netloc,
            urllib.parse.quote(p.path, safe="/%"),
            urllib.parse.quote(p.query, safe="=&%+"),
            p.fragment,
        ))

    def req(self, method: str, path: str, body=None, params: str = "", timeout: float = 30):
        url = self._url(path, params)
        data = None
        headers = {}
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        r = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(r, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8")
                return resp.status, (json.loads(raw) if raw else None)
        except urllib.error.HTTPError as e:
            raw = e.read().decode("utf-8")
            try:
                return e.code, json.loads(raw)
            except Exception:
                return e.code, {"detail": raw}

    def get(self, path: str, params: str = ""):
        return self.req("GET", path, None, params)

    def post(self, path: str, body=None):
        return self.req("POST", path, body if body is not None else {})


def 等健康(k: 客, 秒: float = 40.0) -> bool:
    t0 = time.time()
    while time.time() - t0 < 秒:
        try:
            s, j = k.get("/健康")
            if s == 200 and j and j.get("ok"):
                return True
        except Exception:
            time.sleep(0.4)
    return False


def 空闲端口() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def 拉起服务() -> tuple[客, subprocess.Popen, str]:
    port = 空闲端口()
    tmp = tempfile.mkdtemp(prefix="gap-auto-")
    env = dict(os.environ)
    env["数据目录"] = tmp
    env["预置目录"] = str(夹具)
    py = sys.executable
    log = open(os.path.join(tmp, "uvicorn.log"), "wb")
    proc = subprocess.Popen(
        [py, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port)],
        cwd=str(后端),
        env=env,
        stdout=log,
        stderr=subprocess.STDOUT,
    )

    def 收尸():
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=8)
            except Exception:
                proc.kill()
        log.close()

    atexit.register(收尸)
    k = 客(f"http://127.0.0.1:{port}")
    if not 等健康(k):
        try:
            with open(log.name, "rb") as f:
                out = f.read(8000)
        except Exception:
            out = b""
        收尸()
        raise SystemExit("自拉起 uvicorn 失败：\n" + out.decode("utf-8", "ignore"))
    return k, proc, tmp


def 校验五字段(k: 客, key: str):
    s, v = k.get("/补投序/校验", f"设备键={urllib.parse.quote(key)}")
    记录(s == 200, "校验口 HTTP 200", str(s))
    for f in ("设备键", "期望下一序", "缺口序列表", "已补令号", "valid"):
        记录(f in v, f"校验口含字段 {f}")
    记录(isinstance(v.get("缺口序列表"), list), "缺口序列表为数组")
    记录(v.get("设备键") == key, "校验口设备键正确")
    return v


def 跑预置对照(k: 客, 名: str, 期望更大序送达: bool):
    print(f"\n=== JSON 预置对照：{名} ===")
    s, j = k.post("/演示/挖洞预置?名=" + urllib.parse.quote(名), {})
    if s != 200:

        s, j = k.get("/演示/挖洞预置", "名=" + urllib.parse.quote(名))
    记录(s == 200, f"预置 {名} 可执行", str(s))
    run = j.get("运行", j)
    a = run.get("断言", {})
    for 项, val in a.items():
        if isinstance(val, bool):
            记录(val, f"[{名}] {项}")
    记录(run.get("ok") is True, f"[{名}] 场景总断言 ok")
    v = run.get("校验口", {})
    记录(v.get("缺口序列表") == [2] or 2 in v.get("全部缺口序列表", []),
         f"[{名}] 缺口序为 2", str(v.get("缺口序列表")))

    key = run.get("设备键")
    s2, led = k.get("/缺口账", f"设备键={urllib.parse.quote(key)}")
    seqs = [x["序"] for x in led]
    记录(s2 == 200 and any(x == 2 for x in seqs), f"[{名}] 缺口账持久可查", str([(x['序'], x['状态']) for x in led]))
    记录(seqs == sorted(seqs), f"[{名}] 缺口账按序升序稳定", str(seqs))

    # 序锚点：缺口可查即有锚点行；缺口列表哈希与现场同源；补洞/续补可核。
    s3, 核 = k.get("/核证/序锚点", f"设备键={urllib.parse.quote(key)}")
    记录(s3 == 200, f"[{名}] 核证口 HTTP 200", str(s3))
    for f in ("设备键", "期望下一序", "缺口列表", "补洞票有无", "valid"):
        记录(f in (核 or {}), f"[{名}] 核证口含字段 {f}")
    记录(bool(核.get("缺口列表")) or bool(核.get("缺口序列表")), f"[{名}] 缺口可查")
    记录(核.get("锚点编号") is not None, f"[{名}] 缺口可查即有锚点行", str(核.get("锚点编号")))
    记录(核.get("锚点缺口哈希") == 核.get("缺口哈希") == v.get("缺口列表哈希"),
         f"[{名}] 缺口列表哈希与锚点同源")

    s4, 审 = k.get("/核证/序锚点/审计", f"设备键={urllib.parse.quote(key)}")
    记录(s4 == 200 and len(审.get("审计", [])) > 0, f"[{名}] 锚点审计追加可查", f"{len((审 or {}).get('审计', []))} 行")
    return run


def 抹锚点再续补对照(k: 客, 基线键: str):
    print("\n=== 抹锚点后再续补：更大序是否送达可区分 ===")
    key = "auto-wipe"
    k.post("/设备册", {"设备键": key, "别名": "抹锚夹具"})
    k.post("/设备册/断线", {"设备键": key})
    for i in range(3):
        k.post("/指令廊/下发", {"设备键": key, "动作": f"抹锚令{i}"})
    k.post("/补投序/口径", {"设备键": key, "口径": "跳过"})
    k.post("/补投序/挖洞", {"设备键": key, "序": 2, "方式": "隔离"})

    s, 核 = k.get("/核证/序锚点", f"设备键={urllib.parse.quote(key)}")
    记录(s == 200 and 核.get("锚点编号") is not None, "抹锚前缺口有锚点行", str(核.get("锚点编号")))

    # 场景接口内部会抹锚并重连（外部直接删行不好经 HTTP 做），断言其结论。
    s2, j = k.post("/演示/抹锚点再续补", {"口径": "跳过"})
    记录(s2 == 200, "抹锚点再续补场景可执行", str(s2))
    if s2 == 200:
        a = j.get("断言", {})
        for 项, val in a.items():
            if isinstance(val, bool):
                记录(val, f"[抹锚] {项}")
        记录(j.get("基线", {}).get("更大序送达") is True, "[抹锚] 基线：锚点在，更大序送达")
        记录(j.get("抹锚点", {}).get("更大序送达") is False, "[抹锚] 抹锚后：更大序未送达")
        记录(j.get("抹锚点", {}).get("续补失败闭") is True, "[抹锚] 抹锚后续补失败闭")
        记录(j.get("抹锚点", {}).get("补洞整拒") is True, "[抹锚] 抹锚后补洞整拒")
        记录(
            j.get("基线", {}).get("更大序送达") is True
            and j.get("抹锚点", {}).get("更大序送达") is False,
            "[抹锚] 更大序送达与否可区分",
        )


def 真实并发恰好一次(k: 客):
    print("\n=== 真实 HTTP 并发重连：恰好一次 / 禁止同一序双令 ===")
    key = "auto-conc"
    k.post("/设备册", {"设备键": key, "别名": "并发夹具"})
    k.post("/设备册/断线", {"设备键": key})
    for i in range(3):
        s, j = k.post("/指令廊/下发", {"设备键": key, "动作": f"并发令{i}"})
        assert s == 200, j
    results: list[dict] = []
    lock = threading.Lock()
    bar = threading.Barrier(8)

    def worker():
        bar.wait()
        s, j = k.post("/设备册/重连补投", {"设备键": key})
        with lock:
            results.append((s, j))

    ts = [threading.Thread(target=worker) for _ in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    total = sum((j or {}).get("补投数", 0) for s, j in results if s == 200)
    记录(total == 3, "8 并发重连补投总数恰为 3（无重复补投）", f"total={total}")
    all_ids = []
    dup = False
    for _, j in results:
        for m in (j or {}).get("令号", []):
            if m in all_ids:
                dup = True
            all_ids.append(m)
    记录(not dup and len(all_ids) == 3, "各令号在并发响应中至多出现一次", f"ids={len(all_ids)}")
    s, rows = k.get("/补投条")
    mine = [r for r in rows if r["设备键"] == key]
    记录(len(mine) == 3 and all(r["状态"] == "已补" for r in mine), "三张票最终均且仅为已补")


def 主():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", default=os.environ.get("基址") or os.environ.get("BASE_URL"))
    ap.add_argument("--prefix", default=os.environ.get("前缀", ""))
    ap.add_argument("--spawn", action="store_true")
    args = ap.parse_args()

    proc = None
    tmp = None
    if args.base_url:
        k = 客(args.base_url, args.prefix)
        记录(等健康(k, 5), "目标服务健康检查")
    elif args.spawn:
        k, proc, tmp = 拉起服务()
        print(f"自拉起服务于 {k.base}（数据目录 {tmp}）")
    else:
        probe = 客("http://127.0.0.1:12100")
        if 等健康(probe, 2):
            k = probe
            print("复用已运行服务 http://127.0.0.1:12100")
        else:
            k, proc, tmp = 拉起服务()
            print(f"未探测到存量服务，自拉起于 {k.base}（数据目录 {tmp}）")

    try:
        
        b = 跑预置对照(k, "预置挖洞阻塞", False)
        s = 跑预置对照(k, "预置挖洞跳过", True)

        
        print("\n=== 校验口契约 ===")
        v = 校验五字段(k, b["设备键"])
        记录(v["valid"] is False and v["期望下一序"] == 2, "阻塞口径 valid=false / 期望下一序=2",
             f"valid={v['valid']} exp={v['期望下一序']}")

        
        print("\n=== 可区分性 ===")
        记录(b["断言"]["模式可区分"], "阻塞口径断言：更大序令未送达")
        记录(s["断言"]["模式可区分"], "跳出口径断言：更大序令已送达且审计在账")

        # 缺口置顶链到锚点 + 指令廊按序过滤与期望下一序一致
        print("\n=== 缺口置顶链锚点 / 指令廊按序过滤 ===")
        v = 校验五字段(k, b["设备键"])
        s5, rows = k.get("/指令廊", f"设备键={urllib.parse.quote(b['设备键'])}&序={v['期望下一序']}")
        记录(s5 == 200 and len(rows) == 1 and rows[0]["序"] == v["期望下一序"],
             "指令廊按序过滤命中期望下一序", f"期望下一序={v['期望下一序']}")

        真实并发恰好一次(k)
        抹锚点再续补对照(k, b["设备键"])
    finally:
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=8)
            except Exception:
                proc.kill()

    print("\n" + "=" * 64)
    print(f"通过 {len(通过)} 项，失败 {len(失败)} 项")
    if 失败:
        print("失败项：")
        for x in 失败:
            print(" - " + x)
        sys.exit(1)
    print("全部断言通过：阻塞/跳过可区分，同一序无双令，缺口持久可审计，并发失败闭。")
    sys.exit(0)


if __name__ == "__main__":
    主()
