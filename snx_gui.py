# -*- coding: utf-8 -*-
"""Scarlet Nexus exchange-bypass - tiny desktop switch.

Double-click launcher: "ScarletNexus-Exchange.cmd" (same folder).
No administrator rights needed. Nothing is written into the game folder.
"""
import ctypes
import os
import sys
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from snx_core import SnxProcess, SnxError          # noqa: E402
from snx_exchange import ExchangePatch, PatchError, DATA_DIR  # noqa: E402


class _Sink(object):
    """Stand-in for sys.stdout / sys.stderr in a windowed (no console) build.

    Without this, any stray print() raises AttributeError on a None stream.
    """

    def __init__(self, path):
        self.path = path

    def write(self, text):
        if not text:
            return 0
        try:
            with open(self.path, 'a', encoding='utf-8') as f:
                f.write(text)
        except OSError:
            pass
        return len(text)

    def isatty(self):
        return False

    def flush(self):
        pass

    def close(self):
        pass


if sys.stdout is None:
    sys.stdout = _Sink(os.path.join(DATA_DIR, 'gui_stdout.log'))
if sys.stderr is None:
    sys.stderr = _Sink(os.path.join(DATA_DIR, 'gui_stderr.log'))

BG = '#12121a'
CARD = '#1d1d27'
CARD2 = '#262633'
FG = '#ececf2'
DIM = '#8b8b9c'
ACCENT = '#f5c542'
OK = '#5ddc7a'
WARN = '#ff8a5c'
FONT = ('Microsoft YaHei UI', 10)
FONT_BIG = ('Microsoft YaHei UI', 13, 'bold')
FONT_TITLE = ('Microsoft YaHei UI', 15, 'bold')


def dpi_fix():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass


