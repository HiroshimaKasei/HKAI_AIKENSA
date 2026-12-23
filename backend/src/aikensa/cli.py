"""Command line: ``aikensa serve | supervise | app | config | calib | ml | models | parts | openapi``."""

from __future__ import annotations

import codecs
import io
import json
import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Annotated

import typer

from aikensa import __version__

# Under pythonw.exe (auto-start, no console) stdout/stderr are None; give them a sink.
for _name in ("stdout", "stderr"):
    if getattr(sys, _name) is None:
        setattr(sys, _name, open(os.devnull, "w", encoding="utf-8"))  # noqa: SIM115

app = typer.Typer(add_completion=False, no_args_is_help=True, help="AIKENSA inspection platform")
config_app = typer.Typer(no_args_is_help=True, help="Configuration tools")
app.add_typer(config_app, name="config")
calib_app = typer.Typer(no_args_is_help=True, help="Calibration tools (boards, canvas, legacy import)")
app.add_typer(calib_app, name="calib")
ml_app = typer.Typer(no_args_is_help=True, help="Machine-learning runtime (torch / GPU)")
app.add_typer(ml_app, name="ml")
models_app = typer.Typer(no_args_is_help=True, help="Model registry (checkpoints + aliases)")
app.add_typer(models_app, name="models")
parts_app = typer.Typer(no_args_is_help=True, help="Part recipes: check, run, replay against legacy")
app.add_typer(parts_app, name="parts")
mysql_app = typer.Typer(no_args_is_help=True, help="Central MySQL table (login from Settings -> MySQL)")
app.add_typer(mysql_app, name="mysql")
mcp_app = typer.Typer(no_args_is_help=True, help="Commands for agents: the MCP server of the running AIKENSA")
app.add_typer(mcp_app, name="mcp")
agc_app = typer.Typer(no_args_is_help=True, help="AGC machine (branch agc): part files, legacy import")
app.add_typer(agc_app, name="agc")

StationOpt = Annotated[
    str | None, typer.Option("--station", "-s", help="Station id (config/stations/<id>.yaml)")
]


def _export_env(**values: object) -> None:
    """Pass CLI overrides to the app via env vars so uvicorn --reload workers see them too."""
    for k, v in values.items():
        if v is not None:
            os.environ[f"AIKENSA_{k.upper()}"] = str(v)


@app.command()
def version() -> None:
    """Print the version."""
    typer.echo(__version__)


@app.command()
def serve(
    station: StationOpt = None,
    host: Annotated[str | None, typer.Option(help="Bind address (0.0.0.0 = reachable from the LAN)")] = None,
    port: Annotated[int | None, typer.Option(help="HTTP port")] = None,
    reload: Annotated[bool, typer.Option(help="Auto-reload on code changes (development only)")] = False,
) -> None:
    """Run the backend (API + web UI + hardware runtime). Only one server runs per PC."""
    import uvicorn

    from aikensa.core import single_instance as si
    from aikensa.core.settings import load_settings

    lock = si.InstanceLock(si.SERVER)
    if not lock.acquired:
        typer.echo(
            "AIKENSA is already running on this PC (another server holds the GPU, cameras and PLC). "
            "Not starting a second one. / AIKENSA は既に起動しています。",
            err=True,
        )
        raise typer.Exit(si.ALREADY_RUNNING_EXIT)
    _export_env(station=station, host=host, port=port)
    settings = load_settings()
    from aikensa.core import startup_status

    startup_status.write(startup_status.status_file(settings.paths.logs_dir), "server", "running", "starting")
    if reload:  # development: uvicorn's reloader owns the process, the UI's 終了 button is not available
        uvicorn.run(
            "aikensa.api.app:create_app",
            factory=True,
            host=settings.host,
            port=settings.port,
            reload=True,
            reload_dirs=[str(Path(__file__).parent)],
            log_config=None,
        )
        return

    from aikensa.core import lifecycle

    config = uvicorn.Config(
        "aikensa.api.app:create_app",
        factory=True,
        host=settings.host,
        port=settings.port,
        log_config=None,  # our own logging setup (aikensa.core.log_setup)
        # 終了 / restart: open requests get 5 s to finish, then uvicorn cancels them and the process exits
        timeout_graceful_shutdown=5,
    )
    server = uvicorn.Server(config)
    lifecycle.set_quit_handler(lambda: setattr(server, "should_exit", True))
    server.run()
    if lifecycle.restart_requested():
        typer.echo("AIKENSA restarts (asked from the UI). / AIKENSA を再起動します。")
        raise typer.Exit(lifecycle.RESTART_EXIT)
    if lifecycle.quit_requested():
        typer.echo("AIKENSA was quit from the UI. / AIKENSA を終了しました。")
        raise typer.Exit(lifecycle.QUIT_EXIT)


