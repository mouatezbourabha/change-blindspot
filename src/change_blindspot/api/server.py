"""A server for one person on one machine.

It listens on the loopback interface only. A web page open in the same browser could still try to
reach it, so requests must name this server as their host, which defeats DNS rebinding, and those
that act must carry a header that another site cannot send without permission.
"""

from __future__ import annotations

import json
import os
import re
import threading
import webbrowser
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path
from typing import Annotated, Protocol, runtime_checkable

import uvicorn
from fastapi import Depends, FastAPI, Query, Request, Response
from fastapi import Path as InPath
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.types import Scope

from .. import __version__
from ..ai import build_context, explain
from ..ai.explain import CLIENT_DIR
from ..cache import cache
from ..engine import analyze_changes, analyze_symbols, open_graph, simulate_change
from ..errors import AnalysisNotFoundError, BlindspotError, SymbolNotFoundError
from ..graph import DependencyGraph
from ..i18n import current, localize, set_language, translate, translate_lines
from ..models import (
    AnalysisSummary,
    ExplanationContext,
    ExplanationResult,
    ImpactReport,
    ScanResult,
    Scenario,
    SimulationReport,
)
from ..parser import check_extractor
from ..scanner import resolve_repository
from ..storage import Store, crash_file, data_directory
from . import views
from .contracts import (
    AnalysisResponse,
    Explorer,
    Health,
    ImpactRequest,
    NodeDetails,
    OpenRepository,
    Overview,
    Problem,
    SymbolMatch,
)
from .settings import Settings, SettingsFile

HEADER = "x-blindspot"
EXAMPLE = Path(__file__).parents[1] / "example"  # The project of the guide.
LANGUAGE_HEADER = "x-blindspot-language"
PAGE_DATA = re.compile(r"(__next\.[^/]+)\.__PAGE__")
MAX_RECENT = 8
DASHBOARD = Path(__file__).resolve().parents[3] / "dashboard" / "out"
POLICY = (
    "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; font-src 'self'; connect-src 'self'; frame-ancestors 'none'; "
    "base-uri 'none'; form-action 'none'"
)
AnalysisId = Annotated[str, InPath(pattern=r"^[0-9a-f]{12}$")]


@runtime_checkable
class _Streamed(Protocol):
    """What ``call_next`` returns."""

    @property
    def body_iterator(self) -> AsyncIterator[str | bytes | memoryview]: ...


def _bytes(chunk: str | bytes | memoryview) -> bytes:
    return chunk.encode() if isinstance(chunk, str) else bytes(chunk)


class Dashboard(StaticFiles):
    """Next.js asks for ``__next.page.__PAGE__.txt``, and writes ``__next.page/__PAGE__.txt``."""

    async def get_response(self, path: str, scope: Scope) -> Response:
        return await super().get_response(PAGE_DATA.sub(r"\1/__PAGE__", path), scope)


class NoRepositoryError(BlindspotError):
    """The user has not chosen a repository yet."""


def _speak(request: Request) -> None:
    set_language("fr" if request.headers.get(LANGUAGE_HEADER) == "fr" else "en")


def _current(request: Request) -> Settings:
    files: SettingsFile = request.app.state.settings
    settings = files.load()
    if not settings.repository:
        raise NoRepositoryError("Choose a repository first.")
    return settings


Current = Annotated[Settings, Depends(_current)]


def _graph(settings: Settings) -> tuple[ScanResult, DependencyGraph]:
    return open_graph(settings.repository or "", settings.scan)


