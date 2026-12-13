# 长篇工坊 v1.2 源码

[使用说明](../README.md)涵盖项目恢复、模型配置、写作与导出。单独下载源码包时可查阅 [GitHub 上的使用说明](https://github.com/supersupergay/NovelWorkshop#readme)。

## 本地开发与测试

从包含 `source` 的目录执行。源码运行需要 Python 3.10+ 和 SQLite。建议指定单独的测试目录，以免影响日常写作。

```text
python source/novel.py --data-dir ./build/dev-data
python -m unittest discover -s source -p "test_*.py"
node source/test_interface.cjs
```

页面联动测试需要支持内置 fetch 的 Node.js。安装 Playwright 和浏览器后，可运行 `python source/browser_smoke.py --source` 检查页面交互。测试使用模拟模型。

## Windows x64 构建

使用系统 WebView2 的桌面版请按[桌面版构建说明](DESKTOP.md)操作。

浏览器版可使用 CPython 3.13 和已有的兼容 EXE 复用运行库。请为输出选择新文件名。

```text
python source/build_windows.py --reuse-runtime OLD.exe NEW.exe
python source/verify_release.py NEW.exe
```

`source/icon.ico` 是默认图标和构建输入。需要自定义运行时图标时，可在程序根目录放置 `icon.ico`。
