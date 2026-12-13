# 长篇工坊 v1.2

**一款完全在本机运行的 Windows 长篇小说写作台。** 无需注册、联网或配置 AI，即可进行文学创作。

[下载 Windows x64 便携版（含源码）](https://github.com/supersupergay/NovelWorkshop/releases/download/v1.2/NovelWorkshop_v1.2_Windows_x64.zip) · [使用与恢复说明](source/DESKTOP.md) · [源码与测试](source/README.md)

解压后双击 `NovelWorkshop_v1.2.exe`，直接进入独立写作窗口。程序使用系统自带的 WebView2。若提示缺少运行时，请安装[微软 Evergreen Runtime x64](https://developer.microsoft.com/microsoft-edge/webview2/#download-section)。

升级前请先在旧版保存项目，将快照复制到独立目录，再关闭旧版。旧版可能无法读取含有新版台账记录或评论范围的快照。

## 在本地写作

- 用章节卡梳理情节和节奏，随时查阅故事规则与前文。正文编辑时按 **Ctrl+S** 保存新版本，可以回看和比较历次修改。可按正文版本保存台账记录、取消定稿或确认定稿。
- 稿件和历史版本保存在项目目录的 `.noveldb` 工作库中。点击「保存项目到本地」生成 `.novelproj` 快照，复制`.novelproj`文件即可轻松备份或换电脑继续写。
- 可将稿件导出为 Word、TXT、Markdown、HTML 或 RTF。若有章节将被跳过，导出前会提示确认。

## 按需启用 AI

首次使用时 AI 默认关闭。在 **设置 → AI 功能** 中选择需要的功能。

| 功能 | 可以做什么 |
| --- | --- |
| AI 创作助手 | 选「只聊天」讨论构思和试写，或选「聊天和生成」生成正文、改写选段。 |
| AI 审稿 | 默认检查章内逻辑和行文节奏，可在「审稿要求」中勾选「审查疑似AI痕迹」。 |
| AI 读者评论定稿 | 从第一章连续阅读当前定稿，可指定截止章节并继续追问。 |

在 **设置 → 模型与 API** 中为启用的功能分别选择服务商、填写模型 ID 和所需的密钥，点击「应用并测试连接」。

**想让稿件始终留在本机，可以关闭 AI 或连接本机部署的模型。** 使用远程模型时，相关正文、设定或对话会直接发送到你配置的服务，无第三方中转。建议选择各主流AI公司的官方API，以保障数据安全。

<details>
<summary>支持长篇工坊</summary>

<img src="novelworkshop-donate.png" alt="微信支付和支付宝支持二维码" width="480">

</details>
