"""Analytics & learning (spec §30/§39/§44): measure outcomes and produce
strategy adjustments that feed back into future research and outreach."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select

from database import get_session
from models import (  # noqa: F401
    Lead, Message, Organization, Response, StrategySignal,
)

logger = logging.getLogger("agent.analytics")

POSITIVE = {"POSITIVE", "INTERESTED", "REQUEST_FOR_INFORMATION", "REQUEST_FOR_PROPOSAL",
            "MEETING_REQUEST", "PRICE_REQUEST", "NEGOTIATION", "REFERRAL"}


class AnalyticsAgent:
    def overview(self) -> dict:
        session = get_session()
        try:
            today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
            total_leads = session.execute(select(func.count(Lead.id))).scalar() or 0
            new_today = session.execute(
                select(func.count(Lead.id)).where(Lead.created_at >= today)).scalar() or 0
            qualified = session.execute(
                select(func.count(Lead.id)).where(Lead.lead_score >= 60)).scalar() or 0
            sent = session.execute(
                select(func.count(Message.id)).where(Message.direction == "outbound",
                                                     Message.status.in_(["SENT", "DELIVERED", "OPENED", "CLICKED", "REPLIED"]))).scalar() or 0
            replies = session.execute(
                select(func.count(Message.id)).where(Message.status == "REPLIED")).scalar() or 0
            positive = session.execute(
                select(func.count(Response.id)).where(Response.classification.in_(POSITIVE))).scalar() or 0
            engaged = session.execute(select(func.count(Lead.id)).where(Lead.stage == "ENGAGED")).scalar() or 0
            meetings = session.execute(
                select(func.count(Lead.id)).where(Lead.stage.in_(["MEETING", "PROPOSAL", "WON"]))).scalar() or 0
            won = session.execute(select(func.count(Lead.id)).where(Lead.stage == "WON")).scalar() or 0

            # estimated pipeline value (labelled as estimate)
            pipeline_value = session.execute(
                select(func.coalesce(func.sum(Lead.estimated_value), 0)).where(
                    Lead.stage.in_(["QUALIFIED", "CONTACTED", "ENGAGED", "MEETING", "PROPOSAL"])
                )).scalar() or 0

            # stage distribution
            stages = dict(session.execute(
                select(Lead.stage, func.count(Lead.id)).group_by(Lead.stage)).all())

            # by business area (via service_offer)
            areas = dict(session.execute(
                select(Lead.service_offer, func.count(Lead.id)).group_by(Lead.service_offer)).all())

            # replies over the last 14 days (for the dashboard replies-over-time chart)
            replies_by_day = self._replies_by_day(session, days=14)
            return {
                "totals": {
                    "total_leads": total_leads, "new_today": new_today, "qualified": qualified,
                    "outreach_sent": sent, "replies": replies, "positive_replies": positive,
                    "engaged": engaged, "meetings": meetings, "won": won,
                    "pipeline_estimated_value": float(pipeline_value or 0),
                    "pipeline_currency": "RWF",
                },
                "pipeline": stages,
                "by_area": areas,
                "replies_by_day": replies_by_day,
            }
        finally:
            session.close()

    def opportunity_dashboard(self) -> dict:
        session = get_session()
        try:
            from models import JobOpportunity, Opportunity
            opps = session.execute(
                select(Opportunity.type, func.count(Opportunity.id)).where(
                    Opportunity.status == "OPEN").group_by(Opportunity.type)).all()
            jobs = session.execute(
                select(JobOpportunity.category, func.count(JobOpportunity.id)).where(
                    JobOpportunity.status == "OPEN").group_by(JobOpportunity.category)).all()
            return {"opportunities": dict(opps), "jobs_by_category": dict(jobs)}
        finally:
            session.close()

    def weekly_review(self) -> list[dict]:
        """Analyze performance and emit strategy signals (spec §30/§44)."""
        session = get_session()
        signals: list[dict] = []
        try:
            week_ago = datetime.now(timezone.utc) - timedelta(days=7)
            # Response rates by service offer
            rows = session.execute(
                select(Lead.service_offer, func.count(Response.id))
                .join(Response, Response.lead_id == Lead.id)
                .where(Response.created_at >= week_ago)
                .group_by(Lead.service_offer)
            ).all()
            total_responses = sum(n for _, n in rows) or 1
            for offer, count in rows:
                if count / total_responses >= 0.15:
                    signals.append(self._signal(
                        "response_rate_by_offer",
                        f"{offer} generated {count} responses this week ({count/total_responses:.0%} of all)",
                        {"offer": offer, "responses": count}, 0.6))

            # Positive rate by geography
            geo_rows = session.execute(
                select(Organization.country, func.count(Response.id))
                .join(Lead, Lead.organization_id == Organization.id)
                .join(Response, Response.lead_id == Lead.id)
                .where(Response.created_at >= week_ago, Response.classification.in_(POSITIVE))
                .group_by(Organization.country)
            ).all()
            for country, count in geo_rows:
                if count >= 2:
                    signals.append(self._signal(
                        "positive_geography",
                        f"Positive replies from {country} ({count} this week) — increase research there",
                        {"country": country, "count": count}, 0.5))

            # Subject/style effect on reply rate — via messages per campaign
            campaigns = session.execute(
                select(Message.campaign_id, func.count(Message.id), func.sum(replied_case()))
                .where(Message.direction == "outbound", Message.created_at >= week_ago)
                .group_by(Message.campaign_id)
            ).all()
            for cid, total, replied in campaigns:
                if total and replied and replied / total >= 0.4:
                    signals.append(self._signal(
                        "winning_campaign",
                        f"Campaign {cid} has reply rate {replied/total:.0%} — replicate its message style",
                        {"campaign_id": cid, "reply_rate": round(replied / total, 2)}, 0.7))

            for s in signals:
                session.add(StrategySignal(signal_type=s["signal_type"], observation=s["observation"],
                                           detail=s.get("detail"), confidence=s.get("confidence", 0.5),
                                           applied=False))
            session.commit()
        except Exception:  # noqa: BLE001
            session.rollback()
            logger.exception("Weekly analytics review failed")
        finally:
            session.close()
        return signals

    @staticmethod
    def _replies_by_day(session, days: int = 14) -> list[dict]:
        """Replies grouped per UTC day, oldest-first, with zero-filled gaps.

        Every inbound reply is recorded as a Response row (spec §15); the
        Message table only tracks outbound emails. Returns
        [{"date": "YYYY-MM-DD", "replies": n}].
        """
        start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0) \
            - timedelta(days=days - 1)

        # func.date() is portable across SQLite and PostgreSQL.
        day_expr = func.date(Response.created_at)
        rows = dict(session.execute(
            select(day_expr, func.count(Response.id))
            .where(Response.created_at >= start)
            .group_by(day_expr)
        ).all())

        out: list[dict] = []
        for i in range(days):
            d = (start + timedelta(days=i)).date()
            out.append({"date": d.isoformat(), "replies": int(rows.get(str(d), 0))})
        return out

    @staticmethod
    def _signal(signal_type: str, observation: str, detail: dict | None, confidence: float) -> dict:
        return {"signal_type": signal_type, "observation": observation,
                "detail": detail, "confidence": confidence}


def replied_case():
    """SQLAlchemy CASE expression for messages replied (wrapped in SUM by caller)."""
    from sqlalchemy import case
    return case((Message.status == "REPLIED", 1), else_=0)
