import tkinter as tk
from tkinter import messagebox
from tkinter import ttk
from tkinter import Menu
import requests
import re
import threading
import time
from datetime import datetime, timedelta
import pytz
import yfinance as yf
from post_market_info import show_post_market_info
import ssl
import urllib3
from functools import lru_cache

ssl._create_default_https_context = ssl._create_unverified_context
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

# 停止更新的旗標
is_updating = False
update_thread = None  # 用來存儲更新的線程
update_event = threading.Event()  # 用來控制更新是否停止

global is_US_Stock

def get_yf_code(stock_code):
    if stock_code.isdigit():
        return stock_code + ".TW"
    return stock_code

def get_stock_name_from_cache(stock_code):
    try:
        stock_data = load_all_stock_data()
        for item in stock_data["twse"]:
            if item.get("Code") == stock_code:
                return item.get("Name", stock_code)
        for item in stock_data["tpex"]:
            if item.get("SecuritiesCompanyCode") == stock_code:
                return item.get("CompanyName", stock_code)
        for item in stock_data["tpee"]:
            if item.get("SecuritiesCompanyCode") == stock_code:
                return item.get("CompanyName", stock_code)
    except Exception:
        pass
    return stock_code

def get_tw_market_prefix(stock_code):
    """回傳 'tse'（上市）或 'otc'（上櫃），找不到回傳 None"""
    try:
        stock_data = load_all_stock_data()
        for item in stock_data["twse"]:
            if item.get("Code") == stock_code:
                return "tse"
        for item in stock_data["tpex"]:
            if item.get("SecuritiesCompanyCode") == stock_code:
                return "otc"
    except Exception:
        pass
    return None

def fetch_twse_realtime(stock_code):
    """
    呼叫 TWSE MIS 即時 API，回傳 (price, prev_close, volume_lots, stock_name)。
    盤前/停牌/查無資料時回傳 None。
    """
    prefix = get_tw_market_prefix(stock_code)
    if prefix is None:
        return None
    url = (f"https://mis.twse.com.tw/stock/api/getStockInfo.jsp"
           f"?ex_ch={prefix}_{stock_code}.tw&json=1&delay=0")
    headers = {"Referer": "https://mis.twse.com.tw/"}
    resp = requests.get(url, timeout=5, verify=False, headers=headers)
    msg = resp.json().get("msgArray", [])
    if not msg:
        return None
    item = msg[0]
    z = item.get("z", "-")   # 成交價
    y = item.get("y", "-")   # 昨收
    v = item.get("v", "0")   # 成交量（張）
    n = item.get("n", stock_code)
    if not z or z == "-" or not y or y == "-":
        return None
    price      = float(z)
    prev_close = float(y)
    volume     = int(float(v.replace(",", ""))) if v not in ("-", "") else 0
    return price, prev_close, volume, n.strip()