@app.command()
def supervise(
    station: StationOpt = None,
    host: Annotated[str | None, typer.Option(help="Bind address")] = None,
    port: Annotated[int | None, typer.Option(help="HTTP port")] = None,
) -> None:
    """Run `serve` in a child process and restart it whenever it exits (used by Windows auto-start).

    A native crash inside a camera SDK / CUDA kills the whole Python process; the supervisor brings
    the station back within seconds and records every restart in data/logs/supervisor.log.
    """
    import subprocess
    import time

    from aikensa.core import single_instance as si
    from aikensa.core.lifecycle import QUIT_EXIT, RESTART_EXIT
    from aikensa.core.settings import load_settings

    settings = load_settings(station=station)
    log_path = settings.paths.logs_dir / "supervisor.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    lock = si.InstanceLock(si.SUPERVISOR)
    if not lock.acquired:
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} another supervisor is running; not starting\n")
        typer.echo("AIKENSA supervisor is already running on this PC.", err=True)
        raise typer.Exit(si.ALREADY_RUNNING_EXIT)
    cmd = [sys.executable, "-m", "aikensa", "serve"]
    for flag, val in (("--station", station), ("--host", host), ("--port", port)):
        if val is not None:
            cmd += [flag, str(val)]
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    from aikensa.core import startup_status

    status = startup_status.status_file(settings.paths.logs_dir)
    delay = 2.0
    while True:
        started = time.monotonic()
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} start: {' '.join(cmd)}\n")
        try:
            code = subprocess.call(cmd, cwd=settings.paths.home, creationflags=flags)
        except KeyboardInterrupt:
            return
        ran = time.monotonic() - started
        if code == QUIT_EXIT:  # the operator pressed 終了: stop for good (next logon starts again)
            with open(log_path, "a", encoding="utf-8") as f:
                stamp = time.strftime("%Y-%m-%d %H:%M:%S")
                f.write(f"{stamp} quit from the UI after {ran:.0f}s; supervisor stops\n")
            return
        delay = 2.0 if ran > 60 else min(delay * 2, 60.0)  # back off if it keeps crashing at startup
        if code == RESTART_EXIT:  # asked from the UI (e.g. another kind of machine): start again now
            delay = 2.0 if ran < 10 else 0.5
        if code == si.ALREADY_RUNNING_EXIT:  # a server started by hand: wait until it is closed
            delay = 30.0
        if code != si.ALREADY_RUNNING_EXIT:  # the station window shows it while it waits
            startup_status.write(status, "server", "running", "restarting", code=code, delay=round(delay))
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(
                f"{time.strftime('%Y-%m-%d %H:%M:%S')} exited code={code} after {ran:.0f}s; "
                f"restart in {delay:.0f}s\n"
            )
        time.sleep(delay)


@app.command("app")
def desktop_app(
    url: Annotated[str | None, typer.Option(help="UI address; default http://127.0.0.1:<port>/")] = None,
    port: Annotated[int | None, typer.Option(help="Backend port (default from settings)")] = None,
    windowed: Annotated[bool, typer.Option(help="Normal window instead of full screen")] = False,
    wait: Annotated[
        float,
        typer.Option(
            help="Seconds without start-up progress before the page says the server does not answer"
        ),
    ] = 120.0,
) -> None:
    """Open the web UI in a native full-screen window (station PC). Needs the 'desktop' extra.
    Shows a loading page with the start-up steps (data/logs/startup.json) until the server answers.
    A second start brings the open window to the front instead of opening another one."""
    from aikensa.core import single_instance as si
    from aikensa.core.settings import load_settings
    from aikensa.desktop import run_desktop

    lock = si.InstanceLock(si.WINDOW)
    if not lock.acquired:
        si.bring_window_to_front()
        # a window that is closing (終了 a moment ago) still holds the lock: open a new one once it is gone
        lock = si.wait_for_lock(si.WINDOW, timeout_s=5.0)
        if not lock.acquired:
            raise typer.Exit(0)

    settings = load_settings(port=port)
    host = "127.0.0.1" if settings.host in ("0.0.0.0", "::") else settings.host
    target = url or f"http://{host}:{settings.port}/"
    paths = settings.paths
    raise typer.Exit(
        run_desktop(
            target, fullscreen=not windowed, wait_s=wait, logo_file=paths.logo_file, logs_dir=paths.logs_dir
        )
    )


@config_app.command("check")
def config_check(
    station: StationOpt = None,
    all_: Annotated[
        bool, typer.Option("--all", help="Every station file, this PC's and the templates")
    ] = False,
) -> None:
    """Validate station files: this PC's station (data/station), config/stations and the templates
    (config/station_templates)."""
    from pydantic import ValidationError

    from aikensa.core.settings import load_settings
    from aikensa.domain.station import StationConfig, list_station_ids, load_station
    from aikensa.runtime import pc_station as pcs

    settings = load_settings(station=station)
    paths = settings.paths
    checks: list[tuple[str, Callable[[], StationConfig]]] = []
    if all_:
        checks += [
            (sid, lambda sid=sid: load_station(paths.stations_dir, sid))
            for sid in list_station_ids(paths.stations_dir)
        ]
        tdir = paths.station_templates_dir
        for f in sorted(tdir.glob("*.yaml")) if tdir.is_dir() else []:
            checks.append(
                (f"template:{f.stem}", lambda k=f.stem: pcs.template_station(paths, k, "template", ""))
            )
        if paths.pc_station_file.is_file():
            checks.append(("this PC", lambda: pcs.read_pc_station(paths)))  # type: ignore[arg-type,return-value]
    else:
        try:
            sid = pcs.resolve_station_id(paths, settings.station, create=False)
        except pcs.StationNotSet as exc:
            typer.echo(str(exc))
            raise typer.Exit(0) from None
        checks.append((sid, lambda: pcs.base_station(paths, sid)))
    failed = 0
    for label, load in checks:
        try:
            cfg = load()
            typer.echo(
                f"OK    {label:<20} {cfg.id:<10} {cfg.name or '(no name)'}  "
                f"cameras={[c.id + ':' + c.driver for c in cfg.cameras]} io={cfg.io.driver}"
            )
        except (ValidationError, ValueError, FileNotFoundError, KeyError) as exc:
            failed += 1
            typer.echo(f"ERROR {label}: {exc}", err=True)
    raise typer.Exit(1 if failed else 0)


