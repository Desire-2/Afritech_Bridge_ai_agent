"""Job placement engine (spec §18): discover and categorize vacancies."""
from __future__ import annotations

import logging
import re
from datetime import datetime, timezone

from sqlalchemy import select

from database import get_session
from models import JobOpportunity
from services.research import OpportunityDiscoveryAgent, _extract_country

logger = logging.getLogger("agent.jobs")

JOB_CATEGORIES = {
    "Frontend": ["frontend", "react", "vue", "angular", "html", "css", "ui developer"],
    "Backend": ["backend", "django", "flask", "node", "express", "spring", "laravel", "php"],
    "Full Stack": ["full stack", "fullstack", "full-stack"],
    "Python": ["python"],
    "JavaScript": ["javascript", "typescript", "node.js", "js"],
    "React": ["react"],
    "Next.js": ["next.js", "nextjs", "next js"],
    "Node.js": ["node.js", "nodejs", "node js"],
    "Data Analysis": ["data analysis", "data analyst", "power bi", "tableau", "excel"],
    "AI": ["machine learning", "artificial intelligence", "ai engineer", "llm"],
    "Software Engineering": ["software engineer", "software developer", "developer"],
    "UI/UX": ["ui/ux", "ux designer", "ui designer", "product design"],
    "Cybersecurity": ["cybersecurity", "security analyst", "security engineer"],
    "IT Support": ["it support", "helpdesk", "help desk", "system administrator"],
    "Digital Marketing": ["digital marketing", "social media", "seo", "content marketing"],
    "Other": [],
}

EMPLOYMENT_TYPES = {
    "internship": ["intern", "internship", "trainee"],
    "remote": ["remote"],
    "part-time": ["part-time", "part time", "freelance"],
    "graduate": ["graduate", "entry level", "junior"],
}


class JobPlacementAgent:
    def discover(self, max_items: int = 30) -> dict:
        agent = OpportunityDiscoveryAgent()
        hits = agent.run(areas=["job_placement"], max_per_query=4)
        stats = {"found": 0, "duplicates_skipped": 0}
        session = get_session()
        try:
            for hit in hits:
                r = hit["result"]
                title = r["title"][:350]
                low = f"{title} {r['snippet']}".lower()
                if not any(k in low for k in ["hiring", "vacanc", "internship", "recruit",
                                              "job", "career", "graduate", "trainee", "position"]):
                    continue
                if session.execute(select(JobOpportunity).where(
                        JobOpportunity.title == title,
                        JobOpportunity.company == hit.get("org_name"))).scalars().first():
                    stats["duplicates_skipped"] += 1
                    continue
                job = JobOpportunity(
                    title=title, company=hit.get("org_name"), country=hit.get("country"),
                    category=self._category(low), employment_type=self._employment_type(low),
                    url=r["url"] if r["url"] != "example.com" else None,
                    posted_at=datetime.now(timezone.utc), source=hit.get("query"),
                    status="OPEN", discovered_at=datetime.now(timezone.utc),
                )
                session.add(job)
                stats["found"] += 1
            session.commit()
        except Exception:  # noqa: BLE001
            session.rollback()
            logger.exception("Job discovery failed")
        finally:
            session.close()
        return stats

    @staticmethod
    def _category(text: str) -> str:
        for cat, words in JOB_CATEGORIES.items():
            if any(w in text for w in words):
                return cat
        return "Other"

    @staticmethod
    def _employment_type(text: str) -> str:
        for typ, words in EMPLOYMENT_TYPES.items():
            if any(w in text for w in words):
                return typ
        return "full-time"