# 設置抓取股市資料的函數
def get_stock_info(stock_code, patterns=None):
    yf_code = get_yf_code(stock_code)
    is_tw_stock = yf_code.endswith(".TW")

    try:
        price = prev_close = None
        volume = 0
        used_twse_api = False
        stock_name = get_stock_name_from_cache(stock_code)

        if is_tw_stock:
            result = fetch_twse_realtime(stock_code)
            if result:
                price, prev_close, volume, stock_name = result
                used_twse_api = True

        if price is None:
            # 美股，或台股盤前/停牌/API 失敗 → fallback yfinance
            ticker = yf.Ticker(yf_code)
            fast_info = ticker.fast_info
            price      = fast_info.last_price
            prev_close = fast_info.previous_close
            if price is None or prev_close is None:
                raise ValueError("無法取得股價")
            volume = fast_info.last_volume or 0
            if not is_tw_stock and stock_name == stock_code:
                try:
                    info = ticker.info
                    stock_name = info.get("longName") or info.get("shortName", stock_code)
                except Exception:
                    pass

        change     = round(price - prev_close, 2)
        change_pct = round((change / prev_close) * 100, 2)

        if change > 0:
            price_color = "Red"
            change_str  = f"+{change}"
        elif change < 0:
            price_color = "Green"
            change_str  = str(change)
        else:
            price_color = "Black"
            change_str  = str(change)

        # TWSE API 的 volume 已是「張」；yfinance 的 volume 是「股」需 ÷1000
        if used_twse_api:
            volume_display = f"{volume:,}"
        elif is_tw_stock:
            volume_display = f"{volume // 1000:,}"
        else:
            volume_display = f"{volume:,}"

        price_label.config(text=f"目前股價: {price}", fg=price_color)
        change_label.config(text=f"漲跌幅: {change_str} ({change_pct}%)", fg=price_color)
        volume_label.config(text=f"成交量: {volume_display}", fg="DarkOrange")
        stock_code_label.config(text=f"股票名稱: {stock_name} ({stock_code})")

    except Exception as e:
        price_label.config(text="目前股價: 無法找到", fg="Black")
        change_label.config(text="漲跌幅: 無法找到", fg="Black")
        volume_label.config(text="成交量: 無法找到", fg="DarkOrange")
        stock_code_label.config(text=f"股票名稱: ({stock_code})")
        

# 快取 API 結果，避免每次呼叫都重新抓取
@lru_cache(maxsize=1)
def load_all_stock_data():
    urls = {
        "twse": "https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL",
        "tpex": "https://www.tpex.org.tw/openapi/v1/tpex_mainboard_quotes",
        "tpee": "https://www.tpex.org.tw/openapi/v1/tpex_esb_latest_statistics"
    }

    data = {}

    for key, url in urls.items():
        r = requests.get(url, verify=False)
        r.raise_for_status()
        data[key] = r.json()

    return data

def get_stock_code(User_input_code):

    if not User_input_code:
        return User_input_code

    # 一次抓取所有資料（已自動快取）
    stock_data = load_all_stock_data()

    # 上市
    for item in stock_data["twse"]:
        if item.get("Name") == User_input_code or item.get("Code") == User_input_code:
            return item["Code"]

    # 上櫃
    for item in stock_data["tpex"]:
        if item.get("CompanyName") == User_input_code or item.get("SecuritiesCompanyCode") == User_input_code:
            return item["SecuritiesCompanyCode"]

    # 興櫃
    for item in stock_data["tpee"]:
        if item.get("CompanyName") == User_input_code or item.get("SecuritiesCompanyCode") == User_input_code:
            return item["SecuritiesCompanyCode"]

    return User_input_code

#def get_stock_code(User_input_code):
    # 台灣證券交易所 API（上市股票）
    twse_url = "https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL"
    # 台灣櫃買中心 API（上櫃股票
    tpex_url = "https://www.tpex.org.tw/openapi/v1/tpex_mainboard_quotes"
    # 台灣櫃買中心 API（興櫃股票
    tpee_url = "https://www.tpex.org.tw/openapi/v1/tpex_esb_latest_statistics"

    # 取得上市股票資料
    twse_response = requests.get(twse_url, verify=False)
    twse_response.raise_for_status()
    twse_data = twse_response.json()

    # 取得上櫃股票資料
    tpex_response = requests.get(tpex_url, verify=False)
    tpex_response.raise_for_status()
    tpex_data = tpex_response.json()

    # 取得興櫃股票資料
    tpee_response = requests.get(tpee_url, verify=False)
    tpee_response.raise_for_status()
    tpee_data = tpee_response.json()

    if User_input_code == "":
        return User_input_code  # 如果未找到，返回 User_input_code
    # 查找股票代碼
    for item in twse_data:
        if item["Name"] == User_input_code or item["Code"] == User_input_code:
            return item["Code"]
    # 查找股票代碼
    for item in tpex_data:
        if item["CompanyName"] == User_input_code or item["SecuritiesCompanyCode"] == User_input_code:
            return item["SecuritiesCompanyCode"]
    # 查找股票代碼
    for item in tpee_data:
        if item["CompanyName"] == User_input_code or item["SecuritiesCompanyCode"] == User_input_code:
            return item["SecuritiesCompanyCode"]

    return User_input_code  # 如果未找到，返回 User_input_code

