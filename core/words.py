"""The few sentences people see outside the page: notices and small system messages. The page's own are in web/text.js."""
import locale
import os
import re
import subprocess
import sys

from . import config

LANGUAGES = ("en", "zh", "ko", "ja")
WORDS = {
    "waiting": ("{0} is waiting for your answer", "{0} 在等你回答", "{0}: 답변을 기다리고 있습니다", "{0} が回答を待っています"),
    "done": ("{0} finished a task", "{0} 完成了一个任务", "{0}: 작업을 마쳤습니다", "{0} がタスクを完了しました"),
    "needs_you": ("A task by {0} needs you", "{0} 的任务等你处理", "{0}: 작업에 확인이 필요합니다", "{0} のタスクに対応が必要です"),
    "stuck": ("{0} kept repeating the same thing, so the step is paused", "{0} 一直在重复同一个操作，这一步已暂停",
              "{0}: 같은 일을 반복해서 단계를 멈췄습니다", "{0} が同じことを繰り返したため、手順を止めました"),
    "late": ("{0} gave no report for two and a half hours, so the step was stopped", "{0} 两个半小时没有交阶段汇报，这一步已停下",
             "{0}: 두 시간 반 동안 중간 보고가 없어 단계를 멈췄습니다", "{0} から2時間半たっても途中報告がなく、手順を止めました"),
    "long": ("The task by {0} has taken 12 hours of work. Should it go on?", "{0} 的任务已经做了 12 小时，要继续吗？",
             "{0}: 작업에 12시간이 걸렸습니다. 계속할까요?", "{0} のタスクの作業時間が12時間になりました。続けますか？"),
    "blocked": ("{0} stopped: a serious problem is still there", "{0} 已停下：严重问题还没解决",
                "{0}: 심각한 문제가 해결되지 않아 멈췄습니다", "{0} が停止しました：重大な問題が残っています"),
    "failed": ("A task by {0} failed", "{0} 的任务失败了", "{0}: 작업에 실패했습니다", "{0} のタスクが失敗しました"),
    "quota_low": ("{0} has {1}% left ({2})", "{0} 还剩 {1}%（{2}）", "{0}: {1}% 남았습니다({2})", "{0} の残りは {1}% です（{2}）"),
    "look": ("Click to see it", "点击查看", "클릭해서 보기", "クリックして見る"),
    "look_usage": ("Click to see the usage", "点击查看用量", "클릭해서 사용량 보기", "クリックして使用量を見る"),
    "test": ("Test message from AI Collaborator", "AI 协作台的测试消息", "AI Collaborator의 테스트 메시지입니다", "AI Collaborator からのテストメッセージです"),
    "busy": ("The hub is already starting or closing. Try again in a moment", "协作台正在启动或关闭，请稍后再试",
             "AI Collaborator가 시작되거나 종료되는 중입니다. 잠시 후 다시 시도하세요", "AI Collaborator は起動中か終了中です。少し待ってからもう一度お試しください"),
    "port": ("Port {0} is in use by another program. Pick another one in local/settings.json", "端口 {0} 被其他程序占用，请在 local/settings.json 里换一个",
             "다른 프로그램이 포트 {0}을(를) 쓰고 있습니다. local/settings.json에서 다른 포트를 고르세요",
             "ポート {0} は別のプログラムが使っています。local/settings.json で別のポートを指定してください"),
    "browser": ("No Edge or Chrome was found, so the hub opened in your browser at {0}. To close it, run: python hub.py stop",
                "没找到 Edge 或 Chrome，协作台已在默认浏览器打开：{0}。要关闭它，请运行 python hub.py stop",
                "Edge나 Chrome을 찾지 못해 기본 브라우저에서 열었습니다: {0}. 종료하려면 python hub.py stop을 실행하세요",
                "Edge や Chrome が見つからないため、既定のブラウザーで開きました：{0}。終了するには python hub.py stop を実行してください"),
}


def system():
    """The language of the computer, or English if it isn't one of ours."""
    name = ""
    try:
        if os.name == "nt":
            import ctypes
            name = locale.windows_locale.get(ctypes.windll.kernel32.GetUserDefaultUILanguage(), "")
        elif sys.platform == "darwin":
            for key in ("AppleLanguages", "AppleLocale"):  # The language of the menus comes first. The region can be another one.
                found = re.search(r"[A-Za-z]{2}", subprocess.run(["defaults", "read", "-g", key], capture_output=True, text=True, timeout=5).stdout)
                if found:
                    name = found[0]
                    break
        else:
            name = next((os.environ[k] for k in ("LC_ALL", "LC_MESSAGES", "LANG") if os.environ.get(k)), "")
    except (OSError, subprocess.SubprocessError, AttributeError):
        pass
    return name.strip()[:2].lower() if name.strip()[:2].lower() in LANGUAGES else "en"


def period(name, place):
    """The name of a limit, such as "Gemini: 5 hours", in the user's language."""
    units = dict(minute=(" 分钟", "분", "分"), hour=(" 小时", "시간", "時間"), day=(" 天", "일", "日"))
    return re.sub(r"(\d+) (minute|hour|day)s?\b", lambda m: m[1] + units[m[2]][place - 1], name) if place else name


def say(key, *values):
    try:
        chosen = config.settings()["language"]
    except config.ConfigError:
        chosen = "auto"
    place = LANGUAGES.index(system() if chosen == "auto" else chosen)
    if key == "quota_low":
        values = (*values[:2], period(values[2], place))
    return WORDS[key][place].format(*values)
