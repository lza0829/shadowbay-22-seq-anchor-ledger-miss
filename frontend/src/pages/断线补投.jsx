import React, { useCallback, useEffect, useMemo, useState } from "react";
import { get, post } from "../api.js";

const 默设备 = "dev-bay-01";

function 序码({ n, tone }) {
  return <span className={`序码 ${tone || ""}`} data-seq={n}>{n}</span>;
}

export default function 断线补投() {
  const [key, setKey] = useState(默设备);
  const [draftKey, setDraftKey] = useState(默设备);
  const [挖序, set挖序] = useState(2);
  const [rows, setRows] = useState([]);
  const [账, set账] = useState([]);
  const [验, set验] = useState(null);
  const [口径, set口径] = useState("阻塞");
  const [锚, set锚] = useState(null);
  const [补洞票, set补洞票] = useState("");
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);

  const q = useMemo(() => encodeURIComponent(key), [key]);

  const 刷 = useCallback(async () => {
    try {
      const [all, led, v, a] = await Promise.all([
        get("/补投条"),
        get(`/缺口账?设备键=${encodeURIComponent(key)}`),
        get(`/补投序/校验?设备键=${encodeURIComponent(key)}`),
        get(`/核证/序锚点?设备键=${encodeURIComponent(key)}`),
      ]);
      setRows(all.filter((r) => r.设备键 === key));
      set账(led || []);
      set验(v);
      set锚(a);
      if (v && v.口径) set口径(v.口径);
    } catch (e) {
      setMsg("读取失败：" + e.message);
    }
  }, [key]);

  useEffect(() => {
    刷();
  }, [刷]);

  const 跑 = async (fn, okMsg) => {
    setBusy(true);
    setMsg("");
    try {
      const x = await fn();
      if (okMsg) setMsg(typeof okMsg === "function" ? okMsg(x) : okMsg);
      else if (x && x.说明) setMsg(x.说明);
      else setMsg("完成");
      await 刷();
      return x;
    } catch (e) {
      setMsg("操作失败（失败闭）：" + e.message);
      await 刷().catch(() => {});
    } finally {
      setBusy(false);
    }
  };

  const 离线三令 = () =>
    跑(async () => {
      await post("/设备册", { 设备键: key, 别名: key }).catch(() => {});
      await post("/设备册/断线", { 设备键: key });
      const out = [];
      for (let i = 1; i <= 3; i++) {
        out.push(await post("/指令廊/下发", { 设备键: key, 动作: `夹具令${i}` }));
      }
      return { 说明: `已离线连发三令，分配序 ${out.map((x) => x.序).join("/")}` };
    });

  const 挖洞 = (方式) =>
    跑(() => post("/补投序/挖洞", { 设备键: key, 序: Number(挖序), 方式 }),
      (x) => `已${方式}序 ${x.挖去序}（令 ${x.挖去令号}），缺口已入持久账`);

  const 重连 = () =>
    跑(() => post("/设备册/重连补投", { 设备键: key }),
      (x) => `${x.状态}：补投 ${x.补投数} 条${x.阻塞 ? `，缺口 ${JSON.stringify(x.缺口序列表)} 阻塞后续` : ""}`);

  const 设口径 = (k) =>
    跑(() => post("/补投序/口径", { 设备键: key, 口径: k }), `口径已置为 ${k}`);

  const 补洞 = (n) =>
    跑(
      () =>
        post("/补投序/补洞", {
          设备键: key,
          序: n,
          补洞票: 补洞票.trim() || undefined,
          期望缺口哈希: 验?.缺口列表哈希 || undefined,
        }),
      (x) => `序 ${n} 已人工补洞核销（票 ${x.补洞票}；缺口哈希已随锚点续写）`,
    );

  const 一键预置 = async (k) => {
    setBusy(true);
    setMsg("");
    try {
      const x = await post("/演示/挖洞" + k, {});
      setKey(x.设备键);
      setDraftKey(x.设备键);
      setMsg(`${k}对照已跑完：${x.断言.结论}`);
    } catch (e) {
      setMsg("预置失败：" + e.message);
    } finally {
      setBusy(false);
    }
  };

  const 开口账 = 账.filter((x) => x.状态 === "未处置" || x.状态 === "阻塞中");
  const 处置账 = 账.filter((x) => x.状态 !== "未处置" && x.状态 !== "阻塞中");
  const openGaps = 验?.缺口序列表 || [];

  return (
    <div>
      <h2 className="题">断线补投 · 补投序缺口</h2>
      <p className="述">
        序由序水位单调分配并与补投条同票落库，(设备,序) 唯一禁止同序双令。见缺口按口径
        <b> 阻塞</b>（更大序令不得送达）或 <b>跳过</b>（记隔离账后续投，空洞令不补）；缺口账持久可审计。
      </p>

      <div className="行">
        <label className="淡">设备键</label>
        <input
          className="输入"
          value={draftKey}
          onChange={(e) => setDraftKey(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && setKey(draftKey.trim() || 默设备)}
          placeholder="dev-bay-01"
        />
        <button className="铜钮" onClick={() => setKey(draftKey.trim() || 默设备)}>选定设备</button>
        <span className="淡">口径</span>
        {["阻塞", "跳过"].map((k) => (
          <button
            key={k}
            className={口径 === k ? "主钮" : ""}
            onClick={() => 设口径(k)}
            disabled={busy}
          >
            {k === "阻塞" ? "缺口阻塞" : "跳过空洞"}
          </button>
        ))}
        <button onClick={刷} disabled={busy}>刷新</button>
      </div>

      <div className="行">
        <button onClick={() => 跑(() => post("/设备册/断线", { 设备键: key }), "已断线")} disabled={busy}>
          模拟断线
        </button>
        <button className="铜钮" onClick={离线三令} disabled={busy}>夹具：离线连发三令</button>
        <label className="淡">挖去序</label>
        <input
          className="输入 窄"
          type="number"
          min={1}
          value={挖序}
          onChange={(e) => set挖序(e.target.value)}
        />
        <button className="铜钮" onClick={() => 挖洞("隔离")} disabled={busy}>人工隔离该序（挖中序）</button>
        <button onClick={() => 挖洞("删除")} disabled={busy}>人工删除该序</button>
        <button className="主钮" onClick={重连} disabled={busy}>重连并补投</button>
      </div>

      <div className="行">
        <span className="淡">一键 JSON 预置对照：</span>
        <button onClick={() => 一键预置("阻塞")} disabled={busy}>挖洞阻塞预置</button>
        <button onClick={() => 一键预置("跳过")} disabled={busy}>挖洞跳过预置</button>
        <label className="淡">补洞票号</label>
        <input
          className="输入"
          value={补洞票}
          onChange={(e) => set补洞票(e.target.value)}
          placeholder="留空自动生成（同一票号不得二次核销）"
          data-testid="补洞票输入"
        />
        {msg && <span className="讯" role="status">{msg}</span>}
      </div>

      {}
      <section className="缺口置顶" data-testid="缺口置顶" aria-label="未处置缺口置顶">
        <div className="缺口置顶眉">
          ⛔ 缺口序置顶（未处置 · 标红直到空洞令出现或人工补洞）
          <span className="缺口计数">{openGaps.length}</span>
        </div>
        <div className="锚点链" data-testid="缺口置顶锚点链">
          缺口置顶 → 序锚点：
          {锚 && 锚.锚点编号 != null ? (
            <b className={锚.valid ? "好" : "坏"}>
              锚点 #{锚.锚点编号} · {锚.valid ? "valid" : "无效"} ·
              缺口哈希 {String(锚.锚点缺口哈希 || "").slice(0, 12)}…
            </b>
          ) : (
            <b className="坏">锚点缺失（缺行即整拒补洞 / 续补）</b>
          )}
        </div>
        {开口账.length === 0 ? (
          <div className="缺口空">当前无未处置缺口{验 ? `（校验 valid=${String(验.valid)}）` : ""}</div>
        ) : (
          <table className="红表">
            <thead>
              <tr><th>缺口序</th><th>令号</th><th>来源</th><th>账状态</th><th>发现时</th><th>锚点</th><th>处置</th></tr>
            </thead>
            <tbody>
              {开口账.map((g) => (
                <tr key={g.缺口号} className="红行" data-gap-seq={g.序}>
                  <td><b className="坏 大序">{g.序}</b></td>
                  <td>{g.令号 || "—（原条已删）"}</td>
                  <td>{g.来源}</td>
                  <td className="坏">{g.状态}</td>
                  <td className="淡">{g.发现时}</td>
                  <td className="淡" data-anchor-seq={g.序}>
                    {锚 && 锚.锚点编号 != null
                      ? <a href="#序锚点核证" className={锚.valid ? "好" : "坏"}>#{锚.锚点编号}</a>
                      : <span className="坏">缺锚</span>}
                  </td>
                  <td><button className="小钮" onClick={() => 补洞(g.序)}>人工补洞</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      {}
      <section className="校验口" data-testid="校验口">
        <div className="校验口头">
          <b>校验口</b>
          <span className="淡">GET /补投序/校验?设备键={key}</span>
          <button className="小钮" onClick={刷}>重验</button>
        </div>
        {验 ? (
          <div className="校验格">
            <div className="kv"><span>设备键</span><b data-field="设备键">{验.设备键}</b></div>
            <div className="kv"><span>期望下一序</span><b data-field="期望下一序">{验.期望下一序}</b></div>
            <div className="kv">
              <span>valid</span>
              <b className={验.valid ? "好" : "坏"} data-field="valid">{String(验.valid)}</b>
            </div>
            <div className="kv"><span>口径 / 阻塞态</span><b>{验.口径} · {验.阻塞态}</b></div>
            <div className="kv kv宽">
              <span>缺口序列表（升序）</span>
              <b data-field="缺口序列表">
                {(验.缺口序列表 || []).length === 0
                  ? <span className="好">[] 无未处置缺口</span>
                  : 验.缺口序列表.map((n) => <序码 key={n} n={n} tone="红" />)}
              </b>
            </div>
            <div className="kv kv宽">
              <span>已补令号</span>
              <b data-field="已补令号" className="令号表">
                {(验.已补令号 || []).length ? 验.已补令号.join("，") : "（暂无）"}
              </b>
            </div>
            <div className="kv kv宽">
              <span>全部缺口（含已隔离跳过，审计）</span>
              <b>{(验.全部缺口序列表 || []).map((n) => <序码 key={n} n={n} tone="灰" />)}</b>
            </div>
            <div className="kv kv宽">
              <span>序锚点（缺口哈希同源 · 补洞/续补前置）</span>
              <b data-field="锚点">
                {验.锚点编号 != null ? (
                  <>
                    锚点 #{验.锚点编号} · 期望下一序 {验.锚点期望下一序} ·
                    哈希 <span className="序码 灰">{String(验.缺口列表哈希 || "").slice(0, 12)}</span> ·
                    <span className={验.锚点有效 ? "好" : "坏"}>
                      {验.锚点有效 ? " 一致" : " 不一致/缺失（禁止推进）"}
                    </span>
                    {验.补洞票有无 && <> · 最近补洞票 {验.补洞票}</>}
                  </>
                ) : (
                  <span className="坏">缺口可查但锚点缺失 —— 补洞 / 续补一律整拒</span>
                )}
              </b>
            </div>
          </div>
        ) : (
          <div className="淡">尚无校验结果（设备可能未入册）。</div>
        )}
      </section>

      {}
      <section className="校验口" id="序锚点核证" data-testid="锚点核证口">
        <div className="校验口头">
          <b>序锚点核证（与缺口置顶同屏对表）</b>
          <span className="淡">GET /核证/序锚点?设备键={key}</span>
          <button className="小钮" onClick={刷}>重验</button>
        </div>
        {锚 ? (
          <div className="校验格">
            <div className="kv"><span>设备键</span><b>{锚.设备键 || key}</b></div>
            <div className="kv"><span>期望下一序</span><b>{锚.期望下一序 ?? "—"}</b></div>
            <div className="kv"><span>补洞票有无</span><b className={锚.补洞票有无 ? "好" : "淡"}>{String(!!锚.补洞票有无)}</b></div>
            <div className="kv"><span>valid</span><b className={锚.valid ? "好" : "坏"}>{String(锚.valid)}</b></div>
            <div className="kv kv宽">
              <span>缺口列表 / 现场缺口哈希</span>
              <b>
                {(锚.缺口列表 || []).length
                  ? 锚.缺口列表.map((n) => <序码 key={n} n={n} tone="红" />)
                  : <span className="好">[] 无缺口</span>}
                <span className="淡"> · {锚.缺口哈希}</span>
              </b>
            </div>
            <div className="kv kv宽">
              <span>最新锚点行（追加-only 审计）</span>
              <b>
                {锚.锚点 ? (
                  <>
                    #{锚.锚点.编号} · {锚.锚点.状态} · 缺口哈希 {锚.锚点.缺口哈希} ·
                    期望下一序 {锚.锚点.期望下一序} · 锚时 {锚.锚点.时刻}
                  </>
                ) : <span className="坏">无锚点行</span>}
              </b>
            </div>
          </div>
        ) : (
          <div className="淡">尚无锚点核证结果。</div>
        )}
      </section>

      <h3 className="小节题">缺口账（持久 · 可审计 · 升序返回）</h3>
      <table data-testid="缺口账">
        <thead>
          <tr><th>序</th><th>令号</th><th>来源</th><th>状态</th><th>口径</th><th>发现时</th><th>处置时</th><th>详情</th></tr>
        </thead>
        <tbody>
          {账.map((g) => (
            <tr key={g.缺口号} className={g.状态 === "已补洞" ? "淡行" : g.状态 === "隔离跳过" ? "黄行" : "红底行"}>
              <td><b>{g.序}</b></td>
              <td>{g.令号 || "—"}</td>
              <td className="淡">{g.来源}</td>
              <td className={g.状态 === "已补洞" ? "好" : g.状态 === "隔离跳过" ? "警" : "坏"}>{g.状态}</td>
              <td>{g.口径}</td>
              <td className="淡">{g.发现时}</td>
              <td className="淡">{g.处置时 || "—"}</td>
              <td className="淡">{g.详情}</td>
            </tr>
          ))}
          {账.length === 0 && <tr><td colSpan={8} className="淡">暂无缺口账</td></tr>}
        </tbody>
      </table>

      <h3 className="小节题">补投条（{key}）</h3>
      <table>
        <thead>
          <tr><th>序</th><th>条号</th><th>令号</th><th>状态</th><th>入条</th><th>补投</th></tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr
              key={r.条号}
              className={r.状态 === "已隔离" ? "红底行" : r.状态 === "积压" && openGaps.length ? "滞行" : ""}
            >
              <td><b>{r.序}</b></td>
              <td>{r.条号}</td>
              <td>{r.令号}</td>
              <td className={r.状态 === "已补" ? "好" : r.状态 === "已隔离" ? "坏" : "淡"}>{r.状态}</td>
              <td className="淡">{r.入条时}</td>
              <td className="淡">{r.补投时 || "—"}</td>
            </tr>
          ))}
          {rows.length === 0 && <tr><td colSpan={6} className="淡">该设备暂无补投条，可点「夹具：离线连发三令」</td></tr>}
        </tbody>
      </table>

      {处置账.length > 0 && (
        <p className="淡 小注">已处置 {处置账.length} 条（隔离跳过 / 已补洞）保留在缺口账中可回翻，不会静默删除审计。</p>
      )}
    </div>
  );
}
