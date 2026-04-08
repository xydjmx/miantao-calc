"""
面套成本计算器 — Excel模板工作流版 v2

正确的成本计算逻辑（匹配参考 Cost Model）：
  1. 原材料成本(RM) = Σ(净用量/利用率 × 单价)
  2. 外购件成本(HOP) = Σ(数量 × 单价)
  3. RM Overhead = RM × rm_overhead%
  4. HOP Overhead = HOP × hop_overhead%
  5. RM Freight = RM × rm_freight%
  6. HOP Freight = HOP × hop_freight%
  7. Total Material = RM + RM_OH + RM_FR + HOP + HOP_OH + HOP_FR
  8. Process = cut_time × labor_rate + sew_time × (labor_rate + burden_rate)
  9. Mfg Cost = Total Material + Process
  10. Scrap = Mfg × scrap%
  11. Cost of Sales = Mfg + Scrap
  12. SGA = Mfg × sga%      ← 基数是制造总成本，不是CoS
  13. Profit = Mfg × profit% ← 同上
  14. FCA = CoS + SGA + Profit + Amort + Others
  15. DDP = FCA + Packaging + Outbound

启动: streamlit run miantao_app.py
"""

import streamlit as st
import pandas as pd
import numpy as np
from io import BytesIO
from datetime import datetime

# ═══════════════════════════════════════════════════════════════
st.set_page_config(page_title="面套成本计算器", page_icon="🚗", layout="wide", initial_sidebar_state="collapsed")

st.markdown("""<style>
.card{border:1px solid #ddd;border-radius:10px;padding:20px;margin:10px 0;background:#fafafa}
.card-header{font-size:18px;font-weight:600;margin-bottom:15px;color:#333;border-bottom:2px solid #e74c3c;padding-bottom:8px}
.step-num{display:inline-block;background:#e74c3c;color:white;border-radius:50%;width:28px;height:28px;text-align:center;line-height:28px;font-weight:bold;margin-right:8px}
.shared{background:#e8f5e9;color:#2e7d32;padding:2px 8px;border-radius:4px;font-size:12px}
</style>""", unsafe_allow_html=True)

# ═══════════════════════════════════════════════════════════════
# 默认费率（从参考模型提取）
# ═══════════════════════════════════════════════════════════════
DEFAULT_RATES = dict(
    labor_rate=5/36,           # RMB/min (直接人工费率 ≈ 0.138889)
    burden_rate=17/216,        # RMB/min (机器Burden费率 ≈ 0.078704)
    rm_overhead=0.015,         # 原材料管理费率 1.5%
    hop_overhead=0.015,        # 外购件管理费率 1.5%
    rm_freight=0.030,          # 原材料入厂运费率 3%
    hop_freight=0.045,         # 外购件入厂运费率 4.5%
    scrap=0.001,               # 废料率 0.1%
    sga=0.05,                  # SGA费率 5%
    profit=0.04,               # 利润率 4%
    amortization=0,            # 摊销费用
    packaging=0,               # 包装费用
    outbound=0,                # 外发运费
    others=0,                  # 其他费用
)

# ═══════════════════════════════════════════════════════════════
# 计算引擎
# ═══════════════════════════════════════════════════════════════
def _f(v, d=0.0):
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return d
    try:
        return float(v)
    except (ValueError, TypeError):
        return d


