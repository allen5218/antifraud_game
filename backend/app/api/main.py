from fastapi import APIRouter

from app.api.routes import (
    admin_cohorts,
    admin_teachers,
    cards,
    classes,
    daily,
    economy,
    equipment,
    exam,
    home,
    inbox,
    invite,
    items,
    leaderboard,
    login,
    mascot,
    oauth,
    onboarding,
    players,
    practice,
    pretest,
    private,
    progression,
    quick,
    scenario,
    score,
    seasons,
    team,
    trial,
    users,
    utils,
)
from app.core.config import settings
from app.progression import collections

api_router = APIRouter()
api_router.include_router(collections.router)
api_router.include_router(login.router)
api_router.include_router(oauth.router)
api_router.include_router(users.router)
api_router.include_router(utils.router)
api_router.include_router(items.router)
api_router.include_router(pretest.router)
api_router.include_router(practice.router)
api_router.include_router(score.router)
api_router.include_router(mascot.router)
api_router.include_router(home.router)
api_router.include_router(inbox.router)
api_router.include_router(onboarding.router)
api_router.include_router(economy.router)
api_router.include_router(quick.router)
api_router.include_router(cards.router)
api_router.include_router(scenario.router)
api_router.include_router(daily.router)
api_router.include_router(exam.router)
api_router.include_router(exam.badge_router)
api_router.include_router(team.router)
api_router.include_router(trial.router)
api_router.include_router(leaderboard.router)
api_router.include_router(invite.router)
api_router.include_router(admin_cohorts.router)
api_router.include_router(admin_teachers.router)
api_router.include_router(classes.router)
api_router.include_router(progression.router)
api_router.include_router(equipment.router)
api_router.include_router(seasons.router)
api_router.include_router(players.router)


if settings.ENVIRONMENT == "local":
    api_router.include_router(private.router)
