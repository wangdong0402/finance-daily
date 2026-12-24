# -*- coding: utf-8 -*-
"""
市场情绪数据抓取
----------------
产出三个文件：
  data/sentiment.json          原有：同花顺 5/10/20 日行业资金流（结构不变）
                              新增：today 快照（涨跌家数 / 涨跌停 / 炸板）
  data/sentiment_history.json  新增：每个交易日一条收盘记录，用于画趋势
  data/fundflow.json           新增：主力资金流 + 两融融资余额，用于资金面

口径约定：
  涨停 / 跌停 / 炸板 一律用东方财富三个池子的家数（不含北交所），
  保证趋势图和今日卡片是同一把尺子。
  上涨 / 下跌家数只有乐咕（stock_market_activity_legu）能给，它含北交所，
  这一项单独标注来源，不做混用。

历史写入规则：
  一天跑三次（07:15 / 12:30 / 20:45），只有收盘后才写历史，
  盘前和盘中只刷新 sentiment.json 里的 today，避免把半场数据当成全天。
  首次运行时自动回补东财池子还能查到的最近交易日（约 12~15 天）。
"""

import akshare as ak
import json
import os
import time
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone

BJ = timezone(timedelta(hours=8))          # 北京时间，全站统一
DATA_DIR = "data"
SENTIMENT_FILE = os.path.join(DATA_DIR, "sentiment.json")
HISTORY_FILE = os.path.join(DATA_DIR, "sentiment_history.json")
FUNDFLOW_FILE = os.path.join(DATA_DIR, "fundflow.json")

BACKFILL_MAX = 25       # 往回收多少个交易日
BACKFILL_PER_RUN = 8    # 每次运行最多补几天，避免一次打太多请求被东财限流
FUNDFLOW_DAYS = 60      # 资金面保留多少个交易日


# ---------------------------------------------------------------- 工具

def now_bj():
    return datetime.now(BJ)


def session_of(dt):
    """判断当前处于交易的哪个阶段"""
    if dt.weekday() >= 5:                      # 周六周日
        return "closed"
    hm = dt.hour * 100 + dt.minute
    if hm < 915:
        return "closed"                        # 还没开盘
    if hm < 930:
        return "pre"                           # 集合竞价
    if 930 <= hm <= 1130:
        return "intraday"
    if 1130 < hm < 1300:
        return "noon"
    if 1300 <= hm <= 1500:
        return "intraday"
    return "close"                             # 15:00 之后