def fetch_data():
    global is_updating, update_thread, update_event

    update_event = threading.Event()
    update_thread = None
    User_input_code = stock_code_input.get()
    stock_code = get_stock_code(User_input_code)

    # 禁用按鈕防止重複點擊
    fetch_button.config(state=tk.DISABLED, text="補燃料...", fg="White", disabledforeground="White")

    is_updating = True
    update_event.clear()  # 重置事件

    # 啟動一個新線程來處理持續更新
    update_thread = threading.Thread(target=update_stock_data, args=(stock_code,))
    update_thread.daemon = True
    update_thread.start()
    
def getpattern():
        # 正則表達式
    patterns = {
        "price_max_up": r'class="Fz\(32px\) Fw\(b\) Lh\(1\) Mend\(16px\) C\(\#fff\) Px\(6px\) Py\(2px\) Bdrs\(4px\) Bgc\(\$c-trend-up\)">([^<]+)</span>',
        "price_max_down": r'class="Fz\(32px\) Fw\(b\) Lh\(1\) Mend\(16px\) C\(\#fff\) Px\(6px\) Py\(2px\) Bdrs\(4px\) Bgc\(\$c-trend-down\)">([^<]+)</span>',
        "price_up": r'class="Fz\(32px\) Fw\(b\) Lh\(1\) Mend\(16px\) D\(f\) Ai\(c\) C\(\$c-trend-up\)">([^<]+)</span>',
        "price_down": r'class="Fz\(32px\) Fw\(b\) Lh\(1\) Mend\(16px\) D\(f\) Ai\(c\) C\(\$c-trend-down\)">([^<]+)</span>',
        "price_no_change": r'class="Fz\(32px\) Fw\(b\) Lh\(1\) Mend\(16px\) D\(f\) Ai\(c\)">([^<]+)</span>',
        "US_price_up": r'class="Fz\(32px\) Fw\(b\) Lh\(1\) Mend\(4px\) D\(f\) Ai\(c\) C\(\$c-trend-up\)">([^<]+)</span>',
        "US_price_down": r'class="Fz\(32px\) Fw\(b\) Lh\(1\) Mend\(4px\) D\(f\) Ai\(c\) C\(\$c-trend-down\)">([^<]+)</span>',
        "US_price_no_change": r'class="Fz\(32px\) Fw\(b\) Lh\(1\) Mend\(4px\) D\(f\) Ai\(c\) C\(\$c-trend-up\)">([^<]+)</span>',
        "change_up": r'class="Jc\(fe\) Fz\(20px\) Lh\(1.2\) Fw\(b\) D\(f\) Ai\(c\) C\(\$c-trend-up\)">([^<]+)</span>',
        "change_down": r'class="Jc\(fe\) Fz\(20px\) Lh\(1.2\) Fw\(b\) D\(f\) Ai\(c\) C\(\$c-trend-down\)">([^<]+)</span>',
        "change_no_change": r'class="Jc\(fe\) Fz\(20px\) Lh\(1.2\) Fw\(b\) D\(f\) Ai\(c\)">([^<]+)</span>',
        "stock_name": r'class="C\(\$c-link-text\)[^"]*">([^<]+)</h1>',
        "volume": r'class="Fz\(16px\) C\(\$c-link-text\) Mb\(4px\)">([^<]+)</span>',
        "US_volume": r'class="Fw\(600\) Fz\(16px\)--mobile Fz\(14px\)">([^<]+)</span>',
        "change_value_up": r'class="Fw\(600\) Fz\(16px\)--mobile Fz\(14px\) D\(f\) Ai\(c\) C\(\$c-trend-up\)"><span class="Mend\(4px\) Bds\(s\)" style="border-color:transparent transparent #ff333a transparent;border-width:0 5px 7px 5px"></span>([^<]+)</span>',
        "change_value_down": r'<span class="Fw\(600\) Fz\(16px\)--mobile Fz\(14px\) D\(f\) Ai\(c\) C\(\$c-trend-down\)"><span class="Mend\(4px\) Bds\(s\)" style="border-color:#00ab5e transparent transparent transparent;border-width:7px 5px 0 5px"></span>([^<]+)</span>',
        "change_value_nochange": r'<span class="Fw\(600\) Fz\(16px\)--mobile Fz\(14px\) D\(f\) Ai\(c\)">([^<]+)</span>'
    }
    return patterns

