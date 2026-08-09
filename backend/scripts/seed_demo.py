"""Seed a realistic demo dataset (offline mode) and run the full workflow once.

Usage:
    python scripts/seed_demo.py          # seed + run daily cycle
    python scripts/seed_demo.py --seed-only
This demonstrates the complete §48 acceptance workflow end-to-end without any
external API keys: discovery -> research -> qualify -> outreach (logged) ->
conversation -> follow-up scheduling.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

os.environ.setdefault("AGENT_SCHEDULER", "0")


def main(seed_only: bool = False) -> None:
    from database import init_db, get_session
    from knowledge_base import sync_knowledge_to_db
    from models import Lead, Organization

    init_db()
    sync_knowledge_to_db()

    # --- Seed demo organizations if none exist -------------------------
    session = get_session()
    demo_orgs = [
        {"name": "Kigali Innovation Hub", "website": "https://kigaliinnovationhub.rw",
         "domain": "kigaliinnovationhub.rw", "country": "Rwanda", "industry": "Innovation & startups",
         "org_type": "Innovation hub", "is_demo": True,
         "evidence": [{"claim": "Runs youth digital skills and incubation programs, seeks training partners.",
                       "url": "https://kigaliinnovationhub.rw", "fetched_at": "2026-08-08T00:00:00Z"}]},
        {"name": "Rwanda Women Network", "website": "https://rwandawomennetwork.rw",
         "domain": "rwandawomennetwork.rw", "country": "Rwanda", "industry": "NGO",
         "org_type": "NGO", "is_demo": True,
         "evidence": [{"claim": "Digital literacy project for women cooperatives in rural districts; needs ICT training delivery partner.",
                       "url": "https://rwandawomennetwork.rw", "fetched_at": "2026-08-08T00:00:00Z"}]},
        {"name": "Nairobi Foundry", "website": "https://nairobigrowth.example",
         "domain": "nairobigrowth.example", "country": "Kenya", "industry": "SaaS",
         "org_type": "Startup", "is_demo": True,
         "evidence": [{"claim": "Series A startup needs a web app with booking + mobile money payments and dashboard; accepting agency proposals.",
                       "url": "https://nairobigrowth.example", "fetched_at": "2026-08-08T00:00:00Z"}]},
        {"name": "Rwanda TVET Board", "website": "https://tvetboard.rw",
         "domain": "tvetboard.rw", "country": "Rwanda", "industry": "Public education",
         "org_type": "Government", "is_demo": True,
         "evidence": [{"claim": "Public tender: integrated LMS platform for 20 vocational training centers, deadline August 2026.",
                       "url": "https://tvetboard.rw", "fetched_at": "2026-08-08T00:00:00Z"}]},
        {"name": "Kampala Fintech", "website": "https://kampalafintech.example",
         "domain": "kampalafintech.example", "country": "Uganda", "industry": "Fintech",
         "org_type": "Startup", "is_demo": True,
         "evidence": [{"claim": "Hiring 6 software engineers; open to graduate talent pipelines and recruitment partners in East Africa.",
                       "url": "https://kampalafintech.example", "fetched_at": "2026-08-08T00:00:00Z"}]},
    ]
    existing = session.query(Organization).count()
    if existing == 0:
        for o in demo_orgs:
            session.add(Organization(**o))
        session.commit()
        print("Seeded %d demo organizations" % len(demo_orgs))
    else:
        print("Organizations already present (%d) — skipping seed" % existing)

    # Seed a decision-maker + demo reply conversation for lead #1 if present
    lead = session.query(Lead).order_by(Lead.id).first()
    session.close()

    if seed_only:
        return

    # --- Run the full autonomous workflow once -------------------------
    print("\n=== Running full autonomous daily cycle (offline mode) ===")
    from orchestrator import orchestrator
    result = orchestrator.run_daily_cycle(trigger="demo")
    for step, detail in result.items():
        print(f"  {step}: {detail}")

    print("\n=== Dashboard summary ===")
    from services.analytics import AnalyticsAgent
    import json
    print(json.dumps(AnalyticsAgent().overview(), indent=2, default=str))

    if lead:
        print("\n=== Simulating an inbound reply on lead #%d ===" % lead.id)
        from services.conversation import ConversationAgent
        outcome = ConversationAgent().process_inbound(
            lead_id=lead.id, conversation_id=None, contact_email="prospect@example.com",
            raw_text="Thanks for reaching out — we would be interested to hear more. Could we have a short call next week?",
        )
        print("  Inbound classified:", outcome["classification"], "| action:", outcome["action"])
        if outcome.get("reply"):
            print("  Auto-reply:\n", outcome["reply"][:300])

    print("\nDone. Start the dashboard with: python run.py  (then open /dashboard)")


if __name__ == "__main__":
    main(seed_only="--seed-only" in sys.argv)