def load_json(path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


# ---------------------------------------------------------------- 原有：行业资金流

def _pct(v):
    """同花顺的涨跌幅是 '8.16%' 这种字符串，剥掉百分号"""
    if v is None:
        return 0.0
    try:
        return round(float(str(v).replace("%", "").strip()), 2)
    except Exception:
        return 0.0


def fetch_ths_sector_flow(symbol):
    """获取同花顺行业资金流排行

    注意：5/10/20 日排行接口的涨跌幅列叫「阶段涨跌幅」（值是 '8.16%' 字符串），
    只有「即时」那个接口才叫「行业-涨跌幅」。以前固定读后者，导致页面上
    每个行业的涨跌幅恒为 +0.00%。这里两种列名都兼容。
    """
    try:
        df = ak.stock_fund_flow_industry_ths(symbol=symbol)
        if "净额" in df.columns:
            df = df.sort_values(by="净额", ascending=False)

        if "阶段涨跌幅" in df.columns:
            chg_col = "阶段涨跌幅"
        elif "行业-涨跌幅" in df.columns:
            chg_col = "行业-涨跌幅"
        else:
            chg_col = None
            print(f"[警告] {symbol} 没有涨跌幅列：{list(df.columns)}")

        def _row(r):
            return {
                "name": str(r.get("行业", "")),
                "change": _pct(r.get(chg_col)) if chg_col else 0.0,
                "main_net": round(float(r.get("净额", 0) or 0), 2),
            }

        inflow = [_row(r) for _, r in df.head(10).iterrows()]
        outflow = [_row(r) for _, r in df.tail(10).iloc[::-1].iterrows()]
        print(f"[成功] {symbol}: 流入 {len(inflow)} 条，流出 {len(outflow)} 条，"
              f"涨跌幅列={chg_col}")
        return inflow, outflow
    except Exception as e:
        print(f"[警告] {symbol} 接口异常: {e}")
        return [], []


# ---------------------------------------------------------------- 涨跌家数

def fetch_market_activity():
    """乐咕乐股：上涨 / 下跌 / 平盘 / 停牌家数（含北交所，只有当日）"""
    try:
        df = ak.stock_market_activity_legu()
        kv = dict(zip(df["item"].astype(str), df["value"]))
        out = {}
        for k, key in [("上涨", "up"), ("下跌", "down"), ("平盘", "flat"),
                       ("停牌", "suspend"), ("涨停", "zt_all"), ("跌停", "dt_all"),
                       ("真实涨停", "zt_real"), ("真实跌停", "dt_real"),
                       ("活跃度", "activity"), ("统计日期", "stat_date")]:
            if k in kv:
                out[key] = kv[k]
        print(f"[成功] 涨跌家数: 上涨 {out.get('up')} / 下跌 {out.get('down')}")
        return out
    except Exception as e:
        print(f"[警告] 涨跌家数接口异常: {e}")
        return {}


# ---------------------------------------------------------------- 东财三池

def _pool_count(fn, date_str):
    """返回池子家数；接口异常返回 None"""
    try:
        df = fn(date=date_str)
        if df is None:
            return None
        return int(len(df))
    except Exception as e:
        print(f"  [池子异常] {date_str}: {str(e)[:80]}")
        return None


def fetch_pools(date_str):
    """涨停池 / 跌停池 / 炸板池家数，口径统一（不含北交所）

    东财对短时间密集请求会限流，三个池子之间留足间隔；
    涨停池拿不到就直接返回，不再浪费后面两个请求。
    """
    zt = _pool_count(ak.stock_zt_pool_em, date_str)
    if zt is None:
        return None, None, None
    time.sleep(1.5)
    dt = _pool_count(ak.stock_zt_pool_dtgc_em, date_str)
    time.sleep(1.5)
    zb = _pool_count(ak.stock_zt_pool_zbgc_em, date_str)
    time.sleep(1.5)
    return zt, dt, zb


def zt_streak(date_str):
    """当日最高连板数，取涨停池的『连板数』列"""
    try:
        df = ak.stock_zt_pool_em(date=date_str)
        if df is None or len(df) == 0 or "连板数" not in df.columns:
            return None
        return int(df["连板数"].max())
    except Exception:
        return None


def zb_rate(zt, zb):
    """炸板率 = 炸板 ÷（涨停 + 炸板）"""
    if zt is None or zb is None:
        return None
    total = zt + zb
    if total <= 0:
        return None
    return round(zb / total * 100, 1)


# ---------------------------------------------------------------- 交易日

def recent_trade_dates(n):
    """最近 n 个已经结束的交易日（不含今天）"""
    try:
        df = ak.calendar_trade_date_hist_sina()
        dates = [str(x)[:10] for x in df["trade_date"].tolist()]
        today = now_bj().strftime("%Y-%m-%d")
        past = [d for d in dates if d < today]
        return past[-n:]
    except Exception as e:
        print(f"[警告] 交易日历异常，改用工作日估算: {e}")
        out, d = [], now_bj() - timedelta(days=1)
        while len(out) < n:
            if d.weekday() < 5:
                out.append(d.strftime("%Y-%m-%d"))
            d -= timedelta(days=1)
        return list(reversed(out))


# ---------------------------------------------------------------- 历史文件

def build_history(today_dt, today_record=None):
    """读取历史，补齐缺口，收盘后写入当天记录

    补齐是增量的：只补最近 BACKFILL_MAX 个交易日里还缺的日期，
    并且记住已知最早有数据的日期（earliest），下次不再往前空探，
    避免每次运行都白跑十几个查不到的死日期把东财惹毛。
    """
    hist = load_json(HISTORY_FILE, {"updated": "", "days": []})
    days = {d["date"]: d for d in hist.get("days", []) if d.get("date")}
    # 已有历史时用最早那条兜底，避免每次运行都去探早已查不到的日期
    earliest = hist.get("earliest") or (min(days) if days else "")

    today_str = today_dt.strftime("%Y-%m-%d")
    is_new = len(days) == 0

    # 1) 补齐缺口
    probe = recent_trade_dates(BACKFILL_MAX)
    if earliest:
        probe = [d for d in probe if d >= earliest]

    missing = [d for d in probe if d not in days]
    if len(missing) > BACKFILL_PER_RUN:
        print(f"[补齐] 缺 {len(missing)} 天，本次先补 {BACKFILL_PER_RUN} 天，剩下的下次自动继续")
        missing = missing[:BACKFILL_PER_RUN]
    if missing:
        print(f"[补齐] 待补 {len(missing)} 天：{missing[0]} ~ {missing[-1]}")
        fail_streak = 0
        for d in missing:
            zt, dtc, zb = fetch_pools(d.replace("-", ""))
            if zt is None:
                print(f"  [失败] {d} 请求异常，本次停止补齐，下次再试")
                break
            if zt == 0:
                print(f"  [无数据] {d} 池子已清理")
                fail_streak += 1
                # 首次探测时，连续 3 个空日期说明再往前就没有了
                if is_new and fail_streak >= 3:
                    print("  [探测] 连续无数据，停止往前找")
                    break
                continue
            fail_streak = 0
            days[d] = {
                "date": d, "zt": zt, "dt": dtc if dtc is not None else 0,
                "zb": zb if zb is not None else 0,
                "zb_rate": zb_rate(zt, zb),
                "streak": None, "up": None, "down": None,
            }
            if not earliest or d < earliest:
                earliest = d
            print(f"  [补齐] {d} 涨停 {zt} 跌停 {dtc} 炸板 {zb}")

    # 2) 收盘后写入/覆盖当天
    if today_record:
        days[today_str] = today_record
        if not earliest or today_str < earliest:
            earliest = today_str
        print(f"[历史] 写入 {today_str}: 涨停 {today_record.get('zt')} "
              f"跌停 {today_record.get('dt')} 上涨 {today_record.get('up')}")

    ordered = sorted(days.values(), key=lambda x: x["date"])

    # 3) 普涨记录（上涨家数 >= 3000）
    window = ordered[-30:]
    hot = [{"date": d["date"], "up": d["up"]}
           for d in window if (d.get("up") or 0) >= 3000]
    hot.reverse()

    out = {
        "updated": today_dt.strftime("%Y-%m-%d %H:%M"),
        "earliest": earliest or (ordered[0]["date"] if ordered else ""),
        "days": ordered,
        "hot_days": hot,
    }
    save_json(HISTORY_FILE, out)
    print(f"[历史] 共 {len(ordered)} 天，普涨 {len(hot)} 次")
    return out


# ---------------------------------------------------------------- 资金面

def _is_rate_limited(msg):
    """东财限流的几种典型报错"""
    keys = ("限流", "断开", "RemoteDisconnected", "Max retries", "Connection aborted")
    return any(k in msg for k in keys)


def _retry(fn, tries=2, wait=45, label=""):
    """失败后等一会再试一次，东财限流多为短时的"""
    last = None
    for k in range(tries):
        try:
            return fn()
        except Exception as e:
            last = e
            msg = str(e)
            if _is_rate_limited(msg):
                print(f"[重试] {label} 被限流，第 {k + 1}/{tries} 次")
            else:
                print(f"[重试] {label} 异常（第 {k + 1}/{tries} 次）：{msg[:120]}")
            if k < tries - 1:
                time.sleep(wait)
    raise last


def fetch_fundflow():
    """两融融资余额 + 主力资金净流入，各取最近 FUNDFLOW_DAYS 个交易日

    两融走东财数据中心，比较稳，先跑；
    主力资金流走 push2 行情服务器，容易被限流，放后面并重试一次。
    任何一路失败都沿用上次文件里的序列，绝不把已有数据覆盖成空。
    """
    result = {"updated": now_bj().strftime("%Y-%m-%d %H:%M"),
              "main": {"labels": [], "values": []},
              "margin": {"labels": [], "values": []}}
    old = load_json(FUNDFLOW_FILE, {})

    # --- 两融融资余额（亿元）
    def _margin():
        df = ak.stock_margin_account_info()
        df = df[df["融资余额"].notna()].tail(FUNDFLOW_DAYS)
        labels = [str(r["日期"])[:10] for _, r in df.iterrows()]
        values = [round(float(r["融资余额"]), 0) for _, r in df.iterrows()]
        return labels, values

    try:
        labels, values = _retry(_margin, tries=2, wait=30, label="两融余额")
        result["margin"] = {"labels": labels, "values": values}
        if len(values) >= 2:
            result["margin"]["diff"] = round(values[-1] - values[-2], 0)
            result["margin"]["last"] = values[-1]
        print(f"[成功] 融资余额 {len(labels)} 天，最新 {labels[-1]} {values[-1]} 亿")
    except Exception as e:
        print(f"[警告] 两融余额异常: {str(e)[:120]}")

    # --- 主力资金净流入（亿元）
    def _main():
        try:
            df = ak.stock_fund_flow_market_em()      # akshare >= 1.20.45
        except AttributeError:
            df = ak.stock_market_fund_flow()         # 旧版接口名
        df = df.tail(FUNDFLOW_DAYS)
        labels = [str(r["日期"])[:10] for _, r in df.iterrows()]
        values = [round(float(r["主力净流入-净额"]) / 1e8, 1) for _, r in df.iterrows()]
        return labels, values

    try:
        labels, values = _retry(_main, tries=2, wait=45, label="主力资金流")
        result["main"] = {"labels": labels, "values": values}
        print(f"[成功] 主力资金流 {len(labels)} 天，最新 {labels[-1]} {values[-1]} 亿")
    except Exception as e:
        msg = str(e)
        if _is_rate_limited(msg):
            print("[警告] 主力资金流被东财限流，本次未取到（不影响页面，沿用上次曲线）")
        else:
            print(f"[警告] 主力资金流异常: {msg[:120]}")

    # 失败的那块沿用上次，别把好数据冲掉
    for key, label in (("main", "主力资金流"), ("margin", "两融余额")):
        if not result[key]["values"] and old.get(key, {}).get("values"):
            result[key] = old[key]
            print(f"[保留] {label} 沿用上次数据（{old.get('updated', '')}）")

    if not result["main"]["values"] and not result["margin"]["values"]:
        print("[跳过] 资金面两路数据都为空，不覆盖已有文件")
        return result

    save_json(FUNDFLOW_FILE, result)
    return result


# ---------------------------------------------------------------- 宽基 ETF 份额
# 国家队（中央汇金、证金）没有每日披露买卖的义务，只看得到年报/半年报里的持仓，滞后 1~3 个月。
# 市场通用做法是看宽基 ETF 的份额变化：汇金入场主要走申购沪深300/上证50 这类宽基 ETF 的通道
# （2024 年 2 月、9 月都是），单只 ETF 单日几十亿份的净申购，散户和普通机构做不到。
# 所以这里跟的是「代理指标」，不是国家队持仓本身，页面文案必须写清楚。
#
# 数据源：上交所《ETF 规模》表，可按日期查任意历史交易日的全部沪市 ETF 份额。
# 深交所同类接口没有日期参数（只能取最新），补不了历史，所以 6 只全选沪市标的。
# 注：创业板 ETF（159915）在深市，取不到历史份额，因此不纳入。
ETF_FILE = "data/etf_share.json"
ETF_LIST = [
    ("510300", "沪深300", "沪深300ETF华泰柏瑞"),
    ("510050", "上证50", "上证50ETF华夏"),
    ("510500", "中证500", "中证500ETF南方"),
    ("512100", "中证1000", "中证1000ETF南方"),
    ("588000", "科创50", "科创50ETF华夏"),
    ("512880", "证券", "证券ETF国泰"),
]
ETF_KEEP = 300          # 本地最多保留多少个交易日（约 14 个月）
ETF_BOOTSTRAP = 245     # 首次抓取回溯的交易日数（约一年）
ETF_GAP_MAX = 12        # 日常运行时最多向前补几天缺口
ETF_WORKERS = 5         # 上交所单次请求要 10~16 秒，必须并发，否则一年要跑一小时


def _sse_etf_shares(date_str):
    """取上交所某日的 ETF 份额，返回 ({代码: 亿份}, 实际统计日期)。取不到返回 (None, None)。

    非交易日调用会返回上一交易日的数据，所以用返回里的「统计日期」做键，重复的自动覆盖。"""
    df = ak.fund_etf_scale_sse(date=date_str)
    if df is None or not len(df) or "基金份额" not in getattr(df, "columns", []):
        return None, None
    stat = date_str
    if "统计日期" in df.columns and len(df["统计日期"]):
        stat = str(df["统计日期"].iloc[0])[:10]
    want = {c for c, _, _ in ETF_LIST}
    out = {}
    for _, r in df.iterrows():
        c = str(r.get("基金代码", "")).strip()
        if c in want:
            try:
                out[c] = round(float(r["基金份额"]) / 1e8, 3)
            except Exception:
                pass
    return (out or None), stat


def fetch_etf_nav(codes):
    """取这几只 ETF 的单位净值历史，返回 {代码: {日期: 净值}}。失败返回空 dict，不影响份额。"""
    out = {}
    end = now_bj().strftime("%Y%m%d")
    start = (now_bj() - timedelta(days=520)).strftime("%Y%m%d")
    for c in codes:
        try:
            df = ak.fund_exchange_nav_hist_em(fund=c, start_date=start, end_date=end)
            out[c] = {str(r["净值日期"])[:10]: round(float(r["单位净值"]), 4)
                      for _, r in df.iterrows() if str(r.get("单位净值", "")).strip()}
        except Exception as e:
            print(f"[警告] {c} 净值取不到: {str(e)[:80]}")
        time.sleep(0.8)
    return out


def _fetch_etf_day(d):
    """抓一个交易日的 ETF 份额，失败重试一次。返回 (统计日期, {代码: 亿份})。"""
    for k in range(2):
        try:
            vals, stat = _sse_etf_shares(d.replace("-", ""))
            if vals:
                return stat, vals
        except Exception:
            pass
        if k == 0:
            time.sleep(3)
    return None, None


def fetch_etf_share():
    """宽基 ETF 份额：首次回溯约半年，之后每次只补缺口。

    任何失败都不覆盖已有数据；份额和净值分开存，前端用「份额 × 净值」折算规模。"""
    old = load_json(ETF_FILE, {})
    etfs = {}
    for code, short, name in ETF_LIST:
        src = (old.get("etfs") or {}).get(code) or {}
        etfs[code] = {"short": short, "name": name,
                      "shares": dict(src.get("shares") or {}),
                      "nav": dict(src.get("nav") or {})}

    have = set()
    for v in etfs.values():
        have |= set(v["shares"].keys())

    if not have:
        probe = recent_trade_dates(ETF_BOOTSTRAP)
        print(f"[信息] ETF 份额首次抓取，回溯 {len(probe)} 个交易日（约半年），并发 {ETF_WORKERS}")
    else:
        last = max(have)
        probe = [d for d in recent_trade_dates(ETF_GAP_MAX + 5) if d > last]
        print(f"[信息] ETF 份额已有 {len(have)} 天（截至 {last}），本次补 {len(probe)} 天")

    ok = fail = 0
    if probe:
        with ThreadPoolExecutor(max_workers=ETF_WORKERS) as ex:
            futs = {ex.submit(_fetch_etf_day, d): d for d in probe}
            for i, f in enumerate(as_completed(futs), 1):
                try:
                    stat, vals = f.result()
                except Exception:
                    stat, vals = None, None
                if stat and vals:
                    for c, v in vals.items():
                        if c in etfs:
                            etfs[c]["shares"][stat] = v
                    ok += 1
                else:
                    fail += 1
                if len(probe) > 20 and (i % 20 == 0 or i == len(probe)):
                    print(f"  进度 {i}/{len(probe)}，成功 {ok}、失败 {fail}")

    if ok == 0 and not have:
        print("[警告] ETF 份额首次抓取全部失败，不写文件")
        return None

    # 净值：每次全量刷新近 520 天，接口快且不漏
    navs = fetch_etf_nav([c for c, _, _ in ETF_LIST])
    for c, nd in navs.items():
        if c in etfs and nd:
            etfs[c]["nav"].update(nd)

    # 裁剪到最近 ETF_KEEP 个交易日
    alld = sorted({d for v in etfs.values() for d in v["shares"]})
    if len(alld) > ETF_KEEP:
        cut = alld[-ETF_KEEP]
        for v in etfs.values():
            v["shares"] = {k: x for k, x in v["shares"].items() if k >= cut}
            v["nav"] = {k: x for k, x in v["nav"].items() if k >= cut}
        alld = alld[-ETF_KEEP:]

    out = {"updated": now_bj().strftime("%Y-%m-%d %H:%M"), "etfs": etfs}
    save_json(ETF_FILE, out)
    print(f"[成功] ETF 份额 {len(alld)} 个交易日（{alld[0] if alld else '-'} → "
          f"{alld[-1] if alld else '-'}），本次新增 {ok} 天、失败 {fail} 天")
    return out


# ---------------------------------------------------------------- 主流程

def main():
    dt = now_bj()
    sess = session_of(dt)
    date_str = dt.strftime("%Y%m%d")
    date_dash = dt.strftime("%Y-%m-%d")
    print(f"[时间] 北京 {dt:%Y-%m-%d %H:%M}，阶段 {sess}，交易日 {date_str}")

    sentiment_data = {
        "updated": dt.strftime("%Y-%m-%d %H:%M"),
        "session": sess,
        "periods": {}
    }

    # 1) 行业资金流（原有逻辑，保持不动）
    for key, symbol in [("20d", "20日排行"), ("10d", "10日排行"), ("5d", "5日排行")]:
        in_data, out_data = fetch_ths_sector_flow(symbol)
        sentiment_data["periods"][key] = {"inflow": in_data, "outflow": out_data}
        time.sleep(1)

    # 2) 今日快照
    act = fetch_market_activity()
    today = {
        "date": date_dash,
        "session": sess,
        "up": act.get("up"),
        "down": act.get("down"),
        "flat": act.get("flat"),
        "suspend": act.get("suspend"),
        "zt_all": act.get("zt_all"),
        "dt_all": act.get("dt_all"),
        "zt_real": act.get("zt_real"),
        "dt_real": act.get("dt_real"),
        "activity": act.get("activity"),
        "source_note": "涨跌家数取自乐咕（含北交所）；涨停/跌停/炸板取自东财池子（不含北交所）",
    }

    # 只有开盘日才抓池子：非交易日三个池子都是空的
    if dt.weekday() < 5 and sess in ("intraday", "noon", "close"):
        zt, dtc, zb = fetch_pools(date_str)
        if zt is not None:
            today["zt"] = zt
            today["dt"] = dtc if dtc is not None else 0
            today["zb"] = zb if zb is not None else 0
            today["zb_rate"] = zb_rate(zt, zb)
            today["streak"] = zt_streak(date_str)
            print(f"[成功] 池子: 涨停 {zt} 跌停 {dtc} 炸板 {zb} "
                  f"炸板率 {today['zb_rate']}% 最高连板 {today['streak']}")

    sentiment_data["today"] = today

    # 同花顺整体失败时，行业资金流沿用上次，只刷新 today
    old = load_json(SENTIMENT_FILE, {})
    has_periods = any(sentiment_data["periods"][k]["inflow"] for k in sentiment_data["periods"])
    if not has_periods and old.get("periods"):
        sentiment_data["periods"] = old["periods"]
        print("[保留] 行业资金流本次为空，沿用上次数据")

    save_json(SENTIMENT_FILE, sentiment_data)
    print("情绪数据保存完成。")

    # 3) 历史：只有收盘那条才算数
    close_record = None
    if sess == "close" and today.get("zt") is not None:
        close_record = {
            "date": date_dash,
            "zt": today["zt"],
            "dt": today.get("dt", 0),
            "zb": today.get("zb", 0),
            "zb_rate": today.get("zb_rate"),
            "streak": today.get("streak"),
            "up": today.get("up"),
            "down": today.get("down"),
        }
    try:
        build_history(dt, close_record)
    except Exception:
        print("[错误] 历史生成失败：")
        traceback.print_exc()

    # 4) 资金面
    try:
        fetch_fundflow()
    except Exception:
        print("[错误] 资金面失败：")
        traceback.print_exc()

    # 5) 宽基 ETF 份额（国家队代理指标）
    try:
        fetch_etf_share()
    except Exception:
        print("[错误] ETF 份额失败：")
        traceback.print_exc()

    print("全部完成。")


if __name__ == "__main__":
    main()