def update_stock_data(stock_code):
    is_US_Stock = not stock_code.isdigit()

    if is_US_Stock:
        market_open_time = "08:25:00"
        market_close_time = "16:15:00"
        eastern = pytz.timezone('US/Eastern')
        current_time = datetime.now(eastern).strftime("%H:%M:%S")
    else:
        market_open_time = "08:55:00"
        market_close_time = "13:45:00"
        current_time = datetime.now().strftime("%H:%M:%S")

    if market_open_time <= current_time <= market_close_time and is_updating:
        while market_open_time <= current_time <= market_close_time and is_updating:
            get_stock_info(stock_code)
            for _ in range(1):
                if update_event.is_set():
                    return
                time.sleep(1)
                if is_US_Stock:
                    eastern = pytz.timezone('US/Eastern')
                    current_time = datetime.now(eastern).strftime("%H:%M:%S")
                else:
                    current_time = datetime.now().strftime("%H:%M:%S")
    else:
        get_stock_info(stock_code)

    fetch_button.config(state=tk.NORMAL, text="To The Moon", fg="black")

def stop_update():
    global is_updating
    is_updating = False
    update_event.set()  # 設置事件，通知更新線程停止

    fetch_button.config(state=tk.NORMAL, text="To The Moon", fg="black")

def on_closing(event=None):
    # 確保停止更新
    stop_update()
    root.destroy()

def adjust_opacity(value):
    # 獲取透明度值，調整窗口透明度
    opacity_value = round(float(value), 2)
    root.wm_attributes('-alpha', float(opacity_value))

    # 綁定Ctrl+方向鍵來控制滑動條的值
def increase_opacity(event):
    current_value = opacity_slider.get()
    new_value = min(current_value + 0.05, 1)  # 增加透明度，最大值為1
    opacity_slider.set(new_value)

def decrease_opacity(event):
    current_value = opacity_slider.get()
    new_value = max(current_value - 0.05, 0.35)  # 減少透明度，最小值為0.35
    opacity_slider.set(new_value)
    
    # 函數：切換視窗是否保持在最上層
def toggle_always_on_top():
    global always_on_top
    always_on_top = not always_on_top  # 切換布爾值
    root.attributes("-topmost", always_on_top)  # 設置視窗屬性
    # 更新選單文字
    if always_on_top:
        menu.entryconfig(0, label="取消置頂")
    else:
        menu.entryconfig(0, label="視窗置頂")

# 狀態變量
always_on_top = False

def show_menu(event):
    menu.post(event.x_root, event.y_root)

# 定義用於驗證的函數
def validate_input(char):
    # 如果輸入的是空白鍵，則返回 False，否則返回 True
    if char == ' ':
        return False
    return True

# 設置GUI
root = tk.Tk()
root.title("股票資訊")
root.geometry("230x190")  # 縮小視窗尺寸
root.configure(bg="#F7F8F9")  # 背景色改為淺灰
root.resizable(False, False)  # 禁止放大視窗

