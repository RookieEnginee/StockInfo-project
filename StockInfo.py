import tkinter as tk
from tkinter import messagebox
from tkinter import ttk
from tkinter import Menu
import os
import sys
import threading
import time

# 啟動畫面：yfinance 等模組要載入 1～2 秒，先顯示畫面讓使用者知道程式正在開啟
RES_DIR = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))  # 打包後圖檔在 _internal
root = tk.Tk()
root.withdraw()
root.iconbitmap(default=os.path.join(RES_DIR, "aaa.ico"))  # 所有視窗都用程式圖示
splash = tk.Toplevel(root)
splash.overrideredirect(True)
splash.configure(bg="#F7F8F9", highlightthickness=1, highlightbackground="#4289CA")
splash_img = tk.PhotoImage(file=os.path.join(RES_DIR, "splash.png"))  # 浣熊坐火箭，在進度軌道上往右飛
SW, TY = 340, 74  # 畫布寬、軌道的 y
X0, X1 = splash_img.width() // 2, SW - splash_img.width() // 2  # 火箭中心的起點、終點
RY = TY - splash_img.height() // 2 + 6  # 火箭貼著軌道上方
splash_cv = tk.Canvas(splash, width=SW, height=TY + 8, bg="#F7F8F9", highlightthickness=0)
splash_cv.pack(padx=20, pady=(12, 0))
splash_cv.create_line(X0, TY, X1, TY, width=8, fill="#DDE3EA", capstyle="round")
splash_trail = splash_cv.create_line(X0, TY, X0, TY, width=8, fill="#4289CA", capstyle="round")
splash_rocket = splash_cv.create_image(X0, RY, image=splash_img)
tk.Label(splash, text="火箭升空中…", font=("Microsoft JhengHei", 12, "bold"), bg="#F7F8F9", fg="#333").pack(pady=(4, 14))
splash.update_idletasks()
splash.geometry(f"+{(splash.winfo_screenwidth() - splash.winfo_reqwidth()) // 2}"
                f"+{(splash.winfo_screenheight() - splash.winfo_reqheight()) // 2}")

def _load_slow_modules():
    import yfinance, post_market_info  # noqa: F401  在背景載入，主執行緒才能讓進度條跑動

_loader = threading.Thread(target=_load_slow_modules, daemon=True)
_loader.start()
# ponytail: 載入比例無法得知，載入中往 90% 逐漸逼近；載入完才衝到底，所以「跑到底」一定等於「載入完成」
progress = 0.0
while progress < 1:
    progress = progress + (0.9 - progress) * 0.03 if _loader.is_alive() else min(1.0, progress + 0.02)
    x = X0 + (X1 - X0) * progress
    splash_cv.coords(splash_rocket, x, RY)
    splash_cv.coords(splash_trail, X0, TY, x, TY)
    root.update()
    time.sleep(0.02)
splash.destroy()

import requests
import re
from datetime import datetime, timedelta
import pytz
import yfinance as yf
from post_market_info import show_post_market_info
import ssl
import urllib3
from functools import lru_cache

ssl._create_default_https_context = ssl._create_unverified_context
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

update_thread = None  # 用來存儲更新的線程
update_event = threading.Event()  # 用來控制更新是否停止

global is_US_Stock

