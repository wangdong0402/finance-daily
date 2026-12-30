import json
import os
import base64
import html
import shutil
from datetime import datetime, timezone, timedelta

NEWS_FILE = "data/news.json"
REPORTS_FILE = "data/reports.json"
SENTIMENT_FILE = "data/sentiment.json"
MACRO_FILE = "data/macro.json"
RATE_CHAIN_FILE = "data/rate_chain.json"
# 利率传导页顶部的口径说明（季度项的报告期，季报披露后改这一处）
RTM_QUARTER = "2026Q4"
SENTIMENT_HISTORY_FILE = "data/sentiment_history.json"
FUNDFLOW_FILE = "data/fundflow.json"
ETF_FILE = "data/etf_share.json"
OUTPUT_FILE = "dist/index.html"


def format_relative_time(value):
    """将时间转换为相对时间（如：2小时前、昨天 14:30）"""
    if not value:
        return ""
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        now = datetime.now(timezone.utc)
        diff = now - dt
        if diff.total_seconds() < 0:
            return "刚刚"
        
        if diff.days == 0:
            if diff.seconds < 3600:
                return f"{diff.seconds // 60} 分钟前"
            return f"{diff.seconds // 3600} 小时前"
        elif diff.days == 1:
            # 转为北京时间显示
            local_dt = dt + timedelta(hours=8)
            return f"昨天 {local_dt.strftime('%H:%M')}"
        else:
            local_dt = dt + timedelta(hours=8)
            return local_dt.strftime('%m-%d %H:%M')
    except Exception:
        return str(value)[:16]


def load_json(filepath, default):
    if not os.path.exists(filepath):
        return default
    with open(filepath, "r", encoding="utf-8") as f:
        return json.load(f)


def build_news_cards(items):
    if not items:
        return '<div class="empty">还没有新闻数据。</div>'
    
    # 提取所有分类
    categories = sorted(list(set(item.get("category", "") for item in items if item.get("category"))))
    
    # 构建分类筛选栏
    filter_html = '<div class="filter-bar" id="filter-bar">'
    filter_html += f'<button class="filter-btn active" onclick="filterNews(\'all\', this)">全部</button>'
    for cat in categories:
        filter_html += f'<button class="filter-btn" onclick="filterNews(\'{cat}\', this)">{cat}</button>'
    filter_html += '</div>'

    cards = []
    last_date_key = None
    today_local = (datetime.now(timezone.utc) + timedelta(hours=8)).date()
    weekday_cn = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
    for item in items:
        # 按北京时间日期分组，插入日期分隔标签
        date_key = None
        try:
            _dt = datetime.fromisoformat(item.get("published", "").replace("Z", "+00:00"))
            _local = (_dt + timedelta(hours=8)).date()
            # 未来时间戳（源站时区提前）统一归到当天，避免出现"明天的分组"
            if _local > (datetime.now(timezone.utc) + timedelta(hours=8)).date():
                _local = (datetime.now(timezone.utc) + timedelta(hours=8)).date()
            date_key = _local
        except Exception:
            date_key = None
        if date_key != last_date_key:
            last_date_key = date_key
            if date_key is not None:
                delta_days = (today_local - date_key).days
                label_date = f"{date_key.month}月{date_key.day}日"
                if delta_days == 0:
                    group_label = f"今天 · {label_date}"
                elif delta_days == 1:
                    group_label = f"昨天 · {label_date}"
                else:
                    group_label = f"{label_date} {weekday_cn[date_key.weekday()]}"
                cards.append(f'<div class="date-group">{group_label}</div>')

        title = html.escape(item.get("title", ""))
        link = html.escape(item.get("link", ""))
        summary = html.escape(item.get("summary", ""))
        source = html.escape(item.get("source", ""))
        category = html.escape(item.get("category", ""))
        published = format_relative_time(item.get("published", ""))
        
        tag_style = ""
        border_color = "#e5e7eb" # 默认左侧边框颜色
        if "宏观" in category or "政策" in category:
            tag_style = "background: #fee2e2; color: #991b1b;"
            border_color = "#ef4444"
        elif "国际财经" in category:
            tag_style = "background: #dcfce7; color: #166534;"
            border_color = "#10b981"
        elif "数据" in category:
            tag_style = "background: #f3e8ff; color: #6b21a8;"
            border_color = "#a855f7"
        elif "投资" in category:
            tag_style = "background: #fef3c7; color: #92400e;"
            border_color = "#f59e0b"
        elif "产业" in category or "商业" in category or "科技" in category:
            tag_style = "background: #dbeafe; color: #1e40af;"
            border_color = "#3b82f6"
        else:
            tag_style = "background: #f3f4f6; color: #374151;"

        summary_html = f'<p class="summary">{summary}</p>' if summary else ""
        if summary and len(summary) > 90:
            summary_html += '<button class="more-btn" onclick="toggleSummary(this)">展开全文</button>'
        
        cards.append(f'''
        <article class="card news-card" data-category="{category}" style="border-left: 4px solid {border_color};">
          <div class="meta">
            <span class="tag" style="{tag_style}">{category}</span>
            <span>{source}</span>
            <span class="time-text">{published}</span>
          </div>
          <h2><a href="{link}" target="_blank" rel="noopener noreferrer">{title}</a></h2>
          {summary_html}
        </article>''')

    return filter_html + "\n".join(cards)


REPORT_TYPE_ORDER = ["个股研报", "行业研报", "产业分析"]


def report_type(item):
    """判断研报类型：优先用数据里的 reportType，否则按字段推断"""
    rt = (item.get("reportType") or "").strip()
    if rt:
        return rt
    if not item.get("stock") and item.get("industry"):
        return "行业研报"
    return "个股研报"


def build_report_filter(reports):
    """研报分类胶囊：全部 / 个股研报 / 行业研报（将来会有产业分析）"""
    present = []
    for item in reports:
        t = report_type(item)
        if t and t not in present:
            present.append(t)
    present.sort(key=lambda x: REPORT_TYPE_ORDER.index(x) if x in REPORT_TYPE_ORDER else 99)
    if len(present) < 2:
        return ""

    html_parts = ['<div class="filter-bar" id="report-type-bar">']
    html_parts.append('<button class="filter-btn active" onclick="filterReportType(\'all\', this)">全部</button>')
    for t in present:
        html_parts.append(f'<button class="filter-btn" onclick="filterReportType(\'{html.escape(t)}\', this)">{html.escape(t)}</button>')
    html_parts.append('</div>')
    return "".join(html_parts)


def build_report_cards(reports):
    if not reports:
        return '<div class="empty">还没有研报数据。</div>'
    cards = []
    for item in reports:
        title = html.escape(item.get("title", ""))
        link = html.escape(item.get("link", ""))
        detail_raw = item.get("detail") or item.get("link", "")
        if item.get("detail"):
            detail_raw += ("&" if "?" in detail_raw else "?") + "tab=reports"
        detail = html.escape(detail_raw)
        org = html.escape(item.get("org", ""))
        date = html.escape(item.get("date", ""))
        rating = html.escape(item.get("rating", ""))
        stock = html.escape(item.get("stock", ""))
        code = html.escape(item.get("code", ""))
        industry = html.escape(item.get("industry", ""))
        # 行业研报没有股票名、只有行业名；个股研报两者都有
        is_industry = (not stock) and bool(industry)
        search_str = f"{stock} {code} {industry}".lower()
        rating_color = "#6e6e73"
        if "买入" in rating or "推荐" in rating:
            rating_color = "#dc2626"
        elif "增持" in rating:
            rating_color = "#ea580c"
        elif "中性" in rating or "持有" in rating:
            rating_color = "#2563eb"
        rating_html = f'<span style="color: {rating_color}; font-weight: bold; margin-left: 8px;">[{rating}]</span>' if rating else ""

        badge_bg, badge_fg = "#f3f4f6", "#6e6e73"
        if "买入" in rating or "推荐" in rating:
            badge_bg, badge_fg = "#fee2e2", "#b91c1c"
        elif "增持" in rating:
            badge_bg, badge_fg = "#ffedd5", "#c2410c"
        elif "中性" in rating or "持有" in rating:
            badge_bg, badge_fg = "#dbeafe", "#1d4ed8"
        rating_badge = f'<span class="rating-badge" style="background: {badge_bg}; color: {badge_fg};">{rating}</span>' if rating else ""

        lines = [ln.strip() for ln in (item.get("summary", "") or "").splitlines() if ln.strip()]
        if lines and code and len(lines[0]) <= 30 and code in lines[0]:
            lines.pop(0)
        labels = {"核心观点", "主要观点", "投资要点", "事件", "点评", "摘要", "观点", "投资建议", "核心结论", "报告摘要"}
        while lines and lines[0] in labels:
            lines.pop(0)
        preview = " ".join(lines)
        if len(preview) > 120:
            preview = preview[:120] + "…"
        summary_html = f'<p class="summary clamp2">{html.escape(preview)}</p>' if preview else ""

        # 行业研报：标签换成绿色「行业研报」，主体位置显示行业名
        rtype = report_type(item)
        if is_industry:
            tag_bg, tag_fg, tag_text = "#ecfdf5", "#047857", rtype
            subject = industry
        else:
            tag_bg, tag_fg, tag_text = "#e0e7ff", "#3730a3", rtype
            subject = f"{stock} ({code})" if code else stock

        cards.append(f'''
        <article class="card report-card" data-search="{search_str}" data-type="{html.escape(rtype)}">
          <div class="meta">
            <span class="tag" style="background: {tag_bg}; color: {tag_fg};">{tag_text}</span>
            <span style="font-weight: bold; color: #1d1d1f;">{subject}</span>
            <span>{org}</span>
            <span>{date}</span>
            {rating_badge}
          </div>
          <h2><a href="{detail}" rel="noopener noreferrer">{title}</a></h2>
          {summary_html}
        </article>''')
    return "\n".join(cards)


def build_sector_rows(sectors):
    rows = ""
    for s in sectors:
        name = html.escape(s.get("name", ""))
        change = s.get("change", 0)
        net = s.get("main_net", 0)
        net_color = "#ef4444" if net > 0 else "#10b981" if net < 0 else "#6b7280"
        net_text = f"+{net} 亿" if net > 0 else f"{net} 亿"
        rows += f'''
        <div style="display: flex; justify-content: space-between; padding: 8px 0; border-bottom: 1px solid #eee;">
          <div style="flex: 1; font-size: 13px; color: #1d1d1f;">{name} <span style="font-size:11px;color:#98989d;">({change:+.2f}%)</span></div>
          <div style="font-size: 13px; font-weight: bold; color: {net_color};">{net_text}</div>
        </div>'''
    return rows or '<div style="color: #98989d; font-size: 12px; padding: 12px 0;">暂无数据</div>'


def _n(v, unit=""):
    """数字格式化：None 显示破折号，整数加千分位"""
    if v is None:
        return "—"
    try:
        if isinstance(v, float) and v == int(v):
            v = int(v)
        return f"{v:,}{unit}"
    except Exception:
        return str(v)


def build_sector_flow_html(data):
    """原有：5/10/20 日行业资金流（结构未改动，只换了外层容器）"""
    periods = (data or {}).get("periods") or {}
    period_labels = {"20d": "20个交易日", "10d": "10个交易日", "5d": "5个交易日"}
    blocks = ""
    for key in ["20d", "10d", "5d"]:
        p = periods.get(key, {})
        inflow = p.get("inflow", [])
        outflow = p.get("outflow", [])
        title = period_labels.get(key, key)
        blocks += f'''
        <div style="margin-bottom: 28px;">
          <div style="font-size: 15px; font-weight: bold; color: #1d1d1f; margin-bottom: 12px; padding-left: 8px; border-left: 4px solid #1d1d1f;">
            📅 {title} · 行业累计资金流向
          </div>
          <div class="sent-flow" style="display: flex; gap: 12px;">
            <div style="flex: 1; min-width: 0; background: #fff; border-radius: 12px; padding: 14px;">
              <div style="font-size: 13px; font-weight: bold; color: #ef4444; margin-bottom: 8px;">流入 TOP10</div>
              {build_sector_rows(inflow)}
            </div>
            <div style="flex: 1; min-width: 0; background: #fff; border-radius: 12px; padding: 14px;">
              <div style="font-size: 13px; font-weight: bold; color: #10b981; margin-bottom: 8px;">流出 TOP10</div>
              {build_sector_rows(outflow)}
            </div>
          </div>
        </div>'''
    return blocks


ETF_ORDER = ["510300", "510050", "510500", "512100", "588000", "512880"]
ETF_COLORS = {"510300": "#ef4444", "510050": "#f59e0b", "510500": "#10b981",
              "512100": "#3b82f6", "588000": "#8b5cf6", "512880": "#ec4899"}
ETF_WINDOW = 120


def build_etf_payload(etf_data):
    """把 ETF 份额 + 单位净值折成前端序列：份额（亿份）与推算规模（亿元）。"""
    etfs = (etf_data or {}).get("etfs") or {}
    payload = {"dates": [], "series": [],
               "total": {"labels": [], "values": []},
               "last": "", "updated": (etf_data or {}).get("updated", "")}
    alld = sorted({d for v in etfs.values() for d in (v.get("shares") or {})})
    if not alld:
        return payload

    dates = alld[-ETF_WINDOW:]
    payload["dates"] = dates
    payload["last"] = dates[-1]

    tot = [0.0] * len(dates)
    tot_ok = [True] * len(dates)
    for code in ETF_ORDER:
        v = etfs.get(code)
        if not v:
            continue
        sh = v.get("shares") or {}
        nav = v.get("nav") or {}
        shares, scale = [], []
        for i, d in enumerate(dates):
            s = sh.get(d)
            shares.append(s)
            n = nav.get(d)
            if s is not None and n:
                sc = round(s * n, 1)          # 亿份 × 元/份 = 亿元
                scale.append(sc)
                tot[i] += sc
            else:
                scale.append(None)
                tot_ok[i] = False
        payload["series"].append({
            "code": code,
            "short": v.get("short", code),
            "name": v.get("name", ""),
            "color": ETF_COLORS.get(code, "#64748b"),
            "shares": shares,
            "scale": scale,
            "last_shares": next((x for x in reversed(shares) if x is not None), None),
            "last_scale": next((x for x in reversed(scale) if x is not None), None),
        })

    payload["total"] = {
        "labels": dates,
        "values": [round(tot[i], 1) if tot_ok[i] else None for i in range(len(dates))],
    }
    return payload


