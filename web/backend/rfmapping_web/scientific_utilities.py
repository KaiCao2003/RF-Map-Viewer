"""Web adapters for user-installed scientific utilities and private outputs."""

from __future__ import annotations

import fcntl
import hashlib
import json
import logging
import os
import shutil
import tempfile
import threading
from contextlib import contextmanager
from pathlib import Path
from types import ModuleType
from typing import Literal
from urllib.parse import urlencode
from uuid import UUID, uuid4
from zipfile import ZIP_DEFLATED, ZipFile

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, StrictInt

from .companions import SESSION_RE, companion_for_positions, load_probe_geometry
from .paths import is_within, resolve_under
from .roi_files import load_adn_units, remember_roi, roi_name, save_adn_units


Probe = Literal["ProbeA", "ProbeB"]


class UtilityRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class CCGRequest(UtilityRequest):
    session: str
    probe: Probe
    unitIds: list[StrictInt] = Field(min_length=2, max_length=3)
    binMs: float = Field(default=1, gt=0)
    windowMs: float = Field(default=50, gt=0)


class ROIRequest(UtilityRequest):
    name: str
    unitIds: list[StrictInt]


class GenerateRequest(UtilityRequest):
    source: str
    probe: Probe
    positions: bool = True
    waveforms: bool = True
    goodOnly: bool = True
    singleShank: bool = False
    rawFile: str | None = None
    rawChannels: StrictInt | None = Field(default=None, gt=0)
    sampleRate: float = Field(default=30000, gt=0, le=1000000)
    gain: float | None = Field(default=None, gt=0)