def calc(cov, fabs, prts, mat_db, prt_db):
    """
    计算单个面套的完整成本。
    mat_db: {材料名: {price, utilization}}
    prt_db: {零件名: {price, unit}}
    """
    dr = dict(DEFAULT_RATES)
    # 从面套清单覆盖费率
    dr["labor_rate"]   = _f(cov.get("直接人工费率"), dr["labor_rate"])
    dr["burden_rate"]  = _f(cov.get("机器Burden费率"), dr["burden_rate"])
    dr["rm_overhead"]  = _f(cov.get("原材料管理费率"), dr["rm_overhead"])
    dr["hop_overhead"] = _f(cov.get("外购件管理费率"), dr["hop_overhead"])
    dr["rm_freight"]   = _f(cov.get("原材料入厂运费率"), dr["rm_freight"])
    dr["hop_freight"]  = _f(cov.get("外购件入厂运费率"), dr["hop_freight"])
    dr["scrap"]        = _f(cov.get("废料率"), dr["scrap"])
    dr["amortization"] = _f(cov.get("摊销费用_RMB"), 0)
    dr["others"]       = _f(cov.get("其他费用_RMB"), 0)
    dr["sga"]          = _f(cov.get("SGA费率"), dr["sga"])
    dr["profit"]       = _f(cov.get("利润率"), dr["profit"])
    dr["packaging"]    = _f(cov.get("包装费用_RMB"), 0)
    dr["outbound"]     = _f(cov.get("外发运费_RMB"), 0)

    cut_t = _f(cov.get("裁剪工时_min"))
    sew_t = _f(cov.get("缝纫工时_min"))

    # ── 原材料成本 (Raw Materials) ──
    mds = []
    rm = 0.0
    for f in fabs:
        nm = str(f.get("材料名称", "")).strip()
        nu = _f(f.get("净用量_m2"))
        db = mat_db.get(nm, {})
        pr = _f(f.get("单价_RMBm2"), db.get("price", 0))
        ut = _f(f.get("利用率"), db.get("utilization", 0.8))
        gr = nu / ut if ut > 0 else 0
        c = gr * pr
        rm += c
        mds.append(dict(
            面套编号=cov["面套编号"], 面套名称=cov.get("面套名称", ""),
            材料名称=nm, 净用量_m2=round(nu, 6), 利用率=ut,
            毛用量_m2=round(gr, 6), 单价_RMBm2=pr, 材料成本_RMB=round(c, 4),
        ))

    # ── 外购件成本 (Hang on Parts) ──
    pds = []
    hop = 0.0
    for p in prts:
        nm = str(p.get("零件名称", "")).strip()
        db = prt_db.get(nm, {})
        pp = _f(p.get("单价_RMB"), db.get("price", 0))
        pq = _f(p.get("数量"))
        pc = pp * pq
        hop += pc
        pds.append(dict(
            面套编号=cov["面套编号"], 面套名称=cov.get("面套名称", ""),
            零件名称=nm, 单价_RMB=pp, 数量=pq, 小计_RMB=round(pc, 4),
        ))

    # ── 分层成本计算（匹配参考模型） ──
    rm_overhead  = rm * dr["rm_overhead"]
    hop_overhead = hop * dr["hop_overhead"]
    rm_freight   = rm * dr["rm_freight"]
    hop_freight  = hop * dr["hop_freight"]

    total_material = rm + rm_overhead + rm_freight + hop + hop_overhead + hop_freight

    # 工序成本 = 裁剪工时×人工 + 缝纫工时×(人工+Burden)
    process = cut_t * dr["labor_rate"] + sew_t * (dr["labor_rate"] + dr["burden_rate"])

    mfg_cost = total_material + process
    scrap = mfg_cost * dr["scrap"]
    cost_of_sales = mfg_cost + scrap
    sga = mfg_cost * dr["sga"]       # SGA 基数 = 制造总成本
    profit = mfg_cost * dr["profit"] # Profit 基数 = 制造总成本
    fca = cost_of_sales + sga + profit + dr["amortization"] + dr["others"]
    ddp = fca + dr["packaging"] + dr["outbound"]

    summary = dict(
        面套编号=cov["面套编号"], 面套名称=cov.get("面套名称", ""), 供应商=cov.get("供应商", ""),
        面料种数=len(fabs), 零件种数=len(prts),
        原材料总成本=round(rm, 4),
        原材料管理费=round(rm_overhead, 4),
        原材料运费=round(rm_freight, 4),
        外购件总成本=round(hop, 4),
        外购件管理费=round(hop_overhead, 4),
        外购件运费=round(hop_freight, 4),
        材料合计=round(total_material, 4),
        工序成本=round(process, 4),
        制造总成本=round(mfg_cost, 4),
        废料费=round(scrap, 4),
        销售成本=round(cost_of_sales, 4),
        SGA费=round(sga, 4),
        利润=round(profit, 4),
        包装费=dr["packaging"], 外发运费=dr["outbound"],
        FCA单价=round(fca, 4), DDP单价=round(ddp, 4),
    )
    return summary, mds, pds


