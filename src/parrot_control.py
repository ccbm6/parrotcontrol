#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Parrot Control - مركز تحكم باروت (GTK3)"""
import os, re, sys, json, glob, shutil, threading, subprocess, time

HOME = os.path.expanduser("~")
CFG = os.path.join(HOME, ".config", "parrot-control")
DISPLAY_FILE = os.path.join(CFG, "display.json")
AUTOSTART = os.path.join(HOME, ".config", "autostart", "parrot-control-display.desktop")
DCONF_FILE = os.path.join(CFG, "mate-settings.dconf")
LAPTOP_PREFIX = ("eDP", "LVDS", "DSI")


def sh(cmd, timeout=None):
    try:
        r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout)
        return r.returncode, (r.stdout + r.stderr).strip()
    except subprocess.TimeoutExpired:
        return 124, "انتهت المهلة"


# ---------------- الشاشة ----------------
def xrandr_state():
    _, out = sh("xrandr --query")
    res = []
    for line in out.splitlines():
        m = re.match(r"^(\S+) (connected|disconnected)( primary)?( (\d+x\d+)\+(\d+)\+(\d+))?", line)
        if m:
            res.append({"name": m.group(1), "connected": m.group(2) == "connected",
                        "primary": bool(m.group(3)), "active": bool(m.group(4)),
                        "mode": m.group(5), "x": m.group(6), "y": m.group(7)})
    return res


def build_cmd(state):
    parts = []
    for o in state:
        if not o["connected"]:
            continue
        if o["active"]:
            p = f"--output {o['name']} --mode {o['mode']} --pos {o['x']}x{o['y']}"
            if o["primary"]:
                p += " --primary"
            parts.append(p)
        else:
            parts.append(f"--output {o['name']} --off")
    return "xrandr " + " ".join(parts) if parts else ""


def save_profile():
    state = xrandr_state()
    if not any(o["active"] for o in state):
        return False, "لا توجد شاشة نشطة لحفظها"
    os.makedirs(CFG, exist_ok=True)
    data = {"cmd": build_cmd(state),
            "on": [o["name"] for o in state if o["active"]]}
    with open(DISPLAY_FILE, "w") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    return True, data["cmd"]


def apply_profile():
    """يطبّق الإعداد المحفوظ فقط إذا كانت إحدى الشاشات المفعّلة فيه متصلة (حتى لا تصبح الشاشة سوداء)."""
    if not os.path.exists(DISPLAY_FILE):
        return False, "لا يوجد إعداد محفوظ"
    with open(DISPLAY_FILE) as f:
        data = json.load(f)
    connected = {o["name"] for o in xrandr_state() if o["connected"]}
    if not connected.intersection(data["on"]):
        return False, "الشاشة المحفوظة غير متصلة حاليًا — لم يتم تغيير شيء"
    rc, out = sh(data["cmd"])
    return rc == 0, out or data["cmd"]


if "--apply-display" in sys.argv:
    time.sleep(1)
    print(apply_profile()[1])
    sys.exit(0)

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, GLib, Pango


def human(n):
    for u in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f} {u}"
        n /= 1024
    return f"{n:.1f} TB"


def path_size(p):
    try:
        if os.path.isfile(p):
            return os.path.getsize(p)
        t = 0
        for r, _, fs in os.walk(p):
            for f in fs:
                try:
                    t += os.path.getsize(os.path.join(r, f))
                except OSError:
                    pass
        return t
    except OSError:
        return 0


def desktop_env():
    d = (os.environ.get("XDG_CURRENT_DESKTOP", "") + os.environ.get("DESKTOP_SESSION", "")).lower()
    for k in ("mate", "kde", "plasma", "xfce", "gnome"):
        if k in d:
            return "kde" if k == "plasma" else k
    return "unknown"