def show_institutional_info():
    """顯示三大法人買賣超資訊"""
    stock_input = stock_code_input.get()
    if not stock_input:
        messagebox.showwarning("提示", "請先輸入股票代碼")
        return
    stock_code = get_stock_code(stock_input)

    top = tk.Toplevel(root)
    top.title("三大法人")
    top.geometry("460x315")
    top.configure(bg="#F7F8F9")
    top.resizable(False, False)
    top.attributes("-topmost", always_on_top)

    # 底部透明度調整列（先 pack，確保在最底層）
    slider_bar = tk.Frame(top, bg="#EBEBEB")
    slider_bar.pack(side="bottom", fill="x")
    tk.Label(slider_bar, text="透明度", font=("Arial", 8),
             bg="#EBEBEB", fg="#666").pack(side="left", padx=6)
    top_opacity = ttk.Scale(slider_bar, from_=0.2, to=1.0, orient="horizontal",
                            command=lambda v: top.wm_attributes('-alpha', float(v)))
    top_opacity.set(1.0)
    top_opacity.pack(side="left", fill="x", expand=True, padx=(0, 6), pady=3)

    # 內容區域
    content_frame = tk.Frame(top, bg="#F7F8F9")
    content_frame.pack(fill="both", expand=True)

    loading_label = tk.Label(content_frame, text="載入中...", font=("Arial", 11), bg="#F7F8F9")
    loading_label.pack(expand=True)

    def parse_shares(val_str):
        try:
            return int(str(val_str).replace(",", ""))
        except Exception:
            return 0

    def lots_str(shares):
        return f"{abs(shares) // 1000:,} 張"

    def net_display(shares):
        lots = shares // 1000
        if shares > 0:
            return f"▲ {lots:,} 張", "#CC0000"
        elif shares < 0:
            return f"▼ {abs(lots):,} 張", "#009900"
        else:
            return "─ 0 張", "#666666"

    def fetch_and_display():
        now = datetime.now()
        current_time = now.strftime("%H:%M:%S")
        is_after_close = current_time >= "13:30:00"
        # 盤中 (09:00~13:30) 看前一天；盤後看當天
        start_date = now if is_after_close else now - timedelta(days=1)
        today_str  = now.strftime("%Y%m%d") if is_after_close else None

        found_row = None
        found_date = None

        for i in range(7):
            check_date = start_date - timedelta(days=i)
            if check_date.weekday() >= 5:
                continue
            date_str = check_date.strftime("%Y%m%d")
            try:
                url = (f"https://www.twse.com.tw/fund/T86"
                       f"?response=json&date={date_str}&selectType=ALL")
                resp = requests.get(url, timeout=10, verify=False)
                jdata = resp.json()
                if jdata.get("stat") == "OK" and jdata.get("data"):
                    for row in jdata["data"]:
                        if row[0].strip() == stock_code:
                            found_row = row
                            found_date = date_str
                            break
                if found_row:
                    break
            except Exception:
                continue

        # 盤後但當天資料尚未更新
        today_data_missing = (is_after_close and today_str is not None
                              and found_date != today_str)

        def update_ui():
            for w in content_frame.winfo_children():
                w.destroy()

            if not found_row:
                tk.Label(content_frame,
                         text="查無三大法人資料\n(上櫃/興櫃股票不在 TWSE T86 範圍內)",
                         font=("Arial", 11), bg="#F7F8F9", fg="#888",
                         justify="center").pack(expand=True)
                return

            # 盤後但當天資料尚未更新 → 跳出提示
            if today_data_missing:
                today_display = f"{today_str[:4]}/{today_str[4:6]}/{today_str[6:8]}"
                messagebox.showinfo(
                    "資料尚未更新",
                    f"今日（{today_display}）三大法人資料尚未公布，\n將顯示前一天資料。",
                    parent=top
                )

            d = found_date
            display_date = f"{d[:4]}/{d[4:6]}/{d[6:8]}"
            name = found_row[1].strip()

            # 標題列
            hdr = tk.Frame(content_frame, bg="#4289CA")
            hdr.pack(fill="x")
            tk.Label(hdr, text=f"{name} ({stock_code})  三大法人",
                     font=("Arial", 11, "bold"),
                     bg="#4289CA", fg="white").pack(pady=6)

            tk.Label(content_frame, text=f"資料日期：{display_date}",
                     font=("Arial", 9), bg="#F7F8F9", fg="#888").pack(pady=(4, 0))

            # 計算各法人買進/賣出/買賣超（單位：股）
            # 外資（不含外資自營商）: [2][3][4]
            f_buy  = parse_shares(found_row[2])
            f_sell = parse_shares(found_row[3])
            f_net  = parse_shares(found_row[4])
            # 投信: [8][9][10]
            t_buy  = parse_shares(found_row[8])
            t_sell = parse_shares(found_row[9])
            t_net  = parse_shares(found_row[10])
            # 自營商合計: buy=[12]+[15], sell=[13]+[16], net=[11]
            d_buy  = parse_shares(found_row[12]) + parse_shares(found_row[15])
            d_sell = parse_shares(found_row[13]) + parse_shares(found_row[16])
            d_net  = parse_shares(found_row[11])
            # 三大合計
            total_net = parse_shares(found_row[18])

            table_frame = tk.Frame(content_frame, bg="#F7F8F9")
            table_frame.pack(pady=6, padx=16, fill="x")

            col_w = [7, 10, 10, 12]  # 欄寬（字元數）
            hfont = ("Arial", 10, "bold")
            rfont = ("Arial", 10)

            # 表頭
            headers = ["", "買  進", "賣  出", "買賣超"]
            hdr_frame = tk.Frame(table_frame, bg="#E0EAF4")
            hdr_frame.pack(fill="x")
            for col, (h, w) in enumerate(zip(headers, col_w)):
                anchor = "w" if col == 0 else "e"
                tk.Label(hdr_frame, text=h, font=hfont, bg="#E0EAF4",
                         width=w, anchor=anchor).grid(row=0, column=col, padx=2, pady=3)

            rows_data = [
                ("外  資", f_buy, f_sell, f_net),
                ("投  信", t_buy, t_sell, t_net),
                ("自營商", d_buy, d_sell, d_net),
            ]

            for r_idx, (label, buy, sell, net) in enumerate(rows_data):
                bg = "#FFFFFF" if r_idx % 2 == 0 else "#F7F8F9"
                row_frame = tk.Frame(table_frame, bg=bg)
                row_frame.pack(fill="x")

                net_text, net_color = net_display(net)

                tk.Label(row_frame, text=label, font=rfont, bg=bg,
                         width=col_w[0], anchor="w").grid(row=0, column=0, padx=2, pady=4)
                tk.Label(row_frame, text=lots_str(buy), font=rfont, bg=bg,
                         width=col_w[1], anchor="e").grid(row=0, column=1, padx=2, pady=4)
                tk.Label(row_frame, text=lots_str(sell), font=rfont, bg=bg,
                         width=col_w[2], anchor="e").grid(row=0, column=2, padx=2, pady=4)
                tk.Label(row_frame, text=net_text, font=("Arial", 10, "bold"),
                         bg=bg, fg=net_color,
                         width=col_w[3], anchor="e").grid(row=0, column=3, padx=2, pady=4)

            tk.Frame(table_frame, height=1, bg="#CCCCCC").pack(fill="x", pady=2)

            total_text, total_color = net_display(total_net)
            tot_frame = tk.Frame(table_frame, bg="#EEF4FB")
            tot_frame.pack(fill="x")
            tk.Label(tot_frame, text="三大合計", font=("Arial", 10, "bold"),
                     bg="#EEF4FB", width=col_w[0], anchor="w").grid(row=0, column=0, padx=2, pady=5)
            tk.Label(tot_frame, text="", bg="#EEF4FB",
                     width=col_w[1]).grid(row=0, column=1)
            tk.Label(tot_frame, text="", bg="#EEF4FB",
                     width=col_w[2]).grid(row=0, column=2)
            tk.Label(tot_frame, text=total_text, font=("Arial", 10, "bold"),
                     bg="#EEF4FB", fg=total_color,
                     width=col_w[3], anchor="e").grid(row=0, column=3, padx=2, pady=5)

        top.after(0, update_ui)

    threading.Thread(target=fetch_and_display, daemon=True).start()


