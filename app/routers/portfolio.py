from fastapi import APIRouter

from app.deps import AnyUser, PriceServiceDep, SessionDep, SettingsDep
from app.schemas import PortfolioOut, RiskOut
from app.services.portfolio import build_portfolio, build_risk

router = APIRouter(prefix="/portfolio", tags=["portfolio"])


@router.get("", response_model=PortfolioOut)
async def get_portfolio(
    session: SessionDep, prices: PriceServiceDep, _user: AnyUser
) -> PortfolioOut:
    return await build_portfolio(session, prices)


@router.get("/risk", response_model=RiskOut)
async def get_risk(
    session: SessionDep, prices: PriceServiceDep, settings: SettingsDep, _user: AnyUser
) -> RiskOut:
    return await build_risk(
        session,
        prices,
        lookback_days=settings.var_lookback_days,
        confidence=settings.var_confidence,
    )
