cd /d %~dp0
pipreqs --force
pyinstaller --noconfirm --noconsole --onedir --icon=aaa.ico --add-data "aaa.ico;." --add-data "splash.png;." --name="StockInfo" --hidden-import=pytz --hidden-import=yfinance --hidden-import=pandas --hidden-import=requests --hidden-import=urllib3 StockInfo.py