# ═══════════════════════════════════════════════════════════════
# 模板生成
# ═══════════════════════════════════════════════════════════════
def gen_template():
    buf = BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as w:
        # 使用说明
        pd.DataFrame(dict(步骤=["第1步","第2步","第3步","第4步"], 说明=[
            "在【面套清单】中每行填一个面套基本信息和工时（费率有默认值可直接用）",
            "在【面料明细】中填每个面套的面料/泡棉，每行一种（编号必须和面套清单一致）",
            "在【零件明细】中填每个面套的外购件，每行一个（编号必须和面套清单一致）",
            "上传到本网页，系统自动识别重复面料/零件，只需填一次价格，然后一键计算导出"
        ])).to_excel(w, sheet_name="使用说明", index=False)

        # 面套清单
        cols = ["面套编号","面套名称","供应商","终身产量","年均产量",
                "裁剪工时_min","缝纫工时_min",
                "直接人工费率","机器Burden费率","原材料管理费率","外购件管理费率",
                "原材料入厂运费率","外购件入厂运费率","废料率",
                "摊销费用_RMB","其他费用_RMB","SGA费率","利润率","包装费用_RMB","外发运费_RMB","备注"]
        descs = ["唯一标识","如：40RB-PREMIUM","供应商","Life-time","Yearly","裁剪min","缝纫min",
                 "RMB/min","RMB/min","RM Overhead","HOP Overhead","RM Freight","HOP Freight","Scrap",
                 "Amort.","Others","SGA","Profit","Pack.","Outbound",""]
        defs = ["","","",7000,1000,0,0,
                DEFAULT_RATES["labor_rate"],DEFAULT_RATES["burden_rate"],
                DEFAULT_RATES["rm_overhead"],DEFAULT_RATES["hop_overhead"],
                DEFAULT_RATES["rm_freight"],DEFAULT_RATES["hop_freight"],DEFAULT_RATES["scrap"],
                0,0,DEFAULT_RATES["sga"],DEFAULT_RATES["profit"],0,0,""]
        df = pd.DataFrame([defs], columns=cols)
        df.to_excel(w, sheet_name="面套清单", index=False, startrow=3)
        ws = w.sheets["面套清单"]
        ws.merge_cells("A1:U1")
        ws["A1"] = "面套清单  （每行一个面套）"
        ws["A1"].font = ws["A1"].font.copy(bold=True, size=13)
        for j, c in enumerate(cols, 1):
            ws.cell(row=3, column=j, value=c).font = ws.cell(row=3, column=j).font.copy(bold=True)
        for j, d in enumerate(descs, 1):
            ws.cell(row=4, column=j, value=d)
        for r in range(6, 60):
            for j in range(8, 22):
                ws.cell(row=r, column=j, value=defs[j-1])

        # 面料明细
        fc = ["面套编号","材料名称","净用量_m2","单位"]
        fd = ["与面套清单一致","面料/泡棉名称","净面积(m²)","m²"]
        pd.DataFrame([["","","","m²"]], columns=fc).to_excel(w, sheet_name="面料明细", index=False, startrow=2)
        ws = w.sheets["面料明细"]
        ws.merge_cells("A1:D1")
        ws["A1"] = "面料明细  （每行一种面料，同一面套可填多行）"
        ws["A1"].font = ws["A1"].font.copy(bold=True, size=13)
        for j, c in enumerate(fc, 1):
            ws.cell(row=2, column=j, value=c).font = ws.cell(row=2, column=j).font.copy(bold=True)
        for j, d in enumerate(fd, 1):
            ws.cell(row=3, column=j, value=d)
        for r in range(5, 320):
            ws.cell(row=r, column=4, value="m²")

        # 零件明细
        pc = ["面套编号","零件名称","数量"]
        pdesc = ["与面套清单一致","外购件名称","每件面套用量"]
        pd.DataFrame([["","",""]], columns=pc).to_excel(w, sheet_name="零件明细", index=False, startrow=2)
        ws = w.sheets["零件明细"]
        ws.merge_cells("A1:C1")
        ws["A1"] = "零件明细  （每行一个外购件，同一面套可填多行）"
        ws["A1"].font = ws["A1"].font.copy(bold=True, size=13)
        for j, c in enumerate(pc, 1):
            ws.cell(row=2, column=j, value=c).font = ws.cell(row=2, column=j).font.copy(bold=True)
        for j, d in enumerate(pdesc, 1):
            ws.cell(row=3, column=j, value=d)

    buf.seek(0)
    return buf