def build_sentiment_html(data, history=None, fundflow=None, etf=None):
    """市场情绪：全部按收盘口径，以历史趋势为主

    只画历史曲线，不用盘中快照。一天跑三次，只有晚上收盘那次会改变页面。
    """
    data = data or {}
    history = history or {}
    fundflow = fundflow or {}
    all_days = history.get("days") or []
    days = all_days[-60:]                      # 统一 60 个交易日窗口

    last_day = days[-1] if days else None
    last_date = last_day["date"] if last_day else ""
    up_days = [d for d in days if d.get("up") is not None]
    last_up = up_days[-1] if up_days else None

    zt_note = (f"最新 {last_date[5:]}：涨停 {_n(last_day.get('zt'))} / 跌停 {_n(last_day.get('dt'))}"
               if last_day else "暂无数据")
    zb_note = (f"最新 {_n(last_day.get('zb_rate'), '%')}"
               if last_day and last_day.get("zb_rate") is not None else "暂无数据")
    up_note = (f"最新 {last_up['date'][5:]}：上涨 {_n(last_up.get('up'))} 家"
               if last_up else "数据积累中")
    n_up = len(up_days)
    if n_up >= 3:
        up_empty = ""
    elif n_up:
        up_empty = (f"已归档 {n_up} 个交易日，攒到 3 个点后这里自动变成曲线。<br>"
                    f"涨跌家数没有可回溯的公开历史接口，只能从收盘那天起逐日记录。")
    else:
        up_empty = ("涨跌家数没有可回溯的公开历史接口，只能从今天收盘起逐日归档，<br>"
                    "约两到三周后这里会变成一条完整曲线。")

    main_labels = ((fundflow.get("main") or {}).get("labels") or [])
    margin_labels = ((fundflow.get("margin") or {}).get("labels") or [])
    main_note = f"近 60 日 · 截至 {main_labels[-1][5:]}" if main_labels else "近 60 日 · 暂无数据"
    margin_note = f"近 60 日 · 截至 {margin_labels[-1][5:]}" if margin_labels else "近 60 日 · 暂无数据"

    etf = etf or {}
    etf_ser = etf.get("series") or []
    etf_last = etf.get("last") or ""
    etf_note = f"6 只 · 最新 {etf_last[5:]}" if etf_last else "数据积累中"
    tot_vals = [v for v in ((etf.get("total") or {}).get("values") or []) if v is not None]
    etf_scale_note = (f"推算 · 最新 {_n(tot_vals[-1], ' 亿')}" if tot_vals
                      else "推算 · 暂无数据")

    if etf_ser:
        etf_blocks = f'''
      <div class="card" onclick="openSentChartModal('etf', '宽基 ETF 份额')" style="cursor:pointer">
        <div class="sent-h2">宽基 ETF 份额 <span class="sent-h2r">{etf_note}</span><span class="sent-zoom"><span class="sent-zoomit">点击放大 </span>🔍</span></div>
        <div class="sent-chart" style="height:230px"><canvas id="sent-etf"></canvas></div>
        <div class="sent-tip">份额增加＝资金净申购，减少＝净赎回。汇金这类大资金入场主要走宽基 ETF 的申购通道（2024 年 2 月、9 月都是），单日几十亿份的净申购散户做不到，所以份额变化可以当作「国家队动向」的代理指标 —— 但它是代理，不是持仓本身。份额是慢变量，会因大额申赎和基金份额折算而跳变，看斜率比看绝对量级更靠谱。</div>
      </div>

      <div class="card" onclick="openSentChartModal('etfTotal', '宽基 ETF 合计规模')" style="cursor:pointer">
        <div class="sent-h2">宽基 ETF 合计规模 <span class="sent-h2r">{etf_scale_note}</span><span class="sent-zoom"><span class="sent-zoomit">点击放大 </span>🔍</span></div>
        <div class="sent-chart sm"><canvas id="sent-etf-total"></canvas></div>
        <div class="sent-tip">份额 × 当日单位净值推算。份额在涨而规模在跌，说明是净值缩水拖累，不是资金撤离。6 只均为沪市标的，深市接口取不到历史份额，故创业板 ETF 未纳入。</div>
      </div>'''
    else:
        etf_blocks = f'''
      <div class="card">
        <div class="sent-h2">宽基 ETF 份额 <span class="sent-h2r">数据积累中</span></div>
        <div class="sent-empty">首次抓取会回溯约一年，跑完即出图。</div>
        <div class="sent-tip">跟踪沪深300、上证50、中证500、中证1000、科创50、证券 6 只沪市 ETF 的份额变化，作为国家队进出的代理指标。</div>
      </div>'''


    flow_html = build_sector_flow_html(data)
    header = (f"数据截至 {last_date} 收盘 · 共 {len(days)} 个交易日"
              if last_date else "还没有历史数据，收盘后自动生成")

    return f'''
    <div class="sentiment-dashboard">
      <div class="sentiment-time">{header}</div>

      <div class="card" onclick="openSentChartModal('zt', '涨停 / 跌停')" style="cursor:pointer">
        <div class="sent-h2">涨停 / 跌停 <span class="sent-h2r">{zt_note}</span><span class="sent-zoom"><span class="sent-zoomit">点击放大 </span>🔍</span></div>
        <div class="sent-chart"><canvas id="sent-zt"></canvas></div>
        <div class="sent-tip">红柱向上是涨停家数，绿柱向下是跌停家数。两池口径一致（东财，不含北交所）。</div>
      </div>

      <div class="card" onclick="openSentChartModal('zb', '炸板率')" style="cursor:pointer">
        <div class="sent-h2">炸板率 <span class="sent-h2r">{zb_note}</span><span class="sent-zoom"><span class="sent-zoomit">点击放大 </span>🔍</span></div>
        <div class="sent-chart sm"><canvas id="sent-zb"></canvas></div>
        <div class="sent-tip">炸板 ÷（涨停 + 炸板）。20% 以下封板扎实，50% 以上追高容易被埋。</div>
      </div>

      <div class="card" onclick="openSentChartModal('main', '主力资金净流入')" style="cursor:pointer">
        <div class="sent-h2">主力资金净流入 <span class="sent-h2r">{main_note}</span><span class="sent-zoom"><span class="sent-zoomit">点击放大 </span>🔍</span></div>
        <div class="sent-chart"><canvas id="sent-main"></canvas></div>
        <div class="sent-tip">红柱净流入、绿柱净流出，单位亿元。</div>
      </div>

      <div class="card" onclick="openSentChartModal('margin', '两融融资余额')" style="cursor:pointer">
        <div class="sent-h2">两融融资余额 <span class="sent-h2r">{margin_note}</span><span class="sent-zoom"><span class="sent-zoomit">点击放大 </span>🔍</span></div>
        <div class="sent-chart sm"><canvas id="sent-margin"></canvas></div>
        <div class="sent-tip">杠杆资金敢不敢加仓，看这条线的斜率。</div>
      </div>

      <div class="card" onclick="openSentChartModal('up', '市场宽度')" style="cursor:pointer">
        <div class="sent-h2">市场宽度 <span class="sent-h2r">{up_note}</span><span class="sent-zoom"><span class="sent-zoomit">点击放大 </span>🔍</span></div>
        <div class="sent-empty" id="sent-up-empty">{up_empty}</div>
        <div class="sent-chart" id="sent-up-wrap"><canvas id="sent-up"></canvas></div>
        <div class="sent-tip" id="sent-up-tip">红线是每个交易日的上涨家数，虚线是 3000 家普涨线，越过虚线即为普涨。</div>
      </div>
      {etf_blocks}

      <div class="sent-section-title">行业资金流向</div>
      {flow_html}
    </div>
    '''


def _sfx_fmt(v):
    """表格数字：千分位，负数标红。"""
    if v is None:
        return "—"
    txt = f"{v:,.0f}"
    return f'<span class="sfx-neg">{txt}</span>' if v < 0 else txt


def build_sf_table_html(cfg):
    """社融分项明细表：8 列，首列冻结，末行合计。纯静态 HTML，前端不画图。"""
    rows = cfg.get("rows") or []
    head = ('<thead><tr><th>月份</th><th>社融增量</th><th>人民币贷款<br><span class="sfx-sub">社融口径</span></th>'
            '<th>政府债券</th><th>企业债券</th><th>未贴现票据</th><th>其他非信贷</th>'
            '<th>非信贷占比</th></tr></thead>')
    total = {"sf": 0.0, "rmb": 0.0, "gov": 0.0, "cb": 0.0, "und": 0.0, "oth": 0.0}
    body = []
    for i, r in enumerate(rows):
        for k in total:
            if r.get(k) is not None:
                total[k] += r[k]
        last = i == len(rows) - 1
        cls = ' class="latest"' if last else ""
        badge = '<span class="sfx-badge">最新</span>' if last else ""
        ratio = r.get("ratio")
        body.append(
            f'<tr{cls}><td class="m">{r.get("m", "")}{badge}</td>'
            f'<td>{_sfx_fmt(r.get("sf"))}</td><td>{_sfx_fmt(r.get("rmb"))}</td>'
            f'<td>{_sfx_fmt(r.get("gov"))}</td><td>{_sfx_fmt(r.get("cb"))}</td>'
            f'<td>{_sfx_fmt(r.get("und"))}</td><td>{_sfx_fmt(r.get("oth"))}</td>'
            f'<td>{"—" if ratio is None else f"{ratio:.1f}%"}</td></tr>'
        )
    ratio_total = (f'{(total["sf"] - total["rmb"]) / total["sf"] * 100:.1f}%' if total["sf"] else "—")
    foot = (f'<tfoot><tr><td>合计</td><td>{_sfx_fmt(total["sf"])}</td><td>{_sfx_fmt(total["rmb"])}</td>'
            f'<td>{_sfx_fmt(total["gov"])}</td><td>{_sfx_fmt(total["cb"])}</td>'
            f'<td>{_sfx_fmt(total["und"])}</td><td>{_sfx_fmt(total["oth"])}</td>'
            f'<td>{ratio_total}</td></tr></tfoot>')
    return f'<div class="sfx-wrap"><table>{head}<tbody>{"".join(body)}</tbody>{foot}</table></div>'


def _sfx_signed(v):
    """同比增减：带正负号，负数标红。"""
    if v is None:
        return "—"
    txt = f"{v:+,.0f}"
    return f'<span class="sfx-neg">{txt}</span>' if v < 0 else txt


def _sfx_pct(v):
    """百分比：一位小数，负值标红。"""
    if v is None:
        return "—"
    txt = f"{v:.1f}%"
    return f'<span class="sfx-neg">{txt}</span>' if v < 0 else txt


def build_dept_table_html(cfg):
    """社融增量分部门表：11 列，首列冻结，末行合计。纯静态 HTML，与分项表共用 .sfx-* 样式。
    列序按「先看核心、再看占比」排：部门增量与同比在前，三个占比统一放右侧，
    这样窄卡片首屏就能看到社融/政府/企业/居民和两个同比，占比需要横滑才出现。"""
    rows = cfg.get("rows") or []
    head = ('<thead><tr>'
            '<th>月份</th>'
            '<th>社融增量</th>'
            '<th>社融<br><span class="sfx-sub">同比增减</span></th>'
            '<th>政府<br><span class="sfx-sub">政府债券</span></th>'
            '<th>企业<br><span class="sfx-sub">贷款+债券+表外</span></th>'
            '<th>居民<br><span class="sfx-sub">住户贷款</span></th>'
            '<th>居民<br><span class="sfx-sub">同比增减</span></th>'
            '<th>其他<br><span class="sfx-sub">轧差</span></th>'
            '<th>政府<br><span class="sfx-sub">占比</span></th>'
            '<th>企业<br><span class="sfx-sub">占比</span></th>'
            '<th>居民<br><span class="sfx-sub">占比</span></th>'
            '</tr></thead>')
    total = {"sf": 0.0, "gov": 0.0, "ent": 0.0, "hh": 0.0, "oth": 0.0}
    body = []
    for i, r in enumerate(rows):
        for k in total:
            if r.get(k) is not None:
                total[k] += r[k]
        last = i == len(rows) - 1
        cls = ' class="latest"' if last else ""
        badge = '<span class="sfx-badge">最新</span>' if last else ""
        body.append(
            f'<tr{cls}><td class="m">{r.get("m", "")}{badge}</td>'
            f'<td>{_sfx_fmt(r.get("sf"))}</td>'
            f'<td>{_sfx_signed(r.get("d_sf"))}</td>'
            f'<td>{_sfx_fmt(r.get("gov"))}</td>'
            f'<td>{_sfx_fmt(r.get("ent"))}</td>'
            f'<td>{_sfx_fmt(r.get("hh"))}</td>'
            f'<td>{_sfx_signed(r.get("d_hh"))}</td>'
            f'<td>{_sfx_fmt(r.get("oth"))}</td>'
            f'<td>{_sfx_pct(r.get("gov_r"))}</td>'
            f'<td>{_sfx_pct(r.get("ent_r"))}</td>'
            f'<td>{_sfx_pct(r.get("hh_r"))}</td></tr>'
        )

    def _r(k):
        return total[k] / total["sf"] * 100 if total["sf"] else None

    foot = (f'<tfoot><tr><td>合计</td><td>{_sfx_fmt(total["sf"])}</td>'
            f'<td>—</td>'
            f'<td>{_sfx_fmt(total["gov"])}</td><td>{_sfx_fmt(total["ent"])}</td>'
            f'<td>{_sfx_fmt(total["hh"])}</td><td>—</td><td>{_sfx_fmt(total["oth"])}</td>'
            f'<td>{_sfx_pct(_r("gov"))}</td><td>{_sfx_pct(_r("ent"))}</td>'
            f'<td>{_sfx_pct(_r("hh"))}</td></tr></tfoot>')
    return f'<div class="sfx-wrap sfx-dept"><table>{head}<tbody>{"".join(body)}</tbody>{foot}</table></div>'


