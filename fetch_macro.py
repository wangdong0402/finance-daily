import akshare as ak
import io
import json
import os
import pandas as pd
import re
import time
import html
from datetime import datetime, timezone, timedelta
import requests

# 美元指数 DXY：FRED（美联储圣路易斯分行）六个汇率，按 ICE 官方权重公式合成，无需 API key
FRED_FX6_URL = ("https://fred.stlouisfed.org/graph/fredgraph.csv"
                "?id=DEXUSEU,DEXJPUS,DEXUSUK,DEXCAUS,DEXSDUS,DEXSZUS")

# 常量配置
MACRO_CONFIGS = [
    # 💵 货币与信用
    {"id": "rmb_loan", "name": "新增人民币贷款 (亿元)", "category": "货币", "api": "macro_china_rmb_loan_ths", "x_col": "月份", "y_col": "总额", "type": "bar", "color": "#8b5cf6"},
    # 社融数据已单独处理，此处移除
    {"id": "lpr", "name": "贷款市场报价利率 LPR (%)", "category": "货币", "api": "interest_rate_lpr_em", "x_col": "日期", "y_col": "LPR1Y", "type": "line", "color": "#f59e0b"},
    # 📈 物价与通胀
    {"id": "cpi", "name": "居民消费价格指数 (CPI) - 同比 (%)", "category": "物价", "api": "macro_china_cpi", "x_col": "月份", "y_col": "全国-同比增长", "type": "line", "color": "#ef4444"},
    {"id": "ppi", "name": "工业生产者出厂价格 (PPI) - 同比 (%)", "category": "物价", "api": "macro_china_ppi", "x_col": "月份", "y_col": "当月同比增长", "type": "line", "color": "#10b981"},
    {"id": "qyspjg", "name": "企业商品价格指数 - 同比 (%)", "category": "物价", "api": "macro_china_cgpi", "x_col": "月份", "y_col": "同比增长", "type": "line", "color": "#ec4899"},
    # 🏭 工业与景气
    {"id": "gyzjz", "name": "工业增加值 - 同比 (%)", "category": "工业", "api": "macro_china_industrial_value_added", "x_col": "月份", "y_col": "同比增长", "type": "bar", "color": "#14b8a6"},
    # 🏗️ 投资与外贸
    {"id": "gdzctz", "name": "固定资产投资 - 同比 (%)", "category": "外贸", "api": "macro_china_fixed_asset_investment", "x_col": "月份", "y_col": "同比增长", "type": "line", "color": "#6366f1"},
]

def fetch_social_financing_from_ak(months=60):
    """
    AKShare新版接口 macro_china_social_financing
    返回符合原有格式的 DataFrame：包含 '月份' 和 '社会融资规模增量' 两列。
    """
    try:
        df = ak.macro_china_social_financing()
        keep = ["月份", "社会融资规模增量"]
        if "其中-人民币贷款" in df.columns:
            keep.append("其中-人民币贷款")
        df = df[keep].copy()
        df["社会融资规模增量"] = pd.to_numeric(df["社会融资规模增量"], errors="coerce")
        df = df.dropna()
        df = df.sort_values("月份", ascending=False).reset_index(drop=True).head(months)
        print(f"[成功] AKShare 社融，共 {len(df)} 条，最新：{df.iloc[0]['月份']}")
        return df
    except Exception as e:
        print(f"[AK社融失败] {e}")
        return None

def clean_text(value, max_len=500):
    if not value:
        return ""
    if isinstance(value, list):
        value = "，".join([str(v).strip() for v in value if v])
    text = str(value).strip().replace("\n", " ").replace("\r", " ")
    if len(text) > max_len:
        return text[:max_len] + "..."
    return text

def extract_series(df, x_col_fuzzy, y_col_fuzzy, target_len=60):
    try:
        col_x = [c for c in df.columns if x_col_fuzzy in c][0]
        col_y = [c for c in df.columns if y_col_fuzzy in c][0]
        df = df[[col_x, col_y]].copy()
        df.columns = ['date', 'value']
        df['value'] = pd.to_numeric(df['value'], errors='coerce')
        df = df.dropna()
        def parse_date_to_sortable(d):
            match = re.search(r'(\d{4})\D*(\d{1,2})', str(d))
            if match:
                return f"{match.group(1)}-{int(match.group(2)):02d}"
            return str(d)
        df['sort_date'] = df['date'].apply(parse_date_to_sortable)
        df = df.sort_values(by='sort_date').reset_index(drop=True).tail(target_len)
        return {"labels": [str(x)[:10] for x in df['date']], "data": [round(float(v), 2) for v in df['value']]}
    except Exception as e:
        print(f"    [警告] 数据解析失败: {e}")
        return None

def resample_monthly(df, date_col, value_cols, target_len=60):
    try:
        df = df.copy()
        df['dt'] = pd.to_datetime(df[date_col], errors='coerce')
        df = df.dropna(subset=['dt'])
        for col in value_cols:
            df[col] = pd.to_numeric(df[col], errors='coerce')
        df = df.set_index('dt').sort_index()
        monthly = df[value_cols].resample('ME').last().dropna(how='all').tail(target_len)
        if monthly.empty:
            return None, []
        labels = [d.strftime('%Y-%m') for d in monthly.index]
        return monthly, labels
    except Exception as e:
        print(f"  [重采样报错] {e}")
        return None, []

def _cn_period_to_ym(value):
    """把「2026年10月份」「2026年第1-3季度」这类中文期间统一成 YYYY-MM 标签。"""
    try:
        text = str(value)
        m = re.match(r'^\s*(\d{4})(\d{2})\s*$', text)
        if m and 1 <= int(m.group(2)) <= 12:
            return f"{m.group(1)}-{m.group(2)}"
        m = re.match(r'^\s*(\d{4})[-/\.](\d{1,2})', text)
        if m:
            return f"{m.group(1)}-{int(m.group(2)):02d}"
        year = re.search(r'(\d{4})', text)
        if not year:
            return None
        y = year.group(1)
        q = re.search(r'第\s*(\d)\s*(?:-\s*(\d))?\s*季度', text)
        if q:
            end_q = int(q.group(2) or q.group(1))
            return f"{y}-{min(end_q * 3, 12):02d}"
        m = re.search(r'(\d{1,2})\s*月', text)
        if m:
            return f"{y}-{int(m.group(1)):02d}"
        return None
    except Exception:
        return None


def monthly_by_ym(df, date_col, value_col, target_len=60):
    """按 YYYY-MM 归并成月度序列，返回 (labels, values)。"""
    work = df.copy()
    work['_ym'] = work[date_col].map(_cn_period_to_ym)
    work[value_col] = pd.to_numeric(work[value_col], errors='coerce')
    work = work.dropna(subset=['_ym', value_col])
    work = work.drop_duplicates('_ym', keep='last').sort_values('_ym').tail(target_len)
    labels = list(work['_ym'])
    values = [round(float(v), 2) for v in work[value_col]]
    return labels, values


# 财政部《财政收支情况》：一般公共预算收入 / 支出（累计口径）
MOF_LIST_URL = "https://www.mof.gov.cn/gkml/caizhengshuju/index.htm"
MOF_PAGE_URL = "https://www.mof.gov.cn/gkml/caizhengshuju/index_{}.htm"
MOF_HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"}
_MOF_ITEM_RE = re.compile(r'<a[^>]+href="(https://gks\.mof\.gov\.cn/tongjishuju/[^"]+)"[^>]*>([^<]*财政收支情况[^<]*)</a>')
_MOF_DATA_RE = re.compile(r'全国一般公共预算(收入|支出)(\d+(?:\.\d+)?)亿元，同比(增长|下降)([\d.]+)%')


def _mof_get(url, timeout=25):
    r = requests.get(url, headers=MOF_HEADERS, timeout=timeout)
    r.encoding = r.apparent_encoding or "utf-8"
    return r.text


def _mof_plain(text):
    text = re.sub(r"<script.*?</script>|<style.*?</style>", "", text, flags=re.S)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", text)))


def _mof_period_month(head):
    m = re.search(r"1-?(\d{1,2})月", head)
    if m:
        return int(m.group(1))
    if "前三季度" in head:
        return 9
    if "上半年" in head:
        return 6
    if "一季度" in head:
        return 3
    if "全年" in head:
        return 12
    m = re.search(r"前(\d{1,2})个月", head)
    return int(m.group(1)) if m else None


def _mof_parse(text, year):
    out = {}
    for m in _MOF_DATA_RE.finditer(text):
        mon = _mof_period_month(text[max(0, m.start() - 40):m.start()])
        if not mon or m.group(1) in out:
            continue
        out[m.group(1)] = (f"{year}-{mon:02d}", float(m.group(2)),
                           (-1 if m.group(3) == "下降" else 1) * float(m.group(4)))
    if "收入" in out and "支出" in out:
        return {"ym": out["收入"][0], "rev": out["收入"][1], "rev_yoy": out["收入"][2],
                "exp": out["支出"][1], "exp_yoy": out["支出"][2]}
    return None


def mof_fiscal_rows(max_pages=15, max_articles=None):
    """抓财政部月度《财政收支情况》，返回 [{ym, rev, rev_yoy, exp, exp_yoy}]（累计口径，亿元）。"""
    items, seen = [], set()
    for i in range(max_pages):
        url = MOF_LIST_URL if i == 0 else MOF_PAGE_URL.format(i)
        try:
            page = _mof_get(url)
        except Exception as e:
            print(f"    列表页 {i} 失败: {e}")
            break
        for u, title in _MOF_ITEM_RE.findall(page):
            if u in seen:
                continue
            seen.add(u)
            items.append((u, title.strip()))
        if max_articles and len(items) >= max_articles:
            break
    rows = []
    for url, title in (items[:max_articles] if max_articles else items):
        ym = re.search(r"(20\d\d)", title)
        if not ym:
            continue
        try:
            d = _mof_parse(_mof_plain(_mof_get(url)), ym.group(1))
        except Exception:
            d = None
        if d:
            rows.append(d)
        time.sleep(0.2)
    return rows


