#!/usr/bin/env python3
"""PomodoroPlus — Pomodoro timer with AI break suggestions."""

import rumps
import threading
import time
import json
import urllib.request
import subprocess
import os
import tempfile
from datetime import datetime
from PIL import Image, ImageDraw
from Foundation import NSBlockOperation, NSOperationQueue

# ── Config ──
WORK_MIN = 25
BREAK_MIN = 5
DEEPSEEK_URL = "https://api.deepseek.com/v1/chat/completions"
KEYCHAIN_ACCOUNT = "PomodoroPlus"
KEYCHAIN_SERVICE = "com.pomodoroplus.apikey"

def main_thread(fn):
    op = NSBlockOperation.alloc().init()
    op.addExecutionBlock_(fn)
    NSOperationQueue.mainQueue().addOperation_(op)

def get_api_key():
    r = subprocess.run(["security","find-generic-password","-a",KEYCHAIN_ACCOUNT,"-s",KEYCHAIN_SERVICE,"-w"],
                       capture_output=True,text=True,timeout=5)
    return r.stdout.strip() if r.returncode == 0 else ""

def store_api_key(key):
    subprocess.run(["security","delete-generic-password","-a",KEYCHAIN_ACCOUNT,"-s",KEYCHAIN_SERVICE],
                   capture_output=True,timeout=5)
    r = subprocess.run(["security","add-generic-password","-a",KEYCHAIN_ACCOUNT,"-s",KEYCHAIN_SERVICE,"-w",key,"-U"],
                       capture_output=True,timeout=5)
    return r.returncode == 0

def call_ai(prompt):
    key = get_api_key()
    if not key: return None
    data = json.dumps({"model":"deepseek-chat","messages":[
        {"role":"system","content":"You are a productivity coach. Suggest one short, specific break activity (Chinese + English, 1 sentence each). Be creative."},
        {"role":"user","content":prompt}
    ],"temperature":0.8,"max_tokens":200}).encode()
    req = urllib.request.Request(DEEPSEEK_URL,data=data,
        headers={"Authorization":f"Bearer {key}","Content-Type":"application/json"},method="POST")
    try:
        with urllib.request.urlopen(req,timeout=15) as resp:
            return json.loads(resp.read())["choices"][0]["message"]["content"]
    except: return None

def create_icon():
    img = Image.new("RGBA",(32,32),(0,0,0,0))
    draw = ImageDraw.Draw(img)
    # Tomato shape
    draw.ellipse([4,6,28,28],fill=(255,80,80,255))
    draw.ellipse([8,2,24,8],fill=(60,180,60,255))
    path = os.path.join(tempfile.gettempdir(),"pomodoroplus_icon.png")
    img.save(path,"PNG")
    return path

class PomodoroPlus(rumps.App):
    def __init__(self):
        icon_path = create_icon()
        super().__init__("🍅", icon=icon_path, template=False)
        self.state = "idle"  # idle / work / break
        self.remaining = WORK_MIN * 60
        self.session_log = []
        self.timer = rumps.Timer(self.tick, 1)
        self.build_menu()

    def build_menu(self):
        self.menu.clear()
        status = self._status_text()
        self.menu.add(rumps.MenuItem(status))
        self.menu.add(rumps.separator)

        if self.state == "idle":
            self.menu.add(rumps.MenuItem("▶️  开始工作 / Start Work", callback=self.start_work))
        elif self.state == "work":
            self.menu.add(rumps.MenuItem("⏸️  暂停 / Pause", callback=self.pause))
        elif self.state == "break":
            self.menu.add(rumps.MenuItem("▶️  继续工作 / Next Work", callback=self.start_work))

        self.menu.add(rumps.MenuItem("⏹️  重置 / Reset", callback=self.reset))
        self.menu.add(rumps.separator)

        if self.session_log:
            log_menu = rumps.MenuItem("📋 历史 / History")
            for entry in self.session_log[-5:]:
                log_menu.add(rumps.MenuItem(entry))
            self.menu.add(log_menu)
            self.menu.add(rumps.separator)

        self.menu.add(rumps.MenuItem("⚙️  设置 API Key / Settings", callback=self.settings))
        self.menu.add(rumps.MenuItem("❌  退出 / Quit", callback=rumps.quit_application))

    def _status_text(self):
        if self.state == "idle":
            return "🍅 准备就绪 / Ready"
        mins, secs = divmod(self.remaining, 60)
        label = "专注 Work" if self.state == "work" else "休息 Break"
        return f"{'🍅' if self.state=='work' else '☕'} {label}: {mins:02d}:{secs:02d}"

    def start_work(self, _=None):
        self.state = "work"
        self.remaining = WORK_MIN * 60
        self.timer.start()
        self.build_menu()
        main_thread(lambda: rumps.notification("PomodoroPlus","🍅 开始专注","25分钟，全力以赴！"))

    def pause(self, _=None):
        self.timer.stop()
        self.state = "idle"
        self.build_menu()

    def reset(self, _=None):
        self.timer.stop()
        self.state = "idle"
        self.remaining = WORK_MIN * 60
        self.build_menu()

    def tick(self, _):
        if self.state == "idle":
            self.timer.stop()
            return
        self.remaining -= 1
        self.title = self._status_text()

        if self.remaining <= 0:
            self.timer.stop()
            if self.state == "work":
                self._work_done()
            else:
                self._break_done()

    def _work_done(self):
        now = datetime.now().strftime("%H:%M")
        self.session_log.append(f"🍅 {now} 完成1个番茄")
        main_thread(lambda: rumps.notification("PomodoroPlus","🎉 番茄完成！","休息5分钟吧 ☕"))
        self.state = "break"
        self.remaining = BREAK_MIN * 60
        self.timer.start()
        self.build_menu()
        # AI suggestion in background
        threading.Thread(target=self._suggest_break, daemon=True).start()

    def _break_done(self):
        main_thread(lambda: rumps.notification("PomodoroPlus","☕ 休息结束","开始下一个番茄！🍅"))
        self.state = "idle"
        self.remaining = WORK_MIN * 60
        self.build_menu()

    def _suggest_break(self):
        suggestion = call_ai(f"It's {datetime.now().strftime('%H:%M')}. Suggest a 5-minute break activity.")
        if suggestion:
            main_thread(lambda: rumps.notification("PomodoroPlus","💡 AI 休息建议", suggestion[:80]))

    def settings(self, _):
        current = get_api_key()
        masked = current[:10]+"..."+current[-4:] if current else "未设置"
        win = rumps.Window(title="⚙️ 设置 / Settings",
            message=f"DeepSeek API Key: {masked}\n（可选 — 用于AI休息建议）\n\n输入新Key：",
            default_text="", ok="保存", cancel="取消")
        r = win.run()
        if r.clicked == 1 and r.text.strip():
            store_api_key(r.text.strip())
            rumps.notification("PomodoroPlus","✅ Key已保存","")

if __name__ == "__main__":
    app = PomodoroPlus()
    app.run()
