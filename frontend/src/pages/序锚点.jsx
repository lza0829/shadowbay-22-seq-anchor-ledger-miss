import React, { useCallback, useEffect, useState } from "react";
import { get } from "../api.js";

export default function 页序锚点() {
  const [键, set键] = useState("");
  const [草稿, set草稿] = useState("");
  const [现场, set现场] = useState(null);
  const [审计, set审计] = useState([]);
  const [err, setErr] = useState("");

  const 刷 = useCallback(async () => {
    setErr("");
    try {
      const q = 键 ? `?设备键=${encodeURIComponent(键)}` : "";
      const a = 键 ? `?设备键=${encodeURIComponent(键)}&限=200` : "?限=40";
      const [现, 审] = await Promise.all([get("/核证/序锚点" + q), get("/核证/序锚点/审计" + a)]);
      set现场(现);
      set审计(审.审计 || []);
    } catch (e) {
      setErr(String(e.message || e));
    }
  }, [键]);

  useEffect(() => {
    刷();
  }, [刷]);

  return (
    <div>
      <h1 className="题">序锚点核证</h1>
      <p className="述">
        序锚点账追加-only：缺口落成 / 补洞核销 / 续补推进各落一行。缺口列表与缺口哈希同源，
        补洞与续补须先读锚点；无锚点禁止抬期望下一序。
      </p>
      <div className="行">
        <label className="淡">设备键</label>
        <input
          className="输入"
          value={草稿}
          placeholder="留空查看全部锚点审计"
          onChange={(e) => set草稿(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && set键(草稿.trim())}
        />
        <button className="铜钮" onClick={() => set键(草稿.trim())}>选定设备</button>
        <button className="次" onClick={刷}>刷新</button>
      </div>
      {err && <pre className="码">{err}</pre>}

      <h3 className="小节题">核证口</h3>
      <pre className="码">{现场 ? JSON.stringify(现场, null, 2) : "（空）"}</pre>

      <h3 className="小节题">锚点审计（追加-only · 编号倒序）</h3>
      <table data-testid="锚点审计表">
        <thead>
          <tr>
            <th>编号</th>
            <th>设备键</th>
            <th>状态</th>
            <th>期望下一序</th>
            <th>缺口哈希</th>
            <th>补洞票</th>
            <th>锚时</th>
          </tr>
        </thead>
        <tbody>
          {审计.map((r) => (
            <tr key={r.编号} data-anchor-id={r.编号}>
              <td><b>#{r.编号}</b></td>
              <td>{r.设备键 || "—"}</td>
              <td className={r.状态 === "补洞核销" ? "好" : r.状态 === "缺口落成" || r.状态 === "人工挖洞" ? "坏" : "淡"}>
                {r.状态 || "—"}
              </td>
              <td>{r.期望下一序 ?? "—"}</td>
              <td className="淡" style={{ fontFamily: "var(--mono)" }}>{(r.缺口哈希 || "").slice(0, 16)}…</td>
              <td className="淡">{r.补洞票 || "—"}</td>
              <td className="淡">{r.时刻 || "—"}</td>
            </tr>
          ))}
          {审计.length === 0 && <tr><td colSpan={7} className="淡">暂无锚点行</td></tr>}
        </tbody>
      </table>
    </div>
  );
}
