"""The local AI on this PC: on / off, the model process, downloads and self-tests (設定 → アシスタント).

* **Off** (default): no process, no GPU memory, no listener on the inspection.
* **On**: before it starts, models of parts that are not selected are unloaded and the free GPU memory is
  checked: what an inspection needs is never taken. When memory is short it takes a smaller reading memory,
  or does not start and says why.
* **Voice** (talking mode) is a second process beside it, only with the voice pack and its own switch. When it
  cannot run, the typed chat still does.
* **An inspection comes first** (:mod:`aikensa.runtime.gpu_priority`): the model process is frozen at the
  press and goes on after the result. When the GPU still runs out of memory, the assistant is closed and the
  inspection step runs once more.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import contextlib
import logging
import shutil
import sys
import threading
import time
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from aikensa.assistant.local import downloads, hearing, loudness, tools
from aikensa.assistant.local.catalog import (
    Catalog,
    EarsSpec,
    FileRef,
    LocalAiFile,
    load_catalog,
    load_local_ai,
    save_local_ai,
)
from aikensa.assistant.local.chat import Chat
from aikensa.assistant.local.downloads import Cancelled, DownloadError
from aikensa.assistant.local.gguf import GgufError
from aikensa.assistant.local.gpu import GB, Gpu
from aikensa.assistant.local.llama import LlamaError, LlamaServer, Stopped
from aikensa.assistant.local.models import (
    ModelInfo,
    ModelStore,
    check_chat_model,
    check_picture_module,
    fits,
    need_gb,
    slug,
)
from aikensa.assistant.local.selftest import self_test
from aikensa.assistant.local.voice import VoicePack, VoiceServer
from aikensa.runtime.gpu_priority import GpuGuest

if TYPE_CHECKING:
    from aikensa.api.deps import AppState

log = logging.getLogger(__name__)

State = Literal["off", "starting", "ready", "error"]
START_DELAY_S = 15.0  # after the start of AIKENSA: cameras and the part's models go first
WATCH_S = 2.0
COMMAND_S = 90.0  # longest wait for a command: the question (20 s) and an inspection (30 s)


class Refused(RuntimeError):
    """Not possible now; ``code`` is stable: off, starting, busy, job_running, no_model, not_tested …"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class LocalAi:
    def __init__(self, state: AppState) -> None:
        self.state = state
        self.rt = state.runtime
        self.paths = self.rt.paths
        self.store = ModelStore(self.paths)
        self.gpu = Gpu()
        self.server_class: Callable[..., LlamaServer] = LlamaServer  # tests: a program that is no AI
        self.settings: LocalAiFile = load_local_ai(self.paths)
        self.status_: State = "off"
        self.error: dict[str, str] | None = None  # {code, message}
        self.running: dict[str, Any] | None = None  # {model, context, memory_gb, tools}
        self.job: dict[str, Any] = {"state": "idle"}
        self.chat: Chat | None = None
        self._server: LlamaServer | None = None  # the chat's, or the one being tested
        self.voice_class: Callable[..., VoiceServer] = VoiceServer
        self._voice: VoiceServer | None = None
        self.voice_state: State = "off"
        self.voice_error: str | None = None
        self._lock = threading.RLock()
        self._cancel = threading.Event()  # ends the start that runs now
        self._job_cancel = threading.Event()
        self._job_thread: threading.Thread | None = None
        self._asking = threading.Lock()
        self._stop_answer: threading.Event | None = None
        self._closed = threading.Event()

    # -- facts -------------------------------------------------------------------------------------
    def catalog(self) -> Catalog:
        return load_catalog(self.paths)

    def chosen(self) -> ModelInfo | None:
        with contextlib.suppress(KeyError):
            if self.settings.model:
                return self.store.get(self.settings.model)
        return None

    def _set(self, status: State, code: str | None = None, message: str = "") -> None:
        self.status_ = status
        self.error = {"code": code, "message": message} if code else None
        if code:
            log.warning("local AI: %s: %s", code, message)
        self.rt.bus.publish("local_ai.state", state=status, code=code)

    def _set_voice(self, state: State, error: str | None = None) -> None:
        self.voice_state, self.voice_error = state, error
        if error:
            log.warning("voice of the local AI: %s", error)
        self.rt.bus.publish("local_ai.state", state=self.status_, code=None)

    def _job(self, **kw: Any) -> None:
        self.job.update(kw)
        if "state" in kw or "step" in kw:
            self.rt.bus.publish("local_ai.job", state=self.job["state"], step=self.job.get("step"))

    @property
    def paused(self) -> bool:
        return self._server is not None and self.rt.gpu.busy

    # -- life cycle --------------------------------------------------------------------------------
    def start(self) -> None:
        """At the start of AIKENSA: when it was on, it comes back by itself a little later."""
        self._closed.clear()
        if self.settings.enabled:
            self._set("starting")
            threading.Thread(target=self._start_later, name="local-ai-start", daemon=True).start()

    def _start_later(self) -> None:
        if not self._closed.wait(START_DELAY_S) and self.settings.enabled and self._server is None:
            self.launch()

    def close(self) -> None:
        self._closed.set()
        self._job_cancel.set()
        self._shut()

    def switch(self, new: LocalAiFile) -> None:
        """Save this PC's choice and apply it at once."""
        old = self.settings
        if new.enabled and not old.enabled:
            self._startable(new)
        if old.operate and not new.operate and self._stop_answer is not None:
            self._stop_answer.set()  # an order that is being carried out, and its open question
        self.settings = save_local_ai(self.paths, new)
        if self._testing():  # the self-test goes on; the choice applies after it
            self._set("starting" if new.enabled else "off")
        elif not new.enabled:
            self._shut()
            self._set("off")
        elif (old.enabled, old.model, old.context) != (new.enabled, new.model, new.context) or (
            self.status_ == "error"
        ):
            self._shut()
            self.launch()
        elif (old.voice, old.ears) != (new.voice, new.ears) and self.status_ == "ready":
            if new.voice:
                self._launch_voice()
            else:
                self._shut_voice()

    def _startable(self, s: LocalAiFile) -> None:
        if s.model is None:
            raise Refused("no_model", "no AI model is chosen yet")
        try:
            info = self.store.get(s.model)
        except KeyError as exc:
            raise Refused("no_model", str(exc.args[0])) from None
        if info.test is None or not info.test.ok:
            raise Refused("not_tested", f"{info.name} has not passed its self-test")

    def launch(self) -> None:
        """Start the model in the background (also "try again" after an error)."""
        with self._lock:
            if self._testing():
                raise Refused("job_running", "a self-test is running")
            self._shut()
            self._cancel = cancel = threading.Event()
            self._set("starting")
            threading.Thread(target=self._launch, args=(cancel,), name="local-ai", daemon=True).start()

    def _launch(self, cancel: threading.Event) -> None:
        try:
            self._startable(self.settings)
            info = self.store.get(self.settings.model or "")
            while not self.rt.gpu.wait_idle(0.5):
                if cancel.is_set():
                    return
            limits = self.catalog().limits
            self._make_memory()
            server = None
            for context in self._contexts():
                need = need_gb(self.store.gguf(info.id), context, limits)
                if self._enough(need):
                    server = self._new_server(info.id, context)
                    break
            if server is None:
                raise Refused("memory", self._memory_text(need))
            before = self.gpu.memory()
            self._run_server(server, cancel)
            chat = Chat(self.state, limits.answer_tokens, limits.thinking_tokens)
            use_tools = bool(info.test and info.test.tools)
            chat.read_instructions(server, "ja", cancel, use_tools, use_tools and self.settings.operate)
            after = self.gpu.memory()
            used = round((after.used - before.used) / GB, 2) if before and after else None
            with self._lock:
                if cancel.is_set():
                    raise Stopped("stopped")
                self.chat = chat
                self.running = {"model": info.id, "name": info.name, "context": server.context,
                                "memory_gb": used, "tools": use_tools}  # fmt: skip
                self.rt.inspector.on_out_of_memory = self.give_way
                self._set("ready")
            log.info("local AI ready: %s, %d word-pieces, %s GB", info.name, server.context, used)
            if self.settings.voice:
                self._launch_voice()
            self._watch(server, cancel)
        except Stopped:
            pass
        except (Refused, LlamaError, GgufError, OSError, ValueError, KeyError) as exc:
            self._fail(cancel, getattr(exc, "code", "failed"), str(exc))

    def _fail(self, cancel: threading.Event, code: str, message: str) -> None:
        with self._lock:
            if cancel.is_set():  # it was stopped or started again meanwhile
                return
            self._shut()
            self._set("error", code, message)

    def _run_server(self, server: LlamaServer, cancel: threading.Event) -> None:
        self._attach(server, cancel)
        server.start(cancel)

    def _attach(self, server: LlamaServer, cancel: threading.Event) -> None:
        """From now on this process steps aside for inspections."""
        with self._lock:
            if cancel.is_set():
                raise Stopped("stopped")
            self._server = server
        self._register()

    def _register(self) -> None:
        """Tell the inspection whom to freeze (at once, when one is running)."""
        guests = [s for s in (self._server, self._voice) if s is not None]

        def all_of(name: str) -> Callable[[], None]:
            return lambda: [getattr(s, name)() for s in guests] and None

        self.rt.gpu.register(
            GpuGuest(pause=all_of("freeze"), resume=all_of("thaw"), part_loaded=self._part_loaded)
        )

    # -- voice -------------------------------------------------------------------------------------
    def pack(self) -> VoicePack:
        return VoicePack(self.store, self.catalog().voice)

    def _ears(self, pack: VoicePack) -> EarsSpec:
        """The chosen Whisper model, or the pack's own when that one is not on this PC."""
        ears = pack.spec.hearing(self.settings.ears)
        return ears if pack.has_ears(ears) else pack.spec.ears[0]

    def _launch_voice(self, device: str | None = None) -> None:
        with self._lock:
            self._shut_voice()
            if not self.pack().installed:
                self._set_voice("error", "the voice pack is not installed")
                return
            self._set_voice("starting")
            cancel = self._cancel
            threading.Thread(
                target=self._start_voice, args=(cancel, device), name="local-ai-voice", daemon=True
            ).start()

    def _start_voice(self, cancel: threading.Event, device: str | None) -> None:
        voice = None
        try:
            while not self.rt.gpu.wait_idle(0.5):
                if cancel.is_set():
                    return
            pack = self.pack()
            ears = self._ears(pack)
            if device is None:  # the inspection's memory is never taken: then she hears a little slower
                device = "cuda" if self._enough(ears.gpu_gb) else "cpu"
            log_file = self.paths.logs_dir / "assistant" / "voice.log"
            voice = self.voice_class(pack.folder, log_file, device, pack.ears_folder(ears))
            with self._lock:
                if cancel.is_set() or not self.settings.voice:
                    return
                self._voice = voice
                self._register()
            voice.start(cancel)
            with self._lock:
                if self._voice is voice:
                    self._set_voice("ready")
                    log.info("voice of the local AI ready (%s, Whisper %s)", device, ears.id)
        except Stopped:
            pass
        except (Refused, LlamaError, OSError) as exc:
            if self._voice is voice or voice is None:
                self._shut_voice()
                self._set_voice("error", str(exc))

    def _shut_voice(self) -> None:
        with self._lock:
            voice, self._voice = self._voice, None
            if voice is not None and self._server is not None:
                self._register()
            if self.voice_state != "off":
                self._set_voice("off")
        if voice is not None:
            voice.stop()

    def _talking(self) -> VoiceServer:
        if self.voice_state != "ready" or self._voice is None:
            raise Refused(self.voice_state, "the voice is not running")
        return self._voice

    def hear(self, sound: bytes, lang: str, expect: str) -> dict[str, Any]:
        """What was said to her. Without her name (``expect`` name) nothing of it is returned or kept."""
        text = hearing.clean(self._talking().listen(sound, lang, expect == "answer"), lang)
        rest = hearing.called(text)
        if expect == "answer":
            return {"called": rest is not None, "text": None, "yes": hearing.yes_no(text)}
        if expect == "question":  # her name was said just before
            return {"called": True, "text": text if rest is None else rest, "yes": None}
        return {"called": rest is not None, "text": rest, "yes": None}

    def say(self, text: str, lang: str) -> bytes:
        voice, spec = self._talking(), self.catalog().voice
        sound = voice.speak(text, lang, spec.speaker(self.settings.speaker).style)
        return loudness.adjust(sound, self.settings.voice_volume)

    def _new_server(self, mid: str, context: int, mmproj: bool = False) -> LlamaServer:
        cat = self.catalog()
        exe = self.store.runtime_exe(cat, cat.runtime.build_for(self.gpu.driver()))
        if exe is None:
            raise Refused("no_runtime", "the AI program (llama.cpp) is not installed")
        return self.server_class(
            exe,
            self.store.model_file(mid),
            self.paths.logs_dir / "assistant" / "llama-server.log",
            context,
            threads=cat.limits.threads,
            thinking_tokens=cat.limits.thinking_tokens,
            mmproj=self.store.mmproj_file(mid) if mmproj else None,
        )

    def _shut(self) -> None:
        """End the processes; no listener, no GPU memory is left."""
        self._shut_voice()
        with self._lock:
            self._cancel.set()
            if self._stop_answer is not None:
                self._stop_answer.set()
            server, self._server = self._server, None
            self.running = None
            self.chat = None
            self.rt.gpu.register(None)
            self.rt.inspector.on_out_of_memory = None
        if server is not None:
            server.stop()

    def _watch(self, server: LlamaServer, cancel: threading.Event) -> None:
        """While it runs: did it end by itself, is memory getting short?"""
        low = 0
        while not cancel.wait(WATCH_S):
            if not server.alive():
                self._fail(cancel, "ended", server.last_error())
                return
            if (v := self._voice) is not None and self.voice_state == "ready" and not v.alive():
                self._shut_voice()
                self._set_voice("error", v.last_error())
            low = low + 1 if self._low_memory() else 0
            if low >= 3:
                if self._voice is None or self._voice.device == "cpu":
                    self._close_for_memory()
                    return
                self._launch_voice("cpu")  # the voice gives its memory back first
                low = 0

    # -- GPU memory --------------------------------------------------------------------------------
    def _contexts(self) -> list[int]:
        c = self.settings.context
        if c != "auto":
            return [int(c)]
        m = self.gpu.memory()
        total = m.total / GB if m else 0.0
        rules = self.catalog().limits.contexts
        return [r.tokens for r in rules if total >= r.min_gpu_gb] or [rules[-1].tokens]

    def _keep(self) -> list[str]:
        """Recipes whose models stay loaded: the selected part and the 日常点検 gauge."""
        part = self.rt.production.part
        gauge = [i.id for i in self.rt.inspector.library.infos() if i.kind == "daily_check" and i.valid]
        return [*([part] if part else []), *gauge]

    def _make_memory(self) -> None:
        n = self.rt.inspector.release_models(self._keep())
        if n:
            log.info("local AI: %d model(s) of other parts unloaded", n)

    @staticmethod
    def _inspection_holds() -> float:
        """GPU memory the inspection has already (GB)."""
        torch = sys.modules.get("torch")
        try:
            return torch.cuda.memory_reserved() / GB if torch and torch.cuda.is_initialized() else 0.0
        except Exception:
            return 0.0

    def _enough(self, need: float) -> bool:
        m = self.gpu.memory()
        if m is None:
            raise Refused("no_gpu", "no NVIDIA graphics card was found")
        limits = self.catalog().limits
        still = max(0.0, limits.inspection_gb - self._inspection_holds())
        return m.free / GB - need >= still + limits.spare_gb

    def _memory_text(self, need: float) -> str:
        m = self.gpu.memory()
        free = m.free / GB if m else 0.0
        return (
            f"not enough GPU memory: {need:.1f} GB needed, {free:.1f} GB free, and the inspection keeps "
            f"{self.catalog().limits.inspection_gb:g} GB"
        )

    def _low_memory(self) -> bool:
        m = self.gpu.memory()
        return m is not None and m.free / GB < self.catalog().limits.low_gb

    def _part_loaded(self, part: str) -> None:
        """A part was selected and its models are loaded: unload the ones before it."""
        self._make_memory()

    def _close_for_memory(self) -> None:
        self._shut()
        self._set("error", "memory", "the GPU memory became short: the inspection needs it")

    def give_way(self) -> bool:
        """An inspection ran out of GPU memory: close the assistant. True = something was freed."""
        if self._server is None:
            return False
        self._close_for_memory()
        return True

    # -- asking ------------------------------------------------------------------------------------
    async def ask(
        self,
        cid: str,
        question: str,
        lang: str,
        page: str | None,
        think: bool | None,
        here: bool = False,
        spoken: bool = False,
    ) -> AsyncIterator[dict[str, Any]]:
        """The answer as a stream of events. Closing the stream stops the answer and withdraws an open
        question. ``here``: asked on the station PC itself, the only place that may give orders."""
        chat, server = self.chat, self._server
        if self.status_ != "ready" or chat is None or server is None:
            raise Refused(self.status_, "the assistant is not running")
        if not self._asking.acquire(blocking=False):
            raise Refused("busy", "another question is being answered")
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        stop = self._stop_answer = threading.Event()
        use_tools = bool(self.running and self.running["tools"])
        operate = here and use_tools and self.settings.operate
        caller = tools.OPERATOR if operate else tools.CALLER

        def emit(ev: dict[str, Any]) -> None:
            with contextlib.suppress(RuntimeError):  # the loop is closed: AIKENSA ends
                loop.call_soon_threadsafe(queue.put_nowait, ev)

        def run(name: str, args: dict[str, Any]) -> Any:
            job = asyncio.run_coroutine_threadsafe(self.state.assistant.run(name, args, caller), loop)
            end = time.monotonic() + COMMAND_S
            while True:
                try:
                    return job.result(0.1).data
                except concurrent.futures.TimeoutError:
                    if job.done() or time.monotonic() > end:
                        raise
                if stop.is_set():  # only the question: what a person agreed to is finished
                    loop.call_soon_threadsafe(self.state.assistant.withdraw_own)

        if think is None and not self.settings.think_why:
            think = False

        def work() -> None:
            try:
                end = chat.ask(
                    server, cid, question, lang, page, think, use_tools, run, emit, stop, operate, spoken
                )
                emit({"type": "done", **end})
            except Stopped:
                emit({"type": "stopped"})
            except Exception as exc:
                if not isinstance(exc, LlamaError):
                    log.exception("local AI answer failed")
                emit({"type": "error", "message": str(exc) or type(exc).__name__})
            finally:
                self._asking.release()

        threading.Thread(target=work, name="local-ai-answer", daemon=True).start()
        waiting = False
        try:
            while True:
                try:
                    ev = await asyncio.wait_for(queue.get(), 0.25)
                except TimeoutError:
                    if self.rt.gpu.busy != waiting:  # an inspection runs: the answer goes on after it
                        waiting = not waiting
                        yield {"type": "waiting", "on": waiting}
                    continue
                if waiting and not self.rt.gpu.busy:
                    waiting = False
                    yield {"type": "waiting", "on": False}
                yield ev
                if ev["type"] in ("done", "stopped", "error"):
                    return
        finally:
            stop.set()

    def forget(self, cid: str) -> None:
        if self.chat is not None and not self._asking.locked():
            self.chat.forget(cid)

    # -- downloads and self-tests ------------------------------------------------------------------
    def _job_running(self) -> bool:
        t = self._job_thread
        return t is not None and t.is_alive() and t is not threading.current_thread()

    def _testing(self) -> bool:
        """A self-test has the GPU now (a download does not disturb the assistant)."""
        return self._job_running() and self.job.get("step") == "test"

    def _begin(self, kind: str, label: str, work: Callable[[threading.Event], None], total: int = 0) -> None:
        with self._lock:
            if self._job_running():
                raise Refused("job_running", "a download or self-test is running")
            self._job_cancel = cancel = threading.Event()
            self.job = {"state": "running", "kind": kind, "label": label,
                        "step": "test" if kind == "test" else "download", "bytes": 0,
                        "total": total or None, "error": None, "started_at": downloads.now(),
                        "finished_at": None}  # fmt: skip

            def run() -> None:
                try:
                    work(cancel)
                    self._job(state="done", finished_at=downloads.now())
                except (Cancelled, Stopped):
                    self._job(state="cancelled", finished_at=downloads.now())
                except Exception as exc:
                    log.error("local AI, %s of %s: %s", kind, label, exc)
                    self._job(
                        state="error", error=str(exc) or type(exc).__name__, finished_at=downloads.now()
                    )
                finally:
                    if self.settings.enabled and self._server is None and not self._closed.is_set():
                        self.launch()

            self._job_thread = threading.Thread(target=run, name="local-ai-job", daemon=True)
            self._job_thread.start()
        self._job(state="running")

    def cancel_job(self) -> None:
        self._job_cancel.set()

    def _added(self, n: int) -> None:
        self.job["bytes"] += n

    def _runtime_files(self) -> tuple[list[FileRef], Path]:
        """What is missing of the program for this PC's driver, and where it goes."""
        cat = self.catalog()
        build = cat.runtime.build_for(self.gpu.driver())
        if build is None:
            oldest = ".".join(map(str, cat.runtime.builds[-1].min_driver))
            raise Refused("no_gpu", f"an NVIDIA graphics card with driver {oldest} or newer is needed")
        folder = self.store.runtime_folder(cat, build)
        return ([] if self.store.runtime_exe(cat, build) else build.files), folder

    def _get_runtime(self, cancel: threading.Event) -> None:
        refs, folder = self._runtime_files()
        if not refs:
            return
        work = self.store.root / "downloads" / folder.name
        fresh = work / "unpacked"
        shutil.rmtree(fresh, ignore_errors=True)
        archives = [work / r.url.rsplit("/", 1)[1] for r in refs]
        for ref, f in zip(refs, archives, strict=True):
            if not (f.is_file() and f.stat().st_size == ref.size):
                downloads.fetch(ref, f, self._added, cancel)
            else:
                self._added(ref.size)
        fresh.mkdir(parents=True)
        for f in archives:
            downloads.unpack(f, fresh)
        if not (fresh / "llama-server.exe").is_file():
            raise DownloadError("the AI program is not in its archive")
        shutil.rmtree(folder, ignore_errors=True)
        folder.parent.mkdir(parents=True, exist_ok=True)
        fresh.replace(folder)
        shutil.rmtree(work, ignore_errors=True)

    def install(
        self,
        mid: str,
        name: str,
        source: str,
        model: FileRef,
        mmproj: FileRef | None,
        license_: str | None,
        origin: str | None,
    ) -> None:
        """Download (the program too when it is missing), check, test."""
        missing, _ = self._runtime_files()
        total = model.size + (mmproj.size if mmproj else 0) + sum(f.size for f in missing)
        downloads.need_disk(self.store.root, total)
        self._free_name(mid)

        def work(cancel: threading.Event) -> None:
            self._get_runtime(cancel)
            tmp = self.store.root / "downloads" / mid
            downloads.fetch(model, tmp / "model.gguf", self._added, cancel)
            if mmproj:
                downloads.fetch(mmproj, tmp / "mmproj.gguf", self._added, cancel)
            self._take_in(tmp, mid, name, source, model.sha256, license_, origin)
            self._test(mid, cancel)

        self._begin("install", name, work, total)

    def install_voice(self) -> None:
        """Download the voice pack; talking mode is switched on after it."""
        pack = self.pack()
        if pack.installed:
            raise Refused("exists", "the voice pack is installed already")
        downloads.need_disk(self.store.root, 2 * pack.spec.size)

        def work(cancel: threading.Event) -> None:
            pack.install(self._added, cancel)
            self.switch(self.settings.model_copy(update={"voice": True}))

        self._begin("voice", "voice", work, pack.spec.size)

    def install_ears(self, eid: str) -> None:
        """Download another size of Whisper; it is used from then on."""
        pack = self.pack()
        ears = next((e for e in pack.spec.ears if e.id == eid), None)
        if ears is None:
            raise Refused("not_found", f"there is no speech recognition '{eid}'")
        if not pack.installed:
            raise Refused("no_voice", "the voice pack is not installed")
        if pack.has_ears(ears):
            raise Refused("exists", f"{eid} is installed already")
        downloads.need_disk(self.store.root, 2 * ears.size)

        def work(cancel: threading.Event) -> None:
            pack.install_ears(ears, self._added, cancel)
            self.switch(self.settings.model_copy(update={"ears": eid}))

        self._begin("ears", ears.label["en"], work, ears.size)

    def install_catalog(self, mid: str) -> None:
        m = self.catalog().models[mid]
        self.install(
            mid, m.label["en"].split(" (")[0], "recommended", m.model, m.mmproj, m.license, m.model.url
        )

    def install_hf(self, repo: str, path: str, with_pictures: bool) -> None:
        found = downloads.files(repo)
        f = next((x for x in found["files"] if x["path"] == path), None)
        if f is None or found["login"]:
            raise Refused("not_found", f"{path} of {repo} cannot be downloaded")

        def ref(x: dict[str, Any]) -> FileRef:
            return FileRef(url=x["url"], sha256=x["sha256"], size=x["size"])

        name = Path(path).stem
        pic = ref(found["mmproj"]) if with_pictures and found["mmproj"] else None
        self.install(slug(name), name, "huggingface", ref(f), pic, found["license"], f"{repo}/{path}")

    def install_file(self, name: str, model: Path, mmproj: Path | None) -> None:
        """Files that were sent to AIKENSA (own file). They are taken over or deleted."""
        mid = slug(Path(name).stem)
        try:
            check_chat_model(model)
            if mmproj:
                check_picture_module(mmproj)
            self._free_name(mid)
        except Exception:
            for f in (model, mmproj):
                if f:
                    f.unlink(missing_ok=True)
            raise
        tmp = self.store.root / "downloads" / mid
        shutil.rmtree(tmp, ignore_errors=True)
        tmp.mkdir(parents=True)
        model.replace(tmp / "model.gguf")
        if mmproj:
            mmproj.replace(tmp / "mmproj.gguf")
        missing, _ = self._runtime_files()

        def work(cancel: threading.Event) -> None:
            self._get_runtime(cancel)
            self._job(step="check")
            sha = downloads.sha256_of(tmp / "model.gguf", cancel)
            self._take_in(tmp, mid, Path(name).stem, "file", sha, None, name)
            self._test(mid, cancel)

        self._begin("install", Path(name).stem, work, sum(f.size for f in missing))

    def _free_name(self, mid: str) -> None:
        if any(m.id == mid for m in self.store.installed()):
            raise Refused("exists", f"'{mid}' is installed already")

    def _take_in(
        self, tmp: Path, mid: str, name: str, source: str, sha: str, license_: str | None, origin: str | None
    ) -> None:
        self._job(step="check")
        try:
            g = check_chat_model(tmp / "model.gguf")
            pic = tmp / "mmproj.gguf"
            if pic.is_file():
                check_picture_module(pic)
        except GgufError:
            shutil.rmtree(tmp, ignore_errors=True)
            raise
        license_ = license_ or g.meta.get("general.license")
        info = ModelInfo(
            id=mid,
            name=name,
            source=source,
            origin=origin,
            license=str(license_) if license_ else None,
            free_license=license_ in downloads.FREE_LICENSES,
            sha256=sha,
            size=g.size,
            mmproj_size=pic.stat().st_size if pic.is_file() else None,
            added_at=downloads.now(),
        )
        folder = self.store.folder(mid)
        shutil.rmtree(folder, ignore_errors=True)
        tmp.replace(folder)
        self.store.save(info)

    def test(self, mid: str) -> None:
        info = self.store.get(mid)
        self._begin("test", info.name, lambda cancel: self._test(mid, cancel))

    def _test(self, mid: str, cancel: threading.Event) -> None:
        """Self-test; the assistant is closed meanwhile. The first model that passes is chosen."""
        self._job(step="test")
        while not self.rt.gpu.wait_idle(0.5):
            if cancel.is_set():
                raise Cancelled("cancelled")
        self._shut()
        self._set("starting" if self.settings.enabled else "off")
        info = self.store.get(mid)
        limits = self.catalog().limits
        self._make_memory()
        context = limits.contexts[-1].tokens
        pic = info.mmproj_size or 0
        if not self._enough(need := need_gb(self.store.gguf(mid), context, limits, pic)):
            raise Refused("memory", self._memory_text(need))
        server = self._new_server(mid, context, mmproj=True)
        self._attach(server, cancel)
        try:
            info.test = self_test(server, self.gpu, cancel)
        finally:
            self._shut()
        self.store.save(info)
        if not info.test.ok:
            raise DownloadError(f"self-test: {info.test.error}")
        if self.chosen() is None:
            self.settings = save_local_ai(self.paths, self.settings.model_copy(update={"model": mid}))

    def use(self, mid: str) -> None:
        """このモデルを使う; the one before stays for 元に戻す."""
        if mid == self.settings.model:
            return
        new = self.settings.model_copy(update={"model": mid, "previous": self.settings.model})
        self._startable(new)
        self.switch(new)

    def undo(self) -> None:
        if not self.settings.previous:
            raise Refused("no_model", "there is no earlier model")
        self.use(self.settings.previous)

    def remove(self, mid: str) -> None:
        if mid == self.settings.model and self.settings.enabled:
            raise Refused("in_use", "this model is in use")
        if self._job_running():
            raise Refused("job_running", "a download or self-test is running")
        self.store.remove(mid)
        gone = {k: None for k in ("model", "previous") if getattr(self.settings, k) == mid}
        if gone:
            self.settings = save_local_ai(self.paths, self.settings.model_copy(update=gone))

    # -- for the settings page ---------------------------------------------------------------------
    def status(self) -> dict[str, Any]:
        return {
            "enabled": self.settings.enabled,
            "state": self.status_,
            "error": self.error,
            "model": self.running["name"] if self.running else None,
            "live_data": bool(self.running and self.running["tools"]),
            "operate": bool(self.settings.operate and self.running and self.running["tools"]),
            "voice": self.voice_state,
        }

    def overview(self) -> dict[str, Any]:
        cat = self.catalog()
        m = self.gpu.memory()
        build = cat.runtime.build_for(self.gpu.driver())
        have = {x.id for x in self.store.installed()}
        total = m.total if m else None

        def size(x: Any) -> int:
            return x.model.size + (x.mmproj.size if x.mmproj else 0)

        driver = self.gpu.driver()
        return {
            "status": self.status(),
            "settings": self.settings.model_dump(exclude={"updated_at"}),
            "running": self.running,
            "gpu": {
                "name": self.gpu.name(),
                "driver": ".".join(map(str, driver)) if driver else None,
                "total_gb": round(m.total / GB, 1) if m else None,
                "free_gb": round(m.free / GB, 1) if m else None,
                "usable": build is not None,
            },
            "runtime": {
                "version": cat.runtime.version,
                "license": cat.runtime.license,
                "installed": self.store.runtime_exe(cat, build) is not None,
                "size": build.size if build else None,
            },
            "recommended": [
                {
                    "id": k,
                    "label": x.label,
                    "note": x.note,
                    "tested": x.tested,
                    "license": x.license,
                    "size": size(x),
                    "fits": fits(x.model.size, total, cat.limits),
                    "installed": k in have,
                }
                for k, x in cat.models.items()
            ],
            "installed": [x.model_dump() for x in self.store.installed()],
            "voice": {
                "installed": self.pack().installed,
                "size": cat.voice.size,
                "error": self.voice_error,
                "on_cpu": self._voice is not None and self._voice.device == "cpu",
                "ears": self._ears(self.pack()).id,
                "ears_models": [
                    {
                        "id": e.id,
                        "label": e.label,
                        "note": e.note,
                        "gpu_gb": e.gpu_gb,
                        "size": e.size or sum(f.size for f in cat.voice.files if f.to.startswith("whisper/")),
                        "installed": self.pack().has_ears(e),
                    }
                    for e in cat.voice.ears
                ],
                "speaker": cat.voice.speaker(self.settings.speaker).id,
                "speakers": [s.model_dump(include={"id", "label", "credit"}) for s in cat.voice.speakers],
            },
            "contexts": sorted({r.tokens for r in cat.limits.contexts} | {24576}),
            "disk_free": shutil.disk_usage(self.paths.data_dir).free,
            "job": dict(self.job),
        }

    def fits_here(self, size: int) -> str | None:
        m = self.gpu.memory()
        return fits(size, m.total if m else None, self.catalog().limits)
