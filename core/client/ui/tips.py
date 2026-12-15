# coding: utf-8
"""
提示信息显示模块

提供 TipsDisplay 类用于显示启动提示信息。
"""

from __future__ import annotations

import os

from rich.markdown import Markdown

from core.client.state import console
from config_client import ClientConfig as Config, __version__
from . import logger



def _format_shortcut_name(key: str) -> str:
    """
    格式化快捷键名称用于显示

    Args:
        key: 快捷键名称（如 'caps_lock', 'f12'）

    Returns:
        str: 格式化后的名称（如 'CapsLock', 'F12'）
    """
    # 将下划线替换为空格，然后标题化
    return key.replace('_', ' ').title()


def _get_shortcuts_display() -> str:
    """
    获取所有启用快捷键的显示字符串

    Returns:
        str: 格式化的快捷键列表，用逗号分隔
    """
    enabled_shortcuts = [sc for sc in Config.shortcuts if sc.get('enabled', True)]
    if not enabled_shortcuts:
        return '未配置快捷键'

    # 格式化每个快捷键名称
    formatted = [_format_shortcut_name(sc['key']) for sc in enabled_shortcuts]
    return '、'.join(formatted)


class TipsDisplay:
    """
    提示信息显示器
    
    显示客户端启动时的提示信息。
    """
    
    @staticmethod
    def show_mic_tips() -> None:
        """显示麦克风模式的启动提示"""
        shortcuts_display = _get_shortcuts_display()

        console.rule('[bold #d55252]CapsWriter Offline Client[/]')
        console.print(f'\n版本：[bold green]{__version__}[/]')

        markdown = f'''

项目地址：https://github.com/HaujetZhao/CapsWriter-Offline

**CapsWriter-Offline** 是一个专为 Windows 打造的**完全离线**语音输入工具。

使用步骤：

1. 启动 **Server** 加载本地语音模型。空闲 5 分钟后会自动释放模型。
2. 启动 **Client** 接收快捷键。绿灯与麦克风图标表示话筒，蓝灯与屏幕图标表示电脑声音。
3. 按住 CapsLock 对麦克风说话，或按住 Home 转写电脑播放的声音。松开后输入整段文字。
4. 将音视频文件拖动到 **Client** 端 exe 文件后松开，可转录生成字幕。


特性：

1. **快、准、稳**：完全离线运行，响应极快，支持自动标点、数字 ITN 和中英间距调整。
2. **热词系统**：支持 `hot.txt` 音素级模糊匹配，准确替换专业术语，支持中英。
3. **正则替换**：支持 `hot-rule.txt` 强制替换规则。
4. **LLM 助手**：支持调用大语言模型，用于润色、翻译、代码助手等角色，可配置读取选中文字。
5. **录音归档**：默认关闭，Home 的回录不写入音频文件。
6. **浮窗位置**：默认跟随输入框。右键点击客户端托盘图标，选择“浮窗位置”可改为固定在主屏任务栏上方。
7. **托盘管理**：可复制最近的结果、添加热词、重启音频。


注意事项：

1. 当前快捷键：`{shortcuts_display}`，可在 `config_client.py` 中修改。
2. 如需在管理员权限运行的程序（如任务管理器、游戏）中输入，请**以管理员权限运行客户端**。
3. 识别结果默认去除末尾逗句号。
4. 录音保存功能：若检测到 `FFmpeg`，会以 `mp3` 压缩保存；否则保存为 `wav` 。
        '''

        console.print(Markdown(markdown), highlight=True)
        console.rule()
        console.print(f'\n当前基文件夹：[cyan underline]{os.getcwd()}[/]')
        console.print(f'\n服务端地址： [cyan underline]{Config.addr}:{Config.port}[/]')
        console.print(f'\n当前所用快捷键：[green4]{shortcuts_display}[/]')
        console.line()

        logger.debug("已显示麦克风模式启动提示")
    
    @staticmethod
    def show_file_tips() -> None:
        """显示文件转录模式的启动提示"""
        console.print(f'\n版本：[bold green]{__version__}[/]')

        markdown = '\n项目地址：https://github.com/HaujetZhao/CapsWriter-Offline'
        console.print(Markdown(markdown), highlight=True)
        console.print(f'当前基文件夹：[cyan underline]{os.getcwd()}[/]')
        console.print(f'服务端地址： [cyan underline]{Config.addr}:{Config.port}[/]')
        
        logger.debug("已显示文件转录模式启动提示")