@calib_app.command("board")
def calib_board(
    out: Annotated[Path, typer.Argument(help="PNG to write")],
    board: Annotated[str, typer.Option(help="intrinsic | template")] = "intrinsic",
    px_per_square: Annotated[int, typer.Option(help="Pixels per square")] = 200,
    margin_squares: Annotated[float, typer.Option(help="White margin in squares")] = 1.0,
    station: StationOpt = None,
) -> None:
    """Printable image of a calibration board, exactly as configured for the station."""
    from aikensa.imageio import imwrite
    from aikensa.runtime.local_settings import load_effective_station
    from aikensa.vision.boards import render_board

    settings = _settings(station)
    cfg = load_effective_station(settings.paths, settings.station).calibration
    spec = cfg.intrinsic_board if board == "intrinsic" else cfg.template_board
    img = render_board(spec, px_per_square, round(margin_squares * px_per_square))
    imwrite(out, img)
    typer.echo(
        f"wrote {out}: {img.shape[1]}x{img.shape[0]} px, {spec.squares[0]}x{spec.squares[1]} squares "
        f"{spec.dictionary}. Print at 100 % and measure one square -> printed_square_mm."
    )


@calib_app.command("fit-canvas")
def calib_fit_canvas(
    image: Annotated[Path, typer.Argument(help="Template image, e.g. legacy homography_template_border.png")],
    station: StationOpt = None,
) -> None:
    """Fit the canvas spec (board origin + square size in px) to a template image."""
    from aikensa.imageio import imread
    from aikensa.runtime.local_settings import load_effective_station
    from aikensa.vision.boards import fit_canvas

    settings = _settings(station)
    cfg = load_effective_station(settings.paths, settings.station).calibration
    img = imread(image)
    if img is None:
        raise typer.BadParameter(f"cannot read {image}")
    spec, resid = fit_canvas(img, cfg.template_board)
    typer.echo(f"max residual {resid:.3f} px")
    typer.echo(f"calibration:\n  canvas: {spec.model_dump_json()}")


@calib_app.command("import-legacy")
def calib_import_legacy(
    param_dir: Annotated[Path, typer.Argument(help="Legacy aikensa/core/param/camera folder")],
    image_size: Annotated[
        str, typer.Option(help="Frame size WxH the legacy files were made for")
    ] = "3072x2048",
    station: StationOpt = None,
) -> None:
    """Import legacy Calibration_camera_*.yaml + homography_param_cam*.yaml (files are only read)."""
    from aikensa.calibration.legacy import import_legacy
    from aikensa.calibration.store import CalibrationStore
    from aikensa.runtime.local_settings import load_effective_station

    settings = _settings(station)
    st = load_effective_station(settings.paths, settings.station)
    w, h = (int(v) for v in image_size.lower().split("x"))
    store = CalibrationStore.for_station(settings.paths.calibration_dir, st.id)
    rep = import_legacy(param_dir, store, st, (w, h))
    for line in rep.imported:
        typer.echo(f"imported  {line}")
    for line in rep.warnings:
        typer.echo(f"WARNING   {line}", err=True)


@calib_app.command("synth-scene")
def calib_synth_scene(
    out: Annotated[Path, typer.Option(help="Folder (relative = under the data dir)")] = Path("samples/calib"),
    views: Annotated[int, typer.Option(help="Intrinsic-board views per camera")] = 12,
    width: int = 3072,
    height: int = 2048,
    station: StationOpt = None,
) -> None:
    """Render a simulated calibration scene (both boards, known lens) for the 'devcalib' station."""
    import numpy as np

    from aikensa.imageio import imwrite
    from aikensa.runtime.local_settings import load_effective_station
    from aikensa.vision import boards, synthetic

    settings = _settings(station)
    cfg = load_effective_station(settings.paths, settings.station).calibration
    root = settings.paths.resolve_data(out)
    size = (width, height)
    lens = synthetic.demo_lens(size, fx=3.0 * width)
    hs = synthetic.demo_two_camera_homographies(cfg.canvas, size)
    canvas_img = boards.render_canvas(
        cfg.canvas, cfg.template_board, px_per_square=round(cfg.canvas.square_px)
    )
    rng = np.random.default_rng(7)
    for cam, h in hs.items():
        d = root / cam
        d.mkdir(parents=True, exist_ok=True)
        for old in d.glob("*.png"):
            old.unlink()
        imwrite(
            d / "a_template.png",
            synthetic.template_view(cfg.canvas, cfg.template_board, h, lens, size, canvas_img),
        )
        for i, img in enumerate(
            synthetic.random_board_views(cfg.intrinsic_board, lens, views, rng, px_per_square=40)
        ):
            imwrite(d / f"b_view_{i:02d}.png", img)
        typer.echo(f"{cam}: 1 template view + {views} intrinsic views -> {d}")


@ml_app.command("check")
def ml_check(
    require_gpu: Annotated[bool, typer.Option(help="Exit 2 unless a CUDA GPU really runs")] = False,
) -> None:
    r"""Report the installed torch build and whether the GPU works (used by scripts\setup.ps1)."""
    from aikensa.inference.environment import ml_report

    rep = ml_report()
    for key, value in rep.items():
        typer.echo(f"{key:13s} {value}")
    if rep["torch"] is None:
        raise typer.Exit(1)
    raise typer.Exit(2 if require_gpu and not rep["gpu_ok"] else 0)


def _settings(station: str | None = None):  # type: ignore[no-untyped-def]
    from aikensa.core.settings import load_settings
    from aikensa.engine.library import adopt_legacy_parts
    from aikensa.runtime.pc_station import StationNotSet, resolve_station_id

    settings = load_settings(station=station)
    adopt_legacy_parts(settings.paths)
    try:  # this PC's station (or the development one asked for); tools never make one
        settings.station = resolve_station_id(settings.paths, settings.station, create=False)
    except StationNotSet as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(2) from None
    return settings


