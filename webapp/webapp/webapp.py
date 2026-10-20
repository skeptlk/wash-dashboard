"""ECM web app entry point — registers pages and creates the rx.App instance."""

from __future__ import annotations

import reflex as rx

from .auth_middleware import AuthMiddleware
from .components.system_theme import SystemTheme
from .pages.analysis import analysis_page
from .pages.degradation import degradation_page
from .pages.login import login_page
from .pages.schedule import schedule_page
from .pages.egt import egt_page
from .pages.constructor import constructor_page
from .state.analysis import AnalysisState
from .state.auth import AuthState
from .state.base import GlobalState
from .state.degradation import DegradationState
from .state.egt import EgtState
from .state.schedule import ScheduleState
from .state.constructor import ConstructorState

app = rx.App(
    stylesheets=["/controls.css"],
    extra_app_wraps={(19, "SystemTheme"): lambda _: SystemTheme.create()},
    head_components=[
        rx.el.link(rel="icon", href="/plane.svg", type="image/svg+xml"),
    ],
)
app.add_middleware(AuthMiddleware(), index=0)
for route in ("/", "/constructor"):
    app.add_page(
        constructor_page,
        route=route,
        title="ECM — Constructor",
        on_load=[AuthState.require_auth, ConstructorState.on_load],
    )
app.add_page(
    login_page,
    route="/login",
    title="ECM — Sign In",
    on_load=AuthState.redirect_if_authenticated,
)
app.add_page(
    degradation_page,
    route="/degradation",
    title="ECM — Degradation",
    on_load=[AuthState.require_auth, GlobalState.hydrate_prefs, DegradationState.hydrate_prefs],
)
app.add_page(
    analysis_page,
    route="/analysis",
    title="ECM — Wash Analysis",
    on_load=[AuthState.require_auth, GlobalState.hydrate_prefs, AnalysisState.on_load],
)
app.add_page(
    schedule_page,
    route="/schedule",
    title="ECM — Wash Schedule",
    on_load=[AuthState.require_auth, GlobalState.hydrate_prefs, ScheduleState.on_load],
)
app.add_page(
    egt_page,
    route="/egt",
    title="ECM — EGT Indication",
    on_load=[AuthState.require_auth, GlobalState.hydrate_prefs, EgtState.on_load],
)