# 右鍵選單
menu = Menu(root, tearoff=0)
menu.add_command(label="視窗置頂", command=toggle_always_on_top)
menu.add_command(label="盤後資訊", command=lambda: show_post_market_info(root))  # 傳遞主視窗 root
menu.add_command(label="三大法人", command=show_institutional_info)

# 綁定右鍵選單到主視窗
root.bind("<Button-3>", show_menu)

# 綁定關閉事件
root.protocol("WM_DELETE_WINDOW", on_closing)

# 設置驗證命令
vcmd = (root.register(validate_input), "%S")  # "%S" 代表正在被輸入的字符

# 標題字型
label_font = ("Arial", 13, "bold")
value_font = ("Arial", 12)

# 顯示股價
price_label = tk.Label(root, text="目前股價: ", font=label_font, width=35, anchor="w", bg="#F7F8F9", fg="#333")
price_label.pack(pady=2)

# 顯示漲跌幅
change_label = tk.Label(root, text="漲跌幅: ", font=label_font, width=35, anchor="w", bg="#F7F8F9", fg="#333")
change_label.pack(pady=2)

# 顯示成交量
volume_label = tk.Label(root, text="成交量: ", font=label_font, width=35, anchor="w", bg="#F7F8F9", fg="#333")
volume_label.pack(pady=2)