class App(object):
    def __init__(self, root):
        import tkinter as tk
        self.tk = tk
        self.root = root
        self.patch = ExchangePatch()
        self.wanted = True          # user intent: patch should be on
        self.follow = True
        self.busy = False
        self.last_note = ''
        self._pending = None

        root.title('绯红结系 · 商店交换无视材料')
        root.configure(bg=BG)
        root.geometry('520x430')
        root.minsize(480, 400)
        root.protocol('WM_DELETE_WINDOW', self.on_close)

        tk.Label(root, text='SCARLET NEXUS', bg=BG, fg=ACCENT,
                 font=('Microsoft YaHei UI', 9, 'bold')).pack(anchor='w', padx=18, pady=(14, 0))
        tk.Label(root, text='商店交换 · 无视材料需求', bg=BG, fg=FG,
                 font=FONT_TITLE).pack(anchor='w', padx=18)
        tk.Label(root, text='只改游戏内存，不动存档、不改游戏文件；关掉游戏即完全恢复',
                 bg=BG, fg=DIM, font=('Microsoft YaHei UI', 8)).pack(anchor='w', padx=18, pady=(2, 10))

        card = tk.Frame(root, bg=CARD)
        card.pack(fill='x', padx=16, pady=4)
        self.dot = tk.Label(card, text='●', bg=CARD, fg=DIM,
                            font=('Segoe UI', 18))
        self.dot.pack(side='left', padx=(14, 6), pady=12)
        box = tk.Frame(card, bg=CARD)
        box.pack(side='left', fill='x', expand=True, pady=10)
        self.state_lbl = tk.Label(box, text='正在检查…', bg=CARD, fg=FG,
                                  font=FONT_BIG, anchor='w')
        self.state_lbl.pack(anchor='w')
        self.detail_lbl = tk.Label(box, text='', bg=CARD, fg=DIM,
                                   font=('Microsoft YaHei UI', 8), anchor='w')
        self.detail_lbl.pack(anchor='w')

        self.btn = tk.Button(root, text='开启：交换无视材料', command=self.toggle,
                             bg=ACCENT, fg='#1a1a1a', activebackground='#ffd75e',
                             activeforeground='#1a1a1a', relief='flat',
                             font=('Microsoft YaHei UI', 12, 'bold'), height=2,
                             cursor='hand2', bd=0)
        self.btn.pack(fill='x', padx=16, pady=(10, 6))

        row = tk.Frame(root, bg=BG)
        row.pack(fill='x', padx=18)
        self.follow_var = tk.BooleanVar(value=True)
        chk = self.tk.Checkbutton(row, text='跟随游戏：游戏重新启动后自动再开启',
                                  variable=self.follow_var, command=self.on_follow,
                                  bg=BG, fg=DIM, selectcolor=CARD2,
                                  activebackground=BG, activeforeground=FG,
                                  font=('Microsoft YaHei UI', 8), bd=0,
                                  highlightthickness=0)
        chk.pack(anchor='w')

        self.logbox = tk.Text(root, height=7, bg=CARD2, fg=DIM, bd=0,
                              font=('Consolas', 9), padx=10, pady=8,
                              state='disabled', wrap='word')
        self.logbox.pack(fill='both', expand=True, padx=16, pady=(8, 14))

        self.say('等待游戏启动…')
        root.after(200, self.tick)

    # ---------------------------------------------------------- helpers
    def say(self, text):
        stamp = time.strftime('%H:%M:%S')
        self.logbox.configure(state='normal')
        self.logbox.insert('end', '[%s] %s\n' % (stamp, text))
        self.logbox.see('end')
        self.logbox.configure(state='disabled')
        self.last_note = text

    def set_state(self, text, detail, color):
        self.state_lbl.configure(text=text)
        self.detail_lbl.configure(text=detail)
        self.dot.configure(fg=color)

    def set_button(self, on):
        if on:
            self.btn.configure(text='关闭：恢复材料检查', bg=CARD2, fg=FG,
                               activebackground='#33334a')
        else:
            self.btn.configure(text='开启：交换无视材料', bg=ACCENT, fg='#1a1a1a',
                               activebackground='#ffd75e')

    # ---------------------------------------------------------- actions
    def toggle(self):
        self.wanted = not self.wanted
        self.say('已请求开启' if self.wanted else '已请求关闭')
        if self._pending:
            try:
                self.root.after_cancel(self._pending)
            except Exception:
                pass
            self._pending = None
        self.tick()

    def on_follow(self):
        self.follow = bool(self.follow_var.get())
        self.say('跟随游戏：%s' % ('开' if self.follow else '关'))

    def on_close(self):
        try:
            if self.patch.applied:
                self.patch.disable()
        except Exception:
            pass
        self.root.destroy()

    # ---------------------------------------------------------- main loop
    def tick(self, force=False):
        self._pending = None
        if self.busy:
            self._pending = self.root.after(1200, self.tick)
            return
        self.busy = True
        try:
            self._tick_once()
        except Exception as exc:
            self.say('异常：%s' % exc)
        finally:
            self.busy = False
        self._pending = self.root.after(1500, self.tick)

    def _tick_once(self):
        pids = [pid for pid, exe in SnxProcess.find_pid() if 'shipping' in exe]

        if not pids:
            if self.patch.alive():
                self.patch.detach()
                self.say('游戏已退出，补丁随之消失（存档没有任何改动）')
            self.set_state('游戏未运行', '启动绯红结系后这里会自动连接', DIM)
            self.set_button(False)
            return

        if not self.patch.alive():
            if not self.patch.attach():
                self.set_state('连接失败', '游戏在跑，但打不开它的进程', WARN)
                return
            self.say('已连接游戏')
            # adopt a patch applied by a previous run
            if self.patch.status() == 'patched-or-unknown':
                if self.patch.adopt():
                    self.wanted = True
                    self.say('检测到补丁已在生效，已接管')

        if self.wanted:
            if not self.patch.applied:
                try:
                    self.patch.enable()
                    self.say('已开启：交换时不再检查材料')
                except (PatchError, SnxError) as exc:
                    self.set_state('开启失败', str(exc), WARN)
                    self.say('开启失败：%s' % exc)
                    return
            rva = 'rva=0x%X' % self.patch.rva if self.patch.rva else ''
            self.set_state('已开启 · 交换不检查材料',
                           '补丁点 %s（内存中，重启游戏即复原；材料仍可能被扣）' % rva, OK)
            self.set_button(True)
        else:
            if self.patch.applied:
                try:
                    self.patch.disable()
                    self.say('已关闭：材料检查恢复正常')
                except (PatchError, SnxError) as exc:
                    self.say('关闭失败：%s' % exc)
            self.set_state('已连接 · 未开启', '点上面的按钮开启', DIM)
            self.set_button(False)