def get_yf_code(stock_code):
    if not stock_code[:1].isdigit():
        return stock_code  # 美股
    # 上櫃、興櫃在 Yahoo 是 .TWO；上市與查無的維持 .TW
    data = load_all_stock_data()
    if any(i.get("SecuritiesCompanyCode") == stock_code for i in data["tpex"] + data["tpee"]):
        return stock_code + ".TWO"
    return stock_code + ".TW"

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
    查無資料（MIS 沒有昨收）時回傳 None。
    """
    prefix = get_tw_market_prefix(stock_code)
    if prefix is None:
        return fetch_tpex_esb_realtime(stock_code)  # 興櫃（或查無）不在 TWSE MIS
    try:
        return fetch_yahoo_tw_realtime(stock_code, prefix)
    except Exception:
        pass  # Yahoo 失敗或改版 → 退回 MIS（盤中可能慢 1～2 分鐘）
    url = (f"https://mis.twse.com.tw/stock/api/getStockInfo.jsp"
           f"?ex_ch={prefix}_{stock_code}.tw&json=1&delay=0")
    headers = {"Referer": "https://mis.twse.com.tw/"}
    resp = requests.get(url, timeout=5, verify=False, headers=headers)
    msg = resp.json().get("msgArray", [])
    if not msg:
        return None
    item = msg[0]
    z = item.get("z", "-")   # 成交價（最近一盤；這一盤沒撮合時是 "-"）
    if z in ("-", ""):
        z = (item.get("trade") or {}).get("z", "-")   # 改用今天最後一筆成交
    y = item.get("y", "-")   # 昨收
    v = item.get("v", "0")   # 成交量（張）
    n = item.get("n", stock_code)
    if not y or y == "-":
        return None
    prev_close = float(y)
    price      = float(z) if z not in ("-", "") else prev_close  # 今天還沒成交 → 顯示昨收、漲跌 0
    volume     = int(float(v.replace(",", ""))) if v not in ("-", "") else 0
    return price, prev_close, volume, n.strip()

def fetch_yahoo_tw_realtime(stock_code, prefix):
    """Yahoo 奇摩股市即時報價（盤中延遲數秒；MIS 盤中約每 2 分鐘才更新）"""
    sym = f"{stock_code}.{'TW' if prefix == 'tse' else 'TWO'}"
    x = requests.get("https://tw.stock.yahoo.com/_td-stock/api/resource/StockServices.stockList;symbols=" + sym,
                     timeout=5, headers={"User-Agent": "Mozilla/5.0"}).json()[0]
    prev_close = float(x["regularMarketPreviousClose"]["raw"])
    p, v = x["price"]["raw"], x["volume"]
    price = float(p) if p not in ("-", "") else prev_close  # 今天還沒成交 → 昨收、漲跌 0
    return price, prev_close, (int(v) // 1000 if v not in ("-", "") else 0), x["symbolName"]

def fetch_tpex_esb_realtime(stock_code):
    """興櫃：櫃買中心興櫃即時報價，漲跌基準是前日均價。查無時回傳 None。"""
    resp = requests.post("https://mis.tpex.org.tw/Quote.asmx/GETQ20",
                         data={"SymbolID": stock_code}, timeout=5, verify=False)
    q = dict(re.findall(r"<(\w+)>([^<]*)</\1>", resp.text))
    if q.get("SymbolID") != stock_code or not q.get("PreAverage"):
        return None
    prev_avg = float(q["PreAverage"])
    price = float(q["TradePrice"] or 0) or prev_avg  # 今天還沒成交 → 顯示前日均價、漲跌 0
    return price, prev_avg, int(q["TradeStatisticTtlVol"] or 0) // 1000, q["SymbolName"]

# 設置抓取股市資料的函數
def get_stock_info(stock_code, stop):
    yf_code = get_yf_code(stock_code)
    is_tw_stock = yf_code.endswith((".TW", ".TWO"))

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

        if stop.is_set():  # 已換查別檔或暫停 → 不要蓋掉新的畫面
            return
        price_label.config(text=f"目前股價: {round(price, 2)}", fg=price_color)
        change_label.config(text=f"漲跌幅: {change_str} ({change_pct}%)", fg=price_color)
        volume_label.config(text=f"成交量: {volume_display}", fg="DarkOrange")
        stock_code_label.config(text=f"股票名稱: {stock_name} ({stock_code})")

    except Exception as e:
        if stop.is_set():
            return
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
    global update_thread, update_event

    update_event.set()                  # 停掉上一個還在跑的更新執行緒
    update_event = threading.Event()    # 每次查詢一個自己的停止訊號
    update_thread = None
    User_input_code = stock_code_input.get()
    stock_code = get_stock_code(User_input_code)

    # 禁用按鈕防止重複點擊
    fetch_button.config(state=tk.DISABLED, text="補燃料...", fg="White", disabledforeground="White")

    # 啟動一個新線程來處理持續更新
    update_thread = threading.Thread(target=update_stock_data, args=(stock_code, update_event))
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

def update_stock_data(stock_code, stop):
    is_US_Stock = not stock_code[:1].isdigit()

    if is_US_Stock:
        market_open_time = "08:25:00"
        market_close_time = "16:15:00"
        eastern = pytz.timezone('US/Eastern')
        current_time = datetime.now(eastern).strftime("%H:%M:%S")
    else:
        market_open_time = "08:55:00"
        market_close_time = "13:45:00"
        current_time = datetime.now().strftime("%H:%M:%S")

    if market_open_time <= current_time <= market_close_time and not stop.is_set():
        while market_open_time <= current_time <= market_close_time and not stop.is_set():
            get_stock_info(stock_code, stop)
            for _ in range(1):
                if stop.is_set():
                    return
                time.sleep(1)
                if is_US_Stock:
                    eastern = pytz.timezone('US/Eastern')
                    current_time = datetime.now(eastern).strftime("%H:%M:%S")
                else:
                    current_time = datetime.now().strftime("%H:%M:%S")
    else:
        get_stock_info(stock_code, stop)

    if not stop.is_set():  # 被新查詢取代時，按鈕狀態歸新的執行緒管
        fetch_button.config(state=tk.NORMAL, text="To The Moon", fg="black")

def stop_update():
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

# 設置GUI（root 已在檔案開頭的啟動畫面建立）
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
        lots = abs(shares) // 1000
        if shares > 0:
            return f"▲ {lots:,} 張", "#CC0000"
        elif shares < 0:
            return f"▼ {lots:,} 張", "#009900"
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

        # 興櫃/美股沒有三大法人資料，直接顯示查無
        prefix = get_tw_market_prefix(stock_code)
        for i in range(7 if prefix else 0):
            check_date = start_date - timedelta(days=i)
            if check_date.weekday() >= 5:
                continue
            date_str = check_date.strftime("%Y%m%d")
            try:
                if prefix == "tse":
                    url = (f"https://www.twse.com.tw/fund/T86"
                           f"?response=json&date={date_str}&selectType=ALL")
                    jdata = requests.get(url, timeout=10, verify=False).json()
                    rows = (jdata.get("data") or []) if jdata.get("stat") == "OK" else []
                else:  # 上櫃：櫃買中心，欄位排成 T86 的順序
                    url = (f"https://www.tpex.org.tw/www/zh-tw/insti/dailyTrade"
                           f"?type=Daily&sect=EW&date={check_date:%Y/%m/%d}&response=json")
                    jdata = requests.get(url, timeout=10, verify=False).json()
                    rows = [[r[k] for k in (0, 1, 2, 3, 4, 5, 6, 7, 11, 12, 13, 22, 14, 15, 16, 17, 18, 19, 23)]
                            for r in jdata["tables"][0]["data"]]
                if rows:  # 這天已公布；不在表上 = 當天三大法人沒有買賣（表上沒有全為 0 的列）
                    found_date = date_str
                    found_row = next((r for r in rows if r[0].strip() == stock_code),
                                     [stock_code, get_stock_name_from_cache(stock_code)] + ["0"] * 17)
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
                         text="查無三大法人資料\n(興櫃、美股沒有三大法人資料)",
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


NIGHT_FUTURES = [("TXF", "台指期", 0), ("MXF", "小台指", 0), ("TMF", "微台指", 0),
                 ("EXF", "電子期", 2), ("FXF", "金融期", 2)]  # (期交所代號, 顯示名稱, 小數位數)

def fetch_night_futures():
    """期交所夜盤（15:00～次日05:00）各商品近月報價：[(名稱, 小數位數, 報價 dict 或 None)]"""
    body = {"MarketType": "1", "SymbolType": "F", "KindID": "1", "CID": "", "ExpireMonth": "",
            "RowSize": "全部", "PageNo": "", "SortColumn": "", "AscDesc": "A"}  # MarketType 1 = 夜盤；CID 空白 = 全部指數期貨
    quotes = requests.post("https://mis.taifex.com.tw/futures/api/getQuoteList", json=body,
                           headers={"User-Agent": "Mozilla/5.0"}, timeout=10).json()["RtData"]["QuoteList"]
    # 每個商品第一列是現貨（-P）；週契約代號不同（MX4…）；同代號第一個月契約就是近月
    return [(name, dec, next((q for q in quotes if q["SymbolID"].startswith(cid) and not q["SymbolID"].endswith("-P")), None))
            for cid, name, dec in NIGHT_FUTURES]

def show_night_futures():
    """顯示夜盤資訊，視窗開著就自動更新"""
    top = tk.Toplevel(root)
    top.title("夜盤資訊")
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

    tk.Label(top, text="夜盤資訊（近月）", font=("Arial", 11, "bold"),
             bg="#4289CA", fg="white").pack(fill="x", ipady=6)
    info_label = tk.Label(top, text="載入中...\n", font=("Arial", 9), bg="#F7F8F9", fg="#888")
    info_label.pack(pady=(4, 0))

    table = tk.Frame(top, bg="#F7F8F9")
    table.pack(padx=16, pady=(4, 10))
    headers = ["商品", "成交價", "漲跌", "幅度", "最高", "最低", "成交量(口)"]
    col_w = [7, 9, 8, 7, 9, 9, 10]
    for c, (h, w) in enumerate(zip(headers, col_w)):
        tk.Label(table, text=h, font=("Arial", 10, "bold"), bg="#E0EAF4", width=w,
                 anchor="w" if c == 0 else "e").grid(row=0, column=c, sticky="ew", ipady=3)
    cells = []
    for r in range(len(NIGHT_FUTURES)):
        bg = "#FFFFFF" if r % 2 == 0 else "#F7F8F9"
        cells.append([tk.Label(table, font=("Arial", 10), bg=bg, width=w, anchor="w" if c == 0 else "e")
                      for c, w in enumerate(col_w)])
        for c, lbl in enumerate(cells[r]):
            lbl.grid(row=r + 1, column=c, sticky="ew", ipady=4)

    def num(s, dec):
        return f"{float(s):,.{dec}f}"

    def render(rows, err):
        if not top.winfo_exists():
            return
        now = datetime.now()
        in_session = now.hour >= 15 or now.hour < 5
        if err:
            info_label.config(text=f"夜盤資料取得失敗，稍後自動重試\n{now:%H:%M:%S}", fg="#CC0000")
        else:
            session = next((q["CDate"] for _, _, q in rows if q), "")
            info_label.config(fg="#888", text=f"{session[4:6]}/{session[6:]} 夜盤（15:00～次日 05:00）\n"
                              + ("" if in_session else "非夜盤時段，顯示上一個夜盤　") + f"更新 {now:%H:%M:%S}")
            for r, (name, dec, q) in enumerate(rows):
                traded = q and float(q["CLastPrice"] or 0) > 0
                diff = float(q["CDiff"] or 0) if traded else 0
                color = "#CC0000" if diff > 0 else "#009900" if diff < 0 else "#333"
                arrow = "▲" if diff > 0 else "▼" if diff < 0 else ""
                values = [name, "－", "－", "－", "－", "－", "0"]
                if traded:
                    values[1:] = [num(q["CLastPrice"], dec), f"{arrow}{num(abs(diff), dec)}", f"{q['CDiffRate']}%",
                                  num(q["CHighPrice"], dec), num(q["CLowPrice"], dec), f"{int(q['CTotalVolume']):,}"]
                for c, (lbl, v) in enumerate(zip(cells[r], values)):
                    lbl.config(text=v, fg=color if c in (1, 2, 3) else "#333")
        top.after(5000 if in_session else 60000, refresh)  # 夜盤每 5 秒更新；非夜盤時段每分鐘看一次是否開盤

    def worker():
        try:
            rows, err = fetch_night_futures(), None
        except Exception as e:  # 連線失敗或格式改變：顯示錯誤，下次照常重試
            rows, err = None, e
        try:
            top.after(0, lambda: render(rows, err))
        except (tk.TclError, RuntimeError):  # 抓資料時視窗已關閉
            pass

    def refresh():
        if top.winfo_exists():  # 視窗關掉就停止更新
            threading.Thread(target=worker, daemon=True).start()

    refresh()


# 右鍵選單
menu = Menu(root, tearoff=0)
menu.add_command(label="視窗置頂", command=toggle_always_on_top)
menu.add_command(label="盤後資訊", command=lambda: show_post_market_info(root))  # 傳遞主視窗 root
menu.add_command(label="三大法人", command=show_institutional_info)
menu.add_command(label="夜盤資訊", command=show_night_futures)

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
root.deiconify()
root.mainloop()