# ===== 利率传导链 / 收益率阶梯 =====
# 数据来自 data/rate_chain.json（fetch_macro.py 每日子任务产出），缺文件时用 RTM_DEFAULT 兜底
RTM_CSS = r"""
<style>
/* 页面顶部口径说明 */
.rtm-upd { font-size: 12px; color: #98989d; line-height: 1.6; margin: -4px 0 14px; padding-left: 10px; border-left: 2px solid #d2d2d7; }
.rtm-upd b { color: #6e6e73; font-weight: 600; }

/* ══════ 利率传导链 · 样式（.rtm 前缀隔离，不会污染现有样式） ══════ */
.rtm{
  --i1:#1d1d1f; --i2:#6e6e73; --i3:#98989d;
  --line:rgba(0,0,0,.14); --line2:rgba(0,0,0,.07);
  --track:rgba(0,0,0,.05); --bg:#fff;
  --ok:rgba(10,125,79,.85); --warn:rgba(154,107,0,.85); --bad:rgba(192,49,39,.85);
}
@media (prefers-color-scheme: dark){
  .rtm{
    --i1:#f5f5f7; --i2:#c7c7cc; --i3:#98989d;
    --line:rgba(255,255,255,.18); --line2:rgba(255,255,255,.10);
    --track:rgba(255,255,255,.07); --bg:#1c1c1e;
    --ok:rgba(61,220,151,.9); --warn:rgba(240,178,62,.9); --bad:rgba(255,107,96,.9);
  }
}

.rtm .rtm-note{font-size:10.5px;line-height:1.75;color:var(--i2);
  border-left:2px solid var(--bad);padding:1px 0 1px 9px;margin:-6px 0 14px}
.rtm .rtm-note b{color:var(--i1)}

/* ---- 纵向链条 ---- */
.rtm .rtm-flow{margin:0}
.rtm .rtm-step{display:flex;gap:9px;align-items:flex-start;padding:6px 0}
.rtm .rtm-dot{flex:none;width:9px;height:9px;border-radius:50%;
  border:1.5px solid var(--line);background:var(--bg);margin:5px 0 0 7px}
.rtm .rtm-b{flex:1;min-width:0}
.rtm .rtm-h{display:flex;align-items:baseline;gap:6px}
.rtm .lv{flex:none;width:64px;font-size:9.5px;letter-spacing:.06em;color:var(--i3)}
.rtm .nm{font-size:12px;font-weight:600;color:var(--i1)}
.rtm .val{margin-left:auto;font-size:16px;font-weight:700;color:var(--i1);
  font-variant-numeric:tabular-nums;letter-spacing:-.01em;white-space:nowrap}
.rtm .val .u{font-size:9.5px;font-weight:500;color:var(--i3);margin-left:1px}
.rtm .rtm-d{font-size:10px;line-height:1.6;color:var(--i3);margin-top:2px}
.rtm .rtm-d b{color:var(--i2)}

.rtm .rtm-gap{position:relative;padding-left:26px;height:24px;display:flex;
  align-items:center;gap:7px;font-size:9.5px}
.rtm .rtm-gap::before{content:"";position:absolute;left:11px;top:0;bottom:0;width:1px;background:var(--line)}
.rtm .rtm-gap.brk::before{background:repeating-linear-gradient(to bottom,var(--bad) 0 3px,transparent 3px 6px)}
.rtm .rtm-gap .gt{color:var(--i3);font-weight:600;white-space:nowrap}

.rtm .rtm-pill{font-size:9.5px;font-weight:700;padding:1px 5px;border-radius:3px;
  font-variant-numeric:tabular-nums;white-space:nowrap;letter-spacing:.01em}
.rtm .p-bad{color:var(--bad);background:rgba(192,49,39,.12)}
.rtm .p-warn{color:var(--warn);background:rgba(154,107,0,.13)}
.rtm .p-ok{color:var(--ok);background:rgba(10,125,79,.12)}
.rtm .p-flat{color:var(--i2);background:var(--track)}

/* ---- 三条路径 ---- */
.rtm .rtm-tiles{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin:14px 0 4px}
.rtm .rtm-tile{border:1px solid var(--line2);border-top:2px solid var(--tc);
  border-radius:8px;padding:8px 9px 9px}
.rtm .rtm-tile .t{display:flex;justify-content:space-between;align-items:baseline;gap:4px;
  font-size:9.5px;color:var(--i3)}
.rtm .rtm-tile .t b{color:var(--tc);font-weight:700;font-size:10px}
.rtm .rtm-tile .v{font-size:15px;font-weight:700;color:var(--i1);margin:1px 0 3px;
  font-variant-numeric:tabular-nums;letter-spacing:-.01em}
.rtm .rtm-tile .v u{font-size:9px;font-weight:500;color:var(--i3);text-decoration:none;margin-left:1px}
.rtm .rtm-tile .s{font-size:9.5px;line-height:1.55;color:var(--i2)}

/* ---- 断点 ---- */
.rtm .rtm-pts{display:flex;flex-direction:column;gap:7px;margin-top:12px;
  padding-top:11px;border-top:1px solid var(--line2)}
.rtm .rtm-pt{display:flex;gap:7px;font-size:10px;line-height:1.65;color:var(--i2)}
.rtm .rtm-pt .n{flex:none;width:14px;height:14px;border-radius:3px;margin-top:1px;
  background:var(--bad);color:#fff;font-size:9px;font-weight:700;
  display:flex;align-items:center;justify-content:center}
.rtm .rtm-pt.w .n{background:var(--warn)}
.rtm .rtm-pt b{color:var(--i1)}

.rtm .rtm-foot{font-size:9px;line-height:1.7;color:var(--i3);margin-top:11px;
  padding-top:9px;border-top:1px solid var(--line2)}

/* ---- 收益率阶梯 ---- */
.rtm .rtm-rows{margin:-4px 0 0}
.rtm .rtm-row{display:flex;align-items:center;gap:8px;margin-bottom:5px;font-size:10px}
.rtm .rtm-row .lb{flex:none;width:124px;color:var(--i2);white-space:nowrap;
  overflow:hidden;text-overflow:ellipsis}
.rtm .rtm-row .tk{flex:1;height:11px;background:var(--track);border-radius:3px;overflow:hidden}
.rtm .rtm-row .tk i{display:block;height:100%;border-radius:3px}
.rtm .rtm-row .vv{flex:none;width:40px;text-align:right;font-weight:700;color:var(--i1);
  font-variant-numeric:tabular-nums}
.rtm .rtm-row.k .lb{color:var(--i1);font-weight:600}
.rtm .rtm-legend{display:flex;gap:12px;flex-wrap:wrap;margin-top:9px;font-size:9px;color:var(--i3)}
.rtm .rtm-legend span{display:flex;align-items:center;gap:4px}
.rtm .rtm-legend i{width:7px;height:7px;border-radius:2px;display:inline-block}
.rtm .rtm-lcap{font-size:10px;line-height:1.7;color:var(--i2);margin-top:10px;
  padding-top:9px;border-top:1px solid var(--line2)}
.rtm .rtm-lcap b{color:var(--i1)}

@media (max-width:520px){
  .rtm .rtm-tiles{grid-template-columns:1fr}
  .rtm .rtm-row .lb{width:118px}
  .rtm .lv{width:56px}
}
</style>
"""


RTM_DEFAULT = {
    "y1": 1.0369, "y3": 1.1546, "y5": 1.2598, "y10": 1.5313, "y30": 1.9100,
    "curve_date": "2026-12-29", "y10_low": 1.4908, "y10_low_date": "12-17",
    "cd1y": 1.4000, "cd_date": "2026-12-29",
    "lpr1": 3.00, "lpr5": 3.50, "lpr_date": "2026-12-21", "lpr_ytd_changed": False,
    "fdr001": 1.2500, "fdr007": 1.3600, "repo_date": "2026-12-29",
    "shibor_on": 1.2560, "shibor_date": "2026-12-29",
    "omo": 1.25, "corridor": [1.00, 1.50], "reanchor": "2026-11-02",
    "dep_demand": 0.05, "dep_y1": 0.95, "dep_y3": 1.25, "dep_y5": 1.30,
    "dep_y3_mkt": 1.663, "dep_asof": "2025-05-20",
    "wealth_scale": 35.37, "wealth_yoy": 10.08, "wealth_divins": 94.4,
    "wealth_term": 74.7, "wealth_asof": "2026Q3",
    "nim_industry": 1.41, "nim_bigbank": 1.31,
}


def _rf(v, nd=4):
    """去掉末尾多余的 0，至少保留两位小数（1.25 → 1.25，3.5 → 3.50）"""
    if v is None:
        return "—"
    s = f"{float(v):.{nd}f}".rstrip("0")
    if s.endswith("."):
        s += "00"
    elif len(s.split(".")[1]) == 1:
        s += "0"
    return s


def _bp(v):
    if v is None:
        return "—"
    if abs(v) < 0.5:
        return "≈0 bp"
    return ("+" if v > 0 else "−") + f"{abs(v):.1f}".rstrip("0").rstrip(".") + " bp"


def _bp1(v):
    return "—" if v is None else f"{abs(v):.1f}".rstrip("0").rstrip(".")


def build_rtm_html(rate_chain=None):
    """把 data/rate_chain.json 渲染成「利率传导链」两张卡（纯 HTML+CSS，无 JS）"""
    d = dict(RTM_DEFAULT)
    if isinstance(rate_chain, dict):
        d.update({k: v for k, v in (rate_chain.get("auto") or {}).items() if v is not None})
        d.update({k: v for k, v in (rate_chain.get("manual") or {}).items() if v is not None})

    D = d
    omo = D["omo"]
    s_money = (D["fdr001"] - omo) * 100
    s_10y = (D["y10"] - D["fdr001"]) * 100
    s_10yp = (D["y10"] - omo) * 100
    s_lpr = (D["lpr5"] - D["y10"]) * 100
    s_addon = (D["lpr1"] - omo) * 100
    s_dep = (D["dep_y3"] - D["y10"]) * 100
    s_cd = (D["dep_y1"] - D["cd1y"]) * 100
    cover_bp = D["y10"] / 8.7 * 100          # 10Y 一年票息能覆盖的上行幅度（久期 8.7）
    month = (D.get("curve_date") or "2026-12-29")[:7]
    _vs_policy = "" if abs(s_10y - s_10yp) < 0.3 else f"；对政策利率 {_bp1(s_10yp)}bp"

    def pill_class(v):
        return "p-flat" if abs(v) < 0.5 else "p-bad"

    if D.get("lpr_ytd_changed"):
        _rng = D.get("lpr_ytd_range") or []
        _lpr_tail = "年内已调整" + (f"（{_rf(_rng[0])}–{_rf(_rng[1])}%）" if len(_rng) == 2 else "")
    else:
        _lpr_tail = "全年逐月持平，<b>年内零调整</b>"

    rows = [
        ("活期存款", D["dep_demand"], "#9aa7b0", False),
        ("1 年定存（大行）", D["dep_y1"], "#9aa7b0", False),
        ("1Y 国债", D["y1"], "#c9a961", False),
        ("3 年定存 = 政策利率", D["dep_y3"], "#9aa7b0", True),
        ("5 年定存（大行）", D["dep_y5"], "#9aa7b0", False),
        ("1Y AAA 存单", D["cd1y"], "#7d93a3", False),
        ("10Y 国债", D["y10"], "#c9a961", True),
        ("3 年定存（市场均值）", D["dep_y3_mkt"], "#9aa7b0", False),
        ("30Y 国债", D["y30"], "#c9a961", False),
        ("1Y LPR（借钱成本）", D["lpr1"], "#c98a80", False),
        ("5Y 以上 LPR（借钱成本）", D["lpr5"], "#c98a80", True),
    ]
    rows = sorted(rows, key=lambda r: r[1])
    vmax = max(r[1] for r in rows) or 1
    rows_html = "".join(
        f'<div class="rtm-row{" k" if key else ""}"><span class="lb">{lb}</span>'
        f'<span class="tk"><i style="width:{v / vmax * 100:.2f}%;background:{c}"></i></span>'
        f'<span class="vv">{_rf(v)}</span></div>'
        for lb, v, c, key in rows
    )

    cards = f'''
<div class="macro-card rtm">
  <h3>利率传导链：钱走到哪一环停住了 <span style="font-size:12px; font-weight:normal; color:#98989d; float:right;">{month} 截面</span></h3>

  <div class="rtm-upd">日频读数每日自动更新；季度项（理财、净息差、存款挂牌）为 <b>{RTM_QUARTER}</b> 口径，待季报披露后补充</div>

  <div class="rtm-note">
    <b>短端保流动性，长端防风险。</b>央行四季度例会把“关注长期收益率的变化”改成“密切关注主要投资者的非理性交易行为”，同期 MLF 缩量、3M 买断式逆回购净投放——松，只松在前半段。（政策事件为人工记录，其余读数每日自动更新）
  </div>

  <div class="rtm-flow">

    <div class="rtm-step">
      <span class="rtm-dot"></span>
      <div class="rtm-b">
        <div class="rtm-h"><span class="lv">L1 · 源头</span><span class="nm">政策利率</span><span class="val">{_rf(omo)}<span class="u">%</span></span></div>
        <div class="rtm-d">隔夜逆回购 · 走廊 {_rf(D["corridor"][0])}–{_rf(D["corridor"][1])}% · {D["reanchor"]} 由 7 天期换锚</div>
      </div>
    </div>

    <div class="rtm-gap">
      <span class="rtm-pill {pill_class(s_money)}">{_bp(s_money)}</span><span class="gt">贴地板</span>
    </div>

    <div class="rtm-step">
      <span class="rtm-dot"></span>
      <div class="rtm-b">
        <div class="rtm-h"><span class="lv">L2 · 银行间</span><span class="nm">资金价格</span><span class="val">{_rf(D["fdr001"])}<span class="u">%</span></span></div>
        <div class="rtm-d">FDR001（银银间回购定盘）{D["repo_date"]} ｜ FDR007 {_rf(D["fdr007"])} ｜ Shibor 隔夜 {_rf(D["shibor_on"])} ｜ 1Y AAA 存单 {_rf(D["cd1y"])}</div>
      </div>
    </div>

    <div class="rtm-gap">
      <span class="rtm-pill {pill_class(s_10y)}">{_bp(s_10y)}</span><span class="gt">期限溢价被榨干</span>
    </div>

    <div class="rtm-step">
      <span class="rtm-dot" style="border-color:rgba(192,49,39,.55)"></span>
      <div class="rtm-b">
        <div class="rtm-h"><span class="lv">L3 · 定价锚</span><span class="nm">国债曲线 10Y</span><span class="val">{_rf(D["y10"])}<span class="u">%</span></span></div>
        <div class="rtm-d">{D["curve_date"]} ｜ 1Y {_rf(D["y1"])} ｜ 30Y {_rf(D["y30"])} ｜ 近 30 日低点 {_rf(D["y10_low"])}（{D["y10_low_date"]}）</div>
      </div>
    </div>

    <div class="rtm-gap brk">
      <span class="rtm-pill p-bad">{_bp(s_lpr)}</span><span class="gt" style="color:rgba(192,49,39,.9)">✕ 未传导</span>
    </div>

    <div class="rtm-step">
      <span class="rtm-dot" style="border-color:rgba(192,49,39,.55);border-style:dashed"></span>
      <div class="rtm-b">
        <div class="rtm-h"><span class="lv">L4 · 实体</span><span class="nm">贷款 LPR（5Y 以上）</span><span class="val">{_rf(D["lpr5"])}<span class="u">%</span></span></div>
        <div class="rtm-d">1Y {_rf(D["lpr1"])}% ｜ {D["lpr_date"]} 报价 ｜ 5Y 以上{_lpr_tail}</div>
      </div>
    </div>

  </div>

  <div class="rtm-tiles">
    <div class="rtm-tile" style="--tc:rgba(192,49,39,.85)">
      <div class="t"><b>① 实体融资</b><span>断点</span></div>
      <div class="v">{_rf(D["lpr5"])}<u>%</u></div>
      <div class="s">LPR 与 10Y 国债的缺口 {_bp1(s_lpr)}bp；加点 {_bp1(s_addon)}bp 把降息吃回去了</div>
    </div>
    <div class="rtm-tile" style="--tc:rgba(154,107,0,.85)">
      <div class="t"><b>② 存款</b><span>倒挂</span></div>
      <div class="v">{_rf(D["dep_y3"])}<u>%</u></div>
      <div class="s">大行 3 年挂牌恰等于政策利率，比 10Y 国债还低 {_bp1(s_dep)}bp</div>
    </div>
    <div class="rtm-tile" style="--tc:rgba(10,125,79,.75)">
      <div class="t"><b>③ 类存款</b><span>承接</span></div>
      <div class="v">{_rf(D["wealth_scale"], 2)}<u>万亿</u></div>
      <div class="s">理财 +{_rf(D["wealth_yoy"], 1)}%、分红险保费 +{_rf(D["wealth_divins"], 1)}%，钱在低风险容器里搬家</div>
    </div>
  </div>

  <div class="rtm-pts">
    <div class="rtm-pt">
      <span class="n">1</span>
      <div><b>期限溢价只剩 {_bp1(s_10y)}bp</b>（换锚前经验区间 70–150bp{_vs_policy}）。长端价格里不含保险费：10Y 一年票息 {_rf(D["y10"])}% 只能覆盖约 {cover_bp:.0f}bp 上行，而 2027 预期区间 1.50–1.75%——向上十几 bp、向下二三十 bp，<b>赔率是反的</b>。</div>
    </div>
    <div class="rtm-pt">
      <span class="n">2</span>
      <div><b>LPR 加点 {_bp1(s_addon)}bp</b>（1Y {_rf(D["lpr1"])} − 政策利率 {_rf(omo)}）。LPR 改革以来这个加点长期在 95bp 附近，现在走阔一倍——<b>降息被加点吃了回去</b>，名义宽松 ≠ 实际宽松。</div>
    </div>
    <div class="rtm-pt w">
      <span class="n">3</span>
      <div><b>负债成本倒挂</b>：3 年定存 {_rf(D["dep_y3"])}% 低于 10Y 国债 {_rf(D["y10"])}%，银行净息差已到 {_rf(D["nim_industry"], 2)}%（大行 {_rf(D["nim_bigbank"], 2)}%）。<b>低利率先向金融体系收税</b>，储户在为息差买单，而 62.9% 的居民仍倾向“更多储蓄”。</div>
    </div>
  </div>

  <div class="rtm-foot">
    政策利率 {D["reanchor"]} 起 ｜ 资金面 {D["repo_date"]} ｜ 曲线 {D["curve_date"]} ｜ LPR {D["lpr_date"]} ｜ 存款挂牌 {D["dep_asof"]} 起 ｜ 理财 {D["wealth_asof"]}。利率读数每日自动抓取（中债 / 交易中心 / 东财），存款挂牌、理财、净息差、政策事件为人工维护；截面拼接，各环日期不同属正常。
  </div>
</div>


<div class="macro-card rtm">
  <h3>收益率阶梯：钱能拿到的，和钱要付的 <span style="font-size:12px; font-weight:normal; color:#98989d; float:right;">{month} · %</span></h3>

  <div class="rtm-rows">
    {rows_html}
  </div>

  <div class="rtm-legend">
    <span><i style="background:#9aa7b0"></i>存款</span>
    <span><i style="background:#7d93a3"></i>银行存单</span>
    <span><i style="background:#c9a961"></i>国债</span>
    <span><i style="background:#c98a80"></i>贷款</span>
  </div>

  <div class="rtm-lcap">
    最高的那根（{_rf(vmax)}%）是别人借钱的成本，你拿不到；最低的几根（{_rf(D["dep_demand"])}%–{_rf(D["dep_y3_mkt"])}%）才是你的钱能挣到的。中间约 {_bp1(s_lpr)}bp 的空白，就是“宽货币到宽信用”一直没跨过去的地方，也是资产荒的全部来源。<br>
    再看 1 年定存 {_rf(D["dep_y1"])}% 与 1Y 存单 {_rf(D["cd1y"])}%：<b>银行向储户借钱，比向同业借钱还便宜 {_bp1(s_cd)}bp</b>——负债端已经压到极限了。
  </div>
</div>
'''
    return cards + RTM_CSS



