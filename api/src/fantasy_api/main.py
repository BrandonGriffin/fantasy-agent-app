from fastapi import FastAPI
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.staticfiles import StaticFiles

from fantasy_api.best_ball.draft_store import draft_store
from fantasy_api.best_ball.leaderboard_routes import DashboardCache
from fantasy_api.best_ball.leaderboard_routes import router as leaderboard_router
from fantasy_api.best_ball.lineup_sim import PlayoffSamplesCache
from fantasy_api.best_ball.odds import AdjustedForecasts, playoff_odds_cache
from fantasy_api.best_ball.player_stats import season_stats_cache
from fantasy_api.best_ball.playoff import playoff_sheet_cache
from fantasy_api.best_ball.playoff_scores import playoff_rounds_cache
from fantasy_api.best_ball.roster_fill import roster_filler
from fantasy_api.best_ball.routes import router as best_ball_router
from fantasy_api.config import Settings


def create_app(settings: Settings | None = None) -> FastAPI:
    if settings is None:
        settings = Settings()
    app = FastAPI(title="Fantasy Agent API")
    app.add_middleware(GZipMiddleware, minimum_size=1000)
    app.state.settings = settings
    app.state.playoff_sheet = playoff_sheet_cache(settings)
    app.state.draft_store = draft_store(settings)
    app.state.roster_filler = roster_filler(settings)
    app.state.playoff_odds = playoff_odds_cache()
    app.state.adjusted_odds = AdjustedForecasts()
    app.state.playoff_samples = PlayoffSamplesCache()
    app.state.season_stats = season_stats_cache()
    app.state.playoff_rounds = playoff_rounds_cache()
    app.state.leaderboard_dashboard = DashboardCache()

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(best_ball_router)
    app.include_router(leaderboard_router)

    if settings.web_dist is not None and (settings.web_dist / "index.html").is_file():
        app.mount("/", StaticFiles(directory=settings.web_dist, html=True), name="web")

    return app