def ths_resident_deposit():
    """同花顺-人民币存款：返回 DataFrame[月份, 住户存款(亿元)]。优先 akshare，失败则直连页面。"""
    try:
        df = ak.macro_china_rmb_deposit_ths()
        col = [c for c in df.columns if "储蓄" in str(c)]
        if col:
            return pd.DataFrame({"月份": df["月份"], "住户存款": pd.to_numeric(df[col[0]], errors="coerce")})
    except Exception:
        pass
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"}
    r = requests.get("https://data.10jqka.com.cn/macro/rmb/", headers=headers, timeout=20,
                     proxies={"http": None, "https": None})
    r.encoding = r.apparent_encoding or "utf-8"
    df = pd.read_html(io.StringIO(r.text))[0]
    df.columns = [c[0] if isinstance(c, tuple) else c for c in df.columns]
    col = [c for c in df.columns if "储蓄" in str(c)][0]
    return pd.DataFrame({"月份": df.iloc[:, 0], "住户存款": pd.to_numeric(df[col], errors="coerce")})


def ths_rmb_deposit_all():
    """同花顺-人民币存款余额：DataFrame[月份, 各项存款, 住户存款]，单位亿元。
    注意：同花顺这两列列名是「新增存款-数量」「新增储蓄存款-数量」，实际值是余额（存量），
    不是当月增量——列名是它家历史遗留的误导，数值与央行口径的余额一致。"""
    df = ak.macro_china_rmb_deposit_ths()
    return pd.DataFrame({
        "月份": df["月份"],
        "各项存款": pd.to_numeric(df["新增存款-数量"], errors="coerce"),
        "住户存款": pd.to_numeric(df["新增储蓄存款-数量"], errors="coerce"),
    })


def ths_rmb_loan_balance():
    """同花顺-人民币贷款余额：DataFrame[月份, 贷款余额]，单位亿元。
    取「累计人民币贷款-总额」这一列，即人民币贷款余额（存量）。"""
    df = ak.macro_china_rmb_loan_ths()
    return pd.DataFrame({
        "月份": df["月份"],
        "贷款余额": pd.to_numeric(df["累计人民币贷款-总额"], errors="coerce"),
    })


def merge_by_month(*maps):
    """把若干 {月份: 数值} 字典按月份合并，只增不减。
    后面的 map 覆盖前面的（新数据优先），窗口滑出但历史里存在的月份保留；缺值填 None。
    返回 (labels, [每个 map 对应的一列])，列的顺序与入参一致。"""
    if not maps:
        return [], []
    non_empty = [m for m in maps if m]
    if not non_empty:
        return [], [[] for _ in maps]
    labels = sorted(set().union(*[set(m.keys()) for m in non_empty]))
    return labels, [[(m.get(l) if m else None) for l in labels] for m in maps]


def _curl_get(url, timeout=25, headers=None):
    """
    用系统 curl 取文本。
    为什么不用 requests：FRED 的 CDN 对 Python 的 TLS 指纹不友好，
    直接用 requests 会在 20 秒后 Read timeout（curl 只要 1 秒），GitHub Actions 上同样如此。
    """
    import shutil
    import subprocess
    curl = shutil.which("curl")
    if not curl:
        raise RuntimeError("环境里没有 curl 命令")
    cmd = [curl, "-s", "--noproxy", "*", "-m", str(timeout), url]
    for k, v in (headers or {}).items():
        cmd += ["-H", f"{k}: {v}"]
    try:
        out = subprocess.run(cmd, capture_output=True, timeout=timeout + 8)
    except Exception as e:
        raise RuntimeError(f"curl 执行失败: {e}")
    txt = out.stdout.decode("utf-8", "ignore")
    # 注意：某些站点（如 FRED 的 CDN）会在数据已完整返回后仍报 HTTP/2 收尾错误（rc=92），
    # 所以这里不按退出码判失败，只看有没有拿到内容。
    if not txt.strip():
        raise RuntimeError(f"curl 无输出（rc={out.returncode}）: {out.stderr[:120]}")
    return txt


EM_UDI_URL = ("https://push2his.eastmoney.com/api/qt/stock/kline/get?secid=100.UDI"
              "&ut=fa5fd1943c7b386f172d6893dbfba10b&fields1=f1,f2&fields2=f51,f53"
              "&klt=101&fqt=1&beg=0&end=20500000&lmt=2000")


def dxy_from_eastmoney():
    """东方财富的官方美元指数品种（100.UDI），直接是 DXY 点位。"""
    txt = _curl_get(EM_UDI_URL, timeout=25, headers={"Referer": "https://quote.eastmoney.com/"})
    if '"klines"' not in txt:
        raise ValueError("东财返回里没有 klines")
    data = json.loads(txt).get("data") or {}
    klines = data.get("klines") or []
    if len(klines) < 500:
        raise ValueError(f"东财 K 线过少（{len(klines)} 根）")
    rows = []
    for k in klines:
        parts = k.split(",")
        if len(parts) >= 2:
            rows.append({"date": parts[0], "dxy": parts[1]})
    df = pd.DataFrame(rows)
    monthly, labels = resample_monthly(df, "date", ["dxy"], target_len=60)
    if monthly is None or len(monthly) < 12:
        raise ValueError("东财美元指数月度数据为空")
    return labels, [round(float(v), 2) for v in monthly["dxy"]]


def dxy_from_fred():
    """FRED 六个汇率按 ICE 官方权重公式合成 DXY（备用源，数值与官方误差 <0.1 点）。"""
    txt = _curl_get(FRED_FX6_URL, timeout=30)
    df_fx = pd.read_csv(io.StringIO(txt))
    df_fx["observation_date"] = pd.to_datetime(df_fx["observation_date"])
    df_fx = df_fx.set_index("observation_date").apply(pd.to_numeric, errors="coerce").dropna()
    if len(df_fx) < 200:
        raise ValueError(f"汇率数据过少（{len(df_fx)} 行）")
    dxy = (50.14348112
           * df_fx["DEXUSEU"] ** -0.576
           * df_fx["DEXJPUS"] ** 0.136
           * df_fx["DEXUSUK"] ** -0.119
           * df_fx["DEXCAUS"] ** 0.091
           * df_fx["DEXSDUS"] ** 0.042
           * df_fx["DEXSZUS"] ** 0.036)
    dxy_df = dxy.to_frame("dxy").reset_index().rename(columns={"observation_date": "date"})
    monthly, labels = resample_monthly(dxy_df, "date", ["dxy"], target_len=60)
    if monthly is None or len(monthly) < 12:
        raise ValueError("美元指数月度数据为空")
    return labels, [round(float(v), 2) for v in monthly["dxy"]]


# 央行三份统计表，统一走「年目录 → 子栏目 → 附件」路径：
#   1) 《社会融资规模增量统计表》(Flow)   —— 11 个分项，含政府债券（商务部那份没有这一列）
#   2) 《社会融资规模存量统计表》(Stock)  —— 自带「增速(%)」列，用于社融−M2 剪刀差
#   3) 《金融机构信贷收支表（人民币）》    —— 住户/企事业/非银贷款月度余额，用于拆部门
# 2026 起目录是英文子目录（{year}ntjsj/shrzgm），往年是数字 ID 且子栏目再嵌一层，
# 所以维护一份年目录映射；到新年份（如 2027）只需在 PBC_YEAR_DIR 里补一行。
# 注：往年页面并非 404，只是 URL 是随机数字 ID，无法按年份拼出来，必须查表。
PBC_BASE = "https://www.pbc.gov.cn/diaochatongjisi/116219/116319"
PBC_MIN_YEAR = 2024                                       # 已确认能抓到的最早年份，再往前需补 PBC_YEAR_DIR
PBC_YEAR_DIR = {2024: "5225358", 2025: "5570903"}
PBC_SUB_ID = {(2024, "sf"): "5225359", (2024, "credit"): "5225362",
              (2025, "sf"): "5570885", (2025, "credit"): "5570888"}
PBC_SUB_SLUG = {"sf": "shrzgm", "credit": "jrjgxdsztj"}
PBC_SF_COLS = ["社融增量", "人民币贷款", "外币贷款", "委托贷款", "信托贷款",
               "未贴现", "企业债券", "政府债券", "股票融资", "ABS", "核销"]
PBC_SF_STOCK_KEY = "社会融资规模存量"
PBC_CREDIT_ROWS = {"hh": "1.住户贷款", "ent": "2.企（事）业单位贷款",
                   "nbfi": "3.非银行业金融机构贷款"}


def _pbc_table_rows(table_html):
    """把央行表格 HTML 拆成 [[单元格,...],...]，丢掉空单元格。三份表共用同一套解析。"""
    out = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", table_html, re.S):
        cells = [html.unescape(re.sub(r"<[^>]+>", "", c)).replace("\xa0", " ").strip()
                 for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, re.S)]
        cells = [c for c in cells if c]
        if cells:
            out.append(cells)
    return out


def fetch_pbc_sf_flow(year=None):
    """抓央行某年《社会融资规模增量统计表》，返回 DataFrame[月份(YYYY-MM) + 11 个分项]，单位亿元。

    表结构行=月份、列=分项，2024/2025/2026 三年一致。
    year 为空取当年（北京时间）；main() 会再遍历往年目录补齐历史。取不到返回 None。"""
    from datetime import datetime as _dt, timedelta as _td
    y = year or (_dt.utcnow() + _td(hours=8)).year
    url = _pbc_attach_url(y, "sf", "Flow")
    if not url:
        return None
    try:
        table_html = _curl_get_gb(url, timeout=25)
    except Exception as e:
        print(f"    央行 {y} 年增量表取不到: {e}")
        return None
    rows = []
    for cells in _pbc_table_rows(table_html):
        mm = re.match(r"^(\d{4})\.(\d{1,2})$", cells[0])
        if not mm:
            continue
        vals = cells[1:1 + len(PBC_SF_COLS)]
        if len(vals) < 2:
            continue
        row = {"月份": f"{mm.group(1)}-{int(mm.group(2)):02d}"}
        for name, v in zip(PBC_SF_COLS, vals):
            try:
                row[name] = float(str(v).replace(",", ""))
            except Exception:
                row[name] = None
        rows.append(row)
    if not rows:
        return None
    return pd.DataFrame(rows).sort_values("月份").reset_index(drop=True)


