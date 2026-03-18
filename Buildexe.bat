cd /d %~dp0
pipreqs --force
pyinstaller --noconsole --onefile --icon=aaa.ico --name="StockInfo" --hidden-import=pytz --hidden-import=yfinance --hidden-import=pandas --hidden-import=requests --hidden-import=urllib3 StockInfo.py