# ═══════════════════════════════════════════════════════════════
# 模板解析
# ═══════════════════════════════════════════════════════════════
def parse_template(buf):
    """返回 covers, fabrics, parts (list of dict)"""
    xls = pd.ExcelFile(buf)

    # 面套清单
    dc = pd.read_excel(xls, sheet_name="面套清单", header=2)
    dc = dc.rename(columns={c: c.strip() for c in dc.columns})
    dc = dc.dropna(subset=[c for c in dc.columns if "编号" in str(c)])
    id_col = [c for c in dc.columns if "编号" in str(c)][0]
    dc = dc[dc[id_col].astype(str).apply(lambda x: x[0].isdigit() if x else False)]
    # 统一将面套编号转为字符串（避免int vs str不匹配）
    dc[id_col] = dc[id_col].astype(str).str.strip()
    covers = dc.to_dict("records")

    # 面料明细
    df = pd.read_excel(xls, sheet_name="面料明细", header=1)
    df = df.rename(columns={c: c.strip() for c in df.columns})
    id_c = next((c for c in df.columns if "编号" in str(c)), None)
    nm_c = next((c for c in df.columns if "名称" in str(c)), None)
    area_c = next((c for c in df.columns if any(k in str(c) for k in ["净用量","净面积","面积","用量"])), None)
    if id_c and nm_c:
        df = df.dropna(subset=[id_c, nm_c])
        df = df[~df[id_c].astype(str).str.contains("编号|说明|一致|面套")]
        fabrics = []
        for _, row in df.iterrows():
            cid_raw = str(row[id_c]).strip()
            # 去掉 float 导致的 ".0" 后缀（如 "1.0" → "1"）
            if cid_raw.endswith(".0") and cid_raw[:-2].lstrip("-").isdigit():
                cid_raw = cid_raw[:-2]
            fabrics.append({
                "面套编号": cid_raw,
                "材料名称": str(row[nm_c]).strip(),
                "净用量_m2": _f(row.get(area_c)) if area_c else 0,
            })
    else:
        fabrics = []

    # 零件明细
    dp = pd.read_excel(xls, sheet_name="零件明细", header=1)
    dp = dp.rename(columns={c: c.strip() for c in dp.columns})
    id_c2 = next((c for c in dp.columns if "编号" in str(c)), None)
    nm_c2 = next((c for c in dp.columns if "名称" in str(c)), None)
    qty_c = next((c for c in dp.columns if "数量" in str(c)), None)
    if id_c2 and nm_c2:
        dp = dp.dropna(subset=[id_c2, nm_c2])
        dp = dp[~dp[id_c2].astype(str).str.contains("编号|说明|一致|面套")]
        parts = []
        for _, row in dp.iterrows():
            cid_raw = str(row[id_c2]).strip()
            if cid_raw.endswith(".0") and cid_raw[:-2].lstrip("-").isdigit():
                cid_raw = cid_raw[:-2]
            parts.append({
                "面套编号": cid_raw,
                "零件名称": str(row[nm_c2]).strip(),
                "数量": _f(row.get(qty_c)) if qty_c else 0,
            })
    else:
        parts = []

    return covers, fabrics, parts


