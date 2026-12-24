@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ====================================================
echo   开源仓库选品雷达 - 手动立即扫描一次
echo ====================================================
echo.
python -X utf8 -c "import config, pathlib; cfg = config.load(pathlib.Path('.')); print('检测到 GitHub Token：已配置，将执行完整扫描 (full)' if config.token(cfg) else '未配置 GitHub Token，将执行省流快速扫描 (quick)')"
python -X utf8 -c "import config, pathlib, sys; cfg = config.load(pathlib.Path('.')); sys.exit(0 if config.token(cfg) else 2)"
if %errorlevel%==0 (
    python -X utf8 cli.py scan --mode full
) else (
    python -X utf8 cli.py scan --mode quick
)
echo.
echo === 综合推荐前 8 名 ===
python -X utf8 cli.py top --limit 8 --min-score 65
echo.
echo 扫描完成！最新日报已更新到 exports\daily\
echo 按任意键关闭窗口（或直接打开 http://127.0.0.1:8788 查看）...
pause >nul