def main(argv):
    if '--probe' in argv:
        # support mode: write a small report next to the state file
        import ctypes
        import ctypes.wintypes as wt
        import snx_core
        lines = []

        def rec(s):
            lines.append(s)
            print(s)

        rec('frozen=%s' % getattr(sys, 'frozen', False))
        ti = snx_core.token_integrity()
        rec('integrity=%s' % (('0x%X' % ti) if isinstance(ti, int) else repr(ti)))
        rec('data_dir=%s' % DATA_DIR)
        rec('temp=%r' % os.environ.get('TEMP'))
        rec('mypid=%d user=%r' % (snx_core.k32.GetCurrentProcessId(),
                                  os.environ.get('USERNAME')))
        adv = ctypes.WinDLL('advapi32', use_last_error=True)
        tok = wt.HANDLE()
        adv.OpenProcessToken.argtypes = [wt.HANDLE, wt.DWORD,
                                        ctypes.POINTER(wt.HANDLE)]
        if adv.OpenProcessToken(snx_core.k32.GetCurrentProcess(), 0x0008,
                                ctypes.byref(tok)):
            val = wt.DWORD(0)
            ln = wt.DWORD(0)
            if adv.GetTokenInformation(tok, 29, ctypes.byref(val), 4,
                                       ctypes.byref(ln)):
                rec('is_appcontainer=%d' % val.value)
            snx_core.k32.CloseHandle(tok)
        try:
            rec('toolhelp=%r' % (SnxProcess.find_pid(),))
        except Exception as exc:
            rec('toolhelp FAILED %r' % (exc,))
        try:
            psapi = ctypes.WinDLL('psapi', use_last_error=True)
            arr = (ctypes.c_ulong * 8192)()
            need = ctypes.c_ulong(0)
            psapi.EnumProcesses(arr, ctypes.sizeof(arr), ctypes.byref(need))
            rec('EnumProcesses pidcount=%d'
                % (need.value // ctypes.sizeof(ctypes.c_ulong)))
        except Exception as exc:
            rec('EnumProcesses FAILED %r' % (exc,))
        for pid in (31644,):
            h = snx_core.k32.OpenProcess(0x1F0FFF, False, pid)
            rec('OpenProcess(%d all)=%r err=%r'
                % (pid, bool(h), ctypes.get_last_error()))
            if h:
                snx_core.k32.CloseHandle(h)
        try:
            with open(os.path.join(DATA_DIR, 'probe.txt'), 'w',
                      encoding='utf-8') as f:
                f.write('\n'.join(lines))
        except Exception as exc:
            rec('write report failed: %r' % (exc,))
        return 0
    import tkinter as tk
    dpi_fix()
    root = tk.Tk()
    app = App(root)
    if '--selftest' in argv:
        def finish():
            print('SELFTEST last_note=%r' % app.last_note)
            print('SELFTEST state=%r detail=%r'
                  % (app.state_lbl.cget('text'), app.detail_lbl.cget('text')))
            print('SELFTEST applied=%s rva=0x%X'
                  % (app.patch.applied, app.patch.rva or 0))
            root.destroy()
        root.after(2500, finish)
    root.mainloop()
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main(sys.argv))
    except Exception:
        err = os.path.join(DATA_DIR, 'gui_error.log')
        with open(err, 'w', encoding='utf-8') as f:
            f.write(traceback.format_exc())
        try:
            import tkinter.messagebox as mb
            import tkinter as tk
            r = tk.Tk()
            r.withdraw()
            mb.showerror('启动失败', '详情见 %s' % err)
        except Exception:
            pass
        sys.exit(1)