# ═══════════════════════════════════════════════════════════════
# 结果导出
# ═══════════════════════════════════════════════════════════════
def gen_results(summaries, mat_details, part_details):
    buf = BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as w:
        # 汇总
        cols = ["面套编号","面套名称","供应商","面料种数","零件种数",
                "原材料总成本","原材料管理费","原材料运费",
                "外购件总成本","外购件管理费","外购件运费",
                "材料合计","工序成本","制造总成本","废料费",
                "销售成本","SGA费","利润","包装费","外发运费","FCA单价","DDP单价"]
        df_s = pd.DataFrame(summaries)
        df_s.columns = cols
        df_s.to_excel(w, sheet_name="汇总结果", index=False, startrow=1)
        ws = w.sheets["汇总结果"]
        ws.merge_cells("A1:V1")
        ws["A1"] = "面套成本计算汇总"
        ws["A1"].font = ws["A1"].font.copy(bold=True, size=13)

        # 面料明细
        if mat_details:
            pd.DataFrame(mat_details).to_excel(w, sheet_name="面料成本明细", index=False, startrow=1)
            ws = w.sheets["面料成本明细"]
            ws.merge_cells("A1:G1")
            ws["A1"] = "面料成本明细"
            ws["A1"].font = ws["A1"].font.copy(bold=True, size=13)

        # 零件明细
        if part_details:
            pd.DataFrame(part_details).to_excel(w, sheet_name="零件成本明细", index=False, startrow=1)
            ws = w.sheets["零件成本明细"]
            ws.merge_cells("A1:F1")
            ws["A1"] = "零件成本明细"
            ws["A1"].font = ws["A1"].font.copy(bold=True, size=13)

        # 成本结构占比
        rows = []
        for s in summaries:
            fca = s.get("FCA单价", 0)
            if fca > 0:
                rows.append(dict(
                    面套编号=s["面套编号"], 面套名称=s["面套名称"],
                    原材料占比=round(s["原材料总成本"]/fca*100, 1),
                    外购件占比=round(s["外购件总成本"]/fca*100, 1),
                    工序成本占比=round(s["工序成本"]/fca*100, 1),
                    废料SGA利润等=round((s["废料费"]+s["SGA费"]+s["利润"])/fca*100, 1),
                    FCA单价=s["FCA单价"], DDP单价=s["DDP单价"],
                ))
        if rows:
            pd.DataFrame(rows).to_excel(w, sheet_name="成本结构占比", index=False, startrow=1)
            ws = w.sheets["成本结构占比"]
            ws.merge_cells("A1:H1")
            ws["A1"] = "成本结构占比分析"
            ws["A1"].font = ws["A1"].font.copy(bold=True, size=13)

    buf.seek(0)
    return buf


# ═══════════════════════════════════════════════════════════════
# 界面
# ═══════════════════════════════════════════════════════════════
st.title("🚗 面套成本计算器")
st.caption("基于 Excel 模板的面套成本核算工具 — 重复面料/零件自动识别，价格只填一次")

tab1, tab2 = st.tabs(["📥 Step 1-2: 下载模板 & 上传填写", "📊 Step 3-4: 补全价格 & 计算导出"])

# ═══════════════════════════════════════════════════════════════
with tab1:
    col_a, col_b = st.columns([1, 1])

    with col_a:
        st.markdown('<div class="card"><div class="card-header"><span class="step-num">1</span>下载空白模板</div>', unsafe_allow_html=True)
        st.markdown("下载后用 Excel 打开填写：")
        st.markdown("- **面套清单**: 每行一个面套（编号、名称、工时、费率）")
        st.markdown("- **面料明细**: 每行一种面料（编号、材料名、净面积）")
        st.markdown("- **零件明细**: 每行一个零件（编号、零件名、数量）")
        tpl = gen_template()
        st.download_button("📥 下载模板 Excel", data=tpl, file_name=f"面套模板_{datetime.now().strftime('%Y%m%d')}.xlsx",
                           mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                           type="primary", use_container_width=True)
        st.markdown('</div>', unsafe_allow_html=True)

    with col_b:
        st.markdown('<div class="card"><div class="card-header"><span class="step-num">2</span>上传填好的模板</div>', unsafe_allow_html=True)
        uploaded = st.file_uploader("选择填写好的模板文件", type=["xlsx"], key="tpl_upload")
        if uploaded:
            try:
                covers, fabrics, parts = parse_template(uploaded)
                st.session_state["covers"] = covers
                st.session_state["fabrics"] = fabrics
                st.session_state["parts"] = parts

                cover_ids = {c.get("面套编号","") for c in covers}
                mat_names = set()
                mat_cover_map = {}
                for f in fabrics:
                    nm = f.get("材料名称","").strip()
                    if nm:
                        mat_names.add(nm)
                        mat_cover_map.setdefault(nm, set()).add(f.get("面套编号",""))

                prt_names = set()
                prt_cover_map = {}
                for p in parts:
                    nm = p.get("零件名称","").strip()
                    if nm:
                        prt_names.add(nm)
                        prt_cover_map.setdefault(nm, set()).add(p.get("面套编号",""))

                shared_mats = {k: v for k, v in mat_cover_map.items() if len(v) > 1}
                shared_prts = {k: v for k, v in prt_cover_map.items() if len(v) > 1}

                c1, c2, c3, c4 = st.columns(4)
                c1.metric("面套数", len(covers))
                c2.metric("面料种类", len(mat_names))
                c3.metric("零件种类", len(prt_names))
                c4.metric("重复面料", len(shared_mats))

                with st.expander("📋 面套清单预览"):
                    df_preview = pd.DataFrame(covers)
                    df_preview.columns = [str(c).strip() for c in df_preview.columns]
                    st.dataframe(df_preview, use_container_width=True, hide_index=True)

                if fabrics:
                    with st.expander("🧵 面料明细预览 (%d 行)" % len(fabrics)):
                        fab_preview = []
                        for f in fabrics:
                            nm = f.get("材料名称","")
                            shared = "✅ %d个面套共用" % len(mat_cover_map.get(nm, set())) if nm in shared_mats else ""
                            fab_preview.append({
                                "面套编号": f["面套编号"],
                                "材料名称": nm,
                                "净用量(m²)": round(f.get("净用量_m2",0), 6),
                                "复用": shared,
                            })
                        st.dataframe(pd.DataFrame(fab_preview), use_container_width=True, hide_index=True)

                if parts:
                    with st.expander("🔩 零件明细预览 (%d 行)" % len(parts)):
                        prt_preview = []
                        for p in parts:
                            nm = p.get("零件名称","")
                            shared = "✅ %d个面套共用" % len(prt_cover_map.get(nm, set())) if nm in shared_prts else ""
                            prt_preview.append({
                                "面套编号": p["面套编号"],
                                "零件名称": nm,
                                "数量": p.get("数量",0),
                                "复用": shared,
                            })
                        st.dataframe(pd.DataFrame(prt_preview), use_container_width=True, hide_index=True)

                st.success("✅ 模板解析成功！请切到 Step 3-4 补全价格并计算。")

            except Exception as e:
                st.error(f"解析失败: {e}")
        else:
            st.info("请先下载模板，在 Excel 中填好后上传")
        st.markdown('</div>', unsafe_allow_html=True)


