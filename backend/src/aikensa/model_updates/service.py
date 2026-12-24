"""Model updates of this PC: look for a new release, download, check, link, go back - and publish.

At the start (in the background, after the cameras) and every 30 minutes the newest release is read. With
自動更新 on (default) the models of this PC's parts that have a newer released checkpoint are downloaded and
linked between two inspections; off = the page shows them and somebody presses 更新. Without a connection
the station goes on with the models it has and asks again later.

Only the model changes: part files (crop, mm/px, resolution, thresholds, tolerances) are never touched. A
model a person chose on this PC is kept:

* ``local``: linked here and never released -> kept until somebody takes the released one;
* ``kept``: the release was installed here and somebody went back -> kept until a newer release.

Before a link moves, the checkpoint must match the signed release (SHA-256), load, have the slot's task and
every class the parts here use. The slots of one part file change together or not at all. SAM 2 is not part of
this (``runtime/sam_models.py``).
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel

from aikensa import __version__
from aikensa.core import secrets
from aikensa.core.events import EventBus
from aikensa.core.fetch import Cancelled, DownloadError, need_disk
from aikensa.core.files import replace_file
from aikensa.core.paths import AppPaths
from aikensa.engine import own_slot
from aikensa.engine.class_names import too_old_for
from aikensa.engine.model_assign import check_assignment
from aikensa.model_updates import settings as cfg
from aikensa.model_updates.release import (
    MAX_EARLIER,
    Release,
    ReleasedModel,
    UpdateError,
    new_key,
    public_key,
    sign,
    verify,
)
from aikensa.model_updates.sources import Source, is_repo, normalise, open_source

log = logging.getLogger(__name__)

FIRST_CHECK_S = 20.0  # after the start: cameras and the first inspection go first
RETRY_S = 600.0  # no connection: ask again
AGAIN_S = 1800.0  # a PC that keeps running: look for a newer release
WAITING = ("new", "update")  # states an automatic update acts on
SOURCE_NOTE = "model update"  # registry source / alias note of a released checkpoint


class LastUpdate(BaseModel):
    """The last time released models were linked here (shown on the dashboard and モデル管理)."""

    at: str
    number: int
    note: str = ""
    aliases: list[str]


class UpdateState(BaseModel):
    """``data/models/updates.yaml``"""

    source: str | None = None  # the numbers below belong to it
    number: int = 0  # newest release seen: an older one is never accepted again
    checked_at: str | None = None
    updated_at: str | None = None
    last: LastUpdate | None = None
    installed: dict[str, str] = {}  # alias -> released checkpoint that was linked here last
    previous: dict[str, str] = {}  # alias -> the checkpoint before it


def slot_state(local: str | None, rel: ReleasedModel | None, installed: str | None) -> str:
    if rel is None:
        return "unpublished"
    if local is None:
        return "new"
    if local == rel.sha256:
        return "same"
    if installed == rel.sha256:
        return "kept"
    return "update" if local in rel.earlier else "local"


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def read_bytes(f: Path) -> bytes:
    """Read a file another thread may be replacing at the same moment (Windows then refuses the reader)."""
    for _ in range(50):
        try:
            return f.read_bytes()
        except PermissionError:
            time.sleep(0.02)
    return f.read_bytes()


def read_text(f: Path) -> str:
    """The same for a text file (UTF-8)."""
    return read_bytes(f).decode("utf-8")


def _write(f: Path, data: bytes) -> None:
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_bytes(data)
    replace_file(tmp, f)


class ModelUpdates:
    def __init__(
        self,
        paths: AppPaths,
        inspector: Any,
        when_idle: Callable[[Callable[[], None]], bool],
        changed: Callable[[set[str]], None],
        bus: EventBus | None = None,
    ) -> None:
        """``when_idle(fn)``: runs ``fn`` only while no inspection runs (False = busy, try again);
        ``changed``: told which aliases have another model now."""
        self.paths = paths
        self.inspector = inspector
        self.registry = inspector.registry
        self._when_idle, self._changed, self.bus = when_idle, changed, bus
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._cancel = threading.Event()
        self._stop = threading.Event()
        self.job: dict[str, Any] = {"state": "idle"}
        self.problem: dict[str, str] | None = None  # why the last check / job failed
        self.slot_problems: dict[str, dict[str, str]] = {}  # alias -> why its model was not used
        self.after_check: Callable[[], None] | None = None  # also looked at by the timer (part settings)

    # -- files --------------------------------------------------------------------------------------
    @property
    def _state_file(self) -> Path:
        return self.paths.models_dir / "updates.yaml"

    @property
    def _release_file(self) -> Path:
        return self.paths.models_dir / "release.json"

    def _load_state(self, source: str | None) -> UpdateState:
        s = UpdateState()
        if self._state_file.is_file():
            try:
                s = UpdateState.model_validate(yaml.safe_load(read_text(self._state_file)) or {})
            except (ValueError, yaml.YAMLError) as exc:
                log.error("ignoring %s: %s", self._state_file, exc)
        if s.source != source:  # another repository counts its releases from 1
            s.source, s.number, s.checked_at = source, 0, None
        return s

    def _save_state(self, s: UpdateState) -> None:
        _write(self._state_file, yaml.safe_dump(s.model_dump(), sort_keys=False).encode("utf-8"))

    def release(self) -> Release | None:
        """The newest release this PC has seen (verified again: the file lies on the disk)."""
        s = cfg.load(self.paths)
        if not s.source or not self._release_file.is_file():
            return None
        if self._load_state(s.source).number == 0:  # it came from another repository
            return None
        try:
            return verify(read_bytes(self._release_file), s.publishers)
        except UpdateError:
            return None

    # -- what the parts here use ---------------------------------------------------------------------
    def slots(self) -> dict[str, dict[str, Any]]:
        """alias -> task, part files and (recipe, slot) pairs, for every model slot except SAM."""
        out: dict[str, dict[str, Any]] = {}
        for fid, pf in self.inspector.library.files().items():
            for rid in pf.recipe_ids():
                try:
                    r = pf.resolve(rid.partition("/")[2] or None)
                except Exception:  # an invalid part is reported on its own page
                    continue
                for name, ref in r.models.items():
                    if ref.alias is None or ref.task == "sam":
                        continue
                    s = out.setdefault(ref.alias, {"task": ref.task, "files": [], "uses": []})
                    if fid not in s["files"]:
                        s["files"].append(fid)
                    s["uses"].append((rid, name))
        return out

    def _rows(self, rel: Release | None, st: UpdateState) -> list[dict[str, Any]]:
        here = self.registry.aliases()
        names = {e.sha256: Path(e.file).name.split("-", 1)[-1] for e in self.registry.entries()}
        rows = []
        for alias, s in sorted(self.slots().items()):
            m = rel.models.get(alias) if rel else None
            local = here.get(alias)
            before = st.previous.get(alias)
            state = slot_state(local, m, st.installed.get(alias))
            rows.append({
                "alias": alias, "task": s["task"], "files": s["files"], "state": state,
                "local_name": names.get(local or ""), "local_sha256": local,
                "released_name": m.name if m else None, "released_sha256": m.sha256 if m else None,
                "size": m.size if m else None, "number": m.number if m else None, "note": m.note if m else "",
                "problem": self.slot_problems.get(alias) if state in (*WAITING, "local", "kept") else None,
                "can_go_back": state == "same" and before in names and before != local,
            })  # fmt: skip
        return rows

    def state(self) -> dict[str, Any]:
        s = cfg.load(self.paths)
        st = self._load_state(s.source)
        rel = self.release()
        conn = s.connection()
        return {
            "source": s.source,
            "kind": None if not s.source else ("hf" if is_repo(s.source) else "folder"),
            "configured": conn is not None,
            "auto_update": s.auto_update,
            "has_token": bool(s.token),
            "publisher": s.publisher if s.signing_key else None,
            "connection_code": conn.code() if conn else None,
            "release": None
            if rel is None
            else {k: getattr(rel, k) for k in ("number", "created_at", "publisher", "note")},
            "checked_at": st.checked_at,
            "updated_at": st.updated_at,
            "last_update": st.last.model_dump() if st.last else None,
            "problem": self.problem,
            "job": dict(self.job),
            "slots": self._rows(rel, st),
        }

    # -- settings ------------------------------------------------------------------------------------
    def save_settings(self, source: str | None, auto_update: bool, token: str | None = None) -> None:
        """``token``: None = keep, "" = remove. Another place forgets the key
        (one typed before any place was known stays) and, on a PC that does not
        publish, whose releases to trust."""
        s = cfg.load(self.paths)
        source = normalise(source) if source and source.strip() else None
        if source != s.source:
            s.token = None if s.source else s.token
            s.source = source
            s.publishers = [public_key(s.secret("signing_key") or "")] if s.signing_key else []
            self.problem, self.slot_problems = None, {}
        s.auto_update = auto_update
        if token is not None:
            token = token.strip()
            if any(c.isspace() or not c.isprintable() for c in token):
                raise UpdateError("bad_token", "the access key contains a space or a line break")
            s.token = secrets.protect(token) if token else None
        cfg.save(self.paths, s)

    def connect(self, c: cfg.Connection) -> None:
        cfg.connect(self.paths, c)
        self.problem, self.slot_problems = None, {}

    def become_publisher(self, name: str) -> None:
        """Make this PC's signing key (once). Its public part goes to the stations with the connection."""
        name = name.strip()
        if not name:
            raise UpdateError("no_name", "give this PC a name")
        s = cfg.load(self.paths)
        if not s.signing_key:
            secret = new_key()
            s.signing_key = secrets.protect(secret)
            s.publishers = [*s.publishers, public_key(secret)]
        s.publisher = name[:80]
        cfg.save(self.paths, s)

    def _source(self, s: cfg.UpdateSettings) -> Source:
        if not s.source or not s.publishers:
            raise UpdateError("not_set", "no model repository is set on this PC")
        return open_source(s.source, s.secret("token"))

    def test(self) -> dict[str, Any]:
        """Read the release (and check the right to publish on a publishing PC). Changes nothing."""
        s = cfg.load(self.paths)
        src = self._source(s)
        body = src.read_release()
        rel = verify(body, s.publishers) if body else None
        if s.signing_key:
            src.check_write()
        return {"number": rel.number if rel else None, "can_publish": bool(s.signing_key)}

    # -- check and install ----------------------------------------------------------------------------
    def busy(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def _start_job(self, kind: str, work: Callable[[], None], wait: bool, quiet: bool = False) -> None:
        with self._lock:
            if self.busy():
                raise UpdateError("running", "a model update is already running")
            self._cancel.clear()
            self.job = {"state": "running", "kind": kind, "bytes": 0, "total": None, "done": [],
                        "started_at": _now(), "finished_at": None}  # fmt: skip
            self._thread = threading.Thread(
                target=self._run, args=(work, quiet), name="model_updates", daemon=True
            )
            self._thread.start()
            thread = self._thread
        if wait:
            thread.join()

    def _run(self, work: Callable[[], None], quiet: bool = False) -> None:
        state, before = "done", self.problem
        try:
            work()
            self.problem = None
        except Cancelled:
            state = "cancelled"
        except Exception as exc:
            state = "error"
            code = getattr(exc, "code", None)
            if not isinstance(code, str):
                code = "download" if isinstance(exc, DownloadError) else "failed"
                if not isinstance(exc, DownloadError):
                    log.exception("model update failed")
            self.problem = {"code": code, "message": str(exc)}
            log.warning("model update: %s", exc)
        self.job.update(state=state, finished_at=_now())
        news = self.job["done"] or (self.problem is not None and self.problem != before)
        if self.bus is not None and (news or not quiet):
            self.bus.publish("models.updates", **{k: self.job[k] for k in ("state", "kind", "done")})

    def check(self, wait: bool = False, quiet: bool = False) -> None:
        """Look for a new release; with 自動更新 also install what it has for this PC.
        ``quiet``: an event only when a model changed or a new problem came up."""
        self._start_job("check", self._check, wait, quiet)

    def install(self, take: list[str] | None = None, wait: bool = False) -> None:
        """Look again and install what is waiting, also without 自動更新. ``take``: these aliases also when a
        person had chosen another model here."""
        self._start_job("install", lambda: self._check(install=True, take=take or []), wait)

    def cancel(self) -> None:
        self._cancel.set()

    def _read(self) -> tuple[cfg.UpdateSettings, Source, Release | None, UpdateState]:
        s = cfg.load(self.paths)
        src = self._source(s)
        st = self._load_state(s.source)
        body = src.read_release()
        rel = verify(body, s.publishers) if body else None
        if (rel.number if rel else 0) < st.number:
            raise UpdateError(
                "older", f"release {rel.number if rel else '-'} is older than release {st.number} seen before"
            )
        if rel is not None and body is not None:
            _write(self._release_file, body)
            st.number = rel.number
        return s, src, rel, st

    def _check(self, install: bool = False, take: list[str] | None = None) -> None:
        s, src, rel, st = self._read()
        st.checked_at = _now()
        self.slot_problems = {}
        if rel is not None:
            here = self.registry.aliases()
            for alias, m in rel.models.items():  # also linked by a package or on the publishing PC
                if here.get(alias) == m.sha256:
                    st.installed[alias] = m.sha256
        self._save_state(st)
        if rel is None or not (install or s.auto_update):
            return
        want = [
            r["alias"] for r in self._rows(rel, st) if r["state"] in WAITING or r["alias"] in (take or [])
        ]
        want = [a for a in want if a in rel.models and self.registry.aliases().get(a) != rel.models[a].sha256]
        if want:
            self._install(src, rel, want)
        if not s.publisher:
            self._part_files_back(rel)
        new = [r["alias"] for r in self._rows(rel, self._load_state(s.source)) if r["state"] == "new"]
        more = [a for a in new if a not in want and a in rel.models]  # a slot a part just got for its own
        if more:
            self._install(src, rel, more)

    def _part_files_back(self, rel: Release) -> None:
        """A part file from before its slot was split off came back (an earlier version, one from the server):
        it is on the shared slot again, whose released model does not have its classes."""
        here = self.registry.aliases()
        same = [a for a, s in self.slots().items() if len(s["files"]) > 1 and a in rel.models]
        same = [a for a in same if here.get(a) == rel.models[a].sha256]
        if any(own_slot.misfits(self.inspector, a, here[a]) for a in same):
            self._between_inspections(lambda: own_slot.repair(self.inspector, aliases=same) and None)

    def _install(self, src: Source, rel: Release, want: list[str]) -> None:
        slots = self.slots()
        have = {e.sha256 for e in self.registry.entries() if (self.paths.models_dir / e.file).is_file()}
        todo = {rel.models[a].sha256: rel.models[a] for a in want if rel.models[a].sha256 not in have}
        work = self.paths.models_dir / "downloads" / "released"
        self.job["total"] = sum(m.size for m in todo.values())
        if todo:
            need_disk(work, self.job["total"])
        failed: DownloadError | None = None
        for sha, m in todo.items():
            got = 0

            def progress(n: int) -> None:
                nonlocal got
                got += n
                self.job["bytes"] += n

            dest = work / f"{sha}.pt"
            try:
                src.download(m, dest, progress, self._cancel)
                self.registry.add(dest, source=f"{SOURCE_NOTE}: release {m.number}", name=m.name)
            except Cancelled:
                raise
            except DownloadError as exc:  # the other models still come; asked again later
                failed = exc
                self.job["bytes"] -= got
                for a in want:
                    if rel.models[a].sha256 == sha:
                        self.slot_problems[a] = {"code": "download", "message": str(exc)}
            finally:
                dest.unlink(missing_ok=True)
        self.inspector.name_classes()  # with the models linked until now
        apart: dict[str, list[str]] = {}  # parts that keep their model on a slot of their own
        for a in want:
            if a not in self.slot_problems and (bad := self._unfit(slots[a], rel.models[a])):
                if parts := self._misfits(a, rel):
                    apart[a] = parts
                    slots[a] = {**slots[a], "files": [f for f in slots[a]["files"] if f not in parts]}
                else:
                    self.slot_problems[a] = bad
        self._block_whole_parts(slots, want)
        for a, parts in apart.items():  # only when the others really get the new one
            if a not in self.slot_problems and (bad := self._split(a, parts, rel)):
                self.slot_problems[a] = bad
        self._block_whole_parts(slots, want)
        good = [a for a in want if a not in self.slot_problems]
        if good:
            self._link(rel, good)
        for a, p in self.slot_problems.items():
            log.warning("model update of %s not used: %s", a, p["message"])
        if failed is not None:
            raise failed

    def _unfit(self, slot: dict[str, Any], m: ReleasedModel) -> dict[str, str] | None:
        """Why this PC's parts cannot use the checkpoint (None = they can)."""
        for rid, name in slot["uses"]:
            try:
                chk = check_assignment(self.registry, self.inspector.compiled(rid), name, m.sha256)
            except Exception as exc:
                return {"code": "unfit", "message": f"{rid}: {exc}"}
            if chk.blocking:
                return {"code": "unfit", "message": f"{rid}: {'; '.join(chk.blocking)}"}
            lost = [c.message or str(c.key) for c in chk.classes if c.status == "unknown_class"]
            lost = lost or chk.moved  # ids that could not be changed to names: never another clip type
            if (
                not lost
                and not chk.by_name
                and too_old_for(
                    self.paths, self.inspector.library.files()[rid.partition("/")[0]], self.registry, m.sha256
                )
            ):
                lost = ["the part lists its clips by class id of an older model: take a newer version of it"]
            if lost:
                return {"code": "classes", "message": f"{rid}: {'; '.join(lost)}"}
        return None

    def _misfits(self, alias: str, rel: Release) -> list[str]:
        """Parts that need a class the released model lacks while it fits others on the slot, when all of them
        can keep the model they have (or get theirs from this release) on a slot of their own."""
        try:
            parts = own_slot.keep_apart(self.inspector, alias, rel.models[alias].sha256, set(rel.models))
        except Exception:  # one odd part file never stops the update of the others
            log.exception("model update of %s", alias)
            return []
        return [pf.file_id for pf in parts]

    def _split(self, alias: str, parts: list[str], rel: Release) -> dict[str, str] | None:
        """Give these parts a slot of their own; what is wrong with the shared one after that."""
        note = f"{SOURCE_NOTE}: release {rel.models[alias].number} does not have every class of this part"

        def now() -> None:
            st = self._load_state(cfg.load(self.paths).source)
            for fid in parts:
                new, _ = own_slot.own_slot(self.inspector, fid, alias, note, unlinked=True)
                for seen in (st.installed, st.previous):  # what a person went back from stays so
                    if alias in seen:
                        seen.setdefault(new, seen[alias])
            self._save_state(st)

        try:
            self._between_inspections(now)
        except Cancelled:
            raise
        except Exception as exc:
            log.exception("model update of %s", alias)
            return {"code": "classes", "message": str(exc)}
        log.info("%s keep(s) the model used until now", ", ".join(parts))
        return self._unfit(self.slots()[alias], rel.models[alias])

    def _block_whole_parts(self, slots: dict[str, dict[str, Any]], want: list[str]) -> None:
        """A part never runs with half of an update: one bad slot keeps every slot of its part file."""
        while True:
            bad = {f: a for a in want if a in self.slot_problems for f in slots[a]["files"]}
            more = {
                a: bad[f] for a in want if a not in self.slot_problems for f in slots[a]["files"] if f in bad
            }
            if not more:
                return
            for a, because in more.items():
                self.slot_problems[a] = {"code": "with", "message": because}

    def _link(self, rel: Release, aliases: list[str]) -> None:
        targets = {a: rel.models[a].sha256 for a in aliases}

        def now() -> None:
            before = self.registry.aliases()
            self.registry.set_aliases(targets, f"{SOURCE_NOTE}: release {rel.number} {rel.note}".strip())
            st = self._load_state(cfg.load(self.paths).source)
            st.installed.update(targets)
            st.previous.update({a: before[a] for a in aliases if a in before})
            st.updated_at = _now()
            st.last = LastUpdate(
                at=st.updated_at, number=rel.number, note=self._notes(rel, aliases), aliases=sorted(aliases)
            )
            self._save_state(st)

        self._between_inspections(now)
        self.inspector.name_classes()  # a part that had no model until now
        self.job["done"] = [*self.job["done"], *aliases]
        log.info("model update: release %d linked to %s", rel.number, ", ".join(aliases))
        self._changed(set(aliases))

    @staticmethod
    def _notes(rel: Release, aliases: list[str]) -> str:
        """What the publisher wrote about these models (several releases may come at once)."""
        return " / ".join(dict.fromkeys(rel.models[a].note for a in aliases if rel.models[a].note))

    def _between_inspections(self, fn: Callable[[], None]) -> None:
        while not self._when_idle(fn):
            if self._cancel.wait(0.1):
                raise Cancelled("cancelled")

    def go_back(self, aliases: list[str]) -> None:
        """Link the models from before the last update again; kept until a newer release. The other slots of
        the same part files go back with them."""
        if self.busy():
            raise UpdateError("running", "a model update is already running")
        s = cfg.load(self.paths)
        rows = {r["alias"]: r for r in self._rows(self.release(), self._load_state(s.source))}
        files = {f for a in aliases if a in rows for f in rows[a]["files"]}
        back = [a for a, r in rows.items() if r["can_go_back"] and files & set(r["files"])]
        if not back:
            raise UpdateError("no_previous", "there is no earlier model to go back to")
        previous = self._load_state(s.source).previous
        self.inspector.name_classes()  # with the models linked until now
        self._cancel.clear()
        self._between_inspections(
            lambda: self.registry.set_aliases({a: previous[a] for a in back}, "went back from a model update")
        )
        self._changed(set(back))

    # -- publish -------------------------------------------------------------------------------------
    def publishable(self) -> list[dict[str, Any]]:
        """Every model slot of this PC's parts, whether it differs from the newest release, and why it cannot
        be published."""
        rel = self.release()
        out = []
        for r in self._rows(rel, self._load_state(cfg.load(self.paths).source)):
            problem = None
            if r["local_sha256"] is None:
                problem = {"code": "no_model", "message": "no model is linked"}
            elif r["local_sha256"] != r["released_sha256"]:
                problem = self._unfit(
                    self.slots()[r["alias"]],
                    ReleasedModel(sha256=r["local_sha256"], size=1, name="", task=r["task"], number=1),
                )
            keep = self._could_keep_earlier(r["alias"], r["local_sha256"]) if problem else []
            changed = r["local_sha256"] != r["released_sha256"]
            out.append({**r, "changed": changed, "problem": problem, "keep_earlier": keep})
        return out

    def _could_keep_earlier(self, alias: str, sha256: str | None) -> list[str]:
        """Part files that miss a class in the model linked here, and can get the slot's earlier model on a
        slot of their own; empty unless that lets the others publish this one."""
        if sha256 is None:
            return []
        try:
            return [pf.file_id for pf in own_slot.keep_apart(self.inspector, alias, sha256)]
        except Exception:
            log.exception("looking for an earlier model of %s", alias)
            return []

    def publish(self, aliases: list[str], note: str = "", wait: bool = False) -> None:
        s = cfg.load(self.paths)
        if not s.signing_key:
            raise UpdateError("not_publisher", "this PC is not set up for publishing")
        self._source(s)
        rows = {r["alias"]: r for r in self.publishable()}
        for a in aliases:
            if a not in rows:
                raise UpdateError("unknown", f"no part on this PC uses {a}")
            if rows[a]["problem"]:
                raise UpdateError("unfit", f"{a}: {rows[a]['problem']['message']}")
        if not aliases:
            raise UpdateError("nothing", "choose at least one model")
        self._start_job("publish", lambda: self._publish(aliases, note.strip()[:500]), wait)

    def _released_before(self, prev: Release | None, alias: str, sha256: str) -> list[str]:
        """The first release of a slot that a part got for its own (engine/own_slot.py): the models released
        before for the slot it shared until then. A station with one of them there takes this one."""
        if prev is None or alias not in self.registry.aliases():
            return []
        used = {sha256, *(h["sha256"] for h in self.registry.alias_detail(alias)["history"])}
        out: list[str] = []
        for m in prev.models.values():
            line = [*m.earlier, m.sha256]
            if last := max((i + 1 for i, x in enumerate(line) if x in used), default=0):
                out += line[:last]
        return out

    def _publish(self, aliases: list[str], note: str) -> None:
        s, src, prev, st = self._read()  # never on top of a release that is not signed by a known PC
        was = self._release_file.read_bytes() if prev else None
        number = (prev.number if prev else 0) + 1
        models = dict(prev.models) if prev else {}
        here, slots = self.registry.aliases(), self.slots()
        files: dict[str, Path] = {}
        for a in aliases:
            sha, old = here[a], models.get(a)
            if old and old.sha256 == sha:
                continue
            path = self.registry.path(sha)
            earlier = [*old.earlier, old.sha256] if old else self._released_before(prev, a, sha)
            models[a] = ReleasedModel(
                sha256=sha, size=path.stat().st_size, name=path.name.split("-", 1)[-1], task=slots[a]["task"],
                number=number, note=note,
                earlier=[x for x in dict.fromkeys(earlier) if x != sha][-MAX_EARLIER:],
            )  # fmt: skip
            files[sha] = path
        if not files:
            raise UpdateError("nothing", "these models are already published")
        rel = Release(
            number=number, created_at=_now(), publisher=s.publisher, note=note, app_version=__version__,
            models=models,
        )  # fmt: skip
        body = sign(rel, s.secret("signing_key") or "")
        src.publish(rel, body, files, was)
        _write(self._release_file, body)
        st.number, st.checked_at = number, _now()
        st.installed.update({a: models[a].sha256 for a in aliases})
        self._save_state(st)
        self.job["done"] = aliases
        log.info("model release %d published: %s", number, ", ".join(aliases))

    # -- at the start, and again while the PC runs ---------------------------------------------------
    def start(self, delay_s: float = FIRST_CHECK_S) -> None:
        self._stop.clear()

        def loop() -> None:
            wait, first = delay_s, True
            while not self._stop.wait(wait):
                wait = RETRY_S
                if cfg.load(self.paths).connection() is None:
                    continue  # set up later: the page checks at once, this only keeps looking
                try:
                    self.check(wait=True, quiet=not first)
                except UpdateError:  # another job runs
                    continue
                first = False
                if self.after_check is not None:
                    try:
                        self.after_check()
                    except Exception:
                        log.exception("looking for part settings failed")
                if self.problem is None or self.problem["code"] not in ("offline", "download"):
                    wait = AGAIN_S

        threading.Thread(target=loop, name="model_updates_auto", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()
        self._cancel.set()
