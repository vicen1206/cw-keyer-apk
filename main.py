import math
import random
import threading
import time

from kivy.app import App
from kivy.clock import Clock
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.checkbox import CheckBox
from kivy.uix.label import Label
from kivy.uix.slider import Slider
from kivy.uix.spinner import Spinner
from kivy.uix.textinput import TextInput
from kivy.utils import platform

if platform == "android":
    from jnius import autoclass
    AudioTrack = autoclass("android.media.AudioTrack")
    AudioAttributesBuilder = autoclass("android.media.AudioAttributes$Builder")
    AudioFormat = autoclass("android.media.AudioFormat")
    AudioManager = autoclass("android.media.AudioManager")
else:
    AudioTrack = None

MORSE_DICT = {
    ".-": "A", "-...": "B", "-.-.": "C", "-..": "D", ".": "E",
    "..-.": "F", "--.": "G", "....": "H", "..": "I", ".---": "J",
    "-.-": "K", ".-..": "L", "--": "M", "-.": "N", "---": "O",
    ".--.": "P", "--.-": "Q", ".-.": "R", "...": "S", "-": "T",
    "..-": "U", "...-": "V", ".--": "W", "-..-": "X", "-.--": "Y",
    "--..": "Z",
    "-----": "0", ".----": "1", "..---": "2", "...--": "3", "....-": "4",
    ".....": "5", "-....": "6", "--...": "7", "---..": "8", "----.": "9",
    ".-.-.-": ".", "--..--": ",", "..--..": "?", "-..-.": "/",
}
CHAR_TO_MORSE = {v: k for k, v in MORSE_DICT.items() if len(v) == 1}
ALNUM = [c for c in CHAR_TO_MORSE.keys() if c.isalnum()]

TRAINER_LEVELS = [
    "Nivel 1: Letras y números",
    "Nivel 2: 2 letras / códigos",
    "Nivel 3: Códigos 3-4",
    "Nivel 4: Indicativos",
    "Nivel 5: Frases QSO",
]

CODES_3_4 = ["CQ", "DE", "AR", "SK", "KN", "BT", "QTH", "RST", "QSL", "QRZ", "QSO", "73", "88"]
CALLSIGN_PREFIXES = ["EA1", "EA2", "EA3", "EA4", "EA5", "EB1", "EC1", "EA7", "CT1", "F5", "G3", "DL1"]
PHRASES_QSO = [
    "CQ DE EA1FRZ K",
    "UR RST 599",
    "QTH SORIA",
    "NAME IS PACO",
    "TNX QSO 73",
    "QRZ DE EA1FRZ K",
    "RIG 5W ANT WIRE",
]


