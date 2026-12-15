# CapsWriter Home

在 Windows 上用两个按键做离线中文听写。把光标放在输入框中，按住录音，松开后一次性输入文字。默认不会自动回车或发送消息。

| 操作 | 声音来源 | 用法 |
| --- | --- | --- |
| 按住 `CapsLock` | 麦克风 | 说出要输入的内容，松开后转写 |
| 按住 `Home` | 电脑播放的声音 | 会议或视频开始说话时按住，听完要转写的片段后松开 |
| 短按任一键 | 不转写 | 切换大小写或跳到行首 |

## 状态提示

![从左至右为话筒录音、电脑回录、识别中、完成和无结果](assets/voice-states.png)

按住快捷键时，墨黑色浮窗默认出现在当前输入框上方。上方空间不足时会移到下方，并尽量避开鼠标指针。大型编辑区会尝试按插入光标定位。如果应用没有提供可用的位置，浮窗会回到主屏任务栏上方。浮窗不抢焦点，鼠标可以穿透点击。

在 Windows 版 QQ 中，先点击聊天输入框。识别到聊天编辑区后，浮窗会放在表情、截图等工具按钮上方。多屏缩放不一致时，客户端会根据 QQ 窗口的实际位置校正坐标。

右键点击 **CapsWriter Client** 托盘图标，打开 **浮窗位置**，可在 **跟随输入框（默认）** 和 **固定在主屏任务栏上方** 之间切换。两个快捷键共用这项设置，下次按住时生效，重启后保留。位置偏好保存在 `%LOCALAPPDATA%\CapsWriter-Home\badge-position.txt`。定位时只查询控件类型和位置，不读取输入框文字。

麦克风图标和绿灯表示话筒输入，屏幕图标和蓝灯表示电脑声音。白色声纹随音量变化，松开后变成一列滚动的光点。绿色对勾表示输入完成，橙色叉号表示没有可输入的文字或未能写入。提示随后自动淡出。

## 在 Windows 上使用

仓库提供客户端、服务端及配置源码。可复用上游 v2.6 的 Windows 运行环境，无需单独安装 Python。

1. 从 [CapsWriter-Offline v2.6](https://github.com/HaujetZhao/CapsWriter-Offline/releases/tag/v2.6) 下载完整的 `CapsWriter-Offline-20260914.zip`，解压到一个新目录。先不要启动。
2. 从本仓库的 **Code → Download ZIP** 下载并解压源码。将 `core` 目录合并到上一步的同名目录，覆盖同名文件，保留已有的 DLL。把 `config_client.py`、`config_server.py`、`hot.txt`、`hot-rule.txt`、`hot-server.txt` 复制到两个 EXE 所在目录。已有用户请先备份自己的配置和热词。
3. 从 [模型下载页](https://github.com/HaujetZhao/CapsWriter-Offline/releases/tag/models) 下载 `Qwen3-ASR-1.7B-q5_k.zip`，解压到 `models/Qwen3-ASR/`，确认 `models/Qwen3-ASR/Qwen3-ASR-1.7B/` 下有两个 ONNX 文件和一个 GGUF 文件。
4. 依次运行 `start_server.exe` 和 `start_client.exe`。托盘里会出现服务端和客户端图标。需要登录时自动运行，可以将两者的快捷方式放到 Windows 的 `shell:startup` 文件夹。

建议先打开记事本试用。默认长按阈值为 0.3 秒。按住 Home 前先选好播放设备。松开后保留光标位置，等文字输入完成。如果在等待期间切换窗口，客户端会跳过向新窗口输入，可从托盘菜单选择“复制结果”。

## 录音范围与隐私

- Home 通过 Windows WASAPI 回录按下时可用的共享播放设备，包括耳机和扬声器。它会混合多个应用的声音，不区分飞书、浏览器、游戏和通知音。使用独占模式或受保护的音频可能无法录制。
- Home 不直接采集麦克风。自己的发言只有在电脑也播放该声音时才会录入。录制会议前请征得参会者同意。
- 识别服务默认只监听 `127.0.0.1:6016`。默认关闭录音存档、云端润色和自动回车。请勿将个人密钥、私有热词、日志或录音提交到仓库。

## 性能和设置

客户端与服务端共用一个本地识别模型。服务端连续空闲 300 秒后释放主模型，保持连接。下次开始听写时，客户端会保留按键开始时的音频，服务端一边接收音频一边重新加载模型。短句松键后可能需要多等几秒。

| 文件 | 参数 | 默认值 |
| --- | --- | --- |
| `config_server.py` | `ServerConfig.asr_idle_timeout` | `300` 秒，设为 `0` 可常驻 |
| `config_client.py` | `ClientConfig.threshold` | `0.3` 秒 |
| `config_client.py` | `ClientConfig.language` | `chinese` |

修改后重启对应的托盘程序。默认配置面向支持 DirectML 与 Vulkan 的 Windows 电脑。遇到显卡兼容问题，可在 `config_server.py` 的 `Qwen3ASRGGUFArgs` 中把 `onnx_provider` 改为 `CPU`，按需将 `llm_use_gpu` 改为 `False`。

## 来源与许可

基于 Haujet Zhao 的 [CapsWriter-Offline v2.6](https://github.com/HaujetZhao/CapsWriter-Offline/tree/v2.6) 及该版本的 Windows 发布包源码修改。感谢原作者。项目沿用 [MIT 许可](LICENSE)。第三方依赖及模型各自遵循其原有许可。
