# 长篇工坊 Windows 桌面测试版 R4

本包基于 2026.12.07.2（8591380f6e9e3e9fb7e453e1621e529c0baa7bdd），使用 Windows x64 图形入口。桌面窗口标题带有「桌面测试版」，设置中的版本号对应基础版本。

## 使用

1. 退出正在运行的旧版长篇工坊，完整解压测试包。
2. 双击 `NovelWorkshop_Desktop_Test_x64.exe`。程序使用系统已有的 Microsoft Edge WebView2 Runtime，内含 Python、SQLite 和窗口加载器。无需单独安装 Python。缺少运行时时，请安装[微软 Evergreen 运行时](https://developer.microsoft.com/microsoft-edge/webview2/#download-section)，然后重新启动软件。
3. 在写作台直接编辑。退出前保存正文版本和项目。点击窗口右上角的关闭按钮时，若有未保存的编辑或任务在进行，选择「否」可返回工作台。
4. 导出文件可在 WebView2 下载列表或 Windows 下载目录中查看。项目快照写入项目自己的保存目录。主动点击「设置」底部的 GitHub 链接会通过系统默认浏览器打开外部网站。

默认沿用 `%LOCALAPPDATA%\NovelWorkshop`。请勿用多个版本同时编辑同一项目。需要隔离试用时，可创建 EXE 快捷方式，在「目标」的程序路径后加一个空格和 `--data-dir "%LOCALAPPDATA%\NovelWorkshopDesktopTest"`，再由此快捷方式启动并新建测试项目。打开已有项目文件会访问它所在目录中的工作数据库。

## 退出后继续写作

首次使用 R4 时，打开想继续写的项目，调整好窗口后正常关闭。下次启动会恢复项目、章节、窗口大小和位置。最大化后退出仍会最大化，最小化时退出会按最小化前的状态打开。断开外接显示器后，窗口会移回可见区域。

如果上次正在查看历史稿，程序会尝试重新打开该稿。历史稿已清理时显示最新稿。导入项目时，包含未提交编辑的工作区快照优先恢复。项目数据库暂时缺失时，程序会提示并尝试打开其他可用项目。重新接入原存储设备并重启后，可在项目列表中重新选择。

程序也会记住手动调整的章节工具栏和评论讨论栏宽度、实时预览开关。这些偏好和上次位置保存在本机数据目录的 `profiles.sqlite3`。请继续用「保存为新版本」或「保存项目到本地」保存文稿。

## R4 保存与恢复

- 「保存项目到本地」会保存编辑框内容。重新打开时，若有未提交的章节修改，优先恢复该稿。没有章节修改时优先回到上次关闭的位置。刷新只记住当前页面的位置，刷新前仍需保存正文。
- R3 手动快照与工作库的底稿一致时，程序会尝试补回快照中的编辑。工作库已有新版本时，保留工作库内容。需要单独查看旧快照时，可将快照复制到空目录，换一个未使用的文件名再打开。
- 单个项目快照上限为 128 MiB。超限时保留旧快照。自动保存成功后再清理较早的备份。
- 自定义模型地址中的敏感查询参数会在应用设置后隐藏。勾选记住密钥时，Windows 会使用当前用户账户加密保存。未勾选时，重启后需要重新输入完整地址。清除密钥也会清除隐藏的地址参数。

## 技术说明

桌面测试版 R2 修复了启动时“找不到序数 380”的问题。构建时会把 `desktop.manifest` 嵌入 EXE 的启动资源，指定 Windows 通用控件第 6 版。

`desktop.py` 在主线程加载 `desktop.cpp` 编译的窗口组件，后台线程使用仅监听 127.0.0.1 的随机端口和每次启动随机生成的路径。退出时关闭服务。WebView2 的用户数据位于数据目录的 WebView2 子目录。应用仅携带微软 SDK 的 x64 加载器，无内置浏览器运行时或在线安装器。

## 从源码重建

从包含 `source` 的目录运行。准备 CPython 3.13.5、[Zig 0.13.0](https://ziglang.org/download/#release-0.13.0) 和以下三个输入。构建脚本会核对每个输入的 SHA-256。

- [CPython 3.13.5 Windows embeddable package (64-bit)](https://www.python.org/ftp/python/3.13.5/python-3.13.5-embed-amd64.zip)，另存为 `embed.zip`。
- [PyInstaller 6.14.2 Windows AMD64 wheel](https://files.pythonhosted.org/packages/79/69/111c85292ff99567a2408a6c6e9bf0b31910239f82b97d106321762d222c/pyinstaller-6.14.2-py3-none-win_amd64.whl)，另存为 `pyinstaller.whl`。
- [Microsoft.Web.WebView2 1.0.2903.40](https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/1.0.2903.40/microsoft.web.webview2.1.0.2903.40.nupkg)，另存为 `web.nupkg`。

将 Zig 加入 PATH，或在构建命令结尾使用 `--zig` 指定编译器路径。以下命令中 python 应指向 CPython 3.13.5。

```text
python source/build_desktop.py embed.zip pyinstaller.whl web.nupkg build/NovelWorkshop_Desktop_Test_x64.exe
python source/verify_release.py build/NovelWorkshop_Desktop_Test_x64.exe
python -m unittest discover -s source -p "test_*.py"
node source/test_interface.cjs
```

编辑器的功能说明见同目录 README.md。该文档中浏览器版的启动和打包方式适用于原版。桌面版使用上面的构建命令。验证范围见压缩包根目录的 VERIFICATION.txt。