def build_macro_html(macro_data, rate_chain=None):
    charts = macro_data.get("charts", {})
    categories = {
        "利率": "📉 利率传导",
        "货币": "💵 货币与信用",
        "物价": "📈 物价与通胀",
        "居民": "🏠 居民与消费",
        "工业": "🏭 工业与景气",
        "财政": "🏛️ 财政收支",
        "外贸": "🏗️ 投资与外贸",
        "大类资产": "💰 大类资产"
    }
    
    cat_nav = ""
    first_cat = True
    for cat_id, cat_name in categories.items():
        active = "active" if first_cat else ""
        cat_nav += f'<button class="sub-tab-btn {active}" onclick="switchSubTab(\'{cat_id}\')" id="subbtn-{cat_id}">{cat_name}</button>'
        first_cat = False

    cat_contents = ""
    first_content = True
    for cat_id in categories.keys():
        display = "block" if first_content else "none"
        first_content = False
        
        # 「📉 利率传导」是独立子页，整页就是一张静态模块（无 Chart.js）
        if cat_id == "利率":
            cat_contents += f'<div id="subtab-{cat_id}" class="sub-tab-content" style="display: {display};">{build_rtm_html(rate_chain)}</div>'
            continue

        cat_charts = [v for k, v in charts.items() if v["category"] == cat_id]
        if cat_id == "货币":
            desired_order = ["货币供应量", "新增人民币贷款", "社融", "社会融资规模", "存款余额", "存贷款余额", "存贷比", "LPR"]
            def sort_key(c):
                if c["name"].startswith("社融增量与结构"):
                    return 2
                if c["name"].startswith("社融分项明细"):
                    return 3
                if c["name"].startswith("社融存量同比"):
                    return 3.5
                if c["name"].startswith("社融增量分部门"):
                    return 3.7
                for i, name in enumerate(desired_order):
                    if name in c["name"]:
                        return i
                return 99
            cat_charts.sort(key=sort_key)

        charts_html = ""
        if not cat_charts:
            charts_html = '<div class="empty" style="padding: 30px;">该分类暂无数据，可能正在等待接口更新。</div>'
        else:
            for cfg in cat_charts:
                key = [k for k, v in charts.items() if v == cfg][0]
                note = cfg.get("note") or ""
                note_html = (f'<span style="font-size:12px; font-weight:600; color:#0ea5e9; margin-right:10px;">{note}</span>'
                             if note else "")
                if cfg.get("type") == "table":
                    foot = (cfg.get("foot") or "").replace('"', "&quot;")
                    safe_name = cfg["name"].replace('"', "&quot;")
                    charts_html += (f'<div class="macro-card" data-title="{safe_name}" data-foot="{foot}"'
                                    f' onclick="openTableModal(this)" style="cursor: pointer;">'
                                    f'<h3>{cfg["name"]} {note_html}<span style="font-size:12px; font-weight:normal; color:#98989d; float:right;">点开看大表 🔍</span></h3>'
                                    f'{build_dept_table_html(cfg) if cfg.get("table_kind") == "dept" else build_sf_table_html(cfg)}'
                                    f'<div class="sfx-foot">{cfg.get("foot") or ""}</div></div>')
                    continue
                # 这里改成了紧凑的拼接，避免缩进报错
                charts_html += f'<div class="macro-card" onclick="openChartModal(\'chart-{key}\', \'{cfg["name"]}\')" style="cursor: pointer;"><h3>{cfg["name"]} {note_html}<span style="font-size:12px; font-weight:normal; color:#98989d; float:right;">点击放大 🔍</span></h3><div style="position: relative; height: 200px; width: 100%;"><canvas id="chart-{key}"></canvas></div></div>'
        
        cat_contents += f'<div id="subtab-{cat_id}" class="sub-tab-content" style="display: {display};">{charts_html}</div>'

    return f'''
    <div class="macro-wrapper">
      <div class="sub-tabs">{cat_nav}</div>
      <div class="sub-tab-container">{cat_contents}</div>
    </div>
    '''

ICON_PNG_B64 = (
    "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"
    "AABJRU5ErkJggg=="
)


