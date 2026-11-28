import React, { useCallback, useEffect, useState } from "react";
import { get, post } from "../api.js";

const 页大小 = 10;

export default function 指令廊() {
  const [data, setData] = useState({ 行: [], 总数: 0, 页: 1, 总页数: 1 });
  const [页, set页] = useState(1);
  const [序输入, set序输入] = useState("");
  const [序过滤, set序过滤] = useState("");
  const [设备输入, set设备输入] = useState("");
  const [设备过滤, set设备过滤] = useState("");
  const [last, setLast] = useState(null);
  const [msg, setMsg] = useState("");

  const 刷 = useCallback(async () => {
    const p = new URLSearchParams();
    p.set("页", String(页));
    p.set("页大小", String(页大小));
    if (序过滤 !== "") p.set("序", 序过滤);
    if (设备过滤) p.set("设备键", 设备过滤);
    try {
      setData(await get("/指令廊/分页?" + p.toString()));
    } catch (e) {
      setMsg(String(e));
    }
  }, [页, 序过滤, 设备过滤]);

  useEffect(() => {
    刷();
  }, [刷]);

  const 应用过滤 = () => {
    set页(1);
    set序过滤(序输入.trim());
    set设备过滤(设备输入.trim());
  };

  return (
    <div>
      <h2 className="题">指令廊</h2>
      <p className="述">在线直达为送达；离线入在途并进补投条带序积压；指纹不符即拒令。可按补投序过滤并翻页回查。</p>
      <div className="行">
        <button
          className="主钮"
          onClick={() =>
            post("/演示/下发").then((x) => {
              setLast(x);
              刷();
            })
          }
        >
          推演示令
        </button>
        <label className="淡">按序过滤</label>
        <input
          className="输入 窄"
          inputMode="numeric"
          placeholder="如 2"
          value={序输入}
          onChange={(e) => set序输入(e.target.value.replace(/[^\d]/g, ""))}
          onKeyDown={(e) => e.key === "Enter" && 应用过滤()}
          data-testid="序过滤输入"
        />
        <label className="淡">设备</label>
        <input
          className="输入"
          placeholder="设备键（可选）"
          value={设备输入}
          onChange={(e) => set设备输入(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && 应用过滤()}
        />
        <button className="铜钮" onClick={应用过滤} data-testid="序过滤钮">过滤</button>
        <button
          onClick={() => {
            set序输入("");
            set序过滤("");
            set设备输入("");
            set设备过滤("");
            set页(1);
          }}
        >
          清除
        </button>
        <button onClick={刷}>刷新</button>
        {last && (
          <span className="讯">
            最近 {last.令号} · {last.状态}{last.序 ? ` · 序 ${last.序}` : ""}
          </span>
        )}
        {msg && <span className="讯 坏">{msg}</span>}
      </div>

      {(序过滤 !== "" || 设备过滤) && (
        <div className="行">
          <span className="筛签">
            当前过滤：{序过滤 !== "" ? `序 = ${序过滤}` : ""} {设备过滤 ? `设备 = ${设备过滤}` : ""}
          </span>
        </div>
      )}

      <table data-testid="指令廊表">
        <thead>
          <tr>
            <th>补投序</th>
            <th>令号</th>
            <th>设备</th>
            <th>动作</th>
            <th>状态</th>
            <th>指纹</th>
            <th>说明</th>
          </tr>
        </thead>
        <tbody>
          {data.行.map((r) => (
            <tr key={r.令号} data-cmd-seq={r.序 ?? ""}>
              <td>{r.序 != null ? <b>{r.序}</b> : <span className="淡">—</span>}</td>
              <td>{r.令号}</td>
              <td>{r.设备键}</td>
              <td>{r.动作}</td>
              <td className={r.状态 === "拒令" ? "坏" : r.状态 === "送达" ? "好" : r.状态 === "已隔离" ? "坏" : "淡"}>
                {r.状态}
              </td>
              <td className="淡">{r.凭证指纹}</td>
              <td className="淡">{r.说明}</td>
            </tr>
          ))}
          {data.行.length === 0 && (
            <tr><td colSpan={7} className="淡">没有符合条件的指令</td></tr>
          )}
        </tbody>
      </table>

      <div className="行 分页" data-testid="分页">
        <button disabled={页 <= 1} onClick={() => set页((p) => Math.max(1, p - 1))}>
          ← 上一页（回翻）
        </button>
        <span className="讯">
          第 {data.页} / {data.总页数} 页 · 共 {data.总数} 条
        </span>
        <button disabled={页 >= data.总页数} onClick={() => set页((p) => p + 1)}>
          下一页 →
        </button>
      </div>
    </div>
  );
}