@models_app.command("add")
def models_add(
    file: Annotated[Path, typer.Argument(help="Checkpoint (.pt) to copy into the registry")],
    alias: Annotated[
        str | None, typer.Option(help="Point this alias at it, e.g. 828XXW0X0P/clip@current")
    ] = None,
) -> None:
    """Add a checkpoint to data/models (identified by SHA-256) and optionally set an alias."""
    from aikensa.agc.class_names import name_classes as name_agc_classes
    from aikensa.engine.library import Inspector

    insp = Inspector(_settings().paths)
    if alias:
        insp.name_classes()  # parts that list classes by id: names of the model linked until now
        name_agc_classes(insp.paths.agc_parts_dir, insp.registry)
    e = insp.registry.add(file, alias)
    typer.echo(f"{e.sha256[:12]}  {e.file}" + (f"  <- {alias}" if alias else ""))


@models_app.command("list")
def models_list() -> None:
    """Aliases and the checkpoints they point to."""
    from aikensa.inference.registry import ModelRegistry

    reg = ModelRegistry(_settings().paths.models_dir)
    files = {e.sha256: e.file for e in reg.entries()}
    for alias, sha in sorted(reg.aliases().items()):
        typer.echo(f"{alias:40s} {sha[:12]}  {files.get(sha, '?')}")


@models_app.command("info")
def models_info(
    model: Annotated[str, typer.Argument(help="Alias (828XXW0X0P/clip@current), SHA-256 or a .pt file")],
) -> None:
    """Show what a checkpoint was trained with: task, class id -> name, keypoints, image size."""
    from aikensa.inference.environment import prepare_ultralytics
    from aikensa.inference.registry import ModelRegistry

    paths = _settings().paths
    prepare_ultralytics(paths.models_dir / "ultralytics")
    reg = ModelRegistry(paths.models_dir)
    if Path(model).is_file():
        from aikensa.inference.checkpoint import checkpoint_info

        info, title = checkpoint_info(Path(model)), model
    else:
        e = reg.resolve_alias(model) if "@" in model else reg.entry(model)
        info, title = reg.info(e.sha256), f"{model}  ({e.sha256[:12]}  {e.file})"
    typer.echo(title)
    for k in ("task", "kpt_shape", "imgsz", "epochs", "trained_at", "ultralytics_version"):
        if info.get(k) is not None:
            typer.echo(f"  {k:20s} {info[k]}")
    if info.get("needs_compat"):
        typer.echo(
            f"  note                 pickled {', '.join(info['missing_modules'])} (training only): "
            "compat copy"
        )
    typer.echo("  classes:")
    for i, n in sorted(info["names"].items()):
        typer.echo(f"    {i:3d}  {n}")


@models_app.command("sam-download")
def models_sam_download(
    model: Annotated[
        str | None,
        typer.Argument(help="sam2_t, sam2_b, sam2.1_t … (config/models/sam2.yaml); default: the chosen one"),
    ] = None,
) -> None:
    """Download a SAM 2 model (unless this PC has it) and link it to the parts that use SAM (only parts
    with a sam_refine step: the daily-check gauge), as 設定 → SAM 2 does. Exit 1 when every source failed."""
    from aikensa.engine.library import PartLibrary
    from aikensa.inference.registry import ModelRegistry
    from aikensa.runtime.sam_models import SamModels

    paths = _settings().paths
    sam = SamModels(
        paths,
        PartLibrary(paths.parts_dir, reasons_file=paths.reasons_file, builtin=paths.builtin_parts_dir),
        ModelRegistry(paths.models_dir),
    )
    try:
        out = sam.apply(model, wait=True)
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from None
    job = out["job"]
    if job["state"] != "done":
        typer.echo(f"FAILED   {job['model']}: {job['error']}", err=True)
        raise typer.Exit(1)
    linked = ", ".join(job["linked"]) or "(no SAM slot in the parts)"
    typer.echo(f"OK       {job['model']} linked to: {linked}")


@models_app.command("import-legacy")
def models_import_legacy(
    repo: Annotated[Path, typer.Argument(help="Legacy repository root, e.g. ../AIKENSA23_GO")],
) -> None:
    """Copy the checkpoints listed in config/models/legacy.yaml for this repository (files are only read).
    Legacy backups named ``*_old.pt`` / ``*_old2.pt`` ... are never imported (superseded models)."""
    import re

    import yaml

    from aikensa.engine.library import Inspector
    from aikensa.inference.registry import ModelRegistry

    paths = _settings().paths
    table = yaml.safe_load((paths.models_config_dir / "legacy.yaml").read_text(encoding="utf-8")) or {}
    entries = table.get(repo.resolve().name)
    if not entries:
        raise typer.BadParameter(f"no entry '{repo.resolve().name}' in config/models/legacy.yaml")
    reg = ModelRegistry(paths.models_dir)
    Inspector(paths).name_classes()  # parts that list classes by id: names of the models linked until now
    failed = 0
    for alias, rel in entries.items():
        src = repo / rel
        if re.search(r"_old\d*$", src.stem, re.IGNORECASE):
            typer.echo(f"SKIPPED  {alias:36s} {src} (legacy _old backup, not used)", err=True)
            failed += 1
            continue
        if not src.is_file():
            typer.echo(f"MISSING  {alias:36s} {src}", err=True)
            failed += 1
            continue
        e = reg.add(src, alias, source=f"{repo.resolve().name}/{rel}")
        typer.echo(f"OK       {alias:36s} {e.sha256[:12]}")
    raise typer.Exit(1 if failed else 0)


