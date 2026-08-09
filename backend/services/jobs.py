"""Job placement engine (spec §18/§62): discover and categorize vacancies."""
from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from urllib.parse import urlparse

from sqlalchemy import select

from config import settings
from database import get_session
from models import JobOpportunity
from services.research import OpportunityDiscoveryAgent, _extract_country

logger = logging.getLogger("agent.jobs")


def _org_name_from_result(result) -> str:
    """Best-effort employer name from a structured job result."""
    host = urlparse(result.url).netloc.replace("www.", "") if result.url else ""
    if host:
        return host.split(".")[0].replace("-", " ").replace("_", " ").title()
    return re.split(r"[-—|:]", result.title)[0].strip()[:120] or "Unknown Employer"


def _parse_posted(value) -> datetime | None:
    """Parse a job posted/deadline date defensively."""
    if not value:
        return None
    try:
        from services.search import parse_published_at
        return parse_published_at(value)
    except Exception:  # noqa: BLE001
        return None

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
        """Discover vacancies. Uses AgentSearch's dedicated /search/jobs when the
        active provider supports it (spec §62), else the generic discovery flow.
        Extracts employer, title, location, posted date, skills, employment
        type where the payload provides them."""
        from services.search import ResearchSearchService

        stats = {"found": 0, "duplicates_skipped": 0, "structured": 0}
        session = get_session()
        try:
            # 1. Structured job search via AgentSearch (spec §62)
            service = ResearchSearchService()
            geo_terms = settings.tier1_list + settings.tier2_list
            job_hits = []
            for g in geo_terms[:2]:
                try:
                    job_hits.extend(service.search_jobs(f"{g} technology jobs", count=6))
                except Exception:  # noqa: BLE001
                    continue
            for r in job_hits:
                extra = r.extra or {}
                title = r.title[:350]
                low = f"{r.title} {r.snippet}".lower()
                company = (extra.get("company") or extra.get("employer") or "") or _org_name_from_result(r)
                if not any(k in low for k in ["hiring", "vacanc", "internship", "recruit",
                                              "job", "career", "graduate", "trainee", "position"]):
                    continue
                if session.execute(select(JobOpportunity).where(
                        JobOpportunity.title == title,
                        JobOpportunity.company == company)).scalars().first():
                    stats["duplicates_skipped"] += 1
                    continue
                job = JobOpportunity(
                    title=title, company=company, country=extra.get("location") or _extract_country(low),
                    category=self._category(low), employment_type=self._employment_type(low),
                    url=r.url if r.url and r.url != "example.com" else None,
                    posted_at=_parse_posted(extra.get("posted") or extra.get("posted_date") or r.published),
                    deadline=_parse_posted(extra.get("deadline")),
                    source="agent-search/jobs",
                    status="OPEN", discovered_at=datetime.now(timezone.utc),
                )
                session.add(job)
                stats["found"] += 1
                stats["structured"] += 1
                if stats["found"] >= max_items:
                    break

            # 2. Generic discovery fallback (structured search may return nothing
            #    when the instance is down or has no job engines configured)
            if stats["found"] == 0:
                agent = OpportunityDiscoveryAgent()
                hits = agent.run(areas=["job_placement"], max_per_query=4)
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