REPORT_PAGE_TEMPLATE = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#ffffff">
<title>研报详情</title>
<style>
:root{--ink:#1d1d1f;--sub:#6e6e73;--line:#e5e5ea;--bg:#f5f5f7;--blue:#0071e3}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.75 -apple-system,BlinkMacSystemFont,"PingFang SC","Hiragino Sans GB","Microsoft YaHei",sans-serif;-webkit-font-smoothing:antialiased}
.topbar{position:sticky;top:0;z-index:10;display:flex;align-items:center;padding:11px 14px;background:rgba(255,255,255,.94);-webkit-backdrop-filter:saturate(180%) blur(12px);backdrop-filter:saturate(180%) blur(12px);border-bottom:1px solid var(--line)}
.back{color:var(--blue);text-decoration:none;font-size:15px;white-space:nowrap}
.back:active{opacity:.6}
.topbar .name{flex:1;text-align:center;font-size:14px;color:var(--sub);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;padding:0 8px}
.topbar .gap{width:58px}
main{max-width:760px;margin:0 auto;padding:14px 14px 40px}
.card{background:#fff;border-radius:14px;padding:18px 18px 22px;box-shadow:0 1px 3px rgba(0,0,0,.05)}
.tags{display:flex;flex-wrap:wrap;gap:8px;margin-bottom:12px}
.tag{font-size:12px;line-height:1.6;padding:3px 9px;border-radius:6px;background:#eef2ff;color:#3730a3}
.tag.stock{background:#f2f2f7;color:var(--ink);font-weight:600}
h1{font-size:19px;line-height:1.5;margin:0 0 12px;font-weight:600}
.info{display:flex;flex-wrap:wrap;gap:5px 14px;font-size:13px;color:var(--sub);padding-bottom:14px;border-bottom:1px solid var(--line);margin-bottom:16px}
.body p{margin:0 0 13px;font-size:15.5px;line-height:1.9;color:#2c2c30;text-align:justify;word-break:break-word}
.actions{margin-top:22px;display:flex;flex-direction:column;gap:10px}
.btn{display:block;text-align:center;padding:13px 14px;border-radius:11px;text-decoration:none;font-size:15px;font-weight:600}
.btn.primary{background:var(--blue);color:#fff}
.btn.primary:active{background:#0062c4}
.btn.ghost{background:#f2f2f7;color:var(--ink)}
.note{margin-top:16px;font-size:12px;line-height:1.7;color:#8e8e93}
.empty{background:#fff;border-radius:14px;padding:40px 20px;text-align:center;color:var(--sub)}
.empty a{color:var(--blue);text-decoration:none}
</style>
</head>
<body>
<div class="topbar">
  <a class="back" id="nav-back" href="index.html">&#8592; 返回</a>
  <div class="name" id="bar-title">研报详情</div>
  <div class="gap"></div>
</div>
<main id="app"></main>
<script type="application/json" id="report-data">__DATA__</script>
<script>
(function () {
  var app = document.getElementById('app');
  var bar = document.getElementById('bar-title');

  function esc(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;')
      .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  }

  function ratingColor(r) {
    if (!r) return '#6e6e73';
    if (r.indexOf('买入') >= 0 || r.indexOf('推荐') >= 0) return '#dc2626';
    if (r.indexOf('增持') >= 0) return '#ea580c';
    if (r.indexOf('中性') >= 0 || r.indexOf('持有') >= 0) return '#2563eb';
    return '#6e6e73';
  }

  var list = [];
  try { list = JSON.parse(document.getElementById('report-data').textContent); } catch (e) { list = []; }

  var id = '';
  try { id = new URLSearchParams(location.search).get('id') || ''; } catch (e) { id = ''; }

  // 记住是从哪个标签进来的，返回时回到同一个标签（默认研报）
  var tab = 'reports';
  try { tab = new URLSearchParams(location.search).get('tab') || 'reports'; } catch (e) { tab = 'reports'; }
  if (['news', 'reports', 'sentiment', 'macro'].indexOf(tab) < 0) tab = 'reports';
  var backHref = 'index.html?tab=' + encodeURIComponent(tab);
  var navBack = document.getElementById('nav-back');
  if (navBack) navBack.href = backHref;

  var item = null;
  for (var i = 0; i < list.length; i++) {
    if (list[i].id === id) { item = list[i]; break; }
  }

  if (!item) {
    if (bar) bar.textContent = '研报未找到';
    app.innerHTML = '<div class="empty">没有找到这篇研报的详情。<br><br>' +
      '它可能已经过了保留期，<a href="' + backHref + '">回到列表</a> 看看最新的研报。</div>';
    return;
  }

  if (bar) {{
    var _subj = item.stock || item.industry || '';
    bar.textContent = _subj + ((item.stock && item.code) ? ' ' + item.code : '');
  }}
  document.title = (item.stock ? item.stock + ' - ' : '') + (item.title || '研报详情');

  var meta = [];
  if (item.org) meta.push('<span>' + esc(item.org) + '</span>');
  if (item.date) meta.push('<span>' + esc(item.date) + '</span>');
  if (item.rating) meta.push('<span class="rating" style="color:' + ratingColor(item.rating) + '">' + esc(item.rating) + '</span>');
  if (item.researcher) meta.push('<span>研究员 ' + esc(item.researcher) + '</span>');
  if (item.industry) meta.push('<span>' + esc(item.industry) + '</span>');
  if (item.pages) meta.push('<span>' + esc(item.pages) + ' 页</span>');

  var paras = String(item.summary || '').split(/\r?\n/).map(function (s) { return s.trim(); }).filter(function (s) { return s.length > 0; });
  // 去掉首行重复的「股票(代码)」
  if (paras.length && paras[0].length <= 30 && item.code && paras[0].indexOf(item.code) >= 0) {
    paras.shift();
  }
  var bodyHtml = paras.length
    ? paras.map(function (p) { return '<p>' + esc(p) + '</p>'; }).join('')
    : '<p style="color:#8e8e93">这篇研报的公开摘要为空，请点下方按钮下载 PDF 查看全文。</p>';

  var pdfBtn = '';
  if (item.pdf) {
    var label = '在线阅读 PDF';
    var bits = [];
    if (item.pages) bits.push(item.pages + ' 页');
    if (item.size) bits.push(item.size + ' KB');
    if (bits.length) label += '（' + bits.join(' / ') + '）';
    var viewHref = 'viewer.html?pdf=' + encodeURIComponent(item.pdf) +
                   '&title=' + encodeURIComponent(item.title || '研报');
    pdfBtn = '<a class="btn primary" href="' + viewHref + '">' + label + '</a>' +
             '<div style="margin-top:10px;text-align:center;font-size:12px;line-height:1.6">' +
             '<a href="' + esc(item.pdf) + '" target="_blank" rel="noopener noreferrer" referrerpolicy="no-referrer" ' +
             'style="color:#8e8e93;text-decoration:underline">下载原文件（少数浏览器可能被来源校验拦截）</a></div>';
  }

  app.innerHTML =
    '<article class="card">' +
      '<div class="tags"><span class="tag">研报</span>' +
        (item.stock ? '<span class="tag stock">' + esc(item.stock) + (item.code ? ' ' + esc(item.code) : '') + '</span>' : '') +
      '</div>' +
      '<h1>' + esc(item.title) + '</h1>' +
      (meta.length ? '<div class="info">' + meta.join('') + '</div>' : '') +
      '<div class="body">' + bodyHtml + '</div>' +
      '<div class="actions">' + pdfBtn +
        '<a class="btn ghost" href="' + backHref + '">回到研报列表</a>' +
      '</div>' +
      '<div class="note">摘要来自东方财富公开研报页面，仅供个人研究参考，不构成投资建议。</div>' +
    '</article>';
})();
</script>
</body>
</html>
"""


def build_report_page(reports):
    """生成单篇研报详情页（数据内嵌，无需额外请求）"""
    payload = []
    for item in reports:
        payload.append({
            "id": item.get("infoCode") or item.get("id") or "",
            "title": item.get("title", ""),
            "stock": item.get("stock", ""),
            "code": item.get("code", ""),
            "org": item.get("org", ""),
            "date": item.get("date", ""),
            "rating": item.get("rating", ""),
            "researcher": item.get("researcher", ""),
            "industry": item.get("industry", ""),
            "pages": item.get("pages", ""),
            "size": item.get("size", ""),
            "pdf": item.get("pdf", ""),
            "summary": item.get("summary", ""),
        })
    data_json = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    return REPORT_PAGE_TEMPLATE.replace("__DATA__", data_json)


SENT_CSS = r"""
/* ==== 市场情绪：趋势视图 ==== */
.sent-h2 { font-size: 15px; font-weight: 600; color: #1d1d1f; margin: 0 0 12px; display: flex; align-items: center; gap: 7px; }
.sent-h2::before { content: ""; width: 3px; height: 14px; border-radius: 2px; background: #1d1d1f; }
.sent-h2r { margin-left: auto; font-size: 11px; font-weight: 400; color: #98989d; }
.sent-section-title { font-size: 15px; font-weight: 700; color: #1d1d1f; margin: 22px 2px 12px; padding-left: 8px; border-left: 4px solid #1d1d1f; }
.sent-chart { position: relative; height: 200px; }
.sent-chart.sm { height: 150px; }
.sent-tip { font-size: 10.5px; color: #98989d; margin-top: 8px; line-height: 1.65; }
.sent-empty { font-size: 12px; color: #98989d; line-height: 1.8; text-align: center; padding: 26px 12px; background: #fafafa; border-radius: 10px; margin-bottom: 10px; }
.sent-empty[hidden] { display: none; }
.sent-zoom { font-size: 11px; font-weight: 400; color: #98989d; margin-left: 8px; white-space: nowrap; flex: none; }
@media (max-width: 560px) { .sent-zoom .sent-zoomit { display: none; } }
@media (max-width: 560px) { .sent-flow { flex-direction: column; } }

@media (prefers-color-scheme: dark) {
  .sent-h2, .sent-section-title { color: #f5f5f7; }
  .sent-h2::before { background: #f5f5f7; }
  .sent-section-title { border-left-color: #f5f5f7; }
  .sent-h2r, .sent-tip { color: #98989d; }
  .sent-empty { background: #1c1c1e; color: #98989d; }
}
"""

SENT_JS = r"""
<script>
/* ==== 市场情绪图表：切到该 tab 时才渲染，避免隐藏容器 0 宽 ==== */
var sentChartRefs = {};

function sentColors() {
  var isDark = window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches;
  return { text: isDark ? '#98989d' : '#6e6e73', grid: isDark ? '#3a3a3c' : '#e8e8ed' };
}

function renderSentimentCharts() {
  if (typeof Chart === 'undefined') return;
  var c = sentColors();
  var days = ((sentHistory && sentHistory.days) || []).slice(-60);
  if (!days.length) return;
  var labels = days.map(function (d) { return String(d.date || '').slice(5); });

  // 1) 涨停 / 跌停 镜像柱
  var el1 = document.getElementById('sent-zt');
  if (el1 && !sentChartRefs.zt) {
    var maxDt = 100;
    days.forEach(function (d) { if ((d.dt || 0) > maxDt) maxDt = d.dt; });
    sentChartRefs.zt = new Chart(el1.getContext('2d'), {
      type: 'bar',
      data: {
        labels: labels,
        datasets: [
          { label: '涨停', data: days.map(function (d) { return d.zt; }), backgroundColor: '#ef4444', borderRadius: 3, stack: 's', barPercentage: .62, categoryPercentage: .78 },
          { label: '跌停', data: days.map(function (d) { return -(d.dt || 0); }), backgroundColor: '#10b981', borderRadius: 3, stack: 's', barPercentage: .62, categoryPercentage: .78 }
        ]
      },
      options: {
        responsive: true, maintainAspectRatio: false,
        plugins: {
          legend: { display: true, position: 'top', align: 'end', labels: { boxWidth: 10, boxHeight: 10, color: c.text, font: { size: 10 } } },
          tooltip: { callbacks: { label: function (ctx) { return ctx.dataset.label + '：' + Math.abs(ctx.parsed.y) + ' 家'; } } }
        },
        scales: {
          x: { stacked: true, grid: { display: false }, ticks: { color: c.text, maxRotation: 0, autoSkip: true, maxTicksLimit: 7, font: { size: 10 } } },
          y: { stacked: true, min: -Math.ceil(maxDt / 50) * 50, grid: { color: c.grid }, border: { display: false },
               ticks: { color: c.text, font: { size: 10 }, callback: function (v) { return v === 0 ? '0' : (v > 0 ? v : '-' + Math.abs(v)); } } }
        }
      }
    });
  }

  // 2) 炸板率
  var el2 = document.getElementById('sent-zb');
  if (el2 && !sentChartRefs.zb) {
    sentChartRefs.zb = new Chart(el2.getContext('2d'), {
      type: 'line',
      data: {
        labels: labels,
        datasets: [{ data: days.map(function (d) { return d.zb_rate; }), borderColor: '#c98a2b', backgroundColor: 'rgba(201,138,43,.12)', borderWidth: 2, tension: .3, pointRadius: 2.5, pointBackgroundColor: '#c98a2b', fill: true, spanGaps: true }]
      },
      options: {
        responsive: true, maintainAspectRatio: false,
        plugins: {
          legend: { display: false },
          tooltip: { callbacks: { label: function (ctx) { return '炸板率 ' + ctx.parsed.y + '%'; } } }
        },
        scales: {
          x: { grid: { display: false }, ticks: { color: c.text, maxRotation: 0, autoSkip: true, maxTicksLimit: 6, font: { size: 10 } } },
          y: { min: 0, max: 80, grid: { color: c.grid }, border: { display: false }, ticks: { color: c.text, stepSize: 20, font: { size: 10 }, callback: function (v) { return v + '%'; } } }
        }
      }
    });
  }

  // 3) 上涨家数 + 3000 家线
  var el3 = document.getElementById('sent-up');
  var upDays = days.filter(function (d) { return d.up !== null && d.up !== undefined; })
                   .map(function (d) { return { date: d.date, up: d.up }; });
  var upEmpty = document.getElementById('sent-up-empty');
  var upWrap = document.getElementById('sent-up-wrap');
  var upTip = document.getElementById('sent-up-tip');
  var upReady = upDays.length >= 3;
  if (upEmpty) upEmpty.hidden = upReady;
  if (upWrap) upWrap.style.display = upReady ? '' : 'none';
  if (upTip) upTip.style.display = upReady ? '' : 'none';
  if (el3 && !sentChartRefs.up && upDays.length >= 3) {
    var upLabels = upDays.map(function (d) { return String(d.date || '').slice(5); });
    var upData = upDays.map(function (d) { return d.up; });
    sentChartRefs.up = new Chart(el3.getContext('2d'), {
      type: 'line',
      data: {
        labels: upLabels.length ? upLabels : labels,
        datasets: [{ data: upData, borderColor: '#ef4444', backgroundColor: 'rgba(239,68,68,.10)', borderWidth: 2, tension: .3, pointRadius: 3, pointBackgroundColor: '#ef4444', fill: true, spanGaps: false }]
      },
      options: {
        responsive: true, maintainAspectRatio: false,
        plugins: {
          legend: { display: false },
          tooltip: { callbacks: { label: function (ctx) { return '上涨 ' + ctx.parsed.y + ' 家'; } } }
        },
        scales: {
          x: { grid: { display: false }, ticks: { color: c.text, maxRotation: 0, autoSkip: true, maxTicksLimit: 6, font: { size: 10 } } },
          y: { min: 0, max: 5500, grid: { color: c.grid }, border: { display: false }, ticks: { color: c.text, stepSize: 1000, font: { size: 10 } } }
        }
      },
      plugins: [{
        id: 'lineHot',
        afterDatasetsDraw: function (chart) {
          var y = chart.scales.y.getPixelForValue(3000);
          var area = chart.chartArea;
          if (y < area.top || y > area.bottom) return;
          var ctx = chart.ctx;
          ctx.save();
          ctx.setLineDash([5, 4]);
          ctx.strokeStyle = c.text;
          ctx.lineWidth = 1;
          ctx.beginPath();
          ctx.moveTo(area.left, y);
          ctx.lineTo(area.right, y);
          ctx.stroke();
          ctx.restore();
        }
      }]
    });
  }

  // 4) 主力资金净流入
  var el4 = document.getElementById('sent-main');
  var mainData = (fundFlow && fundFlow.main) || {};
  if (el4 && !sentChartRefs.main && mainData.values && mainData.values.length) {
    sentChartRefs.main = new Chart(el4.getContext('2d'), {
      type: 'bar',
      data: {
        labels: mainData.labels.map(function (s) { return String(s).slice(5); }),
        datasets: [{ data: mainData.values, backgroundColor: mainData.values.map(function (v) { return v >= 0 ? '#ef4444' : '#10b981'; }), borderRadius: 2, barPercentage: .8, categoryPercentage: .9 }]
      },
      options: {
        responsive: true, maintainAspectRatio: false,
        plugins: {
          legend: { display: false },
          tooltip: { callbacks: { label: function (ctx) { return '主力净流入 ' + ctx.parsed.y + ' 亿'; } } }
        },
        scales: {
          x: { grid: { display: false }, ticks: { color: c.text, maxRotation: 0, autoSkip: true, maxTicksLimit: 6, font: { size: 10 } } },
          y: { grid: { color: c.grid }, border: { display: false }, ticks: { color: c.text, font: { size: 10 }, callback: function (v) { return v + ' 亿'; } } }
        }
      }
    });
  }

  // 5) 两融融资余额
  var el5 = document.getElementById('sent-margin');
  var mData = (fundFlow && fundFlow.margin) || {};
  if (el5 && !sentChartRefs.margin && mData.values && mData.values.length) {
    sentChartRefs.margin = new Chart(el5.getContext('2d'), {
      type: 'line',
      data: {
        labels: mData.labels.map(function (s) { return String(s).slice(5); }),
        datasets: [{ data: mData.values, borderColor: '#0071e3', backgroundColor: 'rgba(0,113,227,.10)', borderWidth: 2, tension: .3, pointRadius: 0, fill: true }]
      },
      options: {
        responsive: true, maintainAspectRatio: false,
        plugins: {
          legend: { display: false },
          tooltip: { callbacks: { label: function (ctx) { return '融资余额 ' + ctx.parsed.y + ' 亿'; } } }
        },
        scales: {
          x: { grid: { display: false }, ticks: { color: c.text, maxRotation: 0, autoSkip: true, maxTicksLimit: 6, font: { size: 10 } } },
          y: { grid: { color: c.grid }, border: { display: false }, ticks: { color: c.text, font: { size: 10 }, callback: function (v) { return (v / 10000).toFixed(1) + ' 万亿'; } } }
        }
      }
    });
  }

  // 6) 宽基 ETF 份额（国家队代理指标）
  var el6 = document.getElementById('sent-etf');
  if (el6 && !sentChartRefs.etf && etfData.series && etfData.series.length) {
    sentChartRefs.etf = new Chart(el6.getContext('2d'), {
      type: 'line',
      data: {
        labels: etfData.dates.map(function (s) { return String(s).slice(5); }),
        datasets: etfData.series.map(function (s) {
          return {
            label: s.short, data: s.shares,
            borderColor: s.color, backgroundColor: s.color + '18',
            borderWidth: 2, tension: .25, pointRadius: 0, pointHoverRadius: 4,
            spanGaps: true, fill: false
          };
        })
      },
      options: {
        responsive: true, maintainAspectRatio: false,
        interaction: { mode: 'index', intersect: false },
        plugins: {
          legend: { position: 'top', labels: { boxWidth: 10, boxHeight: 10, font: { size: 9 }, padding: 7 } },
          tooltip: { callbacks: { label: function (ctx) {
            return ctx.dataset.label + ' ' + (ctx.parsed.y == null ? '—' : ctx.parsed.y.toFixed(1)) + ' 亿份';
          } } }
        },
        scales: {
          x: { grid: { display: false }, ticks: { color: c.text, maxRotation: 0, autoSkip: true, maxTicksLimit: 6, font: { size: 10 } } },
          y: { grid: { color: c.grid }, border: { display: false }, ticks: { color: c.text, font: { size: 10 }, callback: function (v) { return v >= 1000 ? (v / 1000).toFixed(1) + 'k' : v; } } }
        }
      }
    });
  }

  // 7) 宽基 ETF 合计规模
  var el7 = document.getElementById('sent-etf-total');
  if (el7 && !sentChartRefs.etfTotal && etfData.total && etfData.total.values) {
    sentChartRefs.etfTotal = new Chart(el7.getContext('2d'), {
      type: 'line',
      data: {
        labels: etfData.total.labels.map(function (s) { return String(s).slice(5); }),
        datasets: [{ data: etfData.total.values, borderColor: '#0ea5e9',
                     backgroundColor: 'rgba(14,165,233,.12)', borderWidth: 2,
                     tension: .25, pointRadius: 0, pointHoverRadius: 4, fill: true, spanGaps: true }]
      },
      options: {
        responsive: true, maintainAspectRatio: false,
        plugins: {
          legend: { display: false },
          tooltip: { callbacks: { label: function (ctx) {
            return '合计规模 ' + (ctx.parsed.y == null ? '—' : ctx.parsed.y.toLocaleString()) + ' 亿元';
          } } }
        },
        scales: {
          x: { grid: { display: false }, ticks: { color: c.text, maxRotation: 0, autoSkip: true, maxTicksLimit: 6, font: { size: 10 } } },
          y: { grid: { color: c.grid }, border: { display: false }, ticks: { color: c.text, font: { size: 10 } } }
        }
      }
    });
  }
}

/* ===== 市场情绪卡片放大：复用宏观那套弹窗容器 =====
   不重建配置，直接拿已渲染 Chart 实例的 config 复制到弹窗画布，
   这样梯形图/多线图/正负柱图都能通用，不用为每种图各写一遍。 */
function openSentChartModal(key, title) {
  var src = sentChartRefs[key];
  if (!src) return;                                  // 数据还没攒够时点击无反应

  document.getElementById('chart-modal-overlay').classList.add('show');
  document.getElementById('chart-modal-content').classList.add('show');
  document.getElementById('chart-modal-title').innerText = title;
  document.body.style.overflow = 'hidden';

  var tbl = document.getElementById('chart-modal-table');
  if (tbl) { tbl.style.display = 'none'; tbl.innerHTML = ''; }
  document.getElementById('chart-modal-content').classList.remove('table-mode');

  var canvas = document.getElementById('chart-modal-canvas');
  if (!canvas) return;
  canvas.style.display = '';
  if (modalChartInstance) { modalChartInstance.destroy(); modalChartInstance = null; }

  var base = src.config;
  var bp = (base.options && base.options.plugins) || {};
  var bs = (base.options && base.options.scales) || {};

  var opts = {
    responsive: true,
    maintainAspectRatio: false,
    interaction: (base.options && base.options.interaction) || { mode: 'index', intersect: false },
    plugins: {
      legend: (bp.legend && bp.legend.display === false)
        ? { display: false }
        : { display: true, position: 'top', align: 'start', labels: { boxWidth: 14, boxHeight: 14, font: { size: 12 }, padding: 10 } },
      tooltip: bp.tooltip || {}
    },
    scales: {}
  };
  Object.keys(bs).forEach(function (k) {
    var sc = bs[k] || {};
    opts.scales[k] = Object.assign({}, sc, {
      ticks: Object.assign({}, sc.ticks, { font: { size: 12 }, maxRotation: 45 })
    });
  });

  var data = {
    labels: (base.data.labels || []).slice(),
    datasets: (base.data.datasets || []).map(function (d) {
      var c = Object.assign({}, d);
      c.data = (d.data || []).slice();
      if ((c.type || base.type) === 'line' && !c.pointRadius) c.pointRadius = 2;
      return c;
    })
  };

  // 借宏观那套「按点数决定画布宽度、超出就横向滚」的逻辑，只要给 labels 就够
  modalCfgRef = { labels: data.labels };
  applyModalLayout();

  modalChartInstance = new Chart(canvas.getContext('2d'), { type: base.type, data: data, options: opts });

  // 手机：点开即全屏并尝试锁横屏；桌面：直接按点数排版
  if (isSmallScreen()) enterChartFullscreen();
  else applyModalLayout();
}

/* 首次打开就是情绪 tab 时补一次渲染 */
document.addEventListener('DOMContentLoaded', function () {
  setTimeout(function () {
    var p = document.getElementById('tab-sentiment');
    if (p && p.style.display !== 'none') renderSentimentCharts();
  }, 300);
});
</script>
"""


def main():
    news_data = load_json(NEWS_FILE, {"updated": "", "count": 0, "items": []})
    reports_data = load_json(REPORTS_FILE, [])
    sentiment_data = load_json(SENTIMENT_FILE, {})
    sentiment_history = load_json(SENTIMENT_HISTORY_FILE, {"days": [], "hot_days": []})
    fundflow_data = load_json(FUNDFLOW_FILE, {})
    etf_data = load_json(ETF_FILE, {})
    macro_data = load_json(MACRO_FILE, {"charts": {}})
    rate_chain = load_json(RATE_CHAIN_FILE, {})

    news_items = news_data.get("items", [])
    news_updated = html.escape(format_relative_time(news_data.get("updated", "")))
    news_count = news_data.get("count", len(news_items))

    news_cards_html = build_news_cards(news_items)
    reports_cards_html = build_report_cards(reports_data)
    report_filter_html = build_report_filter(reports_data)
    sentiment_cards_html = build_sentiment_html(sentiment_data, sentiment_history, fundflow_data,
                                                build_etf_payload(etf_data))
    macro_cards_html = build_macro_html(macro_data, rate_chain)

    macro_json_str = json.dumps(macro_data.get("charts", {}), ensure_ascii=False)

    html_doc = f'''<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Cache-Control" content="no-cache, no-store, must-revalidate">
<meta http-equiv="Pragma" content="no-cache">
<meta http-equiv="Expires" content="0">
<title>个人财经终端</title>
<meta property="og:title" content="个人财经终端">
<meta property="og:description" content="每日新闻、券商研报、市场情绪与宏观数据的聚合看板">
<meta property="og:type" content="website">
<link rel="icon" type="image/png" sizes="180x180" href="icon.png">
<link rel="shortcut icon" type="image/png" href="icon.png">
<link rel="apple-touch-icon" href="icon.png">
<meta property="og:image" content="icon.png">
<script src="https://cdn.jsdelivr.net/npm/chart.js"></script>
<style>
:root {{ color-scheme: light dark; }}
* {{ box-sizing: border-box; }}
body {{ margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, "PingFang SC", "Microsoft YaHei", sans-serif; background: #f5f5f7; color: #1d1d1f; }}
header {{ position: sticky; top: 0; backdrop-filter: blur(12px); background: rgba(245, 245, 247, .85); border-bottom: 1px solid rgba(0, 0, 0, .08); padding: 16px 16px 0; z-index: 100; }}
.header-top {{ margin-bottom: 12px; }}
h1 {{ font-size: 20px; margin: 0 0 4px; }}
.sub {{ font-size: 12px; color: #6e6e73; }}
.tabs {{ display: flex; gap: 20px; overflow-x: auto; }}
.tab-btn {{ background: none; border: none; padding: 10px 0; font-size: 16px; font-weight: bold; color: #6e6e73; cursor: pointer; border-bottom: 3px solid transparent; transition: all 0.2s; white-space: nowrap; }}
.tab-btn.active {{ color: #1d1d1f; border-bottom-color: #1d1d1f; }}
main {{ padding: 12px 12px 32px; max-width: 760px; margin: 0 auto; }}
.card {{ background: #fff; border-radius: 14px; padding: 14px 16px; margin-bottom: 12px; box-shadow: 0 1px 2px rgba(0, 0, 0, .04); }}
.meta {{ display: flex; flex-wrap: wrap; gap: 8px; align-items: center; font-size: 12px; color: #6e6e73; margin-bottom: 6px; }}
.tag {{ border-radius: 999px; padding: 2px 8px; font-weight: 500; }}
h2 {{ font-size: 16px; line-height: 1.45; margin: 0 0 6px; }}
h2 a {{ color: inherit; text-decoration: none; }}
h2 a:hover {{ text-decoration: underline; }}
.summary {{ font-size: 14px; line-height: 1.6; color: #3a3a3c; margin: 0; }}
.empty {{ background: #fff; border-radius: 14px; padding: 32px 20px; text-align: center; color: #6e6e73; font-size: 14px; }}

/* 新闻分类筛选栏 */
.filter-bar {{ display: flex; gap: 8px; overflow-x: auto; padding-bottom: 12px; margin-bottom: 4px; }}
.filter-btn {{ background: #fff; border: 1px solid #e5e7eb; padding: 6px 14px; border-radius: 20px; font-size: 13px; color: #3a3a3c; cursor: pointer; white-space: nowrap; transition: all 0.2s; }}
.filter-btn.active {{ background: #1d1d1f; color: #fff; border-color: #1d1d1f; }}

/* 搜索框样式 */
.search-container {{ margin-bottom: 16px; }}
.search-input {{ width: 100%; padding: 12px 16px; border-radius: 10px; border: 1px solid #e5e7eb; font-size: 14px; background: #fff; color: #1d1d1f; outline: none; transition: border-color 0.2s; }}
.search-input:focus {{ border-color: #3b82f6; }}

.sentiment-dashboard {{ background: transparent; }}
.sentiment-time {{ text-align: center; font-size: 12px; color: #98989d; margin-bottom: 20px; }}

.macro-wrapper {{ background: transparent; }}
.sub-tabs {{ display: flex; gap: 10px; overflow-x: auto; margin-bottom: 16px; padding-bottom: 4px; }}
.sub-tab-btn {{ background: rgba(0,0,0,0.05); border: none; padding: 8px 16px; border-radius: 20px; font-size: 13px; font-weight: 500; color: #3a3a3c; cursor: pointer; white-space: nowrap; }}
.sub-tab-btn.active {{ background: #1d1d1f; color: #fff; }}
.macro-card {{ background: #fff; border-radius: 14px; padding: 16px; box-shadow: 0 1px 2px rgba(0, 0, 0, .04); margin-bottom: 16px; }}
.macro-card h3 {{ font-size: 14px; margin: 0 0 16px 0; color: #3a3a3c; }}
.sfx-wrap {{ max-width: 100%; overflow-x: auto; -webkit-overflow-scrolling: touch; border: 1px solid #ececef; border-radius: 10px; }}
.sfx-wrap table {{ border-collapse: separate; border-spacing: 0; width: 100%; min-width: 680px; font-size: 12.5px; }}
.sfx-wrap thead th {{ vertical-align: bottom; line-height: 1.25; position: sticky; top: 0; background: #fafafa; color: #6e6e73; font-weight: 600; font-size: 11.5px; text-align: right; padding: 8px 9px; white-space: nowrap; border-bottom: 1px solid #e8e8ed; }}
.sfx-wrap thead th:first-child {{ text-align: left; left: 0; z-index: 3; }}
.sfx-wrap tbody td {{ padding: 7px 9px; text-align: right; font-variant-numeric: tabular-nums; border-bottom: 1px solid #f2f2f5; white-space: nowrap; }}
.sfx-wrap tbody td.m {{ text-align: left; font-weight: 500; position: sticky; left: 0; background: #fff; z-index: 1; }}
.sfx-wrap tbody tr:hover td {{ background: #fbfbfd; }}
.sfx-wrap tbody tr:hover td.m {{ background: #f6f9ff; }}
.sfx-wrap tr.latest td {{ background: #f4f8ff; }}
.sfx-wrap tr.latest td.m {{ background: #eaf2ff; }}
.sfx-wrap tfoot td {{ padding: 8px 9px; text-align: right; font-weight: 600; font-variant-numeric: tabular-nums; background: #fafafa; border-top: 1.5px solid #e0e0e6; white-space: nowrap; }}
.sfx-wrap tfoot td:first-child {{ text-align: left; position: sticky; left: 0; background: #fafafa; }}
.sfx-sub {{ font-size: 10px; font-weight: 500; color: #a1a1a6; }}
.sfx-neg {{ color: #e5484d; }}
.sfx-badge {{ display: inline-block; margin-left: 5px; padding: 0 4px; border-radius: 4px; background: #dbeafe; color: #1d4ed8; font-size: 10px; font-weight: 600; }}
.sfx-foot {{ font-size: 11px; color: #98989d; margin-top: 8px; line-height: 1.5; }}
#chart-modal-table .sfx-wrap {{ border: none; }}
.sfx-big table {{ min-width: 900px; font-size: 13px; }}
.sfx-dept table {{ min-width: 860px; }}
.sfx-dept thead th, .sfx-dept tbody td, .sfx-dept tfoot td {{ padding-left: 6px; padding-right: 6px; }}
.macro-card .sfx-wrap {{ max-height: 456px; overflow-y: auto; }}
.sfx-big tbody td {{ padding: 9px 12px; }}

/* 返回顶部悬浮按钮 */

@media (prefers-color-scheme: dark) {{
  body {{ background: #000; color: #f5f5f7; }}
  header {{ background: rgba(0, 0, 0, .8); border-bottom-color: rgba(255, 255, 255, .12); }}
  .sub, .meta {{ color: #98989d; }}
  .card, .empty, .macro-card, .search-input, .filter-btn {{ background: #1c1c1e; box-shadow: none; border-color: #3a3a3c; color: #f5f5f7; }}
  .summary {{ color: #d1d1d6; }}
  .macro-card h3 {{ color: #f5f5f7; }}
  .sfx-wrap {{ border-color: #3a3a3c; }}
  .sfx-wrap thead th {{ background: #2c2c2e; color: #98989d; border-bottom-color: #3a3a3c; }}
  .sfx-wrap thead th:first-child {{ background: #2c2c2e; }}
  .sfx-wrap tbody td {{ border-bottom-color: #2c2c2e; color: #f5f5f7; }}
  .sfx-wrap tbody td.m {{ background: #1c1c1e; }}
  .sfx-wrap tbody tr:hover td {{ background: #242426; }}
  .sfx-wrap tbody tr:hover td.m {{ background: #26262a; }}
  .sfx-wrap tr.latest td {{ background: #1f2a3a; }}
  .sfx-wrap tr.latest td.m {{ background: #223049; }}
  .sfx-wrap tfoot td {{ background: #2c2c2e; }}
  .sfx-wrap tfoot td:first-child {{ background: #2c2c2e; }}
  .tab-btn {{ color: #98989d; }}
  .tab-btn.active {{ color: #f5f5f7; border-bottom-color: #f5f5f7; }}
  .filter-btn.active {{ background: #f5f5f7; color: #000; border-color: #f5f5f7; }}
  .sub-tab-btn {{ background: rgba(255,255,255,0.1); color: #d1d1d6; }}
  .sub-tab-btn.active {{ background: #f5f5f7; color: #000; }}
  .meta span[style*="color: #1d1d1f;"] {{ color: #f5f5f7 !important; }}
  .sentiment-dashboard div[style*="background: #fff;"] {{ background: #1c1c1e !important; }}
  .sentiment-dashboard div[style*="border-left: 4px solid #1d1d1f;"] {{ border-left-color: #f5f5f7 !important; }}
  .sentiment-dashboard div[style*="color: #1d1d1f;"] {{ color: #f5f5f7 !important; }}
}}
/* 图表放大弹窗样式 */
.modal-overlay {{ position: fixed; inset: 0; background: rgba(0,0,0,0.45); z-index: 1000; display: none; opacity: 0; transition: opacity .25s; }}
.modal-overlay.show {{ display: block; opacity: 1; }}
.chart-modal-content {{ position: fixed; top: 8vh; left: 2vw; width: 96vw; height: 84vh; background: #fff; border-radius: 16px; z-index: 1001; display: none; flex-direction: column; box-shadow: 0 10px 30px rgba(0,0,0,0.2); transform: scale(0.95); opacity: 0; transition: all 0.3s; }}
.chart-modal-content.show {{ display: flex; transform: scale(1); opacity: 1; }}
.chart-modal-content.table-mode {{ height: auto; max-height: 84vh; }}
.chart-modal-content.table-mode .chart-modal-body {{ flex: none; }}
.chart-modal-content.table-mode .chart-modal-scroll {{ flex: none; }}
.chart-modal-content.table-mode .chart-modal-inner {{ height: auto; }}
.chart-modal-content.table-mode #chart-modal-table {{ max-height: calc(84vh - 116px); overflow: auto; }}
.modal-header {{ display: flex; align-items: center; gap: 8px; padding: 12px 14px 4px; }}
.modal-header h2 {{ margin: 0; font-size: 15px; font-weight: 600; color: #1d1d1f; flex: 1; min-width: 0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
.modal-header button {{ flex: 0 0 auto; border: none; background: #f2f2f7; color: #6e6e73; width: 32px; height: 32px; border-radius: 50%; font-size: 15px; line-height: 32px; text-align: center; cursor: pointer; padding: 0; }}
.modal-header button:active {{ background: #e5e5ea; }}
.chart-modal-hint {{ font-size: 11px; color: #98989d; text-align: center; padding: 0 12px 4px; }}
.chart-modal-body {{ padding: 0 8px 8px; flex: 1; position: relative; min-height: 0; display: flex; flex-direction: column; }}
.chart-modal-scroll {{ flex: 1; min-height: 0; overflow-x: auto; overflow-y: hidden; -webkit-overflow-scrolling: touch; overscroll-behavior-x: contain; cursor: grab; }}
.chart-modal-scroll::-webkit-scrollbar {{ height: 4px; }}
.chart-modal-scroll::-webkit-scrollbar-thumb {{ background: rgba(0,0,0,0.18); border-radius: 2px; }}
.chart-modal-inner {{ position: relative; height: 100%; width: 100%; }}
/* 全屏（安卓/桌面）与 iPhone 伪全屏 */
.chart-modal-content:fullscreen, .chart-modal-content:-webkit-full-screen, .chart-modal-content.pseudo-fs {{ top: 0; left: 0; width: 100%; height: 100%; border-radius: 0; box-shadow: none; transform: none; }}
.chart-modal-content:fullscreen .chart-modal-hint, .chart-modal-content:-webkit-full-screen .chart-modal-hint, .chart-modal-content.pseudo-fs .chart-modal-hint {{ display: none; }}
@media (prefers-color-scheme: dark) {{ .chart-modal-content {{ background: #1c1c1e; }} .modal-header h2 {{ color: #f5f5f7; }} .modal-header button {{ background: #2c2c2e; color: #98989d; }} .modal-overlay {{ background: rgba(0,0,0,0.7); }} }}

/* ==== UI 轻量优化 ==== */
.summary {{ display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden; }}
.summary.clamp2 {{ -webkit-line-clamp: 2; }}
.summary {{ font-size: 15px; line-height: 1.72; }}
.summary.expanded {{ -webkit-line-clamp: unset; overflow: visible; }}
.more-btn {{ background: none; border: none; padding: 4px 0 0; font-size: 13px; color: #0071e3; cursor: pointer; }}
.rating-badge {{ margin-left: auto; font-size: 12px; font-weight: 600; padding: 2px 10px; border-radius: 999px; white-space: nowrap; }}
.report-card .summary {{ font-size: 13.5px; color: #6e6e73; margin-top: 8px; }}

.date-group {{ display: flex; align-items: center; gap: 10px; margin: 14px 2px 10px; font-size: 12px; font-weight: 600; color: #6e6e73; }}
.date-group::after {{ content: ""; flex: 1; height: 1px; background: rgba(0,0,0,.08); }}
#to-top {{ position: fixed; right: 16px; bottom: 28px; width: 42px; height: 42px; border-radius: 50%; border: none; background: rgba(29,29,31,.82); color: #fff; font-size: 18px; line-height: 42px; text-align: center; cursor: pointer; display: none; z-index: 200; box-shadow: 0 2px 8px rgba(0,0,0,.12); }}
.search-wrap {{ position: relative; }}
.search-clear {{ position: absolute; right: 10px; top: 50%; transform: translateY(-50%); width: 22px; height: 22px; border: none; border-radius: 50%; background: #e5e7eb; color: #6e6e73; font-size: 13px; line-height: 22px; cursor: pointer; padding: 0; }}
.search-count {{ font-size: 12px; color: #6e6e73; margin-top: 8px; min-height: 16px; }}
</style>
</head>
<body>
<header>
  <div class="header-top">
    <h1>个人财经终端</h1>
    <div class="sub">更新：{news_updated or "暂无"} · 共 {news_count} 条新闻</div>
  </div>
  <div class="tabs">
    <button class="tab-btn active" onclick="switchTab('news')" id="btn-news">每日新闻</button>
    <button class="tab-btn" onclick="switchTab('reports')" id="btn-reports">券商研报</button>
    <button class="tab-btn" onclick="switchTab('sentiment')" id="btn-sentiment">市场情绪</button>
    <button class="tab-btn" onclick="switchTab('macro')" id="btn-macro">宏观数据</button>
  </div>
</header>
<button id="to-top" title="回到顶部">↑</button>
<main>
  <div id="tab-news">{news_cards_html}</div>
  
  <div id="tab-reports" style="display: none;">
    <div class="search-container">
      <div class="search-wrap">
        <input type="text" id="report-search" class="search-input" placeholder="🔍 输入股票/行业/标题关键词搜索研报..." oninput="filterReports()">
        <button class="search-clear" id="search-clear" onclick="clearSearch()" style="display:none;">×</button>
      </div>
      <div class="search-count" id="search-count"></div>
    </div>
    {report_filter_html}
    <div id="report-list">
      {reports_cards_html}
    </div>
    <div id="report-empty" class="empty" style="display: none;">未找到相关研报</div>
  </div>

  <div id="tab-sentiment" style="display: none;">{sentiment_cards_html}</div>
  <div id="tab-macro" style="display: none;">{macro_cards_html}</div>
</main>

<!-- 图表放大弹窗 -->
<div class="modal-overlay" id="chart-modal-overlay" onclick="closeChartModal()"></div>
<div class="chart-modal-content" id="chart-modal-content">
  <div class="modal-header">
    <h2 id="chart-modal-title">图表放大</h2>
    <button id="chart-fs-btn" onclick="toggleChartFullscreen()" title="全屏 / 横屏">⛶</button>
    <button onclick="closeChartModal()">✕</button>
  </div>
  <div class="chart-modal-hint" id="chart-modal-hint">🔄 点 ⛶ 全屏横屏看；也可左右拖动平移</div>
  <div class="chart-modal-body">
    <div class="chart-modal-scroll" id="chart-modal-scroll">
      <div class="chart-modal-inner" id="chart-modal-inner">
        <canvas id="chart-modal-canvas"></canvas>
        <div id="chart-modal-table" style="display:none; height:100%; overflow:auto;"></div>
      </div>
    </div>
  </div>
</div>


<script>
const macroData = {macro_json_str};
const sentHistory = __SENT_HISTORY__;
const fundFlow = __FUNDFLOW__;
const etfData = __ETF__;
const chartInstances = {{}};

function switchTab(tab) {{
  ['news','reports','sentiment','macro'].forEach(t => {{
    document.getElementById('tab-' + t).style.display = 'none';
    document.getElementById('btn-' + t).classList.remove('active');
  }});
  document.getElementById('tab-' + tab).style.display = 'block';
  document.getElementById('btn-' + tab).classList.add('active');
  window.scrollTo(0, 0);
  if(tab === 'macro') lazyRenderCharts();
  if(tab === 'sentiment' && typeof renderSentimentCharts === 'function') renderSentimentCharts();
}}

function initBackToTop() {{
  var btn = document.getElementById('to-top');
  if (!btn) return;
  btn.onclick = function () {{ window.scrollTo({{ top: 0, behavior: 'smooth' }}); }};
  window.addEventListener('scroll', function () {{
    btn.style.display = window.scrollY > 400 ? 'block' : 'none';
  }}, {{ passive: true }});
}}


// 打开页面时恢复标签：支持 index.html?tab=reports 或 #reports
(function(){{
  var t = '';
  try {{ t = new URLSearchParams(location.search).get('tab') || ''; }} catch(e) {{ t = ''; }}
  if (!t && location.hash) {{ t = location.hash.replace(/^#/, ''); }}
  if (['news','reports','sentiment','macro'].indexOf(t) >= 0) {{ switchTab(t); }}
  initBackToTop();
}})();

function toggleSummary(btn) {{
  var p = btn.previousElementSibling;
  if (!p) return;
  var on = p.classList.toggle('expanded');
  btn.textContent = on ? '收起' : '展开全文';
}}

// 新闻分类筛选
function filterNews(category, btn) {{
  // 更新按钮状态（限定在新闻胶囊条内，避免影响研报胶囊）
  const buttons = document.querySelectorAll('#filter-bar .filter-btn');
  buttons.forEach(b => b.classList.remove('active'));
  btn.classList.add('active');

  // 过滤卡片
  document.querySelectorAll('.date-group').forEach(g => {{
    g.style.display = category === 'all' ? 'flex' : 'none';
  }});

  const cards = document.querySelectorAll('.news-card');
  cards.forEach(card => {{
    if (category === 'all' || card.getAttribute('data-category') === category) {{
      card.style.display = 'block';
    }} else {{
      card.style.display = 'none';
    }}
  }});
}}

// 研报搜索 + 类型筛选
var activeReportType = 'all';

function filterReports() {{
  const query = document.getElementById('report-search').value.toLowerCase().trim();
  const cards = document.querySelectorAll('.report-card');
  let visibleCount = 0;

  cards.forEach(card => {{
    const searchData = card.getAttribute('data-search') || '';
    const typeData = card.getAttribute('data-type') || '';
    const matchQuery = searchData.includes(query);
    const matchType = (activeReportType === 'all') || (typeData === activeReportType);
    if (matchQuery && matchType) {{
      card.style.display = 'block';
      visibleCount++;
    }} else {{
      card.style.display = 'none';
    }}
  }});

  const emptyMsg = document.getElementById('report-empty');
  emptyMsg.style.display = visibleCount === 0 ? 'block' : 'none';

  const filtering = !!query || activeReportType !== 'all';
  const clearBtn = document.getElementById('search-clear');
  if (clearBtn) clearBtn.style.display = query ? 'block' : 'none';
  const countEl = document.getElementById('search-count');
  if (countEl) countEl.textContent = filtering ? ('匹配到 ' + visibleCount + ' 条研报') : '';

  // 分组标签在筛选时隐藏
  document.querySelectorAll('.date-group').forEach(function (g) {{
    g.style.display = filtering ? 'none' : 'flex';
  }});
}}

// 研报分类胶囊（个股研报 / 行业研报 / 产业分析）
function filterReportType(type, btn) {{
  activeReportType = type;
  document.querySelectorAll('#report-type-bar .filter-btn').forEach(b => b.classList.remove('active'));
  if (btn) btn.classList.add('active');
  filterReports();
}}

function clearSearch() {{
  const input = document.getElementById('report-search');
  input.value = '';
  filterReports();
}}

function switchSubTab(catId) {{
  document.querySelectorAll('.sub-tab-content').forEach(el => el.style.display = 'none');
  document.querySelectorAll('.sub-tab-btn').forEach(el => el.classList.remove('active'));
  document.getElementById('subtab-' + catId).style.display = 'block';
  document.getElementById('subbtn-' + catId).classList.add('active');
  lazyRenderCharts();
}}

function lazyRenderCharts() {{
  const isDark = window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches;
  const textColor = isDark ? '#98989d' : '#6e6e73';
  const gridColor = isDark ? '#3a3a3c' : '#e5e7eb';

  const activeContent = document.querySelector('.sub-tab-content[style*="display: block"]');
  if (!activeContent) return;

  activeContent.querySelectorAll('canvas').forEach(canvas => {{
    const chartId = canvas.id.replace('chart-', '');
    if (chartInstances[chartId]) return;

    const cfg = macroData[chartId];
    if (!cfg) return;

    let datasets = [];
    let chartType = (cfg.type === 'multi_line' || cfg.type === 'dual_axis') ? 'line' : cfg.type;
    if (cfg.type === 'dual_axis' && cfg.series.some(s => s.type === 'bar')) chartType = 'bar';

    if (cfg.type === 'mixed') {{
      chartType = 'bar';
      datasets.push({{ type: 'bar', label: '两融余额', data: cfg.bar_data, backgroundColor: cfg.bar_color + '80', borderRadius: 4, yAxisID: 'y' }});
      datasets.push({{ type: 'line', label: '融资余额', data: cfg.line_data, borderColor: cfg.line_color, borderWidth: 2, tension: 0.3, pointRadius: 2, fill: false, yAxisID: 'y1' }});
    }} else if (cfg.type === 'bar_lines') {{
      chartType = 'bar';
      datasets = [{{ type: 'bar', label: cfg.bar_name || '总量', data: cfg.bar_data, backgroundColor: (cfg.bar_color || '#94a3b8') + '99', borderRadius: 4 }}];
      (cfg.lines || []).forEach(l => datasets.push({{ type: 'line', label: l.name, data: l.data, borderColor: l.color, backgroundColor: l.color + '20', borderWidth: 2, tension: 0.3, pointRadius: 2, fill: false, spanGaps: true }}));
    }} else if (cfg.type === 'multi_line') {{
      datasets = cfg.series.map(s => ({{ label: s.name, data: s.data, borderColor: s.color, backgroundColor: s.color + '20', borderWidth: 2, tension: 0.3, pointRadius: 2, fill: false }}));
    }} else if (cfg.type === 'dual_axis') {{
      datasets = cfg.series.map(s => (s.type === 'bar'
        ? {{ type: 'bar', label: s.name, data: s.data, backgroundColor: s.color + '80', borderRadius: 4, yAxisID: s.axis === 'right' ? 'y1' : 'y' }}
        : {{ type: 'line', label: s.name, data: s.data, borderColor: s.color, backgroundColor: s.color + '20', borderWidth: 2, tension: 0.3, pointRadius: 2, fill: false, spanGaps: true, yAxisID: s.axis === 'right' ? 'y1' : 'y' }}));
    }} else if (cfg.type === 'bar') {{
      const bgColors = cfg.data.map(v => v >= 0 ? cfg.color : '#10b981');
      datasets = [{{ data: cfg.data, backgroundColor: bgColors, borderRadius: 4 }}];
    }} else {{
      datasets = [{{ data: cfg.data, borderColor: cfg.color, backgroundColor: cfg.color + '20', borderWidth: 2, tension: 0.3, pointRadius: 3, fill: true }}];
    }}

    const config = {{
      type: chartType,
      data: {{ labels: cfg.labels, datasets: datasets }},
      options: {{
        responsive: true, maintainAspectRatio: false,
        plugins: {{ 
          legend: {{ display: cfg.type === 'multi_line' || cfg.type === 'mixed' || cfg.type === 'dual_axis' || cfg.type === 'bar_lines', position: 'top', labels: {{ boxWidth: 12, font: {{ size: 10 }} }} }},
          tooltip: {{ mode: 'index', intersect: false }}
        }},
        scales: {{
          x: {{ 
            grid: {{ display: false }}, 
            ticks: {{ 
              color: textColor, 
              maxRotation: 60, 
              minRotation: 45, 
              font: {{ size: 10 }},
              autoSkip: true,
              maxTicksLimit: 12,
              callback: function(value) {{
                const str = this.getLabelForValue(value);
                // 匹配 2021年11月、2021-11、202111 等格式
                const match = str.match(/(\d{4})\D*(\d{1,2})/);
                if (match) {{
                  const year = match[1].slice(2); // 取后两位年
                  const month = match[2].padStart(2, '0'); // 补齐两位月
                  return year + '-' + month;
                }}
                return str;
              }}
            }} 
          }},
          y: {{ grid: {{ color: gridColor, drawBorder: false }}, ticks: {{ color: textColor, font: {{ size: 10 }} }}, title: {{ display: !!cfg.left_title, text: cfg.left_title || '', color: textColor, font: {{ size: 10 }} }} }},
          y1: cfg.type === 'dual_axis'
            ? {{ position: 'right', display: true, grid: {{ display: false }}, ticks: {{ color: textColor, font: {{ size: 10 }} }}, title: {{ display: !!cfg.right_title, text: cfg.right_title || '', color: textColor, font: {{ size: 10 }} }} }}
            : {{ display: false, grid: {{ display: false }} }}
        }}
      }}
    }};

    if (cfg.baseline) {{
      config.options.plugins.annotation = {{
        annotations: {{ line1: {{ type: 'line', yMin: cfg.baseline, yMax: cfg.baseline, borderColor: '#ef4444', borderWidth: 1, borderDash: [5, 5], label: {{ display: true, content: cfg.baseline_label || '枯荣线', position: 'end' }} }} }}
      }};
    }}

    chartInstances[chartId] = new Chart(canvas.getContext('2d'), config);
  }});
}}

document.addEventListener('DOMContentLoaded', () => {{
  setTimeout(lazyRenderCharts, 500);
}});
let modalChartInstance = null;
let modalCfgRef = null;
let modalFullscreen = false;
let modalResizeTimer = null;

function canElementFullscreen(el) {{
  return !!(el.requestFullscreen || el.webkitRequestFullscreen);
}}

function isSmallScreen() {{
  return window.innerWidth < 820;
}}

// 按「数据点数量 × 每点最小宽度」决定画布宽度，超出可视宽度就横向滚动
function applyModalLayout() {{
  const cfg = modalCfgRef;
  const scroll = document.getElementById('chart-modal-scroll');
  const inner = document.getElementById('chart-modal-inner');
  if (!cfg || !scroll || !inner) return;
  const avail = scroll.clientWidth || (window.innerWidth - 24);
  const n = (cfg.labels || []).length || 12;
  const per = isSmallScreen() ? 22 : 13;
  inner.style.width = Math.max(avail, n * per) + 'px';
  if (modalChartInstance) modalChartInstance.resize();
}}

async function enterChartFullscreen() {{
  const el = document.getElementById('chart-modal-content');
  if (canElementFullscreen(el)) {{
    try {{ el.requestFullscreen ? await el.requestFullscreen() : el.webkitRequestFullscreen(); }} catch (e) {{}}
  }} else {{
    // iPhone Safari / 微信：不支持元素全屏，退化为铺满视口
    el.classList.add('pseudo-fs');
  }}
  modalFullscreen = true;
  try {{ if (screen.orientation && screen.orientation.lock) await screen.orientation.lock('landscape'); }} catch (e) {{}}
  clearTimeout(modalResizeTimer);
  modalResizeTimer = setTimeout(applyModalLayout, 350);
}}

async function exitChartFullscreen() {{
  try {{ if (screen.orientation && screen.orientation.unlock) screen.orientation.unlock(); }} catch (e) {{}}
  try {{
    if (document.fullscreenElement && document.exitFullscreen) await document.exitFullscreen();
    else if (document.webkitFullscreenElement && document.webkitExitFullscreen) document.webkitExitFullscreen();
  }} catch (e) {{}}
  document.getElementById('chart-modal-content').classList.remove('pseudo-fs');
  modalFullscreen = false;
  clearTimeout(modalResizeTimer);
  modalResizeTimer = setTimeout(applyModalLayout, 250);
}}

function toggleChartFullscreen() {{
  if (modalFullscreen) exitChartFullscreen();
  else enterChartFullscreen();
}}

document.addEventListener('fullscreenchange', () => {{
  if (!(document.fullscreenElement || document.webkitFullscreenElement) && modalChartInstance) {{
    modalFullscreen = false;
    clearTimeout(modalResizeTimer);
    modalResizeTimer = setTimeout(applyModalLayout, 250);
  }}
}});

window.addEventListener('resize', () => {{
  if (!modalChartInstance) return;
  clearTimeout(modalResizeTimer);
  modalResizeTimer = setTimeout(applyModalLayout, 150);
}});

// 桌面端：按住拖动平移
(function () {{
  const scroll = document.getElementById('chart-modal-scroll');
  if (!scroll) return;
  let down = false, startX = 0, startLeft = 0;
  scroll.addEventListener('mousedown', e => {{
    if (scroll.scrollWidth <= scroll.clientWidth) return;
    down = true; startX = e.pageX; startLeft = scroll.scrollLeft; scroll.style.cursor = 'grabbing';
  }});
  scroll.addEventListener('mousemove', e => {{
    if (down) scroll.scrollLeft = startLeft - (e.pageX - startX);
  }});
  ['mouseup', 'mouseleave'].forEach(ev => scroll.addEventListener(ev, () => {{
    down = false; scroll.style.cursor = 'grab';
  }}));
}})();

function openTableModal(cardEl) {{
  const overlay = document.getElementById('chart-modal-overlay');
  const content = document.getElementById('chart-modal-content');
  const canvas = document.getElementById('chart-modal-canvas');
  const holder = document.getElementById('chart-modal-table');
  const src = cardEl.querySelector('.sfx-wrap');
  if (!src || !holder) return;
  if (modalChartInstance) {{ modalChartInstance.destroy(); modalChartInstance = null; }}
  document.getElementById('chart-modal-title').innerText = cardEl.getAttribute('data-title') || '数据表';
  if (canvas) canvas.style.display = 'none';
  holder.style.display = 'block';
  holder.innerHTML = '<div class="sfx-wrap sfx-big">' + src.innerHTML + '</div>';
  document.getElementById('chart-modal-hint').innerText = '👈 左右拖动看完整列；点 ⛶ 可全屏';
  overlay.classList.add('show');
  content.classList.add('show');
  content.classList.add('table-mode');
  document.body.style.overflow = 'hidden';
}}

function openChartModal(chartId, title) {{
  document.getElementById('chart-modal-overlay').classList.add('show');
  document.getElementById('chart-modal-content').classList.add('show');
  document.getElementById('chart-modal-title').innerText = title;
  document.body.style.overflow = 'hidden';

  const originalCfg = macroData[chartId.replace('chart-', '')];
  if (!originalCfg) return;
  modalCfgRef = originalCfg;

  if (modalChartInstance) {{
    modalChartInstance.destroy();
  }}

  const canvas = document.getElementById('chart-modal-canvas');
  const tblHolder = document.getElementById('chart-modal-table');
  if (tblHolder) {{ tblHolder.style.display = 'none'; tblHolder.innerHTML = ''; }}
  document.getElementById('chart-modal-content').classList.remove('table-mode');
  if (canvas) canvas.style.display = '';
  const isDark = window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches;
  const textColor = isDark ? '#98989d' : '#6e6e73';
  const gridColor = isDark ? '#3a3a3c' : '#e5e7eb';

  let datasets = [];
  let chartType = (originalCfg.type === 'multi_line' || originalCfg.type === 'dual_axis') ? 'line' : originalCfg.type;
  if (originalCfg.type === 'dual_axis' && originalCfg.series.some(s => s.type === 'bar')) chartType = 'bar';

  if (originalCfg.type === 'mixed') {{
    chartType = 'bar';
    datasets.push({{ type: 'bar', label: '两融余额', data: originalCfg.bar_data, backgroundColor: originalCfg.bar_color + '80', borderRadius: 4, yAxisID: 'y' }});
    datasets.push({{ type: 'line', label: '融资余额', data: originalCfg.line_data, borderColor: originalCfg.line_color, borderWidth: 2, tension: 0.3, pointRadius: 2, fill: false, yAxisID: 'y1' }});
  }} else if (originalCfg.type === 'bar_lines') {{
    chartType = 'bar';
    datasets = [{{ type: 'bar', label: originalCfg.bar_name || '总量', data: originalCfg.bar_data, backgroundColor: (originalCfg.bar_color || '#94a3b8') + '99', borderRadius: 4 }}];
    (originalCfg.lines || []).forEach(l => datasets.push({{ type: 'line', label: l.name, data: l.data, borderColor: l.color, backgroundColor: l.color + '20', borderWidth: 2, tension: 0.3, pointRadius: 3, pointHoverRadius: 5, fill: false, spanGaps: true }}));
  }} else if (originalCfg.type === 'multi_line') {{
    datasets = originalCfg.series.map(s => ({{ label: s.name, data: s.data, borderColor: s.color, backgroundColor: s.color + '20', borderWidth: 2, tension: 0.3, pointRadius: 2, fill: false }}));
  }} else if (originalCfg.type === 'dual_axis') {{
    datasets = originalCfg.series.map(s => (s.type === 'bar'
      ? {{ type: 'bar', label: s.name, data: s.data, backgroundColor: s.color + '80', borderRadius: 4, yAxisID: s.axis === 'right' ? 'y1' : 'y' }}
      : {{ type: 'line', label: s.name, data: s.data, borderColor: s.color, backgroundColor: s.color + '20', borderWidth: 2, tension: 0.3, pointRadius: 3, pointHoverRadius: 5, fill: false, spanGaps: true, yAxisID: s.axis === 'right' ? 'y1' : 'y' }}));
  }} else if (originalCfg.type === 'bar') {{
    const bgColors = originalCfg.data.map(v => v >= 0 ? originalCfg.color : '#10b981');
    datasets = [{{ data: originalCfg.data, backgroundColor: bgColors, borderRadius: 4 }}];
  }} else {{
    datasets = [{{ data: originalCfg.data, borderColor: originalCfg.color, backgroundColor: originalCfg.color + '20', borderWidth: 2, tension: 0.3, pointRadius: 3, fill: true }}];
  }}

  const config = {{
    type: chartType,
    data: {{ labels: originalCfg.labels, datasets: datasets }},
    options: {{
      responsive: true, maintainAspectRatio: false,
      plugins: {{ 
        legend: {{ display: originalCfg.type === 'multi_line' || originalCfg.type === 'mixed' || originalCfg.type === 'dual_axis' || originalCfg.type === 'bar_lines', position: 'top', labels: {{ boxWidth: 12, font: {{ size: 12 }} }} }},
        tooltip: {{ mode: 'index', intersect: false }}
      }},
      scales: {{
        x: {{ 
          grid: {{ display: false }}, 
          ticks: {{ 
            color: textColor, 
            maxRotation: 90, 
            minRotation: 45, 
            font: {{ size: 11 }}, 
            autoSkip: true, 
            maxTicksLimit: 24,
            callback: function(value) {{
              const str = this.getLabelForValue(value);
              const match = str.match(/(\d{4})\D*(\d{1,2})/);
              if (match) {{
                const year = match[1].slice(2);
                const month = match[2].padStart(2, '0');
                return year + '-' + month;
              }}
              return str;
            }}
          }} 
        }},
        y: {{ grid: {{ color: gridColor, drawBorder: false }}, ticks: {{ color: textColor, font: {{ size: 11 }} }}, title: {{ display: !!originalCfg.left_title, text: originalCfg.left_title || '', color: textColor, font: {{ size: 11 }} }} }},
        y1: originalCfg.type === 'dual_axis'
          ? {{ position: 'right', display: true, grid: {{ display: false }}, ticks: {{ color: textColor, font: {{ size: 11 }} }}, title: {{ display: !!originalCfg.right_title, text: originalCfg.right_title || '', color: textColor, font: {{ size: 11 }} }} }}
          : {{ display: false, grid: {{ display: false }} }}
      }}
    }}
  }};

  if (originalCfg.baseline) {{
    config.options.plugins.annotation = {{
      annotations: {{
        line1: {{ type: 'line', yMin: originalCfg.baseline, yMax: originalCfg.baseline, borderColor: '#ef4444', borderWidth: 1, borderDash: [5, 5], label: {{ display: true, content: originalCfg.baseline_label || '枯荣线', position: 'end' }} }}
      }}
    }};
  }}

  modalChartInstance = new Chart(canvas.getContext('2d'), config);

  const hint = document.getElementById('chart-modal-hint');
  if (hint) {{
    hint.innerText = canElementFullscreen(document.getElementById('chart-modal-content'))
      ? '🔄 点 ⛶ 全屏横屏看；也可左右拖动平移'
      : '🔄 全屏后请手动把手机横过来；可左右拖动平移';
  }}

  // 手机上点开即自动全屏并尝试锁横屏（iPhone 走伪全屏，靠手动旋转）
  if (isSmallScreen()) enterChartFullscreen();
  else applyModalLayout();
}}

function closeChartModal() {{
  if (modalFullscreen) exitChartFullscreen();
  document.getElementById('chart-modal-overlay').classList.remove('show');
  document.getElementById('chart-modal-content').classList.remove('show');
  document.getElementById('chart-modal-content').classList.remove('table-mode');
  document.body.style.overflow = '';
  if (modalChartInstance) {{
    modalChartInstance.destroy();
    modalChartInstance = null;
  }}
  modalCfgRef = null;
}}
</script>
</body>
</html>'''

    os.makedirs(os.path.dirname(OUTPUT_FILE), exist_ok=True)

    # 情绪趋势 / 资金面的数据注入前端
    sent_hist_json = json.dumps({
        "days": sentiment_history.get("days", []),
        "hot_days": sentiment_history.get("hot_days", []),
    }, ensure_ascii=False).replace("</", "<\\/")
    fund_json = json.dumps(fundflow_data or {}, ensure_ascii=False).replace("</", "<\\/")
    etf_json = json.dumps(build_etf_payload(etf_data), ensure_ascii=False).replace("</", "<\\/")
    html_doc = (html_doc
                .replace("</style>", SENT_CSS + "\n</style>")
                .replace("</body>", SENT_JS + "\n</body>")
                .replace("__SENT_HISTORY__", sent_hist_json)
                .replace("__ETF__", etf_json)
                .replace("__FUNDFLOW__", fund_json))

    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        f.write(html_doc)

    icon_path = os.path.join(os.path.dirname(OUTPUT_FILE), "icon.png")
    with open(icon_path, "wb") as f:
        f.write(base64.b64decode(ICON_PNG_B64))

    report_path = os.path.join(os.path.dirname(OUTPUT_FILE), "report.html")
    with open(report_path, "w", encoding="utf-8") as f:
        f.write(build_report_page(reports_data))

    static_dir = "static"
    if os.path.isdir(static_dir):
        for root, _dirs, files in os.walk(static_dir):
            rel = os.path.relpath(root, static_dir)
            target = os.path.dirname(OUTPUT_FILE) if rel == "." else os.path.join(os.path.dirname(OUTPUT_FILE), rel)
            os.makedirs(target, exist_ok=True)
            for fn in files:
                shutil.copy2(os.path.join(root, fn), os.path.join(target, fn))
        print(f"已同步 {static_dir}/ 到 dist/。")

    print(f"已生成 {OUTPUT_FILE}，前端交互已全面优化。")
    print(f"已生成 {report_path}，共 {len(reports_data)} 篇研报详情。")
    print(f"已生成 {icon_path}。")


if __name__ == "__main__":
    main()