@parts_app.command("check")
def parts_check() -> None:
    """Validate every part recipe (steps, references, verdict rules, sounds) and list the models it needs."""
    from aikensa.domain.reasons import load_reasons
    from aikensa.domain.sounds import load_sound_library
    from aikensa.engine.library import PartLibrary
    from aikensa.engine.runner import compile_recipe

    paths = _settings().paths
    bad = 0
    reasons = load_reasons(paths.reasons_file)
    sounds = load_sound_library(paths.sounds_dir)
    lib = PartLibrary.of(paths, reasons)
    for info in lib.infos():
        error = info.error
        if info.valid:
            try:  # sounds are checked here: a missing sound file must not stop a station inspecting
                compile_recipe(lib.recipe(info.id), reasons, sounds)
            except ValueError as exc:
                error = str(exc)
        if error is None:
            typer.echo(f"OK     {info.id:36s} {info.part_number:26s} models={','.join(info.models)}")
        else:
            bad += 1
            typer.echo(f"ERROR  {info.id}: {error}", err=True)
    raise typer.Exit(1 if bad else 0)


@parts_app.command("models")
def parts_models(
    recipe: Annotated[str, typer.Argument(help="Recipe id, e.g. 828387YA6A/RH")],
) -> None:
    """A recipe's models and the class ids / names it uses, checked against the checkpoints."""
    from aikensa.engine.library import Inspector
    from aikensa.engine.model_check import part_model_report
    from aikensa.inference.environment import prepare_ultralytics

    paths = _settings().paths
    prepare_ultralytics(paths.models_dir / "ultralytics")
    insp = Inspector(paths)
    reports, checks = part_model_report(insp.registry, insp.compiled(recipe))
    for r in reports:
        names = ", ".join(f"{i} {n}" for i, n in sorted((r.info or {}).get("names", {}).items()))
        typer.echo(f"{r.status.upper():15s} {r.name:12s} {r.alias or r.file}  [{r.task}]  {names}")
        if r.problem:
            typer.echo(f"                {r.problem}")
    typer.echo("")
    for c in checks:
        label = f"= {c.label}" if c.label is not None else ""
        typer.echo(
            f"{c.status.upper():18s} {c.step:14s} {c.field:22s} {c.model or '-':10s} {c.key!s:>12} {label}"
        )
        if c.message and c.status != "model_unavailable":
            typer.echo(f"                   {c.message}")
    raise typer.Exit(1 if any(c.status == "unknown_class" for c in checks) else 0)


@parts_app.command("run")
def parts_run(
    recipe: Annotated[str, typer.Argument(help="Recipe id, e.g. 828XXW0X0P_KENGEN/080P")],
    image: Annotated[Path, typer.Argument(help="Part image (already cut from the canvas)")],
    out: Annotated[Path | None, typer.Option(help="Write the annotated image here")] = None,
    trace: Annotated[bool, typer.Option(help="Print every step's output")] = False,
    station: StationOpt = None,
) -> None:
    """Inspect one stored part image and print the verdict."""
    from aikensa.engine.library import Inspector
    from aikensa.imageio import imread, imwrite
    from aikensa.runtime.local_settings import load_effective_station

    settings = _settings(station)
    st = load_effective_station(settings.paths, settings.station)
    img = imread(image)
    if img is None:
        raise typer.BadParameter(f"cannot read {image}")
    insp = Inspector(settings.paths, st.inference.device, st.inference.half, station=st.id)
    res, annotated = insp.inspect(recipe, img, with_image=out is not None)
    if trace:
        for t in res.trace:
            typer.echo(json.dumps(t.to_json(), ensure_ascii=False))
    m = res.measurements
    typer.echo(f"{res.status}  {res.reason or ''}  {res.message.get('ja') or ''}  ({res.duration_ms:.0f} ms)")
    if m:
        typer.echo(f"pitch    {m['values']}")
        typer.echo(f"spec     {m['spec']}")
        typer.echo(f"result   {[int(r) for r in m['results']]}")
    if out is not None and annotated is not None:
        imwrite(out, annotated)
        typer.echo(f"wrote {out}")


@parts_app.command("replay")
def parts_replay(
    recipe: Annotated[
        str,
        typer.Argument(
            help="Recipe id (828XXW0X0P_KENGEN/080P) or a part file id: then each "
            "image runs with the variant whose legacy result_dir matches its legacy row"
        ),
    ],
    folder: Annotated[Path, typer.Argument(help="Folder of legacy part images (YYYYMMDD_HHMMSS.png)")],
    legacy_db: Annotated[Path | None, typer.Option(help="Legacy database_results.db to compare with")] = None,
    report: Annotated[Path | None, typer.Option(help="CSV report path")] = None,
    limit: Annotated[int | None, typer.Option(help="Only the first N images")] = None,
    station: StationOpt = None,
) -> None:
    """Run a recipe over stored images; with --legacy-db, report agreement with the legacy verdicts."""
    from aikensa.engine import parity
    from aikensa.engine.library import Inspector
    from aikensa.runtime.local_settings import load_effective_station

    settings = _settings(station)
    st = load_effective_station(settings.paths, settings.station)
    insp = Inspector(settings.paths, st.inference.device, st.inference.half, station=st.id)
    if "/" in recipe:
        ids = [recipe]
    else:
        pf = insp.library.files().get(recipe)
        if pf is None:
            raise typer.BadParameter(f"part '{recipe}' not found")
        ids = pf.recipe_ids()
    by_dir: dict[str, str] = {}
    reasons: dict[str, str] = {}
    for rid in ids:
        rec = insp.compiled(rid).recipe
        if rec.legacy and rec.legacy.result_dir:
            by_dir[rec.legacy.result_dir] = rid
            reasons.update(rec.legacy.reasons)
    rows = None
    if legacy_db is not None:
        if not by_dir:
            raise typer.BadParameter("the recipe has no legacy.result_dir to compare with")
        rows = parity.load_legacy_rows(legacy_db, list(by_dir))
        typer.echo(f"legacy rows {sorted(by_dir)}: {len(rows)}")

    def inspect(img, leg):  # type: ignore[no-untyped-def]
        rid = by_dir.get(leg.part) if leg is not None else (ids[0] if len(ids) == 1 else None)
        if rid is None:
            return None  # no legacy row tells which variant this image is
        return rid, insp.inspect(rid, img, with_image=False)[0]

    def show(r: parity.ReplayRow) -> None:
        leg = f" | legacy {r.legacy.status} {r.legacy.reason}" if r.legacy else ""
        same = r.status_match in (None, True) and r.pitch_match in (None, True)
        typer.echo(f"{r.image} {r.recipe}  {r.status} {r.reason or ''}{leg}  dmax={r.pitch_max_diff}"
                   f"{'' if same else '  <-- differs'}")  # fmt: skip

    summary = parity.replay(folder, inspect, rows, reasons, limit, show)
    typer.echo(json.dumps(summary.counts(), ensure_ascii=False))
    if report is not None:
        parity.write_csv(summary, report)
        typer.echo(f"wrote {report}")


