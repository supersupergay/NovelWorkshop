# 长篇工坊 v1.2 · Windows x64

桌面版在独立窗口中运行，使用系统的 WebView2。启动时无需打开浏览器或保留命令行窗口。

## 使用

1. 退出正在运行的旧版长篇工坊，完整解压发布包。
2. 双击 `NovelWorkshop_v1.2.exe`。程序使用系统已有的 Microsoft Edge WebView2 Runtime，内含 Python、SQLite 和窗口加载器。无需单独安装 Python。缺少运行时时，请安装[微软 Evergreen 运行时](https://developer.microsoft.com/microsoft-edge/webview2/#download-section)，然后重新启动软件。
3. 在写作台直接编辑。退出前保存正文版本和项目。点击窗口右上角的关闭按钮时，若有未保存的编辑或任务在进行，选择「否」可返回工作台。
4. 导出文件可在 WebView2 下载列表或 Windows 下载目录中查看。项目快照写入项目自己的保存目录。主动点击「设置」底部的 GitHub 链接会通过系统默认浏览器打开外部网站。

默认沿用 `%LOCALAPPDATA%\NovelWorkshop`。请勿用多个版本同时编辑同一项目。需要隔离试用时，可创建 EXE 快捷方式，在「目标」的程序路径后加一个空格和 `--data-dir "%LOCALAPPDATA%\NovelWorkshopDesktopTest"`，再由此快捷方式启动并新建测试项目。打开已有项目文件会访问它所在目录中的工作数据库。

## 审稿与定稿

- 「审稿要求」默认包含章内逻辑和行文节奏。「审查疑似AI痕迹」勾选或取消后立即生效，补充要求的文字需另点保存。忽略审稿卡片会取消对应标红，取消忽略可恢复。
- 选中已保存的正文版本，在「台账」中点击「确认定稿」。未审稿也可以定稿。「保存记录」只更新所选版本的台账。「取消定稿」保留正文和记录。
- 取消或清理当前定稿后，本章回到未定稿状态。若要使用历史定稿，需选中该版本并点击「确认定稿」。仅清理历史版本不影响当前定稿。
- 启用审稿后，如果报告过期或仍有问题，可以重新审稿，或勾选「明确接受审稿问题或按手工定稿导入」后定稿。项目会记住勾选状态，直到你取消。每次定稿仍需点击确认。
- 第一章定稿后即可发起「定稿评论」。可从第一章读到指定章节，最远读到首个未定稿章节之前。追问沿用原信的阅读范围。拖动信纸右边缘可单独调宽，双击边缘可恢复默认宽度。

## 退出后继续写作

首次使用 v1.2 时，打开想继续写的项目，调整好窗口后正常关闭。下次启动会恢复项目、章节、窗口大小和位置。最大化后退出仍会最大化，最小化时退出会按最小化前的状态打开。断开外接显示器后，窗口会移回可见区域。

如果上次正在查看历史稿，程序会尝试重新打开该稿。历史稿已清理时显示最新稿。导入项目时，包含未提交编辑的工作区快照优先恢复。项目数据库暂时缺失时，程序会提示并尝试打开其他可用项目。重新接入原存储设备并重启后，可在项目列表中重新选择。

程序也会记住手动调整的章节工具栏、评论信纸和讨论栏宽度、实时预览开关。这些偏好和上次位置保存在本机数据目录的 `profiles.sqlite3`。请继续用「保存为新版本」或「保存项目到本地」保存文稿。

## 保存与恢复

从旧版升级前，请先在旧版保存项目并将快照复制到独立目录。旧版可能无法读取包含新版台账记录或评论阅读范围的快照。

- 「保存项目到本地」会保存编辑框内容。重新打开时，若有未提交的章节修改，优先恢复该稿。没有章节修改时优先回到上次关闭的位置。刷新只记住当前页面的位置，刷新前仍需保存正文。
- 旧测试版的手动快照与工作库的底稿一致时，程序会尝试补回快照中的编辑。工作库已有新版本时，保留工作库内容。需要单独查看旧快照时，可将快照复制到空目录，换一个未使用的文件名再打开。
- 单个项目快照上限为 128 MiB。超限时保留旧快照。自动保存成功后再清理较早的备份。
- 自定义模型地址中的敏感查询参数会在应用设置后隐藏。勾选记住密钥时，Windows 会使用当前用户账户加密保存。未勾选时，重启后需要重新输入完整地址。清除密钥也会清除隐藏的地址参数。

## 技术说明

构建时会把 `desktop.manifest` 嵌入 EXE 的启动资源，指定 Windows 通用控件第 6 版。

`desktop.py` 在主线程加载 `desktop.cpp` 编译的窗口组件，后台线程使用仅监听 127.0.0.1 的随机端口和每次启动随机生成的路径。退出时关闭服务。WebView2 的用户数据位于数据目录的 WebView2 子目录。应用仅携带微软 SDK 的 x64 加载器，无内置浏览器运行时或在线安装器。

## 从源码重建

从包含 `source` 的目录运行。准备 CPython 3.13.5、[Zig 0.13.0](https://ziglang.org/download/#release-0.13.0) 和以下三个输入。构建脚本会核对每个输入的 SHA-256。

- [CPython 3.13.5 Windows embeddable package (64-bit)](https://www.python.org/ftp/python/3.13.5/python-3.13.5-embed-amd64.zip)，另存为 `embed.zip`。
- [PyInstaller 6.14.2 Windows AMD64 wheel](https://files.pythonhosted.org/packages/79/69/111c85292ff99567a2408a6c6e9bf0b31910239f82b97d106321762d222c/pyinstaller-6.14.2-py3-none-win_amd64.whl)，另存为 `pyinstaller.whl`。
- [Microsoft.Web.WebView2 1.0.2903.40](https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/1.0.2903.40/microsoft.web.webview2.1.0.2903.40.nupkg)，另存为 `web.nupkg`。

将 Zig 加入 PATH，或在构建命令结尾使用 `--zig` 指定编译器路径。以下命令中 python 应指向 CPython 3.13.5。

```text
python source/build_desktop.py embed.zip pyinstaller.whl web.nupkg build/NovelWorkshop_v1.2.exe
python source/verify_release.py build/NovelWorkshop_v1.2.exe
# 在安装了 WebView2 的 Windows 上检查启动和窗口恢复
python source/desktop_smoke.py build/NovelWorkshop_v1.2.exe
python -m unittest discover -s source -p "test_*.py"
node source/test_interface.cjs
```

源码运行和测试见[开发说明](README.md)。验证范围见压缩包根目录的 VERIFICATION.txt。