class AndroidTonePlayer:
    def __init__(self):
        self._track = None
        self._sr = 44100
        self._phase = 0.0
        self._active = False
        self._lock = threading.Lock()
        if AudioTrack is not None:
            try:
                min_buf = AudioTrack.getMinBufferSize(
                    self._sr,
                    AudioFormat.CHANNEL_OUT_MONO,
                    AudioFormat.ENCODING_PCM_16BIT,
                )
                buf_size = max(min_buf * 2, 4096)
                attrs = (
                    AudioAttributesBuilder()
                    .setUsage(1)  # USAGE_MEDIA
                    .setContentType(2)  # CONTENT_TYPE_MUSIC
                    .build()
                )
                fmt = (
                    AudioFormat.Builder()
                    .setSampleRate(self._sr)
                    .setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                    .setChannelMask(AudioFormat.CHANNEL_OUT_MONO)
                    .build()
                )
                self._track = AudioTrack(attrs, fmt, buf_size, AudioTrack.MODE_STREAM, 0)
                self._track.play()
                self._active = True
            except Exception:
                self._track = None
                self._active = False

    def push_tone(self, duration_sec, freq_hz, volume):
        if not self._active or self._track is None or duration_sec <= 0:
            time.sleep(max(0.0, duration_sec))
            return
        with self._lock:
            n = max(1, int(self._sr * duration_sec))
            amp = max(0.0, min(1.0, float(volume))) * 24000.0
            ramp = min(n // 2, max(1, int(self._sr * 0.005)))
            samples = []
            step = (2.0 * math.pi * float(freq_hz)) / self._sr
            for i in range(n):
                env = 1.0
                if i < ramp:
                    env = i / float(ramp)
                elif i >= n - ramp:
                    env = (n - i) / float(ramp)
                val = int(amp * env * math.sin(self._phase))
                self._phase = (self._phase + step) % (2.0 * math.pi)
                samples.append(val)
            # Empaquetado PCM 16-bit little-endian en bytes
            raw = bytearray(n * 2)
            for idx, v in enumerate(samples):
                iv = v & 0xFFFF
                raw[idx * 2] = iv & 0xFF
                raw[idx * 2 + 1] = (iv >> 8) & 0xFF
            try:
                self._track.write(bytes(raw), 0, len(raw))
            except Exception:
                pass

    def push_silence(self, duration_sec):
        if duration_sec <= 0:
            return
        if not self._active or self._track is None:
            time.sleep(duration_sec)
            return
        with self._lock:
            n = max(1, int(self._sr * duration_sec))
            try:
                self._track.write(b"\x00" * (n * 2), 0, n * 2)
            except Exception:
                time.sleep(duration_sec)

    def close(self):
        self._active = False
        if self._track is not None:
            try:
                self._track.stop()
                self._track.release()
            except Exception:
                pass
            self._track = None


class KeyerEngine:
    def __init__(self, on_symbol, on_char, on_state):
        self.on_symbol = on_symbol
        self.on_char = on_char
        self.on_state = on_state

        self.wpm = 18
        self.dit_factor = 1.0
        self.dah_factor = 1.0
        self.freq_hz = 650
        self.volume = 0.5
        self.mode = "Iambic B"
        self.swap = False

        self._raw_dit = False
        self._raw_dah = False
        self.key_down = False
        self.running = True
        self.playing_trainer = False
        self._tone = AndroidTonePlayer()

        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def set_touch(self, side, pressed):
        if side == "DIT":
            if self.swap:
                self._raw_dah = pressed
            else:
                self._raw_dit = pressed
        elif side == "DAH":
            if self.swap:
                self._raw_dit = pressed
            else:
                self._raw_dah = pressed

    def stop_trainer_audio(self):
        self.playing_trainer = False
        self.key_down = False

    def play_morse_text(self, text, on_done=None):
        if self.playing_trainer:
            return

        def _worker():
            self.playing_trainer = True
            try:
                dot_sec = 1.2 / max(5, self.wpm)
                for ch in text.upper():
                    if not self.playing_trainer or not self.running:
                        break
                    if ch == " ":
                        self._tone.push_silence(dot_sec * 4.0)
                        continue
                    code = CHAR_TO_MORSE.get(ch)
                    if not code:
                        continue
                    for sym in code:
                        if not self.playing_trainer or not self.running:
                            break
                        self.key_down = True
                        dur = (dot_sec * self.dit_factor) if sym == "." else (dot_sec * 3.0 * self.dah_factor)
                        self._tone.push_tone(dur, self.freq_hz, self.volume)
                        self.key_down = False
                        self._tone.push_silence(dot_sec)
                    self._tone.push_silence(dot_sec * 2.0)
            finally:
                self.key_down = False
                self.playing_trainer = False
                if on_done:
                    on_done()

        threading.Thread(target=_worker, daemon=True).start()

    def _emit_element(self, elem_name, elem_dur, dot_sec):
        self.key_down = True
        self.on_state(self._raw_dit, self._raw_dah, True)
        # Reproducimos en trozos cortos para que la respuesta táctil siga viva
        chunks = max(1, int(elem_dur / 0.02))
        chunk_len = elem_dur / chunks
        for _ in range(chunks):
            if not self.running or self.playing_trainer:
                break
            self._tone.push_tone(chunk_len, self.freq_hz, self.volume)
        self.key_down = False
        self.on_state(self._raw_dit, self._raw_dah, False)

    def _loop(self):
        symbols = ""
        last_end = time.perf_counter()
        char_done = True
        space_done = True
        last_elem = None
        dit_latch = False
        dah_latch = False

        while self.running:
            if self.playing_trainer:
                time.sleep(0.01)
                continue

            dot_sec = 1.2 / max(5, self.wpm)
            self.on_state(self._raw_dit, self._raw_dah, self.key_down)

            if self.mode == "Vertical":
                if self._raw_dit or self._raw_dah:
                    t0 = time.perf_counter()
                    self.key_down = True
                    while self.running and (self._raw_dit or self._raw_dah) and not self.playing_trainer:
                        self._tone.push_tone(0.02, self.freq_hz, self.volume)
                    self.key_down = False
                    dur = time.perf_counter() - t0
                    sym = "-" if dur >= dot_sec * 2.0 else "."
                    symbols += sym
                    self.on_symbol(sym)
                    last_end = time.perf_counter()
                    char_done = False
                    space_done = False
                else:
                    idle = time.perf_counter() - last_end
                    if not char_done and idle >= dot_sec * 2.5:
                        self.on_char(MORSE_DICT.get(symbols, "?"))
                        symbols = ""
                        char_done = True
                    if not space_done and idle >= dot_sec * 6.5:
                        self.on_char(" ")
                        space_done = True
                    time.sleep(0.005)
                continue

            if self._raw_dit:
                dit_latch = True
            if self._raw_dah:
                dah_latch = True

            nxt = None
            if dit_latch and dah_latch:
                nxt = "DAH" if last_elem == "DIT" else "DIT"
            elif dit_latch:
                nxt = "DIT"
            elif dah_latch:
                nxt = "DAH"

            if nxt:
                dit_latch = False
                dah_latch = False
                last_elem = nxt
                elem_dur = (dot_sec * self.dit_factor) if nxt == "DIT" else (dot_sec * 3.0 * self.dah_factor)
                sym = "." if nxt == "DIT" else "-"

                self._emit_element(nxt, elem_dur, dot_sec)
                symbols += sym
                self.on_symbol(sym)

                t0 = time.perf_counter()
                while self.running and (time.perf_counter() - t0) < dot_sec and not self.playing_trainer:
                    self._tone.push_silence(min(0.01, max(0.002, dot_sec - (time.perf_counter() - t0))))
                    if self._raw_dit:
                        dit_latch = True
                    if self._raw_dah:
                        dah_latch = True

                last_end = time.perf_counter()
                char_done = False
                space_done = False
            else:
                idle = time.perf_counter() - last_end
                if not char_done and idle >= dot_sec * 2.4:
                    self.on_char(MORSE_DICT.get(symbols, "?"))
                    symbols = ""
                    char_done = True
                if not space_done and idle >= dot_sec * 6.2:
                    self.on_char(" ")
                    space_done = True
                time.sleep(0.005)

    def stop(self):
        self.running = False
        self.playing_trainer = False
        self.key_down = False
        self._tone.close()


class CWAndroidProtoApp(App):
    def build(self):
        self.title = "CW Keyer Móvil"
        self.target_text = ""
        self._trainer_paused = False
        self._auto_next_ev = None

        root = BoxLayout(orientation="vertical", padding=8, spacing=6)

        top_bar = BoxLayout(size_hint_y=None, height=40, spacing=6)
        self.sp_mode = Spinner(text="Iambic B", values=("Iambic B", "Iambic A", "Vertical"), size_hint_x=0.33)
        self.sp_mode.bind(text=self._on_mode_change)

        self.sp_style = Spinner(text="Estilo Libre", values=("Estilo Libre", "Estilo Entrenador"), size_hint_x=0.37)
        self.sp_style.bind(text=self._on_style_change)

        self.btn_clear = Button(text="Limpiar", size_hint_x=0.30)
        self.btn_clear.bind(on_press=self._clear_output)

        top_bar.add_widget(self.sp_mode)
        top_bar.add_widget(self.sp_style)
        top_bar.add_widget(self.btn_clear)
        root.add_widget(top_bar)

        swap_bar = BoxLayout(size_hint_y=None, height=34, spacing=6)
        self.chk_swap = CheckBox(active=False, size_hint_x=None, width=32)
        self.chk_swap.bind(active=self._on_swap)
        swap_bar.add_widget(self.chk_swap)
        swap_bar.add_widget(Label(text="Invertir DIT/DAH", size_hint_x=0.40))
        self.lbl_status = Label(text="En reposo", size_hint_x=0.50)
        swap_bar.add_widget(self.lbl_status)
        root.add_widget(swap_bar)

        self.trainer_bar1 = BoxLayout(size_hint_y=None, height=38, spacing=4)
        self.sp_run_mode = Spinner(text="Manual", values=("Manual", "Automático"), size_hint_x=0.28)
        self.sp_run_mode.bind(text=self._on_run_mode_change)

        self.sp_level = Spinner(text=TRAINER_LEVELS[0], values=tuple(TRAINER_LEVELS), size_hint_x=0.52)
        self.sp_level.bind(text=lambda *_: self._new_target(autoplay=(self.sp_run_mode.text == "Automático")))

        self.btn_off_on = Button(text="OFF", size_hint_x=0.20)
        self.btn_off_on.bind(on_press=self._toggle_trainer_off_on)

        self.trainer_bar1.add_widget(self.sp_run_mode)
        self.trainer_bar1.add_widget(self.sp_level)
        self.trainer_bar1.add_widget(self.btn_off_on)

        self.trainer_bar2 = BoxLayout(size_hint_y=None, height=38, spacing=4)
        self.btn_new = Button(text="Nuevo", size_hint_x=0.33)
        self.btn_new.bind(on_press=lambda _: self._new_target(autoplay=True))

        self.btn_listen = Button(text="Escuchar", size_hint_x=0.34)
        self.btn_listen.bind(on_press=lambda _: self._play_target())

        self.btn_check = Button(text="Comprobar", size_hint_x=0.33)
        self.btn_check.bind(on_press=lambda _: self._check_target(manual=True))

        self.trainer_bar2.add_widget(self.btn_new)
        self.trainer_bar2.add_widget(self.btn_listen)
        self.trainer_bar2.add_widget(self.btn_check)

        self.trainer_info = BoxLayout(orientation="vertical", size_hint_y=None, height=50, spacing=2)
        self.lbl_target = Label(text="Objetivo: ---", size_hint_y=None, height=24)
        self.lbl_trainer_msg = Label(text="Listo", size_hint_y=None, height=24)
        self.trainer_info.add_widget(self.lbl_target)
        self.trainer_info.add_widget(self.lbl_trainer_msg)

        self.lbl_wpm = Label(text="Velocidad: 18 WPM", size_hint_y=None, height=22)
        self.sl_wpm = Slider(min=5, max=45, value=18, size_hint_y=None, height=28)
        self.sl_wpm.bind(value=self._on_wpm)

        dit_dah_row = BoxLayout(size_hint_y=None, height=48, spacing=6)
        dit_col = BoxLayout(orientation="vertical")
        self.lbl_dit = Label(text="DIT: 100%", size_hint_y=None, height=20)
        self.sl_dit = Slider(min=50, max=150, value=100, size_hint_y=None, height=26)
        self.sl_dit.bind(value=self._on_dit)
        dit_col.add_widget(self.lbl_dit)
        dit_col.add_widget(self.sl_dit)

        dah_col = BoxLayout(orientation="vertical")
        self.lbl_dah = Label(text="DAH: 100%", size_hint_y=None, height=20)
        self.sl_dah = Slider(min=50, max=150, value=100, size_hint_y=None, height=26)
        self.sl_dah.bind(value=self._on_dah)
        dah_col.add_widget(self.lbl_dah)
        dah_col.add_widget(self.sl_dah)

        dit_dah_row.add_widget(dit_col)
        dit_dah_row.add_widget(dah_col)

        tone_vol_row = BoxLayout(size_hint_y=None, height=48, spacing=6)
        tone_col = BoxLayout(orientation="vertical")
        self.lbl_tone = Label(text="Tono: 650 Hz", size_hint_y=None, height=20)
        self.sl_tone = Slider(min=400, max=1000, value=650, size_hint_y=None, height=26)
        self.sl_tone.bind(value=self._on_tone)
        tone_col.add_widget(self.lbl_tone)
        tone_col.add_widget(self.sl_tone)

        vol_col = BoxLayout(orientation="vertical")
        self.lbl_vol = Label(text="Volumen: 50%", size_hint_y=None, height=20)
        self.sl_vol = Slider(min=0, max=100, value=50, size_hint_y=None, height=26)
        self.sl_vol.bind(value=self._on_vol)
        vol_col.add_widget(self.lbl_vol)
        vol_col.add_widget(self.sl_vol)

        tone_vol_row.add_widget(tone_col)
        tone_vol_row.add_widget(vol_col)

        root.add_widget(self.lbl_wpm)
        root.add_widget(self.sl_wpm)
        root.add_widget(dit_dah_row)
        root.add_widget(tone_vol_row)

        self.lbl_symbols = Label(text="Signos: ", size_hint_y=None, height=28)
        self.txt_out = TextInput(text="", readonly=False, size_hint_y=None, height=75)
        root.add_widget(self.lbl_symbols)
        root.add_widget(self.txt_out)

        pad_box = BoxLayout(spacing=10, size_hint_y=1)
        self.btn_dit = Button(text="DIT (.)")
        self.btn_dah = Button(text="DAH (-)")

        self.btn_dit.bind(on_press=lambda _: self.engine.set_touch("DIT", True))
        self.btn_dit.bind(on_release=lambda _: self.engine.set_touch("DIT", False))
        self.btn_dah.bind(on_press=lambda _: self.engine.set_touch("DAH", True))
        self.btn_dah.bind(on_release=lambda _: self.engine.set_touch("DAH", False))

        pad_box.add_widget(self.btn_dit)
        pad_box.add_widget(self.btn_dah)
        root.add_widget(pad_box)

        self._root = root
        self.engine = KeyerEngine(
            on_symbol=lambda s: Clock.schedule_once(lambda dt: self._add_symbol(s), 0),
            on_char=lambda c: Clock.schedule_once(lambda dt: self._add_char(c), 0),
            on_state=lambda d, h, k: Clock.schedule_once(lambda dt: self._set_state(d, h, k), 0),
        )
        self._sync_trainer_ui()
        return root

    def _sync_trainer_ui(self):
        is_trainer = (self.sp_style.text == "Estilo Entrenador")
        if is_trainer:
            base_idx = len(self._root.children) - 2
            if self.trainer_bar1.parent is None:
                self._root.add_widget(self.trainer_bar1, index=base_idx)
            if self.trainer_bar2.parent is None:
                self._root.add_widget(self.trainer_bar2, index=base_idx)
            if self.trainer_info.parent is None:
                self._root.add_widget(self.trainer_info, index=base_idx)
            if not self.target_text and not self._trainer_paused:
                self._new_target(autoplay=(self.sp_run_mode.text == "Automático"))
        else:
            if self._auto_next_ev is not None:
                Clock.unschedule(self._auto_next_ev)
                self._auto_next_ev = None
            self._trainer_paused = False
            self.btn_off_on.text = "OFF"
            if hasattr(self, "engine"):
                self.engine.stop_trainer_audio()
            for w in (self.trainer_info, self.trainer_bar2, self.trainer_bar1):
                if w.parent is not None:
                    self._root.remove_widget(w)

    def _toggle_trainer_off_on(self, _):
        if not self._trainer_paused:
            self._trainer_paused = True
            self.btn_off_on.text = "ON"
            if self._auto_next_ev is not None:
                Clock.unschedule(self._auto_next_ev)
                self._auto_next_ev = None
            self.engine.stop_trainer_audio()
            self.lbl_trainer_msg.text = "Entrenador OFF"
        else:
            self._trainer_paused = False
            self.btn_off_on.text = "OFF"
            if not self.target_text:
                self._new_target(autoplay=(self.sp_run_mode.text == "Automático"))
            else:
                self.lbl_trainer_msg.text = "Entrenador ON"
                if self.sp_run_mode.text == "Automático":
                    self._play_target()

    def _on_style_change(self, _, __):
        self._sync_trainer_ui()

    def _on_run_mode_change(self, _, val):
        if self.sp_style.text == "Estilo Entrenador" and not self._trainer_paused and val == "Automático" and self.target_text:
            self._play_target()

    def _on_mode_change(self, _, val):
        self.engine.mode = val

    def _on_swap(self, _, active):
        self.engine.swap = bool(active)

    def _on_wpm(self, _, val):
        wpm = int(val)
        self.engine.wpm = wpm
        self.lbl_wpm.text = f"Velocidad: {wpm} WPM"

    def _on_dit(self, _, val):
        pct = int(val)
        self.engine.dit_factor = pct / 100.0
        self.lbl_dit.text = f"DIT: {pct}%"

    def _on_dah(self, _, val):
        pct = int(val)
        self.engine.dah_factor = pct / 100.0
        self.lbl_dah.text = f"DAH: {pct}%"

    def _on_tone(self, _, val):
        freq = int(val)
        self.engine.freq_hz = freq
        self.lbl_tone.text = f"Tono: {freq} Hz"

    def _on_vol(self, _, val):
        vol = int(val)
        self.engine.volume = vol / 100.0
        self.lbl_vol.text = f"Volumen: {vol}%"

    def _add_symbol(self, sym):
        cur = self.lbl_symbols.text + sym
        self.lbl_symbols.text = "Signos: " + cur[len("Signos: "):][-48:]

    def _add_char(self, ch):
        self.txt_out.text += ch
        if ch != " ":
            cur = self.lbl_symbols.text + " "
            self.lbl_symbols.text = "Signos: " + cur[len("Signos: "):][-48:]
        if self.sp_style.text == "Estilo Entrenador" and not self._trainer_paused:
            self._check_target(manual=False)

    def _set_state(self, dit, dah, key_down):
        if dit and dah:
            self.lbl_status.text = "DIT + DAH"
        elif dit:
            self.lbl_status.text = "DIT activo"
        elif dah:
            self.lbl_status.text = "DAH activo"
        elif key_down:
            self.lbl_status.text = "Tono CW"
        else:
            self.lbl_status.text = "En reposo"

    def _generate_target(self, level_text):
        if level_text.startswith("Nivel 1"):
            return random.choice(ALNUM)
        if level_text.startswith("Nivel 2"):
            return "".join(random.choices(ALNUM, k=2))
        if level_text.startswith("Nivel 3"):
            return random.choice(CODES_3_4)
        if level_text.startswith("Nivel 4"):
            pref = random.choice(CALLSIGN_PREFIXES)
            num = random.choice(["0", "1", "2", "3", "4", "5", "6", "7", "8", "9"])
            suf = "".join(random.choices([c for c in ALNUM if c.isalpha()], k=random.choice([2, 3])))
            return f"{pref}{num}{suf}"
        return random.choice(PHRASES_QSO)

    def _new_target(self, autoplay=False):
        if self._auto_next_ev is not None:
            Clock.unschedule(self._auto_next_ev)
            self._auto_next_ev = None
        self._trainer_paused = False
        self.btn_off_on.text = "OFF"
        self.target_text = self._generate_target(self.sp_level.text)
        self.lbl_target.text = f"Objetivo: {self.target_text}"
        self.lbl_trainer_msg.text = "Manipula o escribe la respuesta"
        self.txt_out.text = ""
        self.lbl_symbols.text = "Signos: "
        if autoplay:
            self._play_target()

    def _play_target(self):
        if self._trainer_paused:
            return
        if not self.target_text:
            self._new_target(autoplay=False)
        self.lbl_trainer_msg.text = "Reproduciendo tono..."
        self.engine.play_morse_text(
            self.target_text,
            on_done=lambda: Clock.schedule_once(lambda dt: self._on_audio_done(), 0)
        )

    def _on_audio_done(self):
        if self.sp_style.text == "Estilo Entrenador" and not self._trainer_paused and self.target_text:
            self.lbl_trainer_msg.text = "Tu turno"

    def _check_target(self, manual=False):
        if not self.target_text or self._trainer_paused:
            return
        got = " ".join(self.txt_out.text.strip().upper().split())
        exp = " ".join(self.target_text.strip().upper().split())
        if got == exp:
            if self.sp_run_mode.text == "Automático":
                self.lbl_trainer_msg.text = f"¡Bien! ({exp}) — Siguiente..."
                if self._auto_next_ev is None:
                    self._auto_next_ev = Clock.schedule_once(lambda dt: self._new_target(autoplay=True), 0.9)
            else:
                self.lbl_trainer_msg.text = f"¡Bien! Coincide con {exp}"
        elif exp.startswith(got):
            self.lbl_trainer_msg.text = f"Va bien: '{got}'"
        elif manual:
            self.lbl_trainer_msg.text = f"Leído '{got or '-'}' — Esperado '{exp}'"

    def _clear_output(self, _):
        if self._auto_next_ev is not None:
            Clock.unschedule(self._auto_next_ev)
            self._auto_next_ev = None
        self.txt_out.text = ""
        self.lbl_symbols.text = "Signos: "
        self.lbl_status.text = "Pantalla limpia"

    def on_pause(self):
        self.engine.stop_trainer_audio()
        return True

    def on_stop(self):
        if self._auto_next_ev is not None:
            Clock.unschedule(self._auto_next_ev)
        self.engine.stop()


if __name__ == "__main__":
    CWAndroidProtoApp().run()