class App(Gtk.Window):
    def __init__(self):
        super().__init__(title="مركز تحكم باروت — Parrot Control")
        self.set_default_size(860, 680)
        self.connect("destroy", Gtk.main_quit)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.add(root)
        nb = Gtk.Notebook()
        root.pack_start(nb, True, True, 0)
        for title, builder in (("سطح المكتب", self.tab_desktop), ("الإعدادات الأساسية", self.tab_essentials),
                               ("الشاشة", self.tab_display), ("النسخ الاحتياطي", self.tab_backup),
                               ("التنظيف", self.tab_cleanup)):
            sw = Gtk.ScrolledWindow()
            sw.add(builder())
            nb.append_page(sw, Gtk.Label(label=title))
        self.logview = Gtk.TextView(editable=False, wrap_mode=Gtk.WrapMode.WORD_CHAR)
        self.logview.modify_font(Pango.FontDescription("monospace 9"))
        lsw = Gtk.ScrolledWindow()
        lsw.set_size_request(-1, 170)
        lsw.add(self.logview)
        root.pack_start(lsw, False, False, 0)

    # ---------- أدوات مساعدة ----------
    def log(self, t):
        GLib.idle_add(self._log, t)

    def _log(self, t):
        b = self.logview.get_buffer()
        b.insert(b.get_end_iter(), t + "\n")
        self.logview.scroll_to_mark(b.create_mark(None, b.get_end_iter(), False), 0, False, 0, 0)

    def run(self, cmd, title, after=None):
        self.log(f"▶ {title}")

        def w():
            rc, out = sh(cmd)
            self.log(out or "(لا مخرجات)")
            self.log("✔ تم" if rc == 0 else f"✖ رمز الخروج {rc}")
            if after:
                GLib.idle_add(after)
        threading.Thread(target=w, daemon=True).start()

    def confirm(self, msg):
        d = Gtk.MessageDialog(transient_for=self, modal=True, message_type=Gtk.MessageType.QUESTION,
                              buttons=Gtk.ButtonsType.YES_NO, text=msg)
        r = d.run()
        d.destroy()
        return r == Gtk.ResponseType.YES

    def info(self, msg):
        d = Gtk.MessageDialog(transient_for=self, modal=True, message_type=Gtk.MessageType.INFO,
                              buttons=Gtk.ButtonsType.OK, text=msg)
        d.run()
        d.destroy()

    def page(self):
        b = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        b.set_border_width(12)
        return b

    def btn(self, box, text, cb):
        b = Gtk.Button(label=text)
        b.connect("clicked", lambda *_: cb())
        box.pack_start(b, False, False, 0)
        return b

    def lbl(self, box, text):
        l = Gtk.Label(label=text, xalign=0)
        l.set_line_wrap(True)
        box.pack_start(l, False, False, 0)

    # ---------- سطح المكتب ----------
    def tab_desktop(self):
        p = self.page()
        de = desktop_env()
        self.lbl(p, f"سطح المكتب المكتشف: {de.upper()}")
        if de == "mate":
            self.btn(p, "إعادة تشغيل اللوحة (القائمة والشريط)", lambda: self.run(
                "killall mate-panel 2>/dev/null; sleep 1; setsid -f mate-panel --replace >/dev/null 2>&1; echo تم",
                "إعادة تشغيل mate-panel"))
            self.btn(p, "إرجاع تخطيط اللوحة الافتراضي (يعيد قائمة النظام)", self.mate_reset_panel)
            self.btn(p, "إعادة تشغيل مدير النوافذ (marco)", lambda: self.run(
                "setsid -f marco --replace >/dev/null 2>&1; echo تم", "إعادة تشغيل marco"))
            self.btn(p, "إعادة أيقونات سطح المكتب (caja)", lambda: self.run(
                "killall caja 2>/dev/null; setsid -f caja -n --force-desktop >/dev/null 2>&1; echo تم", "إعادة caja"))
            self.btn(p, "إعادة تثبيت حزم اللوحة والقوائم", lambda: self.run(
                "pkexec apt install --reinstall -y mate-panel mate-menus mate-applets", "إعادة تثبيت mate-panel"))
            self.btn(p, "فتح أداة mate-tweak (اختيار تخطيط اللوحة)", lambda: self.run(
                "which mate-tweak >/dev/null && setsid -f mate-tweak >/dev/null 2>&1 && echo فُتحت || echo 'غير مثبتة: sudo apt install mate-tweak'",
                "mate-tweak"))
            self.btn(p, "حفظ إعدادات MATE الحالية", lambda: self.run(
                f"mkdir -p '{CFG}' && dconf dump /org/mate/ > '{DCONF_FILE}' && echo 'حُفظت في {DCONF_FILE}'", "حفظ الإعدادات"))
            self.btn(p, "استرجاع إعدادات MATE المحفوظة", lambda: self.run(
                f"[ -f '{DCONF_FILE}' ] && dconf load /org/mate/ < '{DCONF_FILE}' && echo 'تم الاسترجاع' || echo 'لا يوجد ملف محفوظ'",
                "استرجاع الإعدادات"))
            self.btn(p, "تصفير كل إعدادات MATE (يحتاج تسجيل خروج)", self.mate_reset_all)
        elif de == "kde":
            self.btn(p, "إعادة تشغيل plasmashell (اللوحة)", lambda: self.run(
                "(kquitapp6 plasmashell || kquitapp5 plasmashell) 2>/dev/null; sleep 1; setsid -f plasmashell >/dev/null 2>&1; echo تم",
                "إعادة plasmashell"))
        elif de == "xfce":
            self.btn(p, "إعادة تشغيل لوحة XFCE", lambda: self.run("xfce4-panel -r; echo تم", "xfce4-panel"))
        else:
            self.lbl(p, "لم يتم التعرف على سطح المكتب، شغّل البرنامج من داخل الجلسة الرسومية.")
        return p

    def mate_reset_panel(self):
        if self.confirm("سيتم تصفير إعدادات اللوحة وإرجاعها للوضع الافتراضي. متابعة؟"):
            self.run("dconf reset -f /org/mate/panel/ && killall mate-panel 2>/dev/null; sleep 1; "
                     "setsid -f mate-panel --replace >/dev/null 2>&1; echo تم", "تصفير تخطيط اللوحة")

    def mate_reset_all(self):
        if self.confirm("سيتم تصفير كل إعدادات MATE (المظهر، الاختصارات، اللوحة). متابعة؟"):
            self.run("dconf reset -f /org/mate/ && echo 'تم — سجّل الخروج ثم الدخول'", "تصفير كل الإعدادات")

    # ---------- الإعدادات الأساسية ----------
    def tab_essentials(self):
        p = self.page()
        self.lbl(p, "الإعدادات الأهم لجهاز بذاكرة 4GB وقرص HDD:")
        self.btn(p, "عرض معلومات النظام والحالة", lambda: self.run(
            "echo '--- النظام'; grep PRETTY /etc/os-release; uname -r; "
            "echo '--- المعالج'; grep -m1 'model name' /proc/cpuinfo; "
            "echo '--- الذاكرة'; free -h; echo '--- السواب'; swapon --show; "
            "echo '--- القرص'; df -h / /home 2>/dev/null; "
            "echo '--- الشاشة'; lspci 2>/dev/null | grep -i vga; "
            "echo '--- خدمات ثقيلة مفعّلة'; systemctl list-unit-files --state=enabled 2>/dev/null | grep -E 'apache2|postgresql|mariadb|mysql|nginx|docker' || echo لا يوجد",
            "معلومات النظام"))
        self.btn(p, "تحديث النظام (apt update + full-upgrade)", lambda: self.run(
            "pkexec sh -c 'apt update && apt -y full-upgrade'", "تحديث النظام"))
        self.btn(p, "تفعيل zram (ضغط الذاكرة — مفيد لـ 4GB)", lambda: self.run(
            "pkexec sh -c 'apt install -y zram-tools && systemctl enable --now zramswap || systemctl enable --now zramswap.service'",
            "تفعيل zram"))
        self.btn(p, "منع إيقاف الجهاز عند إغلاق غطاء اللابتوب", lambda: self.run(
            "pkexec sh -c \"mkdir -p /etc/systemd/logind.conf.d && printf '[Login]\\nHandleLidSwitch=ignore\\nHandleLidSwitchExternalPower=ignore\\nHandleLidSwitchDocked=ignore\\n' > /etc/systemd/logind.conf.d/50-lid.conf\" && echo 'يسري بعد إعادة التشغيل'",
            "تعطيل إيقاف الغطاء"))
        self.btn(p, "لوحة المفاتيح: إنجليزي + عربي (Alt+Shift)", lambda: self.run(
            "setxkbmap -layout us,ara -option grp:alt_shift_toggle; pkexec localectl set-x11-keymap us,ara '' '' grp:alt_shift_toggle; echo تم",
            "ضبط لوحة المفاتيح"))
        self.btn(p, "إيقاف الخدمات الثقيلة من الإقلاع (apache/mysql/postgres/nginx)", lambda: self.run(
            "pkexec sh -c 'for s in apache2 postgresql mariadb mysql nginx; do systemctl list-unit-files | grep -q \"^$s\" && systemctl disable --now $s && echo أُوقفت $s; done; echo انتهى'",
            "إيقاف خدمات"))
        self.btn(p, "ضبط المنطقة الزمنية: Asia/Aden", lambda: self.run(
            "pkexec timedatectl set-timezone Asia/Aden && echo تم", "المنطقة الزمنية"))
        return p

    # ---------- الشاشة ----------
    def tab_display(self):
        p = self.page()
        self.lbl(p, "لإطفاء شاشة اللابتوب المعطوبة واعتماد الشاشة الخارجية وحفظ ذلك:")
        self.btn(p, "عرض الشاشات الحالية", self.show_outputs)
        self.btn(p, "① إطفاء شاشة اللابتوب + اعتماد الخارجية + حفظ", self.auto_external)
        self.btn(p, "حفظ الوضع الحالي للشاشات كما هو", self.save_now)
        self.btn(p, "تطبيق الإعداد المحفوظ الآن", lambda: self.run_fn(apply_profile, "تطبيق الإعداد المحفوظ"))
        self.btn(p, "② تطبيق الإعداد تلقائيًا عند كل تسجيل دخول", self.enable_autostart)
        self.btn(p, "إلغاء التطبيق التلقائي", self.disable_autostart)
        self.btn(p, "③ تطبيقه أيضًا على شاشة تسجيل الدخول (LightDM)", self.lightdm)
        self.btn(p, "طوارئ: إعادة تشغيل شاشة اللابتوب", self.emergency)
        self.lbl(p, "أمان: لا يُطفأ اللابتوب عند الإقلاع إلا إذا كانت الشاشة الخارجية متصلة.")
        return p

    def run_fn(self, fn, title):
        self.log(f"▶ {title}")

        def w():
            ok, msg = fn()
            self.log(msg)
            self.log("✔ تم" if ok else "✖ لم يتم")
        threading.Thread(target=w, daemon=True).start()

    def show_outputs(self):
        for o in xrandr_state():
            st = "متصلة" if o["connected"] else "غير متصلة"
            if o["active"]:
                st += f" — مفعّلة {o['mode']}"
            self.log(f"{o['name']}: {st}")

    def laptop_and_ext(self):
        st = [o for o in xrandr_state() if o["connected"]]
        lap = next((o["name"] for o in st if o["name"].startswith(LAPTOP_PREFIX)), None)
        ext = next((o["name"] for o in st if not o["name"].startswith(LAPTOP_PREFIX)), None)
        return lap, ext

    def auto_external(self):
        lap, ext = self.laptop_and_ext()
        if not ext:
            self.info("لم تُكتشف شاشة خارجية متصلة. وصّلها أولًا.")
            return
        if not lap:
            self.info("لم تُكتشف شاشة اللابتوب (قد تكون مطفأة أصلًا). استخدم زر الحفظ.")
            return
        if not self.confirm(f"سيتم تفعيل {ext} كشاشة رئيسية وإطفاء {lap}. متابعة؟"):
            return
        self.log("▶ ضبط الشاشة")

        def w():
            rc, out = sh(f"xrandr --output {ext} --auto --primary --output {lap} --off")
            time.sleep(2)
            ok, msg = save_profile()
            self.log(out or "تم تطبيق الأمر")
            self.log(("✔ حُفظ: " if ok else "✖ ") + msg)
        threading.Thread(target=w, daemon=True).start()

    def save_now(self):
        ok, msg = save_profile()
        self.log(("✔ حُفظ: " if ok else "✖ ") + msg)

    def enable_autostart(self):
        if not os.path.exists(DISPLAY_FILE):
            self.info("احفظ إعداد الشاشة أولًا.")
            return
        os.makedirs(os.path.dirname(AUTOSTART), exist_ok=True)
        with open(AUTOSTART, "w") as f:
            f.write("[Desktop Entry]\nType=Application\nName=Parrot Display Profile\n"
                    "Exec=parrot-control --apply-display\nX-GNOME-Autostart-enabled=true\n")
        self.log("✔ فُعّل التطبيق التلقائي عند الدخول")

    def disable_autostart(self):
        if os.path.exists(AUTOSTART):
            os.remove(AUTOSTART)
        self.log("✔ أُلغي التطبيق التلقائي")

    def lightdm(self):
        if not os.path.exists(DISPLAY_FILE):
            self.info("احفظ إعداد الشاشة أولًا.")
            return
        with open(DISPLAY_FILE) as f:
            data = json.load(f)
        first = data["on"][0]
        script = f"#!/bin/sh\nxrandr | grep -q '^{first} connected' && {data['cmd']}\nexit 0\n"
        tmp = os.path.join(CFG, "lightdm-display-setup.sh")
        with open(tmp, "w") as f:
            f.write(script)
        cmd = (f"pkexec sh -c \"install -m755 '{tmp}' /usr/local/bin/parrot-display-setup && "
               "mkdir -p /etc/lightdm/lightdm.conf.d && "
               "printf '[Seat:*]\\ndisplay-setup-script=/usr/local/bin/parrot-display-setup\\n' "
               "> /etc/lightdm/lightdm.conf.d/50-parrot-display.conf\" && echo 'يسري عند الإقلاع القادم'")
        self.run(cmd, "ضبط شاشة تسجيل الدخول")

    def emergency(self):
        lap, _ = self.laptop_and_ext()
        if not lap:
            rc, out = sh("xrandr --query")
            names = [l.split()[0] for l in out.splitlines() if " connected" in l or " disconnected" in l]
            lap = next((n for n in names if n.startswith(LAPTOP_PREFIX)), None)
        if lap:
            self.run(f"xrandr --output {lap} --auto", "تشغيل شاشة اللابتوب")
        else:
            self.log("لم يُعثر على مخرج اللابتوب")

    # ---------- النسخ الاحتياطي ----------
    def tab_backup(self):
        p = self.page()
        self.lbl(p, "نسخ أدوات OSINT وغيرها (الحزم + الملفات المختارة):")
        row = Gtk.Box(spacing=6)
        self.dest = Gtk.Entry(text=os.path.join(HOME, "parrot-backup"))
        row.pack_start(self.dest, True, True, 0)
        b = Gtk.Button(label="اختيار مجلد")
        b.connect("clicked", lambda *_: self.pick_dest())
        row.pack_start(b, False, False, 0)
        p.pack_start(row, False, False, 0)
        self.checks = []
        cands = [("tools", True), ("Tools", True), ("go/bin", True), (".local/bin", True),
                 (".local/share/pipx", True), (".cargo/bin", True), (".config", False)]
        for rel, on in cands:
            full = os.path.join(HOME, rel)
            if os.path.exists(full):
                self.add_check(p, full, on)
        if os.path.isdir("/opt"):
            self.add_check(p, "/opt", True)
        self.checkbox_area = p
        self.btn(p, "إضافة مجلد آخر…", self.add_folder)
        self.btn(p, "▶ إنشاء نسخة احتياطية", self.do_backup)
        self.btn(p, "⟲ استرجاع من نسخة احتياطية", self.do_restore)
        return p

    def add_check(self, box, path, on):
        c = Gtk.CheckButton(label=path)
        c.set_active(on)
        box.pack_start(c, False, False, 0)
        c.show()
        self.checks.append(c)

    def pick_dest(self):
        d = Gtk.FileChooserDialog(title="اختر مجلد النسخ", parent=self, action=Gtk.FileChooserAction.SELECT_FOLDER)
        d.add_buttons("إلغاء", Gtk.ResponseType.CANCEL, "اختيار", Gtk.ResponseType.OK)
        if d.run() == Gtk.ResponseType.OK:
            self.dest.set_text(d.get_filename())
        d.destroy()

    def add_folder(self):
        d = Gtk.FileChooserDialog(title="اختر مجلدًا", parent=self, action=Gtk.FileChooserAction.SELECT_FOLDER)
        d.add_buttons("إلغاء", Gtk.ResponseType.CANCEL, "إضافة", Gtk.ResponseType.OK)
        if d.run() == Gtk.ResponseType.OK:
            self.add_check(self.checkbox_area, d.get_filename(), True)
        d.destroy()

    def do_backup(self):
        dest = self.dest.get_text().strip()
        paths = [c.get_label() for c in self.checks if c.get_active()]
        if not dest:
            return
        self.log("▶ بدء النسخ الاحتياطي")

        def w():
            d = os.path.join(dest, time.strftime("backup-%Y%m%d-%H%M"))
            os.makedirs(d, exist_ok=True)
            sh(f"apt-mark showmanual > '{d}/apt-manual.txt'")
            sh(f"python3 -m pip list --user --format=freeze > '{d}/pip-user.txt' 2>/dev/null")
            sh(f"pipx list --short > '{d}/pipx.txt' 2>/dev/null")
            if paths:
                args = " ".join("'" + p.lstrip("/") + "'" for p in paths)
                self.log("جارٍ ضغط الملفات… قد يستغرق وقتًا")
                rc, out = sh(f"tar --ignore-failed-read -czpf '{d}/files.tar.gz' --exclude='*/__pycache__' "
                             f"--exclude='*/.cache' -C / {args}")
                if out:
                    self.log(out[-1500:])
            with open(os.path.join(d, "restore.sh"), "w") as f:
                f.write(RESTORE_SH)
            os.chmod(os.path.join(d, "restore.sh"), 0o755)
            self.log(f"✔ اكتملت النسخة: {d}")
        threading.Thread(target=w, daemon=True).start()

    def do_restore(self):
        d = Gtk.FileChooserDialog(title="اختر مجلد النسخة (backup-…)", parent=self,
                                  action=Gtk.FileChooserAction.SELECT_FOLDER)
        d.add_buttons("إلغاء", Gtk.ResponseType.CANCEL, "اختيار", Gtk.ResponseType.OK)
        folder = d.get_filename() if d.run() == Gtk.ResponseType.OK else None
        d.destroy()
        if not folder:
            return
        script = os.path.join(folder, "restore.sh")
        if not os.path.exists(script):
            self.info("لا يوجد restore.sh في هذا المجلد.")
            return
        term = next((t for t in ("mate-terminal", "x-terminal-emulator", "xfce4-terminal", "konsole") if shutil.which(t)), None)
        if not term:
            self.info("لا يوجد طرفية. شغّل: bash " + script)
            return
        subprocess.Popen([term, "-e", "bash", script])
        self.log("فُتحت نافذة الاسترجاع")

    # ---------- التنظيف ----------
    def tab_cleanup(self):
        p = self.page()
        self.lbl(p, "فحص التحميلات والتثبيتات غير المكتملة:")
        self.store = Gtk.ListStore(bool, str, str, bool)
        tv = Gtk.TreeView(model=self.store)
        r = Gtk.CellRendererToggle()
        r.connect("toggled", lambda w, path: self.store.__setitem__(path, [not self.store[path][0]] + list(self.store[path])[1:]))
        tv.append_column(Gtk.TreeViewColumn("حذف", r, active=0))
        tv.append_column(Gtk.TreeViewColumn("المسار", Gtk.CellRendererText(), text=1))
        tv.append_column(Gtk.TreeViewColumn("الحجم", Gtk.CellRendererText(), text=2))
        sw = Gtk.ScrolledWindow()
        sw.set_size_request(-1, 220)
        sw.add(tv)
        p.pack_start(sw, True, True, 0)
        self.btn(p, "🔍 فحص", self.scan)
        self.btn(p, "🗑 حذف المحدد", self.delete_selected)
        self.btn(p, "إصلاح حزم apt/dpkg العالقة وتنظيفها", lambda: self.run(
            "pkexec sh -c 'dpkg --configure -a; apt -f install -y; apt autoremove -y; apt clean'", "إصلاح apt"))
        self.btn(p, "مسح كاش pip", lambda: self.run("python3 -m pip cache purge 2>&1; rm -rf ~/.cache/pip; echo تم", "كاش pip"))
        return p

    def scan(self):
        self.log("▶ جارٍ الفحص…")

        def w():
            items = []
            for pat in ("*.part", "*.crdownload", "*.partial", "*.download", "*.aria2", "*.tmp"):
                for f in glob.glob(os.path.join(HOME, "Downloads", "**", pat), recursive=True):
                    items.append((f, False))
            for f in glob.glob("/var/cache/apt/archives/partial/*"):
                if os.path.basename(f) != "lock":
                    items.append((f, True))
            for pat in ("*/", "*/*/"):
                for d in glob.glob(os.path.join(HOME, pat)):
                    d = d.rstrip("/")
                    if os.path.isdir(os.path.join(d, ".git")):
                        try:
                            rc = subprocess.run(["git", "-C", d, "rev-parse", "--verify", "HEAD"],
                                                capture_output=True, timeout=8).returncode
                        except Exception:
                            rc = 1
                        if rc != 0:
                            items.append((d, False))
            _, audit = sh("dpkg --audit")
            rows = [(True, f, human(path_size(f)), root) for f, root in items]
            GLib.idle_add(self.fill, rows, audit)
        threading.Thread(target=w, daemon=True).start()

    def fill(self, rows, audit):
        self.store.clear()
        for r in rows:
            self.store.append(list(r))
        self.log(f"وُجد {len(rows)} عنصر غير مكتمل")
        if audit:
            self.log("حزم بتثبيت غير مكتمل:\n" + audit + "\n← استخدم زر إصلاح apt/dpkg")

    def delete_selected(self):
        sel = [(row[1], row[3]) for row in self.store if row[0]]
        if not sel or not self.confirm(f"حذف {len(sel)} عنصر نهائيًا؟"):
            return
        root = []
        for path, needs_root in sel:
            if needs_root:
                root.append(path)
            else:
                try:
                    shutil.rmtree(path) if os.path.isdir(path) else os.remove(path)
                    self.log(f"حُذف: {path}")
                except OSError as e:
                    self.log(f"فشل {path}: {e}")
        if root:
            self.run("pkexec rm -rf -- " + " ".join("'" + r + "'" for r in root), "حذف ملفات النظام")
        self.scan()


RESTORE_SH = r'''#!/bin/bash
cd "$(dirname "$0")" || exit 1
if [ -f files.tar.gz ]; then
  echo "[1/3] استرجاع الملفات"; sudo tar -xzpf files.tar.gz -C /
fi
echo "[2/3] تثبيت حزم apt"
sudo apt update
xargs -a apt-manual.txt -r sudo apt install -y || echo "بعض الحزم لم تُثبّت"
echo "[3/3] حزم pip"
[ -s pip-user.txt ] && python3 -m pip install --user --break-system-packages -r pip-user.txt
read -p "انتهى. اضغط Enter للإغلاق"
'''

if __name__ == "__main__":
    Gtk.Widget.set_default_direction(Gtk.TextDirection.RTL)
    w = App()
    w.show_all()
    Gtk.main()