def create_app(
    directory: Path | None = None, port: int | None = None, dashboard: Path | None = DASHBOARD
) -> FastAPI:
    directory = directory or data_directory()
    files = SettingsFile(directory)
    store = cache.store = Store(directory)
    lock = threading.Lock()
    names = ("127.0.0.1", "localhost")
    hosts = {f"{n}:{port}" for n in names} if port else {"testserver"}

    app = FastAPI(
        title="Change Blindspot",
        version=__version__,
        docs_url=None,
        redoc_url=None,
        responses={400: {"model": Problem}},
        separate_input_output_schemas=False,
    )

    app.state.settings = files

    @app.middleware("http")
    async def localized(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        """Translate the sentences of an answer when the page asks for French."""
        _speak(request)
        response = await call_next(request)
        is_json = response.headers.get("content-type", "").startswith("application/json")
        if current() == "en" or not is_json or not isinstance(response, _Streamed):
            return response
        body = b"".join([_bytes(chunk) async for chunk in response.body_iterator])
        content = json.dumps(localize(json.loads(body)), ensure_ascii=False).encode()
        headers = {k: v for k, v in response.headers.items() if k.lower() != "content-length"}
        return Response(content, response.status_code, headers)

    @app.middleware("http")
    async def guard(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        if request.headers.get("host", "").lower() not in hosts:
            return JSONResponse({"detail": "Unknown host."}, status_code=403)
        if request.method not in ("GET", "HEAD") and request.headers.get(HEADER) != "1":
            return JSONResponse({"detail": "This request must come from the dashboard."}, 403)
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = POLICY
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(Exception)
    async def report_crash(request: Request, error: Exception) -> JSONResponse:
        _speak(request)  # This runs outside the middleware above.
        path = crash_file(error)
        detail = f"Something went wrong in the local server. The details are in {path}"
        return JSONResponse({"detail": translate(detail)}, status_code=500)

    @app.exception_handler(BlindspotError)
    async def explain_failure(_: Request, error: Exception) -> JSONResponse:
        status = 400
        if isinstance(error, (AnalysisNotFoundError, SymbolNotFoundError)):
            status = 404
        if isinstance(error, NoRepositoryError):
            status = 409
        return JSONResponse({"detail": str(error)}, status_code=status)

    @app.get("/api/health")
    def health() -> Health:
        problem = node = typescript = None
        try:
            info = check_extractor()
            node, typescript = info.node_version, info.typescript_version
        except BlindspotError as error:
            problem = str(error)
        return Health(
            version=__version__,
            node=node,
            typescript=typescript,
            problem=problem,
            ai_client_installed=(CLIENT_DIR / "node_modules" / "@anthropic-ai" / "sdk").is_dir(),
            ai_key_present=any(
                os.environ.get(v) for v in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")
            ),
        )

    @app.get("/api/settings")
    def get_settings() -> Settings:
        return files.load()

    @app.put("/api/settings")
    def put_settings(settings: Settings) -> Settings:
        """Everything but the repository, which has its own request."""
        with lock:
            before = files.load()
            kept = {"repository": before.repository, "recent": before.recent}
            files.save(settings.model_copy(update=kept))
            return files.load()

    @app.post("/api/repository")
    def open_repository(request: OpenRepository) -> Settings:
        return choose(request.path)

    @app.post("/api/example")
    def open_example() -> Settings:
        return choose(str(EXAMPLE))

    def choose(path: str) -> Settings:
        root = str(resolve_repository(path))
        with lock:
            settings = files.load()
            recent = tuple(dict.fromkeys([root, *settings.recent]))[:MAX_RECENT]
            files.save(settings.model_copy(update={"repository": root, "recent": recent}))
            return files.load()

    @app.get("/api/overview")
    def get_overview(settings: Current) -> Overview:
        return views.overview(*_graph(settings), store)

    @app.get("/api/explorer")
    def get_explorer(settings: Current) -> Explorer:
        return views.explorer(*_graph(settings))

    @app.get("/api/node")
    def get_node(
        settings: Current, id: Annotated[str, Query(min_length=1, max_length=2000)]
    ) -> NodeDetails:
        return views.details(_graph(settings)[1], id)

    @app.get("/api/search")
    def get_search(
        settings: Current,
        q: Annotated[str, Query(max_length=200)],
        limit: Annotated[int, Query(ge=1, le=50)] = 12,
    ) -> list[SymbolMatch]:
        return views.search(_graph(settings)[1], q, limit)

    @app.post("/api/impact")
    def post_impact(settings: Current, request: ImpactRequest) -> ImpactReport:
        root = settings.repository or ""
        if request.symbols:
            if request.base or request.head or request.from_merge_base:
                raise BlindspotError("Give either symbols or versions, not both.")
            report = analyze_symbols(
                root,
                request.symbols,
                config=settings.scan,
                limits=settings.limits,
                risk=settings.risk,
            )
        else:
            report = analyze_changes(
                root,
                request.base or "HEAD",
                request.head,
                from_merge_base=request.from_merge_base,
                config=settings.scan,
                limits=settings.limits,
                risk=settings.risk,
            )
        store.save(report)
        return report

    @app.post("/api/simulate")
    def post_simulate(settings: Current, scenario: Scenario) -> SimulationReport:
        report = simulate_change(
            settings.repository or "",
            scenario,
            config=settings.scan,
            limits=settings.limits,
            risk=settings.risk,
        )
        store.save(report)
        return report

    @app.get("/api/analyses")
    def get_analyses(settings: Current) -> list[AnalysisSummary]:
        return store.recent(settings.repository or "")

    @app.get("/api/analyses/{id}")
    def get_analysis(settings: Current, id: AnalysisId) -> AnalysisResponse:
        stored = store.load(id, settings.repository or "")
        report = stored.report
        if isinstance(report, SimulationReport):
            return AnalysisResponse(created_at=stored.created_at, impact=None, simulation=report)
        return AnalysisResponse(created_at=stored.created_at, impact=report, simulation=None)

    @app.delete("/api/analyses/{id}", status_code=204)
    def delete_analysis(settings: Current, id: AnalysisId) -> None:
        store.delete(id, settings.repository or "")

    @app.get("/api/analyses/{id}/context")
    def get_context(settings: Current, id: AnalysisId) -> ExplanationContext:
        """What an explanation would send. Sends nothing."""
        return build_context(store.load(id, settings.repository or "").report, settings.ai)[0]

    @app.post("/api/analyses/{id}/explanation")
    def post_explanation(settings: Current, id: AnalysisId) -> ExplanationResult:
        if not settings.ai_enabled:
            raise BlindspotError("Explanations are turned off in the settings.")
        return explain(store.load(id, settings.repository or "").report, settings.ai)

    @app.get("/api/{path:path}", include_in_schema=False)
    def unknown(path: str) -> JSONResponse:
        return JSONResponse({"detail": f"Unknown address: /api/{path}"}, status_code=404)

    if dashboard and dashboard.is_dir():
        app.mount("/", Dashboard(directory=dashboard, html=True))
    return app


def run(path: str | None, port: int, *, open_browser: bool) -> None:
    if not (DASHBOARD / "index.html").is_file():
        raise BlindspotError(
            "The dashboard is not built. Run: npm ci --prefix dashboard, "
            "then: npm run build --prefix dashboard"
        )
    app = create_app(port=port)
    if path:
        root = str(resolve_repository(path))
        files = SettingsFile(data_directory())
        settings = files.load()
        recent = tuple(dict.fromkeys([root, *settings.recent]))[:MAX_RECENT]
        files.save(settings.model_copy(update={"repository": root, "recent": recent}))
    address = f"http://127.0.0.1:{port}/"
    print(translate_lines(f"Dashboard: {address}  (Ctrl+C to stop)"))
    if open_browser:
        threading.Timer(1, webbrowser.open, [address]).start()
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