def _curl_get_gb(url, timeout=25):
    """央行表格页是 gb18030 编码，_curl_get 按 utf-8 解会丢掉中文行名，这里单独按 gb18030 解。"""
    import shutil
    import subprocess
    curl = shutil.which("curl")
    if not curl:
        raise RuntimeError("环境里没有 curl 命令")
    cmd = [curl, "-s", "--noproxy", "*", "-m", str(timeout), url]
    out = subprocess.run(cmd, capture_output=True, timeout=timeout + 8)
    raw = out.stdout or b""
    if not raw.strip():
        raise RuntimeError(f"curl 无输出（rc={out.returncode}）")
    txt = raw.decode("gb18030", "ignore")
    if "社会融资" in txt or "信贷收支" in txt or "项目" in txt:
        return txt
    return raw.decode("utf-8", "ignore")


def _pbc_attach_url(year, kind, which=""):
    """返回央行某年统计表的附件 URL。
    kind='sf'：which='Flow'（增量表）/'Stock'（存量表）——中文在 gb18030 转换时会乱码，用附件说明里的英文定位；
    kind='credit'：固定取《金融机构信贷收支表（人民币）》，即子页第 5 个附件
                  （Sources & Uses … (RMB)，排除带 Depository 的存款类机构口径）。"""
    if year >= 2026:
        url = f"{PBC_BASE}/{year}ntjsj/{PBC_SUB_SLUG[kind]}/index.html"
    else:
        d, s = PBC_YEAR_DIR.get(year), PBC_SUB_ID.get((year, kind))
        if not d or not s:
            return None
        url = f"{PBC_BASE}/{d}/{s}/index.html"
    try:
        page = _curl_get_gb(url, timeout=25)
    except Exception as e:
        print(f"    央行 {year} 年 {kind} 子页取不到: {e}")
        return None
    hrefs = re.findall(r'href="(/diaochatongjisi/attachDir/[^"]+\.htm)"', page)
    if not hrefs:
        print(f"    央行 {year} 年 {kind} 子页没有附件链接")
        return None
    for h in hrefs:
        ctx = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", page[max(0, page.find(h) - 400):page.find(h)]))
        if kind == "sf":
            if which in ctx:
                return "https://www.pbc.gov.cn" + h
        elif "Sources & Uses" in ctx and "RMB)" in ctx and "Depository" not in ctx:
            return "https://www.pbc.gov.cn" + h
    # 兜底：社融子页固定顺序 增量(Flow) → 存量(Stock)；信贷收支子页人民币表固定第 5 个
    if kind == "sf":
        return "https://www.pbc.gov.cn" + hrefs[1 if which == "Stock" else 0]
    return "https://www.pbc.gov.cn" + hrefs[4]


def fetch_pbc_sf_stock(year=None):
    """抓央行某年《社会融资规模存量统计表》，返回 {YYYY-MM: {"stock": 万亿元, "yoy": %}}。

    表结构：行=项目，列=月份×[存量, 增速%]，首行「社会融资规模存量」就是总量行。
    year 为空取当年（北京时间）；main() 会再遍历往年目录补齐历史。取不到返回 None。"""
    from datetime import datetime as _dt, timedelta as _td
    y = year or (_dt.utcnow() + _td(hours=8)).year
    url = _pbc_attach_url(y, "sf", "Stock")
    if not url:
        return None
    try:
        table_html = _curl_get_gb(url, timeout=25)
    except Exception as e:
        print(f"    央行 {y} 年存量表取不到: {e}")
        return None
    months, vals = None, None
    for cells in _pbc_table_rows(table_html):
        if months is None and len(cells) >= 6 and re.match(r"^\d{4}\.\d{1,2}$", cells[0]):
            months = cells                      # 表头行：2026.1 / 2026.2 ...
            continue
        if months and len(cells) > 5 and PBC_SF_STOCK_KEY in cells[0]:
            vals = cells[1:]                    # 总量行
            break
    if not months or not vals:
        return None
    out = {}
    for i, mth in enumerate(months):
        mm = re.match(r"^(\d{4})\.(\d{1,2})$", mth)
        if not mm or 2 * i + 1 >= len(vals):
            continue
        try:
            stock = float(str(vals[2 * i]).replace(",", ""))
            yoy = float(str(vals[2 * i + 1]).replace(",", ""))
        except Exception:
            continue
        out[f"{mm.group(1)}-{int(mm.group(2)):02d}"] = {"stock": round(stock, 2), "yoy": round(yoy, 1)}
    return out or None


def fetch_pbc_credit(year=None):
    """抓央行某年《金融机构信贷收支表（人民币）》，返回 {YYYY-MM: {"hh","ent","nbfi"}}，单位亿元。

    表结构：行=项目、列=月份，2024/2025/2026 三年一致，原表精度 0.01 亿。
    单月增量 = 相邻两月余额差（往年前的 12 月自动丢到这个表里，不需要额外处理）。
    取不到返回 None。"""
    from datetime import datetime as _dt, timedelta as _td
    y = year or (_dt.utcnow() + _td(hours=8)).year
    url = _pbc_attach_url(y, "credit")
    if not url:
        return None
    try:
        table_html = _curl_get_gb(url, timeout=25)
    except Exception as e:
        print(f"    央行 {y} 年信贷收支表取不到: {e}")
        return None
    months, out = None, {}
    for cells in _pbc_table_rows(table_html):
        if months is None:
            if cells[0].startswith("项目") and len(cells) > 6:
                months = [re.sub(r"^(\d{4})\.(\d{1,2})$",
                                 lambda g: f"{g.group(1)}-{int(g.group(2)):02d}", c)
                          for c in cells[1:]]
            continue
        name = re.sub(r"\s+", "", cells[0])
        key = next((k for k, p in PBC_CREDIT_ROWS.items() if name.startswith(p)), None)
        if not key:
            continue
        for i, m in enumerate(months):
            if i + 1 >= len(cells):
                break
            try:
                out.setdefault(m, {})[key] = round(float(str(cells[i + 1]).replace(",", "")), 2)
            except Exception:
                pass
    return out or None


def build_dept_items(sf_items, credit_items):
    """把「社融分项」+「信贷收支余额」拼成政府/企业/居民/其他四部门的单月社融增量（亿元）。

    口径：
      政府 = 政府债券
      企业 = 企（事）业单位贷款 + 企业债券 + 股票融资 + 委托贷款 + 信托贷款 + 未贴现票据
      居民 = 住户贷款（含房贷、消费贷、经营贷）
      其他 = 社融 − 政府 − 企业 − 居民（轧差，含 ABS、贷款核销、外币贷款、对非银贷款）
    企业里的贷款是「企（事）业单位贷款」，央行口径本身含机关团体，无法再拆。
    四项加总恒等于社融增量，可直接对账。"""
    inc = {}
    ms = sorted(credit_items)
    for i in range(1, len(ms)):
        cur, prev = credit_items[ms[i]], credit_items[ms[i - 1]]
        if "hh" not in cur or "hh" not in prev:
            continue
        inc[ms[i]] = {"hh": cur["hh"] - prev["hh"],
                      "ent": (cur.get("ent") or 0) - (prev.get("ent") or 0)}
    out = {}
    for m, it in sf_items.items():
        sf = it.get("社融增量")
        if sf is None or m not in inc:
            continue
        gov = it.get("政府债券") or 0.0
        ent = (inc[m]["ent"] + (it.get("企业债券") or 0) + (it.get("股票融资") or 0)
               + (it.get("委托贷款") or 0) + (it.get("信托贷款") or 0) + (it.get("未贴现") or 0))
        hh = inc[m]["hh"]
        # 先各自取整再算轧差，保证「政府+企业+居民+其他」严格等于社融增量，可直接对账
        _sf, _gov, _ent, _hh = round(sf), round(gov), round(ent), round(hh)
        out[m] = {"sf": _sf, "gov": _gov, "ent": _ent, "hh": _hh,
                  "oth": _sf - _gov - _ent - _hh}
    return out


# ============================================================
# 利率传导链（独立文件 data/rate_chain.json，不写进 macro.json）
# 自动：中债国债曲线 / LPR / 银银间回购定盘 FDR / Shibor 隔夜
# 手工：政策利率、存款挂牌、理财、净息差、政策事件
# ============================================================
import datetime as _dt

RATE_CHAIN_FILE = "data/rate_chain.json"

# 手工维护项（半年内基本不变；变了改这里）
RC_MANUAL = {
    "omo": 1.25,                # 政策利率：隔夜逆回购中标利率（2026-11-02 由 7 天期换锚）
    "corridor": [1.00, 1.50],   # 利率走廊
    "reanchor": "2026-11-02",
    "dep_demand": 0.05,         # 活期挂牌
    "dep_y1": 0.95,             # 1 年定存挂牌（大行）
    "dep_y3": 1.25,             # 3 年定存挂牌（大行）
    "dep_y5": 1.30,             # 5 年定存挂牌（大行）
    "dep_y3_mkt": 1.663,        # 3 年期市场均值（2026-11）
    "dep_asof": "2025-05-20",
    "wealth_scale": 35.37,      # 理财存续（万亿，2026Q3）
    "wealth_yoy": 10.08,
    "wealth_divins": 94.4,      # 分红险原保费同比
    "wealth_term": 74.7,        # 居民定期存款占比
    "wealth_asof": "2026Q3",
    "nim_industry": 1.41,
    "nim_bigbank": 1.31,
}


def rc_num(x):
    try:
        v = float(x)
        return None if pd.isna(v) else round(v, 4)
    except Exception:
        return None