@contextmanager
def input_errors():
    try:
        yield
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Recording input or output not found.") from exc
    except (ValueError, OverflowError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def kernel(package: Path, member: str):
    # require() authenticated this official archive. Only load the tool's named
    # numerical module; its desktop entrypoint imports Tk and creates windows.
    with ZipFile(package) as archive:
        try:
            source = archive.read(member + ".py")
        except KeyError as exc:
            raise HTTPException(409, "This add-on version requires a newer Web viewer.") from exc
    filename = f"{package.name}/{member}.py"
    module = ModuleType(member)
    exec(compile(source, filename, "exec"), module.__dict__)
    return module


def checked_ccg_session(root: Path, session: str, probe: Probe, *, needs_times: bool) -> Path:
    directory = resolve_under(root, session, expect="directory")
    match = SESSION_RE.fullmatch(directory.name)
    if match is None:
        raise ValueError("Choose a recording session folder such as 260922_3.")
    recording = int(match["index"])
    resolve_under(root, str(directory / "kilosort" / probe / f"kilosort_{recording}" / "spike_clusters.npy"), expect="file")
    if needs_times:
        resolve_under(root, str(directory / "data" / ("probe" + probe[-1]) / "adc_spike_time.npy"), expect="file")
    return directory


def checked_generator_inputs(root: Path, body: GenerateRequest) -> tuple[Path, Path | None]:
    source = resolve_under(root, body.source, expect="directory")
    if not (body.positions or body.waveforms):
        raise ValueError("Select probe positions, waveforms or both.")
    names = ["spike_clusters.npy", "channel_map.npy", "channel_positions.npy"]
    if body.positions:
        names.append("spike_positions.npy")
    if body.waveforms:
        names.append("spike_times.npy")
    for name in ("channel_shanks.npy", "cluster_group.tsv", "cluster_KSLabel.tsv"):
        path = source / name
        if path.exists() or path.is_symlink():
            names.append(name)
    for name in names:
        resolve_under(root, str(source / name), expect="file")
    raw = None
    if body.waveforms:
        if not body.rawFile or not body.rawChannels or not body.gain:
            raise ValueError("Waveforms require an AP binary, channel count and gain in µV/count.")
        raw = resolve_under(root, body.rawFile, expect="file")
    return source, raw


def atomic_json(path: Path, value: dict) -> None:
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as temporary:
        try:
            json.dump(value, temporary)
            temporary.close()
            os.replace(temporary.name, path)
        finally:
            Path(temporary.name).unlink(missing_ok=True)


def roi_location(record, profile: Path):
    # Both probes from one recording share its ROI file, as on desktop.
    session = next((parent for parent in record.source.parents
                    if SESSION_RE.fullmatch(parent.name) and is_within(parent, record.scope_root)), None)
    key = hashlib.sha256(os.fsencode(session or record.source)).hexdigest()
    return profile / "roi" / key, session


def geometry_for(record, positions_path: str | None):
    companions = record.companions
    if positions_path is not None:
        position_file = resolve_under(record.scope_root, positions_path, expect="file")
        companions = companion_for_positions(companions, position_file, record.scope_root)
    geometry = load_probe_geometry(companions)
    if geometry is None:
        raise HTTPException(422, "Attach probe positions to annotate ROI units.")
    return geometry


def checked_legacy(root, session, name):
    if session is not None and name.casefold() == "adn":
        for filename in ("adn_unit.npy", "adn_neuron.npy"):
            candidate = session / "data" / filename
            if candidate.exists():
                return resolve_under(root, str(candidate), expect="file")
    return None


def register_science_routes(app, store, settings, get_record):
    router = APIRouter(prefix="/api/utilities")
    generating = threading.BoundedSemaphore(1)

    @router.get("/ccg/units")
    def ccg_units(request: Request, session: str, probe: Probe):
        module = kernel(store.require(request, "ccg"), "analysis")
        with input_errors():
            directory = checked_ccg_session(settings.rf_root, session, probe, needs_times=False)
            return {"unitIds": module.available_unit_ids(directory, probe[-1])}

    @router.post("/ccg/compute")
    def ccg_compute(request: Request, body: CCGRequest):
        module = kernel(store.require(request, "ccg"), "analysis")
        with input_errors():
            if body.windowMs / body.binMs > 5000:
                raise ValueError("Choose a time window and bin width with at most 10,001 lag bins.")
            directory = checked_ccg_session(settings.rf_root, body.session, body.probe, needs_times=True)
            frame = module.compute_crosscorrelograms(directory, body.probe[-1], body.unitIds,
                                                     body.binMs / 1000, body.windowMs / 1000)
            return {"lagsMs": (frame.index.to_numpy() * 1000).tolist(),
                    "pairs": [{"reference": int(first), "target": int(second),
                               "ratesHz": frame[first, second].to_numpy().tolist()}
                              for first, second in frame.columns]}

    def roi_data(request, dataset_id, name, positions_path, unit_ids=None):
        package = store.require(request, "roi")
        record = get_record(dataset_id)
        profile = store.profile(request)
        with input_errors(), ZipFile(package) as archive:
            style = json.loads(archive.read("roi.json"))
            geometry = geometry_for(record, positions_path)
            probe = geometry["probe"]
            directory, session = roi_location(record, profile)
            preference = profile / "roi-name.json"
            if name is None:
                if preference.exists():
                    name = json.loads(preference.read_text())
                else:
                    name = "adn" if checked_legacy(record.scope_root, session, "adn") else "ROI"
            name = roi_name(name)
            filename = name + "_unit.npy"
            directory.mkdir(mode=0o700, parents=True, exist_ok=True)
            location = directory / filename
            with (directory / ".lock").open("a+b") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX if unit_ids is not None else fcntl.LOCK_SH)
                legacy = None if location.exists() else checked_legacy(record.scope_root, session, name)
                if unit_ids is not None:
                    allowed = {u["unitId"] for u in geometry["units"]}
                    if set(unit_ids) - allowed:
                        raise ValueError("Selected units must exist in this probe's geometry.")
                    if legacy:
                        # Preserve both probes and publish only a complete personal copy.
                        with tempfile.TemporaryDirectory(dir=directory) as staging:
                            pending = Path(staging) / filename
                            shutil.copyfile(legacy, pending)
                            save_adn_units(pending, probe, unit_ids)
                            os.replace(pending, location)
                    else:
                        save_adn_units(location, probe, unit_ids)
                    remember_roi(preference, name)
                saved = sorted(load_adn_units(location if location.exists() else (legacy or location), probe))
                url = (f"/api/utilities/roi/{dataset_id}/download?" + urlencode({"name": name})
                       if location.exists() else None)
                return {"name": name, "probe": probe, "unitIds": saved, "filename": filename,
                        "downloadUrl": url, "geometry": geometry, "style": style}

    @router.get("/roi/{dataset_id}")
    def get_roi(request: Request, dataset_id: str, name: str | None = None, positionsPath: str | None = None):
        return roi_data(request, dataset_id, name, positionsPath)

    @router.put("/roi/{dataset_id}")
    def save_roi(request: Request, dataset_id: str, body: ROIRequest, positionsPath: str | None = None):
        return roi_data(request, dataset_id, body.name, positionsPath, body.unitIds)

    @router.get("/roi/{dataset_id}/download")
    def download_roi(request: Request, dataset_id: str, name: str):
        store.require(request, "roi")
        with input_errors():
            folder, _ = roi_location(get_record(dataset_id), store.profile(request))
            path = folder / (roi_name(name) + "_unit.npy")
            if not path.is_file():
                raise FileNotFoundError
            return FileResponse(path, filename=path.name, media_type="application/octet-stream")

    @router.post("/companions/jobs", status_code=202)
    def generate(request: Request, body: GenerateRequest):
        module = kernel(store.require(request, "companions"), "generate")
        with input_errors():
            source, raw = checked_generator_inputs(settings.rf_root, body)
        key = str(uuid4())
        job = store.profile(request) / "companions" / key
        if not generating.acquire(blocking=False):
            raise HTTPException(409, "Another companion generation is running. Try again after it finishes.")
        status = {"id": key, "status": "queued", "message": "Queued", "downloadUrl": None}

        def run(lock):
            def progress(message):
                atomic_json(job / "status.json", status | {"status": "running", "message": message})
            try:
                progress("Generating companions")
                with tempfile.TemporaryDirectory(dir=job) as temporary:
                    destination = Path(temporary)
                    module.generate(source, destination, body.probe, positions=body.positions, waveforms=body.waveforms,
                                    good_only=body.goodOnly, single_shank=body.singleShank, raw_file=raw,
                                    raw_channels=body.rawChannels, sample_rate=body.sampleRate, gain=body.gain,
                                    progress=progress)
                    with ZipFile(job / "companions.zip", "w", ZIP_DEFLATED, compresslevel=1) as archive:
                        for file in sorted(destination.rglob("*")):
                            if file.is_file():
                                archive.write(file, file.relative_to(destination))
                atomic_json(job / "status.json", status | {"status": "complete", "message": "Companions ready.",
                           "downloadUrl": f"/api/utilities/companions/jobs/{key}/download"})
            except Exception as error:
                logging.getLogger(__name__).exception("Companion job %s failed", key)
                (job / "companions.zip").unlink(missing_ok=True)
                atomic_json(job / "status.json", status | {"status": "failed", "message": str(error)})
            finally:
                lock.close()
                generating.release()

        lock = None
        try:
            job.mkdir(mode=0o700, parents=True)
            lock = (job / "lock").open("a+b")
            fcntl.flock(lock, fcntl.LOCK_EX)
            atomic_json(job / "status.json", status)
            threading.Thread(target=run, args=(lock,), daemon=True).start()
        except BaseException:
            if lock is not None:
                lock.close()
            generating.release()
            raise
        return status

    def job_state(request, job_id):
        store.require(request, "companions")
        job = store.profile(request) / "companions" / str(job_id)
        with input_errors(), (job / "lock").open("rb") as lock:
            status = json.loads((job / "status.json").read_text())
            if status["status"] in {"queued", "running"}:
                try:
                    fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
                except BlockingIOError:
                    pass
                else:
                    status = json.loads((job / "status.json").read_text())
                    if status["status"] in {"queued", "running"}:
                        status.update(status="failed", message="Generation was interrupted. Start a new job.")
            return job, status

    @router.get("/companions/jobs/{job_id}")
    def get_job(request: Request, job_id: UUID):
        return job_state(request, job_id)[1]

    @router.get("/companions/jobs/{job_id}/download")
    def download_job(request: Request, job_id: UUID):
        job, status = job_state(request, job_id)
        if status["status"] != "complete":
            raise HTTPException(409, "Companions are not ready.")
        return FileResponse(job / "companions.zip", filename="companions.zip", media_type="application/zip")

    app.include_router(router)