@parts_app.command("export")
def parts_export(
    files: Annotated[list[str] | None, typer.Argument(help="Part file ids (none = every part)")] = None,
    out: Annotated[Path | None, typer.Option("--out", "-o", help="Package file (.zip)")] = None,
    station: Annotated[
        str | None, typer.Option("--station", "-s", help="Station whose settings go along")
    ] = None,
    models: Annotated[bool, typer.Option(help="Include the model checkpoints")] = True,
    settings: Annotated[bool, typer.Option(help="Include the station's crops / tolerances / prompts")] = True,
) -> None:
    """Write a part package: part files, pictures, models (+ aliases), reasons, sounds, station settings."""
    from aikensa.transfer.package import default_name, plan_export, write_package

    s = _settings(station)
    plan = plan_export(s.paths, s.station if settings else None, files, models=models, settings=settings)
    dest = out or Path(default_name(s.station))
    m = write_package(plan, dest)
    typer.echo(f"wrote {dest}: {len(m.parts)} parts, {len(m.models)} models, {plan.total_bytes / 1e6:.0f} MB")
    for w in m.warnings:
        typer.echo(f"WARNING {w}", err=True)


@parts_app.command("import")
def parts_import(
    package: Annotated[Path, typer.Argument(help="Package file (.zip) from aikensa parts export")],
    station: Annotated[
        str | None, typer.Option("--station", "-s", help="Station that receives settings")
    ] = None,
    apply: Annotated[bool, typer.Option("--apply", help="Import (without it: only show the plan)")] = False,
    only: Annotated[list[str] | None, typer.Option("--only", help="Import only these part files")] = None,
    overwrite: Annotated[bool, typer.Option(help="Replace parts that differ from this machine's")] = False,
    with_settings: Annotated[bool, typer.Option(help="Also write the exported station settings")] = False,
    with_offsets: Annotated[
        bool, typer.Option(help="Also take the parts' camera offsets (手動補正)")
    ] = False,
    model_repo: Annotated[bool, typer.Option(help="Use the package's model repository on this PC")] = False,
) -> None:
    """Show what a part package would change; with --apply, import it (replaced files are backed up)."""
    import shutil
    import tempfile

    from aikensa.runtime.local_settings import load_effective_station
    from aikensa.transfer.package import ImportChoice, apply_import, open_package, plan_import

    s = _settings(station)
    cfg = load_effective_station(s.paths, s.station)
    enabled = cfg.parts.enabled

    def is_enabled(rid: str) -> bool:
        return enabled == "all" or rid in enabled or rid.partition("/")[0] in enabled

    tmp = Path(tempfile.mkdtemp(prefix="aikensa-import-", dir=s.paths.data_dir))
    try:
        pkg = open_package(package, tmp / "package")
        plan = plan_import(s.paths, s.station, pkg, is_enabled)
        typer.echo(
            f"package from station {plan.station or '?'} ({plan.created_at}, AIKENSA {plan.app_version})"
        )
        for p in plan.parts:
            extra = f"  {p.error}" if p.error else ""
            if p.models_missing:
                extra += f"  models missing: {', '.join(p.models_missing)}"
            if p.not_enabled:
                extra += f"  not enabled on {s.station}: {', '.join(p.not_enabled)}"
            if p.offsets:
                extra += f"  camera offsets: {p.offsets} (--with-offsets to take them)"
            typer.echo(f"{p.status.upper():8s} {p.file_id:30s} -> {p.target}{extra}")
        if plan.model_repo:
            typer.echo(f"REPO     {plan.model_repo_status:8s} {plan.model_repo} (--model-repo to use it)")
        for x in plan.models:
            typer.echo(f"MODEL    {'present' if x.present else 'new':8s} {x.name} ({x.size / 1e6:.1f} MB)")
        for a in plan.aliases:
            if a.status != "same":
                typer.echo(f"ALIAS    {a.status:8s} {a.alias} -> {a.sha256[:12]}")
        for r in plan.reasons + plan.sounds:
            if r.status != "same":
                typer.echo(f"{'REASON' if r in plan.reasons else 'SOUND':8s} {r.status:8s} {r.name}")
        for w in plan.warnings:
            typer.echo(f"WARNING  {w}", err=True)
        if not apply:
            typer.echo("(dry run: add --apply to import)")
            return
        res = apply_import(
            s.paths, s.station, pkg,
            ImportChoice(parts=only or None, overwrite=overwrite, settings=with_settings,
                         offsets=with_offsets, model_repo=model_repo),
            is_enabled, note=package.name,
        )  # fmt: skip
        typer.echo(f"imported: {', '.join(res.imported) or '-'}")
        for fid, why in res.skipped.items():
            typer.echo(f"skipped {fid}: {why}", err=True)
        if res.models_online:
            typer.echo(f"models from the repository at the next start: {', '.join(res.models_online)}")
        if res.backup:
            typer.echo(f"replaced files backed up in {res.backup}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _mysql_target(station: str | None) -> tuple[object, object]:
    """The station's MySQL table config and this PC's saved login (Settings page over AIKENSA_MYSQL_*)."""
    from aikensa.results.mysql_writer import MySqlCredentials, resolve_credentials
    from aikensa.runtime.local_settings import load_mysql_connection
    from aikensa.runtime.pc_station import base_station

    s = _settings(station)
    pw = s.mysql_password
    env = MySqlCredentials(s.mysql_host, s.mysql_user, pw.get_secret_value() if pw else None, s.mysql_port)
    creds, _ = resolve_credentials(env, load_mysql_connection(s.paths))
    if not creds.complete:
        typer.echo("MySQL host / user are not set (Settings -> MySQL)", err=True)
        raise typer.Exit(2)
    return base_station(s.paths, s.station).mysql, creds


@mysql_app.command("check")
def mysql_check(
    station: Annotated[str | None, typer.Option("--station", "-s", help="Station id")] = None,
) -> None:
    """Read-only connection test: server, table, columns, row count (writes nothing)."""
    from aikensa.results.mysql_writer import check_connection

    cfg, creds = _mysql_target(station)
    out = check_connection(cfg, creds)  # type: ignore[arg-type]
    typer.echo(json.dumps(out, ensure_ascii=False, indent=2))
    raise typer.Exit(0 if out["ok"] else 1)


@mysql_app.command("add-columns")
def mysql_add_columns(
    apply: Annotated[
        bool, typer.Option("--apply", help="Run the ALTER TABLE (default: only show it)")
    ] = False,
    station: Annotated[str | None, typer.Option("--station", "-s", help="Station id")] = None,
) -> None:
    """Add AIKENSA's columns (machineNo) to the table: nullable, at the end; rows are not touched."""
    from aikensa.results.mysql_writer import add_columns

    cfg, creds = _mysql_target(station)
    out = add_columns(cfg, creds, apply=apply)  # type: ignore[arg-type]
    typer.echo(f"server {out['server']}; missing columns: {out['missing'] or 'none'}")
    if out["sql"]:
        typer.echo(("ran: " if out["applied"] else "would run (add --apply): ") + out["sql"])


@app.command("reset-password")
def reset_password(
    yes: Annotated[bool, typer.Option("--yes", help="Do not ask first")] = False,
) -> None:
    """Forgotten engineering password (Settings -> Lock): remove it on this PC. A running AIKENSA notices."""
    from aikensa.core.settings import load_settings
    from aikensa.runtime.local_settings import engineering_file

    f = engineering_file(load_settings().paths)
    if not f.exists():
        typer.echo("この PC にパスワードはありません。 / No password is set on this PC.")
        return
    typer.echo(
        "エンジニアモードのパスワードを消します。新しく決めるまで、誰でも設定を開けます。\n"
        "This removes the engineering password. Until a new one is set, everybody can open the settings."
    )
    if not yes:
        typer.confirm("消しますか？ / Remove it?", abort=True)
    f.unlink()
    typer.echo(
        "消しました。設定 → ロック で新しいパスワードを決めてください。\n"
        "Done. Set a new password on Settings -> Lock."
    )


# -- commands for agents (MCP) --------------------------------------------------------------------
ReadOnlyOpt = Annotated[bool, typer.Option("--read-only", help="Only commands that look, none that act")]
UrlOpt = Annotated[str | None, typer.Option(help="Default: http://127.0.0.1:<port>/mcp of this PC")]


def _mcp_url(url: str | None, read_only: bool = False) -> str:
    from aikensa.core.settings import load_settings

    return (url or f"http://127.0.0.1:{load_settings().port}/mcp") + ("?access=read" if read_only else "")


def _json_escape(exc: UnicodeError) -> tuple[str, int]:
    """A character the console cannot show (– on a Japanese console, cp932) as JSON writes it: \\u2013."""
    if not isinstance(exc, UnicodeEncodeError):
        raise exc
    return "".join(json.dumps(c)[1:-1] for c in exc.object[exc.start : exc.end]), exc.end


@mcp_app.callback()
def _mcp_output() -> None:
    codecs.register_error("json_escape", _json_escape)
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(errors="json_escape")


@mcp_app.command("connect")
def mcp_connect(url: UrlOpt = None, read_only: ReadOnlyOpt = False) -> None:
    """Connect an agent on this PC (Claude Code, Claude Desktop ...) to the running AIKENSA, over stdio."""
    from aikensa.assistant.mcp_client import bridge

    bridge(_mcp_url(url, read_only))


@mcp_app.command("tools")
def mcp_tools(
    area: Annotated[str | None, typer.Option(help="Only this area, e.g. inspection")] = None,
    url: UrlOpt = None,
    read_only: ReadOnlyOpt = False,
) -> None:
    """List the commands that are switched on, with their inputs ([x] = may be left out, x=a|b = the allowed
    values), and say what is switched off."""
    from aikensa.assistant.mcp_client import McpUnavailable, list_tools

    try:
        rows, off = list_tools(_mcp_url(url, read_only))
    except McpUnavailable as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from None
    for r in rows:
        if area in (None, r["area"]):
            typer.echo(f"[{r['area']}] {r['type']}  {r['name']}({', '.join(r['inputs'])})")
            typer.echo(f"      {r['description']}")
    if off:
        typer.echo(off)


@mcp_app.command("call")
def mcp_call(
    name: Annotated[str, typer.Argument(help="Command name")],
    inputs: Annotated[str, typer.Argument(help='Inputs as JSON, or "-" to read them from stdin')] = "{}",
    url: UrlOpt = None,
    image: Annotated[Path | None, typer.Option(help="Save the picture of the answer here (.jpg)")] = None,
) -> None:
    """Run one command by hand (a はい / いいえ question appears on the screen like for an agent)."""
    from aikensa.assistant.mcp_client import McpUnavailable, call_tool

    try:
        if inputs == "-":  # bytes: PowerShell pipes UTF-8 with a BOM
            inputs = sys.stdin.buffer.read().decode("utf-8-sig")
        args = json.loads(inputs)
        if not isinstance(args, dict):
            raise ValueError("not an object")
    except ValueError as exc:
        typer.echo(f'inputs must be JSON such as {{"value": "12345"}}: {exc}', err=True)
        raise typer.Exit(2) from None
    try:
        ok, text, jpg = call_tool(_mcp_url(url), name, args)
    except McpUnavailable as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from None
    typer.echo(text)
    if jpg is not None and image is not None:
        image.write_bytes(jpg)
        typer.echo(f"picture saved: {image}", err=True)
    if not ok:
        raise typer.Exit(1)


@agc_app.command("import-legacy")
def agc_import_legacy(
    folder: Annotated[Path, typer.Argument(help="The legacy AGC app's folder, e.g. ..\\AIKENSA_AGC")],
    apply: Annotated[bool, typer.Option(help="Write the part files and copy the checkpoints")] = False,
    overwrite: Annotated[
        bool, typer.Option(help="Replace part files / models that are here already")
    ] = False,
    results: Annotated[bool, typer.Option(help="Also copy the legacy results DB (counters go on)")] = False,
    station: StationOpt = None,
) -> None:
    """AGC part files (data/agc/parts), their checkpoints (model registry) and optionally the results DB from
    the legacy AGC app. Dry run unless --apply. The legacy folder is only read; its mysql/id.yaml never."""
    from aikensa.agc.class_names import name_classes, named
    from aikensa.agc.legacy import LEGACY_DB, legacy_models, legacy_parts
    from aikensa.agc.parts import save_part
    from aikensa.agc.store import AgcStore
    from aikensa.inference.registry import ModelRegistry
    from aikensa.runtime.pc_station import base_station

    s = _settings(station)
    paths = s.paths
    parts = legacy_parts(folder)
    for p in parts:
        dest = paths.agc_parts_dir / f"{p.id}.yaml"
        state = "exists" if dest.is_file() else "new"
        typer.echo(f"PART   {p.id:14s} PLC {p.plc_code}  results {p.result_part}  {p.name.ja}  ({state})")
        typer.echo(f"       off as in the legacy: {p.legacy.get('bypassed_in_legacy')}")
    models = legacy_models(folder, parts)
    used = {r.alias for p in parts for r in p.models.values()}
    missing = sorted(used - {a for _f, a in models})
    reg = ModelRegistry(paths.models_dir) if apply else None
    if reg is not None:
        name_classes(paths.agc_parts_dir, reg)  # files with class ids: of the models linked until now
    old_app: dict[str, str] = {}  # alias -> the legacy app's own checkpoint
    for f, alias in models:
        if reg is not None:
            e = reg.add(f, source=f"AIKENSA_AGC/{f.relative_to(folder).as_posix()}")
            old_app[alias] = e.sha256
            now = reg.aliases().get(alias)
            if now is None or overwrite:
                reg.set_alias(alias, e.sha256)
            kept = "" if now in (None, e.sha256) or overwrite else f"  (kept: {str(now)[:12]} is linked)"
            typer.echo(f"MODEL  {alias:32s} {e.sha256[:12]}{kept}")
        else:
            typer.echo(f"MODEL  {alias:32s} {f.relative_to(folder).as_posix()}")
    for alias in missing:
        typer.echo(f"MISSING {alias}", err=True)
    for p in parts if reg is not None else []:
        assert reg is not None
        dest = paths.agc_parts_dir / f"{p.id}.yaml"
        if overwrite or not dest.is_file():
            # the legacy checks go by class id: the names in the legacy app's own checkpoints
            save_part(dest, named(p, lambda alias: reg.info(old_app[alias])["names"]))
    if results:
        db = folder / LEGACY_DB
        if not db.is_file():
            typer.echo(f"no legacy results DB at {db}", err=True)
        elif apply:
            store = AgcStore(paths.resolve_data(base_station(paths, s.station).storage.db_file))
            try:
                typer.echo(f"RESULTS {store.import_legacy(db)}")
            finally:
                store.close()
        else:
            typer.echo(f"RESULTS would copy {db}")
    if not apply:
        typer.echo("dry run: nothing written (--apply)")
    raise typer.Exit(1 if missing else 0)


@app.command()
def openapi(
    out: Annotated[Path | None, typer.Option(help="Write to this file instead of stdout")] = None,
) -> None:
    """Export the OpenAPI schema (used to generate the frontend API types)."""
    from aikensa.api.app import create_app
    from aikensa.core.settings import load_settings

    # the development station: the schema is the same on every PC, and this never makes a PC's station file
    schema = create_app(load_settings(station="dev"), start_runtime=False, configure_logging=False).openapi()
    text = json.dumps(schema, ensure_ascii=False, indent=2)
    if out:
        out.write_text(text + "\n", encoding="utf-8")
        typer.echo(f"wrote {out}", err=True)
    else:
        sys.stdout.write(text + "\n")


if __name__ == "__main__":
    app()