def rc_curve():
    """中债收益率曲线：国债 1/3/5/10/30 年 + 商业银行普通债 AAA 1 年（存单近似）"""
    end = _dt.date.today()
    start = end - _dt.timedelta(days=45)
    df = ak.bond_china_yield(start_date=start.strftime("%Y%m%d"), end_date=end.strftime("%Y%m%d"))
    df["日期"] = pd.to_datetime(df["日期"])
    out = {}

    gov = df[df["曲线名称"].astype(str).str.contains("国债")].sort_values("日期")
    if not gov.empty:
        last = gov.iloc[-1]
        out.update({
            "y1": rc_num(last.get("1年")), "y3": rc_num(last.get("3年")), "y5": rc_num(last.get("5年")),
            "y10": rc_num(last.get("10年")), "y30": rc_num(last.get("30年")),
            "curve_date": last["日期"].strftime("%Y-%m-%d"),
        })
        y10_hist = pd.to_numeric(gov["10年"], errors="coerce").dropna()
        if len(y10_hist):
            out["y10_low"] = round(float(y10_hist.tail(30).min()), 4)
            out["y10_low_date"] = gov.loc[y10_hist.tail(30).idxmin(), "日期"].strftime("%m-%d")

    bank = df[df["曲线名称"].astype(str).str.contains("商业银行普通债")]
    if not bank.empty:
        out["cd1y"] = rc_num(bank.sort_values("日期").iloc[-1].get("1年"))
        out["cd_date"] = bank.sort_values("日期").iloc[-1]["日期"].strftime("%Y-%m-%d")
    return out


def rc_lpr():
    df = ak.interest_rate_lpr_em()
    df["日期"] = pd.to_datetime(df["日期"])
    df = df.sort_values("日期")
    last = df.iloc[-1]
    # 判断 5Y LPR 今年以来是否变过
    ytd = df[df["日期"] >= pd.Timestamp(_dt.date.today().year.__str__() + "-01-01")]
    changed = bool(ytd["5年期以上LPR"].nunique() > 1) if not ytd.empty else False
    return {
        "lpr1": rc_num(last["1年期LPR"]), "lpr5": rc_num(last["5年期以上LPR"]),
        "lpr_date": last["日期"].strftime("%Y-%m-%d"),
        "lpr_ytd_changed": changed,
        "lpr_ytd_range": [float(ytd["5年期以上LPR"].min()), float(ytd["5年期以上LPR"].max())] if not ytd.empty else None,
    }


def rc_repo():
    """银银间回购定盘利率 FDR001 / FDR007（DR 系列的官方定盘口径）"""
    df = ak.interest_rate_repo_query_cm(symbol="银银间回购定盘利率")
    df["date"] = pd.to_datetime(df["date"])
    last = df.sort_values("date").iloc[-1]
    return {"fdr001": rc_num(last["FDR001"]), "fdr007": rc_num(last["FDR007"]),
            "repo_date": last["date"].strftime("%Y-%m-%d")}


def rc_shibor_on():
    df = ak.interest_rate_interbank_em(market="上海银行同业拆借市场", symbol="Shibor人民币", indicator="隔夜")
    df["报告日"] = pd.to_datetime(df["报告日"])
    last = df.sort_values("报告日").iloc[-1]
    return {"shibor_on": rc_num(last["利率"]), "shibor_date": last["报告日"].strftime("%Y-%m-%d")}