# ═══════════════════════════════════════════════════════════════
with tab2:
    if "covers" not in st.session_state:
        st.info("👈 请先在 Step 1-2 上传填写好的模板")
        st.stop()

    covers = st.session_state["covers"]
    fabrics = st.session_state["fabrics"]
    parts = st.session_state["parts"]

    unique_mats = {}
    for f in fabrics:
        nm = f.get("材料名称","").strip()
        if nm and nm not in unique_mats:
            unique_mats[nm] = {"price": 0, "utilization": 0.8, "covers": set()}
    for f in fabrics:
        nm = f.get("材料名称","").strip()
        if nm:
            unique_mats[nm]["covers"].add(f.get("面套编号",""))

    unique_prts = {}
    for p in parts:
        nm = p.get("零件名称","").strip()
        if nm and nm not in unique_prts:
            unique_prts[nm] = {"price": 0, "unit": "EA", "covers": set()}
    for p in parts:
        nm = p.get("零件名称","").strip()
        if nm:
            unique_prts[nm]["covers"].add(p.get("面套编号",""))
            unique_prts[nm]["unit"] = p.get("unit", "EA")

    sorted_mats = sorted(unique_mats.items(), key=lambda x: -len(x[1]["covers"]))
    sorted_prts = sorted(unique_prts.items(), key=lambda x: -len(x[1]["covers"]))

    st.markdown('<div class="card"><div class="card-header"><span class="step-num">3</span>补全价格（重复材料只需填一次）</div>', unsafe_allow_html=True)

    mat_cols = st.columns([3, 1.2, 1, 2])
    mat_cols[0].markdown("**面料/泡棉价格**")
    mat_cols[1].markdown("**单价 (RMB/m²)**")
    mat_cols[2].markdown("**利用率**")
    mat_cols[3].markdown("**使用面套**")

    mat_price_db = {}
    for i, (nm, info) in enumerate(sorted_mats):
        cols = st.columns([3, 1.2, 1, 2])
        shared_tag = " <span class='shared'>%d个面套共用</span>" % len(info["covers"]) if len(info["covers"]) > 1 else ""
        cols[0].markdown(f"{nm}{shared_tag}", unsafe_allow_html=True)
        price = cols[1].number_input("p", value=float(info["price"]), format="%.4f", step=0.0001, key=f"mp_{i}", label_visibility="collapsed")
        util = cols[2].number_input("u", value=float(info["utilization"]), format="%.4f", step=0.0001, key=f"mu_{i}", label_visibility="collapsed", min_value=0.0001, max_value=1.0)
        cols[3].write(", ".join(sorted(info["covers"])))
        mat_price_db[nm] = {"price": price, "utilization": util}

    st.divider()

    prt_cols = st.columns([3, 1.2, 1, 2])
    prt_cols[0].markdown("**外购件价格**")
    prt_cols[1].markdown("**单价 (RMB)**")
    prt_cols[2].markdown("**单位**")
    prt_cols[3].markdown("**使用面套**")

    part_price_db = {}
    for i, (nm, info) in enumerate(sorted_prts):
        cols = st.columns([3, 1.2, 1, 2])
        shared_tag = " <span class='shared'>%d个面套共用</span>" % len(info["covers"]) if len(info["covers"]) > 1 else ""
        cols[0].markdown(f"{nm}{shared_tag}", unsafe_allow_html=True)
        price = cols[1].number_input("pp", value=float(info["price"]), format="%.4f", step=0.0001, key=f"pp_{i}", label_visibility="collapsed")
        cols[2].write(info["unit"])
        cols[3].write(", ".join(sorted(info["covers"])))
        part_price_db[nm] = {"price": price, "unit": info["unit"]}

    st.markdown('</div>', unsafe_allow_html=True)

    # ── 计算并导出 ──
    st.markdown('<div class="card"><div class="card-header"><span class="step-num">4</span>计算 & 导出</div>', unsafe_allow_html=True)

    zero_mats = [nm for nm, db in mat_price_db.items() if db["price"] <= 0]
    zero_prts = [nm for nm, db in part_price_db.items() if db["price"] <= 0]
    if zero_mats or zero_prts:
        msg = "⚠️ 以下项目价格为 0："
        if zero_mats:
            msg += "\n• 面料: " + ", ".join(zero_mats[:5])
            if len(zero_mats) > 5:
                msg += " 等%d种" % len(zero_mats)
        if zero_prts:
            msg += "\n• 零件: " + ", ".join(zero_prts[:5])
            if len(zero_prts) > 5:
                msg += " 等%d种" % len(zero_prts)
        st.warning(msg)

    calc_btn = st.button("📊 一键计算并导出结果 Excel", type="primary", use_container_width=True)

    if calc_btn:
        summaries = []
        all_mat_details = []
        all_part_details = []

        for cov in covers:
            cid = cov["面套编号"]
            fabs = [f for f in fabrics if f.get("面套编号") == cid]
            prts = [p for p in parts if p.get("面套编号") == cid]
            summary, mds, pds = calc(cov, fabs, prts, mat_price_db, part_price_db)
            summaries.append(summary)
            all_mat_details.extend(mds)
            all_part_details.extend(pds)

        result_buf = gen_results(summaries, all_mat_details, all_part_details)
        fname = f"面套成本结果_{datetime.now().strftime('%Y%m%d_%H%M')}.xlsx"
        st.download_button("📥 下载结果 Excel", data=result_buf, file_name=fname,
                           mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                           type="primary", use_container_width=True)

        st.divider()
        st.markdown("**计算结果汇总：**")
        df_result = pd.DataFrame(summaries)
        st.dataframe(df_result, use_container_width=True, hide_index=True)

        if summaries:
            try:
                import plotly.graph_objects as go
                fig = go.Figure()
                labels = [s["面套名称"] or s["面套编号"] for s in summaries]
                fig.add_trace(go.Bar(name="FCA", x=labels, y=[s["FCA单价"] for s in summaries],
                                    marker_color="#e74c3c"))
                fig.add_trace(go.Bar(name="DDP", x=labels, y=[s["DDP单价"] for s in summaries],
                                    marker_color="#3498db"))
                fig.update_layout(barmode="group", title="FCA/DDP 对比", yaxis_title="RMB")
                st.plotly_chart(fig, use_container_width=True)
            except ImportError:
                st.info("安装 plotly 可显示图表: pip install plotly")

    st.markdown('</div>', unsafe_allow_html=True)