# 顯示股票代碼
stock_code_label = tk.Label(root, text="股票名稱: ", font=label_font, width=35, anchor="w", bg="#F7F8F9", fg="#333")
stock_code_label.pack(pady=2)

# 輸入股票代碼
stock_code_input = tk.Entry(root, font=value_font, width=10, bd=2, relief="solid", validate="key", validatecommand=vcmd)
stock_code_input.pack(anchor='w', padx=5, pady=5)  # 每個控件將顯示在新的一行
# 聚焦到輸入框並打開對話框
stock_code_input.focus_set()  # 自動將焦點設置到輸入框

# 創建一個框架 (Frame) 用來放置兩個按鈕
button_frame = tk.Frame(root)
button_frame.pack(anchor='w',pady=2)

# 按鈕: 開始抓取股市資料
fetch_button = tk.Button(button_frame, text="To The Moon", font=("Arial", 11, "bold"), bg="#4289CA", fg="Black", command=fetch_data, relief="raised", width=10)
fetch_button.pack(side="left", padx=5)  # 按鈕將放在下一行
root.bind('<Return>', lambda event: fetch_button.invoke())

# 按鈕: 停止更新
stop_button = tk.Button(button_frame, text="暫停更新", font=("Arial", 11, "bold"), bg="gray", fg="white", command=stop_update, relief="raised", width=10)
stop_button.pack(side="left", padx=5)  # 停止更新按鈕放在最後一行
root.bind('<space>', lambda event: stop_button.invoke())

# 創建滑動條，範圍從 0 到 1，表示透明度從 0% 到 100%
opacity_slider = ttk.Scale(root, from_=0.35, to_=1,orient="horizontal", command=adjust_opacity)
opacity_slider.set(1)  # 默認透明度為 100%
opacity_slider.pack(anchor="w", pady=5)

# 設置滑動條樣式
style = ttk.Style()
style.configure("TScale",
                thickness=7,  # 增加滑動條的高度
                sliderlength=20,  # 調整滑塊的大小
                )

# 綁定鍵盤事件
root.bind('<Control-Left>', decrease_opacity)  # Ctrl + 左箭頭減少透明度
root.bind('<Control-Right>', increase_opacity)  # Ctrl + 右箭頭增加透明度

# 綁定 Esc 鍵來觸發 on_closing()
root.bind('<Escape>', on_closing)

# 顯示窗體
root.mainloop()