def fetch_rate_chain():
    old = {}
    if os.path.exists(RATE_CHAIN_FILE):
        try:
            old = json.load(open(RATE_CHAIN_FILE, encoding="utf-8"))
        except Exception:
            old = {}

    auto = dict(old.get("auto") or {})
    fails = []
    for name, fn in (("国债曲线", rc_curve), ("LPR", rc_lpr), ("回购定盘", rc_repo), ("Shibor", rc_shibor_on)):
        try:
            got = fn()
            auto.update({k: v for k, v in got.items() if v is not None})
            print(f"  [OK] {name}: {got}")
        except Exception as e:
            fails.append(f"{name}: {type(e).__name__} {str(e)[:80]}")
            print(f"  [失败] {name}: {e}（沿用上次读数）")

    payload = {
        "updated": _dt.datetime.now().strftime("%Y-%m-%d %H:%M"),
        "auto": auto,
        "manual": RC_MANUAL,
        "failed": fails,
    }
    os.makedirs("data", exist_ok=True)
    json.dump(payload, open(RATE_CHAIN_FILE, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(f"利率传导链数据完成 → {RATE_CHAIN_FILE}（失败 {len(fails)} 项）")


def main():
    old_charts = {}
    if os.path.exists("data/macro.json"):
        try:
            with open("data/macro.json", "r", encoding="utf-8") as f:
                old_charts = json.load(f).get("charts", {})
                print(f"[信息] 已加载历史宏观数据，共 {len(old_charts)} 个图表")
        except Exception as e:
            print(f"[警告] 读取旧宏观数据失败: {e}")

    macro_data = {"updated": datetime.now().strftime("%Y-%m-%d"), "charts": {}}
    new_charts = macro_data["charts"]

    # 1. 货币供应量
    print("[信息] 抓取 货币供应量 M0/M1/M2 ...")
    try:
        df_money = ak.macro_china_money_supply_em()
        col_date = [c for c in df_money.columns if "月份" in c][0]
        cols = [[c for c in df_money.columns if f"M{i}" in c and "同比" in c][0] for i in range(3)]
        df_money['sort_date'] = df_money[col_date].apply(lambda x: str(x))
        df_money = df_money.sort_values('sort_date').tail(60)
        new_charts["money_supply"] = {"name": "货币供应量同比增速 (%)", "category": "货币", "type": "multi_line", "labels": [str(x)[:10] for x in df_money[col_date]], "series": [{"name": f"M{i}", "color": ["#ef4444", "#10b981", "#3b82f6"][i], "data": [round(float(v), 2) for v in df_money[cols[i]]]} for i in range(3)]}
    except Exception as e:
        print(f"  [失败] 货币供应量异常: {e}")
        if "money_supply" in old_charts: 
            new_charts["money_supply"] = old_charts["money_supply"]
            print("    [兜底] 已恢复历史货币供应量数据")
    time.sleep(1)

    # 2. 社融：柱=总量，线=其中人民币贷款、非信贷融资（社融 − 贷款）
    #    历史用商务部那份（2015 年起，但只更新到 2026-04、且没有政府债券列），
    #    当月用央行那份覆盖（含政府债券，可到最新月），重叠月份以央行为准。
    print("[信息] 抓取 社会融资规模增量（商务部历史 + 央行当月）...")
    try:
        sf_map = {}
        df_mof = fetch_social_financing_from_ak(months=60)
        if df_mof is not None:
            for _, r in df_mof.iterrows():
                ym = _cn_period_to_ym(r["月份"])
                if not ym:
                    continue
                sf = pd.to_numeric(r["社会融资规模增量"], errors="coerce")
                rmb = pd.to_numeric(r["其中-人民币贷款"], errors="coerce")
                if pd.isna(sf):
                    continue
                sf_v = float(sf)
                rmb_v = None if pd.isna(rmb) else float(rmb)
                # 源数据校验：贷款是社融的一部分，正常情况下不该超过总量太多。
                # 商务部接口个别行存在错位（如 202206 给出贷款 61759 > 社融 51926，比值 1.19），
                # 但社融为负或个别月份贷款略高于总量（其他分项大额为负）属正常，
                # 所以只在「社融>0 且 贷款 > 社融×1.15」时判定为错位，置空该点。
                if rmb_v is not None and sf_v > 0 and rmb_v > sf_v * 1.15:
                    print(f"    [警告] {ym} 源数据错位：人民币贷款 {rmb_v:.0f} > 社融增量 {sf_v:.0f}，该月贷款已置空")
                    rmb_v = None
                sf_map[ym] = {"sf": sf_v, "rmb": rmb_v, "gov": None}
            print(f"    商务部历史 {len(sf_map)} 个月，最新 {max(sf_map) if sf_map else '无'}")

        # 央行增量表：当年 + 往年目录，一次补齐 2024 起的全部月份（往年表结构相同，可直接复用解析）
        _now_y = (datetime.utcnow() + timedelta(hours=8)).year
        frames = []
        for _y in range(_now_y, PBC_MIN_YEAR - 1, -1):
            _d = fetch_pbc_sf_flow(_y)
            if _d is not None and len(_d):
                frames.append(_d)
        df_pbc = (pd.concat(frames).drop_duplicates("月份").sort_values("月份")
                  .reset_index(drop=True) if frames else None)
        if df_pbc is not None:
            for _, r in df_pbc.iterrows():
                if r.get("社融增量") is None:
                    continue
                sf_map[r["月份"]] = {
                    "sf": float(r["社融增量"]),
                    "rmb": None if r.get("人民币贷款") is None else float(r["人民币贷款"]),
                    "gov": None if r.get("政府债券") is None else float(r["政府债券"]),
                }
            print(f"    [成功] 央行增量表 {len(df_pbc)} 个月（{df_pbc['月份'].iloc[0]} → {df_pbc['月份'].iloc[-1]}），"
                  f"社融 {df_pbc['社融增量'].iloc[-1]:.0f} 亿，政府债券 {df_pbc['政府债券'].iloc[-1]:.0f} 亿")
        elif not sf_map:
            raise ValueError("两个源都没取到")

        labels = sorted(sf_map.keys())[-60:]
        bar = [sf_map[l]["sf"] for l in labels]
        rmb = [sf_map[l]["rmb"] for l in labels]
        noncredit = [round(a - b) if (a is not None and b is not None) else None for a, b in zip(bar, rmb)]
        gov = [sf_map[l]["gov"] for l in labels]
        last = labels[-1]
        new_charts["shrzgm"] = {
            "name": "社融增量与结构 (亿元)",
            "category": "货币",
            "type": "bar_lines",
            "bar_name": "社会融资规模增量",
            "bar_color": "#94a3b8",
            "bar_data": bar,
            "lines": [
                {"name": "其中人民币贷款", "color": "#3b82f6", "data": rmb},
                {"name": "非信贷融资（社融−贷款）", "color": "#f59e0b", "data": noncredit},
            ],
            "labels": labels,
            "data": bar,        # 兼容旧字段，老页面读 data 依然可用
            "gov_bond": gov,    # 备用：以后要做真堆叠时直接取这一列
            "note": (f"{last}：社融 {bar[-1]:.0f} / 贷款 {rmb[-1]:.0f}" if rmb[-1] is not None
                     else f"{last}：社融 {bar[-1]:.0f}"),
        }
        if bar[-1] and noncredit[-1] is not None:
            print(f"    [完成] 社融结构图 {len(labels)} 个月（{labels[0]} → {last}），"
                  f"{last} 非信贷占社融 {noncredit[-1] / bar[-1] * 100:.0f}%")
        else:
            print(f"    [完成] 社融结构图 {len(labels)} 个月（{labels[0]} → {last}）")

        # 2b. 社融分项明细表：只有央行那份有 11 个分项，按月累积存档（只增不减），
        #     这样明年央行只剩当年页时，2026 年的分项也不会丢。
        old_items = {}
        try:
            old_items = (old_charts.get("shrzgm_items") or {}).get("items") or {}
        except Exception:
            old_items = {}
        items = {k: dict(v) for k, v in old_items.items() if isinstance(v, dict)}
        if df_pbc is not None:
            for _, r in df_pbc.iterrows():
                rec = {}
                for c in PBC_SF_COLS:
                    v = r.get(c)
                    rec[c] = None if v is None else round(float(v), 1)
                if rec.get("社融增量") is not None:
                    items[r["月份"]] = rec
        if items:
            rows = []
            for m in sorted(items.keys()):
                it = items[m]
                sf, rmb = it.get("社融增量"), it.get("人民币贷款")
                if sf is None:
                    continue
                gov, cb, und = it.get("政府债券") or 0.0, it.get("企业债券") or 0.0, it.get("未贴现") or 0.0
                rmb_v = 0.0 if rmb is None else rmb
                rows.append({
                    "m": m, "sf": round(sf), "rmb": None if rmb is None else round(rmb),
                    "gov": round(gov), "cb": round(cb), "und": round(und),
                    "oth": round(sf - rmb_v - gov - cb - und),
                    "ratio": round((sf - rmb_v) / sf * 100, 1) if sf else None,
                })
            last_m = rows[-1]["m"] if rows else ""
            new_charts["shrzgm_items"] = {
                "name": "社融分项明细 (亿元)",
                "category": "货币",
                "type": "table",
                "items": items,
                "rows": rows,
                "labels": [r["m"] for r in rows],
                "note": f"{last_m}：政府债券 {rows[-1]['gov']:,}" if rows else "",
                "foot": ("「人民币贷款」为社融口径（对实体经济发放），不含对非银金融机构贷款，"
                         "与上方「新增人民币贷款」卡（全口径）不同，两者不可直接相减；"
                         "「其他非信贷」为轧差项，"
                         "含外币贷款、委托、信托、股票融资、ABS、贷款核销及其他；"
                         "人民币贷款为负的月份，非信贷占比会超过 100%，属正常。"),
            }
            print(f"    [完成] 社融分项明细表 {len(rows)} 行（{rows[0]['m']} → {last_m}），已按月累积存档")

        # 2c. 社融存量同比 vs M2 同比（「社融−M2 剪刀差」的标准口径）
        #     两个都是存量口径的同比，量级相当（6~9%），可同轴比较。
        #     央行存量表自带「增速(%)」列，不用自己算同比；但只有当年页，必须按月累积（只增不减）。
        old_stock = {}
        try:
            old_stock = (old_charts.get("sf_stock_yoy") or {}).get("items") or {}
        except Exception:
            old_stock = {}
        stock_items = {k: dict(v) for k, v in old_stock.items() if isinstance(v, dict)}
        df_stock = {}
        for _y in range(_now_y, PBC_MIN_YEAR - 1, -1):
            _s = fetch_pbc_sf_stock(_y)
            if _s:
                df_stock.update(_s)
        if df_stock:
            stock_items.update(df_stock)
            k_new = max(df_stock)
            print(f"    [成功] 央行存量表 {len(df_stock)} 个月（{min(df_stock)} → {k_new}）："
                  f"存量 {df_stock[k_new]['stock']} 万亿，同比 {df_stock[k_new]['yoy']}%")
        if stock_items:
            # M2 同比：直接复用「货币供应量」那张卡里的序列（标签形如 2021年12月份）
            m2_map = {}
            ms = new_charts.get("money_supply") or {}
            m2_series = [s for s in (ms.get("series") or []) if str(s.get("name")) == "M2"]
            if m2_series:
                for lab, v in zip(ms.get("labels") or [], m2_series[0].get("data") or []):
                    mm = re.match(r"(\d{4})\D+(\d{1,2})", str(lab))
                    if mm:
                        m2_map[f"{mm.group(1)}-{int(mm.group(2)):02d}"] = v
            labels = sorted(stock_items.keys())[-60:]
            sf_yoy = [stock_items[l]["yoy"] for l in labels]
            m2_yoy = [m2_map.get(l) for l in labels]
            lastk = labels[-1]
            diff = (sf_yoy[-1] - m2_yoy[-1]) if m2_yoy[-1] is not None else None
            new_charts["sf_stock_yoy"] = {
                "name": "社融存量同比 vs M2 同比 (%)",
                "category": "货币",
                "type": "multi_line",
                "labels": labels,
                "series": [
                    {"name": "社融存量同比", "color": "#3b82f6", "data": sf_yoy},
                    {"name": "M2 同比", "color": "#f59e0b", "data": m2_yoy},
                ],
                "note": (f"{lastk}：社融 {sf_yoy[-1]:.1f}% / M2 {m2_yoy[-1]:.1f}%，剪刀差 {diff:+.1f}pct"
                         if diff is not None else f"{lastk}：社融存量同比 {sf_yoy[-1]:.1f}%（M2 待对齐）"),
                "items": stock_items,
                "foot": ("社融存量同比取自央行《社会融资规模存量统计表》自带的「增速(%)」列，"
                         "M2 同比取自央行货币供应量；两者同为存量口径同比，可直接比较，"
                         "差值（社融−M2）即市场常用的「社融−M2 剪刀差」。"
                         "存量为月末余额，单位万亿元；数据已回溯至 2024-01，此后按月累积、只增不减。"),
            }
            print(f"    [完成] 社融存量同比卡 {len(labels)} 个月（{labels[0]} → {lastk}）")

        # 2d. 社融增量分部门（政府 / 企业 / 居民 / 其他）
        #     社融表本身是按融资工具分的，不按部门分，所以部门拆分要再引入
        #     《金融机构信贷收支表（人民币）》的月度余额，用相邻两月余额差当单月增量。
        old_dept = {}
        try:
            old_dept = (old_charts.get("sf_dept") or {}).get("items") or {}
        except Exception:
            old_dept = {}
        dept_items = {k: dict(v) for k, v in old_dept.items() if isinstance(v, dict)}
        credit_items = {}
        for _y in range(_now_y, PBC_MIN_YEAR - 1, -1):
            _c = fetch_pbc_credit(_y)
            if _c:
                credit_items.update(_c)
        if credit_items:
            print(f"    [成功] 信贷收支表 {len(credit_items)} 个月余额"
                  f"（{min(credit_items)} → {max(credit_items)}）")
        if credit_items and items:
            _fresh = build_dept_items(items, credit_items)
            dept_items.update(_fresh)
            print(f"    [成功] 拼出 {len(_fresh)} 个月部门增量（政府/企业/居民/其他）")
        if dept_items:
            dept_rows = []
            for _m in sorted(dept_items.keys()):
                _it = dept_items[_m]
                _ly = dept_items.get(f"{int(_m[:4]) - 1}{_m[4:]}")
                _sf = _it.get("sf")
                _gov, _ent, _hh = _it.get("gov") or 0, _it.get("ent") or 0, _it.get("hh") or 0
                dept_rows.append({
                    "m": _m, "sf": _sf, "gov": _gov, "ent": _ent, "hh": _hh, "oth": _it.get("oth"),
                    "gov_r": round(_gov / _sf * 100, 1) if _sf else None,
                    "ent_r": round(_ent / _sf * 100, 1) if _sf else None,
                    "hh_r": round(_hh / _sf * 100, 1) if _sf else None,
                    "d_sf": None if not _ly else _sf - (_ly.get("sf") or 0),
                    "d_hh": None if not _ly else _hh - (_ly.get("hh") or 0),
                })
            _last = dept_rows[-1]
            new_charts["sf_dept"] = {
                "name": "社融增量分部门 (亿元)",
                "category": "货币",
                "type": "table",
                "table_kind": "dept",
                "items": dept_items,
                "rows": dept_rows,
                "labels": [r["m"] for r in dept_rows],
                "note": (f"{_last['m']}：政府 {_last['gov']:,} / 企业 {_last['ent']:,} / 居民 {_last['hh']:,}"),
                "foot": ("部门口径：政府=政府债券；企业=企（事）业单位贷款+企业债券+股票融资+委托贷款"
                         "+信托贷款+未贴现票据；居民=住户贷款（含房贷、消费贷、经营贷）；"
                         "其他=社融−上述三项（轧差，含 ABS、贷款核销、外币贷款、对非银金融机构贷款）。"
                         "四项加总恒等于社融增量。贷款取自央行《金融机构信贷收支表（人民币）》，"
                         "单月增量为相邻两月余额差（精度 0.01 亿）。"
                         "「同比」列为与去年同月的增减，正=今年多增、负=今年少增；"
                         "「占比」在社融增量很小的月份会超过 100% 或出现大负值，属正常。"
                         "表自 2024-02 起（2024-01 的单月增量需要 2023-12 的余额，未纳入），"
                         "所以 2024 年的合计数是 2-12 月，与整年不完全可比。"),
            }
            print(f"    [完成] 社融分部门表 {len(dept_rows)} 行（{dept_rows[0]['m']} → {_last['m']}），"
                  f"{_last['m']} 政府 {_last['gov']:,} / 企业 {_last['ent']:,} / 居民 {_last['hh']:,}")

    except Exception as e:
        print(f"  [失败] 社融异常: {e}")
        if "shrzgm" in old_charts:
            new_charts["shrzgm"] = old_charts["shrzgm"]
            print("    [兜底] 已恢复历史 社融 数据")
        if "shrzgm_items" in old_charts:
            new_charts["shrzgm_items"] = old_charts["shrzgm_items"]
            print("    [兜底] 已恢复历史 社融分项明细表")
        if "sf_stock_yoy" in old_charts:
            new_charts["sf_stock_yoy"] = old_charts["sf_stock_yoy"]
            print("    [兜底] 已恢复历史 社融存量同比")
        if "sf_dept" in old_charts:
            new_charts["sf_dept"] = old_charts["sf_dept"]
            print("    [兜底] 已恢复历史 社融分部门表")
    time.sleep(1)

    # 3. 遍历其余配置指标（LPR、CPI、PPI等）
    for cfg in MACRO_CONFIGS:
        print(f"[信息] 抓取 {cfg['name']} ...")
        try:
            df = getattr(ak, cfg["api"])()
            result = extract_series(df, cfg["x_col"], cfg["y_col"], target_len=60)
            if result:
                new_charts[cfg["id"]] = {"name": cfg["name"], "category": cfg["category"], "type": cfg["type"], "color": cfg["color"], **result}
            else:
                raise ValueError("数据解析为空")
        except Exception as e:
            print(f"  [失败] {cfg['name']}: {e}")
            if cfg["id"] in old_charts:
                new_charts[cfg["id"]] = old_charts[cfg["id"]]
                print(f"    [兜底] 已恢复历史 {cfg['name']} 数据")
        time.sleep(1)

    # 3b. 保险业资产总额（月度，全国口径）
    # 保险资金是 A 股重要的长线增量来源，但「投资」「银行存款」两列 2025 年起全部停更，
    # 只剩「资产总额」连续可用，所以只做总量 + 同比，不做权益仓位细分。
    print("[信息] 抓取 保险业资产总额 ...")
    try:
        df_ins = ak.macro_china_insurance()
        d = df_ins[df_ins["省市地区"] == "全国"].copy()
        d["月份"] = d["统计时间"].astype(str).str.replace(".", "-", regex=False)
        # 注意：字符串排序会把 2026-10 排到 2026-2 前面，必须转成日期再排
        d["_dt"] = pd.to_datetime(d["月份"], format="%Y-%m", errors="coerce")
        d["资产总额"] = pd.to_numeric(d["资产总额"], errors="coerce")
        d = d[d["资产总额"].notna() & d["_dt"].notna()].sort_values("_dt")
        if len(d) < 12:
            raise ValueError("有效月份不足 12 个")

        # 同比：按自然月错 12 个月对齐（该表是月末存量，不是累计值）
        _m = d.set_index("_dt")["资产总额"]
        yoy = []
        for _, r in d.iterrows():
            prev = _m.get(r["_dt"] - pd.DateOffset(years=1))
            yoy.append(round((r["资产总额"] / prev - 1) * 100, 1)
                       if prev is not None and prev > 0 else None)

        d = d.tail(60)
        yoy = yoy[-60:]
        new_charts["insurance_asset"] = {
            "name": "保险业资产总额 (万亿元)",
            "category": "货币",
            "type": "dual_axis",
            "note": f"截至 {d['月份'].iloc[-1]} · 投资分项已停更",
            "foot": ("全国口径，月末存量。保险资金是 A 股重要的长线增量来源，"
                     "但「投资」「银行存款」两个分项自 2025 年起已停更，"
                     "因此这里只能看总盘子扩张速度，看不到权益仓位变化。"),
            "labels": d["月份"].tolist(),
            "left_title": "万亿元",
            "right_title": "%",
            "series": [
                {"name": "资产总额", "color": "#0ea5e9",
                 "data": [round(float(v) / 1e8, 2) for v in d["资产总额"]]},
                {"name": "同比", "color": "#f59e0b", "axis": "right", "data": yoy},
            ],
        }
        print(f"  保险资产总额 {len(d)} 个月，最新 {d['月份'].iloc[-1]} "
              f"{d['资产总额'].iloc[-1] / 1e8:.2f} 万亿，同比 {yoy[-1]}%")
    except Exception as e:
        print(f"  [失败] 保险业资产总额: {e}")
        if "insurance_asset" in old_charts:
            new_charts["insurance_asset"] = old_charts["insurance_asset"]
            print("    [兜底] 已恢复历史 保险业资产总额 数据")
    time.sleep(1)

    # 4. PMI
    print("[信息] 抓取 PMI ...")
    try:
        df_pmi = ak.macro_china_pmi()
        mfg = extract_series(df_pmi, "月份", "制造业-指数")
        non_mfg = extract_series(df_pmi, "月份", "非制造业-指数")
        if mfg and non_mfg:
            new_charts["pmi"] = {"name": "采购经理人指数 (PMI)", "category": "工业", "type": "multi_line", "labels": mfg["labels"], "baseline": 50, "series": [{"name": "制造业", "color": "#3b82f6", "data": mfg["data"]}, {"name": "非制造业", "color": "#f59e0b", "data": non_mfg["data"]}]}
        else:
            raise ValueError("数据解析为空")
    except Exception as e: 
        print(f"PMI失败: {e}")
        if "pmi" in old_charts:
            new_charts["pmi"] = old_charts["pmi"]
            print("    [兜底] 已恢复历史 PMI 数据")
    time.sleep(1)
    
    # 5. 海关进出口
    print("[信息] 抓取 海关进出口增减情况 ...")
    try:
        df_hgjck = ak.macro_china_customs_trade()
        exp = extract_series(df_hgjck, "月份", "当月出口额-金额")
        imp = extract_series(df_hgjck, "月份", "当月进口额-金额")
        if exp and imp:
            new_charts["trade_amount"] = {"name": "海关进出口当月金额 (亿美元)", "category": "外贸", "type": "multi_line", "labels": exp["labels"], "series": [{"name": "出口额", "color": "#ef4444", "data": exp["data"]}, {"name": "进口额", "color": "#3b82f6", "data": imp["data"]}]}
        else:
            raise ValueError("数据解析为空")
    except Exception as e: 
        print(f"海关进出口失败: {e}")
        if "trade_amount" in old_charts:
            new_charts["trade_amount"] = old_charts["trade_amount"]
            print("    [兜底] 已恢复历史 海关进出口 数据")
    time.sleep(1)

    # 6. 国债收益率（中/美 2Y + 10Y 四条线）
    print("[信息] 抓取 中美国债收益率 (2Y / 10Y) ...")
    try:
        df_bond = ak.bond_zh_us_yield_em()
        # 表里还有「10年-2年」利差列，必须排除，否则会误匹配
        col_cn10 = next((c for c in df_bond.columns if "中国" in c and "10年" in c and "-" not in c), None)
        col_cn2  = next((c for c in df_bond.columns if "中国" in c and "2年" in c and "10年" not in c), None)
        col_us10 = next((c for c in df_bond.columns if "美国" in c and "10年" in c and "-" not in c), None)
        col_us2  = next((c for c in df_bond.columns if "美国" in c and "2年" in c and "10年" not in c), None)
        cols = [col_cn10, col_cn2, col_us10, col_us2]
        if all(cols):
            monthly, labels = resample_monthly(df_bond, "日期", cols, target_len=60)
            if monthly is not None:
                new_charts["bond_yield"] = {
                    "name": "中美国债收益率 (2Y / 10Y)",
                    "category": "大类资产",
                    "type": "multi_line",
                    "labels": labels,
                    "series": [
                        {"name": "中国 10Y", "color": "#ef4444", "data": [round(float(v), 2) for v in monthly[col_cn10]]},
                        {"name": "中国 2Y",  "color": "#f97316", "data": [round(float(v), 2) for v in monthly[col_cn2]]},
                        {"name": "美国 10Y", "color": "#3b82f6", "data": [round(float(v), 2) for v in monthly[col_us10]]},
                        {"name": "美国 2Y",  "color": "#06b6d4", "data": [round(float(v), 2) for v in monthly[col_us2]]},
                    ],
                }
            else:
                raise ValueError("数据解析为空")
        else:
            raise ValueError(f"国债列名未匹配: {cols}")
    except Exception as e: 
        print(f"国债异常: {e}")
        if "bond_yield" in old_charts:
            new_charts["bond_yield"] = old_charts["bond_yield"]
            print("    [兜底] 已恢复历史 国债收益率 数据")
    time.sleep(1)

    # 7. 汇率
    print("[信息] 抓取 美元兑人民币汇率 ...")
    try:
        df_fx = ak.fx_central_parity_safe()
        col_date = next((c for c in df_fx.columns if "日期" in c), None)
        col_val = next((c for c in df_fx.columns if "美元" in c), None)
        if col_date and col_val:
            df_fx[col_val] = pd.to_numeric(df_fx[col_val], errors='coerce') / 100.0
            monthly, labels = resample_monthly(df_fx, col_date, [col_val], target_len=60)
            if monthly is not None:
                new_charts["exchange_rate"] = {"name": "美元兑人民币中间价", "category": "大类资产", "type": "line", "color": "#10b981", "labels": labels, "data": [round(float(v), 4) for v in monthly[col_val]]}
            else:
                raise ValueError("数据解析为空")
    except Exception as e: 
        print(f"汇率异常: {e}")
        if "exchange_rate" in old_charts:
            new_charts["exchange_rate"] = old_charts["exchange_rate"]
            print("    [兜底] 已恢复历史 汇率 数据")
    time.sleep(1)

    # 8. 沪深300 PE
    print("[信息] 抓取 沪深300 PE ...")
    try:
        df_pe = ak.stock_index_pe_lg(symbol="沪深300")
        col_date = next((c for c in df_pe.columns if "日期" in c), None)
        col_val = next((c for c in df_pe.columns if "滚动市盈率" in c or "等权静态市盈率" in c or "市盈率" in c), None)
        if col_date and col_val:
            monthly, labels = resample_monthly(df_pe, col_date, [col_val], target_len=60)
            if monthly is not None:
                new_charts["hs300_pe"] = {"name": "沪深300 滚动市盈率 (PE-TTM，近五年)", "category": "大类资产", "type": "line", "color": "#8b5cf6", "labels": labels, "data": [round(float(v), 2) for v in monthly[col_val]]}
            else:
                raise ValueError("数据解析为空")
    except Exception as e: 
        print(f"沪深300 PE异常: {e}")
        if "hs300_pe" in old_charts:
            new_charts["hs300_pe"] = old_charts["hs300_pe"]
            print("    [兜底] 已恢复历史 沪深300 PE 数据")
    time.sleep(1)

    # 9. 中证500 PE
    print("[信息] 抓取 中证500 PE ...")
    try:
        df_pe500 = ak.stock_index_pe_lg(symbol="中证500")
        col_date = next((c for c in df_pe500.columns if "日期" in c), None)
        col_val = next((c for c in df_pe500.columns if "滚动市盈率" in c or "等权静态市盈率" in c or "市盈率" in c), None)
        if col_date and col_val:
            monthly, labels = resample_monthly(df_pe500, col_date, [col_val], target_len=60)
            if monthly is not None:
                new_charts["zz500_pe"] = {"name": "中证500 滚动市盈率 (PE-TTM，近五年)", "category": "大类资产", "type": "line", "color": "#ec4899", "labels": labels, "data": [round(float(v), 2) for v in monthly[col_val]]}
            else:
                raise ValueError("数据解析为空")
    except Exception as e: 
        print(f"中证500 PE异常: {e}")
        if "zz500_pe" in old_charts:
            new_charts["zz500_pe"] = old_charts["zz500_pe"]
            print("    [兜底] 已恢复历史 中证500 PE 数据")
    time.sleep(1)

    # 10. 沪深两市两融余额
    print("[信息] 抓取 沪深两市两融余额 ...")
    try:
        df_sh = ak.stock_margin_sse_js()
        df_sz = ak.stock_margin_szse_js()
        
        def prep(df):
            df = df.copy()
            df['dt'] = pd.to_datetime(df['日期'], errors='coerce')
            df = df.dropna(subset=['dt'])
            col_total = next((c for c in df.columns if "融资融券余额" in c), None)
            col_rz = next((c for c in df.columns if "融资余额" in c), None)
            if not col_total or not col_rz:
                raise ValueError(f"找不到两融列名，实际列名: {df.columns.tolist()}")
            df[col_total] = pd.to_numeric(df[col_total], errors='coerce')
            df[col_rz] = pd.to_numeric(df[col_rz], errors='coerce')
            return df[['dt', col_total, col_rz]].set_index('dt')
        
        sh_clean = prep(df_sh)
        sz_clean = prep(df_sz)
        
        if sh_clean is not None and sz_clean is not None:
            merged = pd.concat([sh_clean, sz_clean]).groupby('dt').sum().sort_index()
            monthly = merged.resample('ME').last().dropna().tail(60)
            if not monthly.empty:
                labels = [d.strftime('%Y-%m') for d in monthly.index]
                col_total = [c for c in sh_clean.columns if "融资融券" in c][0]
                col_rz = [c for c in sh_clean.columns if "融资余额" in c][0]
                
                new_charts["margin_balance"] = {
                    "name": "沪深两市两融余额 (亿元)", "category": "大类资产", "type": "mixed", 
                    "labels": labels,
                    "bar_data": [round(float(v) / 100000000, 2) for v in monthly[col_total]],
                    "line_data": [round(float(v) / 100000000, 2) for v in monthly[col_rz]],
                    "bar_color": "#f43f5e", "line_color": "#3b82f6"
                }
            else:
                raise ValueError("数据为空")
    except Exception as e: 
        print(f"两融余额异常: {e}")
        if "margin_balance" in old_charts:
            new_charts["margin_balance"] = old_charts["margin_balance"]
            print("    [兜底] 已恢复历史 两融余额 数据")

    # 11. 黄金现货（上海金交所 Au99.99，元/克，近五年）
    print("[信息] 抓取 黄金现货 Au99.99 ...")
    gold_labels, gold_vals = None, None
    try:
        df_gold = ak.spot_hist_sge(symbol="Au99.99")
        monthly, labels = resample_monthly(df_gold, "date", ["close"], target_len=60)
        if monthly is not None and len(monthly) >= 12:
            gold_labels = labels
            gold_vals = [round(float(v), 2) for v in monthly["close"]]
            print(f"    黄金最新 {labels[-1]}：{gold_vals[-1]:.2f} 元/克，共 {len(gold_vals)} 个月")
        else:
            raise ValueError("数据解析为空")
    except Exception as e:
        print(f"黄金异常: {e}")
    if not gold_vals and "gold_price" in old_charts:
        old_gold = old_charts["gold_price"]
        gold_labels = old_gold.get("labels") or []
        if old_gold.get("series"):          # 兼容旧的「双轴」结构
            gold_vals = (old_gold["series"][0] or {}).get("data") or []
        else:
            gold_vals = old_gold.get("data") or []
        if gold_vals:
            print("    [兜底] 已恢复历史 黄金 数据")

    # 12. 美元指数 DXY：先试东财官方品种 100.UDI，失败再用 FRED 六个汇率合成，都失败则沿用旧数据
    print("[信息] 抓取 美元指数 DXY ...")
    dxy_labels, dxy_vals = None, None
    try:
        dxy_labels, dxy_vals = dxy_from_eastmoney()
        print(f"    [东财] 最新 {dxy_labels[-1]}：{dxy_vals[-1]:.2f}，共 {len(dxy_vals)} 个月")
    except Exception as e:
        print(f"  东财美元指数失败: {e}")
        try:
            dxy_labels, dxy_vals = dxy_from_fred()
            print(f"    [FRED 合成] 最新 {dxy_labels[-1]}：{dxy_vals[-1]:.2f}，共 {len(dxy_vals)} 个月")
        except Exception as e2:
            print(f"  美元指数异常: {e2}")
            old_gu = old_charts.get("gold_price") or {}
            if old_gu.get("type") == "dual_axis" and len(old_gu.get("series") or []) > 1:
                dxy_labels = old_gu.get("labels") or []
                dxy_vals = (old_gu["series"][1] or {}).get("data") or []
                if dxy_vals:
                    print("    [兜底] 已恢复历史 美元指数 数据")

    # 13. 组合成 黄金 + 美元指数 双轴图（黄金缺失时退回单线金价图）
    if gold_vals and dxy_vals:
        _m = dict(zip(dxy_labels or [], dxy_vals or []))
        new_charts["gold_price"] = {
            "name": "黄金 vs 美元指数 (近五年)",
            "category": "大类资产",
            "type": "dual_axis",
            "left_title": "元/克",
            "right_title": "DXY",
            "labels": gold_labels,
            "series": [
                {"name": "黄金 Au99.99", "color": "#d4a017", "axis": "left", "data": gold_vals},
                {"name": "美元指数 DXY", "color": "#8b5cf6", "axis": "right", "data": [_m.get(l) for l in gold_labels]},
            ],
        }
        print("    [完成] 黄金 + 美元指数 已合并为一张双轴图")
    elif gold_vals:
        new_charts["gold_price"] = {
            "name": "黄金现货 Au99.99 (元/克，近五年)",
            "category": "大类资产",
            "type": "line",
            "color": "#d4a017",
            "labels": gold_labels,
            "data": gold_vals,
        }
        print("    [提示] 美元指数未取到，本图仅展示黄金")
    elif "gold_price" in old_charts:
        new_charts["gold_price"] = old_charts["gold_price"]
        print("    [兜底] 已恢复历史 黄金 数据")

    # 14. 居民端：社零当月（柱，左轴）+ 社零当月同比（线，右轴）；消费者信心另作一张
    print("[信息] 抓取 社会消费品零售总额 + 消费者信心指数 ...")
    ret_labels, ret_vals, ret_yoy, conf_labels, conf_vals = [], [], [], [], []
    try:
        df_ret = ak.macro_china_consumer_goods_retail()
        ret_labels, ret_vals = monthly_by_ym(df_ret, "月份", "当月", target_len=60)
        yoy_map = dict(zip(*monthly_by_ym(df_ret, "月份", "同比增长", target_len=240)))
        ret_yoy = [yoy_map.get(l) for l in ret_labels]
        print(f"    [成功] 社零 {len(ret_vals)} 个月，最新 {ret_labels[-1]}：{ret_vals[-1]} 亿元，同比 {ret_yoy[-1]}%")
    except Exception as e:
        print(f"  [失败] 社零: {e}")
    try:
        df_conf = ak.macro_china_consumer_confidence()
        conf_col = [c for c in df_conf.columns if "消费者信心指数" in c and "指数值" in c][0]
        conf_labels, conf_vals = monthly_by_ym(df_conf, "月份", conf_col, target_len=60)
        print(f"    [成功] 消费者信心 {len(conf_labels)} 个月，最新 {conf_labels[-1]}：{conf_vals[-1]}")
    except Exception as e:
        print(f"  [失败] 消费者信心: {e}")

    if ret_labels and ret_vals:
        new_charts["household_consume"] = {
            "name": "居民端：社零当月 + 当月同比 (近五年)",
            "category": "居民",
            "type": "dual_axis",
            "left_title": "社零当月（亿元）",
            "right_title": "当月同比（%）",
            "labels": ret_labels,
            "series": [
                {"name": "社零当月", "color": "#3b82f6", "axis": "left", "type": "bar", "data": ret_vals},
                {"name": "社零当月同比", "color": "#ef4444", "axis": "right", "data": ret_yoy},
            ],
        }
        print("    [完成] 社零当月 + 当月同比 一张图")
    elif "household_consume" in old_charts:
        new_charts["household_consume"] = old_charts["household_consume"]
        print("    [兜底] 已恢复历史 居民消费 数据")

    if conf_labels and conf_vals:
        new_charts["consumer_confidence"] = {
            "name": "消费者信心指数 (近五年)",
            "category": "居民",
            "type": "line",
            "color": "#ef4444",
            "baseline": 100,
            "baseline_label": "100 景气分界",
            "labels": conf_labels,
            "data": conf_vals,
        }
        print("    [完成] 消费者信心指数 单图")
    elif "consumer_confidence" in old_charts:
        new_charts["consumer_confidence"] = old_charts["consumer_confidence"]
        print("    [兜底] 已恢复历史 消费者信心 数据")
    time.sleep(1)

    # 15. 财政：财政收入当月（柱，左轴）+ 财政收入累计同比 / 税收累计同比（线，右轴）
    print("[信息] 抓取 财政收入 + 税收收入 ...")
    fs_labels, fs_vals, fs_yoy, tax_map = [], [], [], {}
    try:
        df_fs = ak.macro_china_fiscal_revenue()
        fs_labels, fs_vals = monthly_by_ym(df_fs, "月份", "当月", target_len=60)
        yoy_col = [c for c in df_fs.columns if "累计-同比增长" in c][0]
        _, fs_yoy = monthly_by_ym(df_fs, "月份", yoy_col, target_len=60)
        print(f"    [成功] 财政收入 {len(fs_vals)} 个月，最新 {fs_labels[-1]}：当月 {fs_vals[-1]} 亿元，累计同比 {fs_yoy[-1]}%")
    except Exception as e:
        print(f"  [失败] 财政收入: {e}")
    try:
        df_tax = ak.macro_china_national_tax_receipts()
        tax_col = [c for c in df_tax.columns if "较上年同期" in c][0]
        tax_labels, tax_vals = monthly_by_ym(df_tax, "季度", tax_col, target_len=60)
        tax_map = dict(zip(tax_labels, tax_vals))
        print(f"    [成功] 税收收入(季度) {len(tax_map)} 期，最新 {tax_labels[-1]}：累计同比 {tax_vals[-1]}%")
    except Exception as e:
        print(f"  [失败] 税收收入: {e}")

    if fs_labels and fs_vals:
        series = [{"name": "财政收入当月", "color": "#0ea5e9", "axis": "left", "type": "bar", "data": fs_vals},
                  {"name": "财政收入累计同比", "color": "#f59e0b", "axis": "right", "type": "line", "data": fs_yoy}]
        if tax_map:
            series.append({"name": "税收累计同比", "color": "#10b981", "axis": "right", "type": "line",
                           "data": [tax_map.get(l) for l in fs_labels]})
        new_charts["fiscal"] = {
            "name": "财政：收入当月 vs 累计同比 (近五年)",
            "category": "财政",
            "type": "dual_axis",
            "left_title": "当月收入（亿元）",
            "right_title": "累计同比（%）",
            "labels": fs_labels,
            "series": series,
        }
        print("    [完成] 财政收入 + 税收 已合并为一张双轴图")
    elif "fiscal" in old_charts:
        new_charts["fiscal"] = old_charts["fiscal"]
        print("    [兜底] 已恢复历史 财政 数据")
    time.sleep(1)

    # 16. 财政收支累计同比（收入 vs 支出）：首次全量抓财政部，之后只增量
    print("[信息] 抓取 财政收支（财政部月度，收入 vs 支出）...")
    old_fb = old_charts.get("fiscal_yoy") or {}
    old_map = {}
    try:
        for i, ym in enumerate(old_fb.get("labels") or []):
            old_map[ym] = (old_fb["series"][0]["data"][i], old_fb["series"][1]["data"][i])
    except Exception:
        old_map = {}
    need_full = len(old_map) < 40
    rows_fb = []
    try:
        rows_fb = mof_fiscal_rows(max_pages=15 if need_full else 2, max_articles=None if need_full else 5)
        print(f"    [成功] 财政部本期解析 {len(rows_fb)} 期（{'全量' if need_full else '增量'}）")
    except Exception as e:
        print(f"  [失败] 财政部抓取: {e}")

    merged = dict(old_map)
    for r in rows_fb:
        merged[r["ym"]] = (round(r["rev_yoy"], 2), round(r["exp_yoy"], 2))

    if merged:
        labels = sorted(merged)[-60:]
        new_charts["fiscal_yoy"] = {
            "name": "财政收支累计同比：收入 vs 支出 (近五年)",
            "category": "财政",
            "type": "multi_line",
            "labels": labels,
            "series": [
                {"name": "财政收入累计同比", "color": "#0ea5e9", "data": [merged[l][0] for l in labels]},
                {"name": "财政支出累计同比", "color": "#ef4444", "data": [merged[l][1] for l in labels]},
            ],
        }
        print(f"    [完成] 财政收支同比图，{len(labels)} 个月（{labels[0]} → {labels[-1]}）")
    else:
        print("    [提示] 财政收支未取到，跳过")
    time.sleep(1)

    # 17. 人民币存款余额（住户 / 各项）+ 人民币贷款余额 + 存贷比
    #     三者统一走同花顺人民币口径，配对比率才干净；只增不减，逐月累积历史
    print("[信息] 抓取 人民币存款余额 / 贷款余额 / 存贷比 ...")
    old_dep = old_charts.get("deposit", {})
    old_dep_labels = old_dep.get("labels", [])
    old_dep_series = {s.get("name"): (s.get("data") or []) for s in old_dep.get("series", [])}
    # 只继承「住户存款余额」的历史；旧的「本外币存款余额」是另一口径，不能混用
    old_house_map = {l: v for l, v in zip(old_dep_labels, old_dep_series.get("住户存款余额", [])) if v is not None}
    old_bal_map = {l: v for l, v in zip(old_dep_labels, old_dep_series.get("各项存款余额", [])) if v is not None}
    old_loan_map = {l: v for l, v in zip(old_dep_labels, old_dep_series.get("人民币贷款余额", [])) if v is not None}

    dep_map, house_map, loan_map = {}, {}, {}
    try:
        df_d = ths_rmb_deposit_all()
        d_lab, d_val = monthly_by_ym(df_d, "月份", "各项存款", target_len=30)
        dep_map = {l: round(v / 10000, 2) for l, v in zip(d_lab, d_val)}
        h_lab, h_val = monthly_by_ym(df_d, "月份", "住户存款", target_len=30)
        house_map = {l: round(v / 10000, 2) for l, v in zip(h_lab, h_val)}
        print(f"    [成功] 各项存款 {len(dep_map)} 个月，最新 {d_lab[-1]}：{dep_map[d_lab[-1]]} 万亿元；住户存款 {len(house_map)} 个月")
    except Exception as e:
        print(f"  [失败] 人民币存款余额: {e}")
    try:
        df_l = ths_rmb_loan_balance()
        l_lab, l_val = monthly_by_ym(df_l, "月份", "贷款余额", target_len=30)
        loan_map = {l: round(v / 10000, 2) for l, v in zip(l_lab, l_val)}
        print(f"    [成功] 贷款余额 {len(loan_map)} 个月，最新 {l_lab[-1]}：{loan_map[l_lab[-1]]} 万亿元")
    except Exception as e:
        print(f"  [失败] 人民币贷款余额: {e}")

    if dep_map and loan_map:
        labels, cols = merge_by_month(old_bal_map, dep_map, old_house_map, house_map, old_loan_map, loan_map)
        # cols 顺序：旧各项、新各项、旧住户、新住户、旧贷款、新贷款 —— 后面的覆盖前面的
        def _pick(*arrs):
            out = []
            for i in range(len(labels)):
                val = None
                for a in arrs:
                    if a[i] is not None:
                        val = a[i]
                out.append(val)
            return out

        dep_bal = _pick(cols[0], cols[1])
        house = _pick(cols[2], cols[3])
        loan_bal = _pick(cols[4], cols[5])
        ratio = [round(a / b * 100, 1) if (a is not None and b) else None for a, b in zip(loan_bal, dep_bal)]

        # 历史里可能残留只有住户存款、没有各项存款/贷款余额的最早月份，
        # 去掉开头缺值的月份，保证三张图起点一致、存贷比首点不为空
        while labels and (dep_bal[0] is None or loan_bal[0] is None):
            labels.pop(0)
            dep_bal.pop(0)
            house.pop(0)
            loan_bal.pop(0)
            ratio.pop(0)

        new_charts["deposit"] = {
            "name": "存款余额：住户 vs 各项（万亿元，人民币）",
            "category": "货币",
            "type": "multi_line",
            "labels": labels,
            "series": [
                {"name": "住户存款余额", "color": "#ef4444", "data": house},
                {"name": "各项存款余额", "color": "#3b82f6", "data": dep_bal},
            ],
            "note": f"{labels[-1]}：住户 {house[-1]} / 各项 {dep_bal[-1]}",
        }
        new_charts["loan_balance"] = {
            "name": "存贷款余额：存款 vs 贷款（万亿元，人民币）",
            "category": "货币",
            "type": "multi_line",
            "labels": labels,
            "series": [
                {"name": "人民币存款余额", "color": "#3b82f6", "data": dep_bal},
                {"name": "人民币贷款余额", "color": "#f59e0b", "data": loan_bal},
            ],
            "note": f"{labels[-1]}：{dep_bal[-1]} / {loan_bal[-1]}",
        }
        last_ratio = next((v for v in reversed(ratio) if v is not None), None)
        new_charts["loan_deposit_ratio"] = {
            "name": "存贷比：贷款 ÷ 存款（%）",
            "category": "货币",
            "type": "line",
            "color": "#8b5cf6",
            "labels": labels,
            "data": ratio,
            "note": f"{labels[-1]}：{last_ratio}%",
        }
        first_ratio = next((v for v in ratio if v is not None), None)
        print(f"    [完成] 存款/贷款/存贷比 各 {len(labels)} 个月（{labels[0]} → {labels[-1]}），"
              f"存贷比 {first_ratio}% → {last_ratio}%")
    else:
        for k in ("deposit", "loan_balance", "loan_deposit_ratio"):
            if k in old_charts:
                new_charts[k] = old_charts[k]
        print("    [兜底] 存款/贷款数据未取到，沿用历史")

    os.makedirs("data", exist_ok=True)
    with open("data/macro.json", "w", encoding="utf-8") as f:
        json.dump(macro_data, f, ensure_ascii=False, indent=2)
    print(f"宏观数据完成，共 {len(new_charts)} 个图表（含兜底恢复）。")

    # 利率传导链（写 data/rate_chain.json，供「📉 利率传导」子页使用）
    try:
        fetch_rate_chain()
    except Exception as e:
        print(f"[警告] 利率传导链抓取失败，页面沿用上次读数：{e}")

if __name__ == "__main__":
    main()
