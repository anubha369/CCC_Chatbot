"""Integration tests covering all core CCC Chatbot (Ira) flows against real PostgreSQL."""

import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.config import Settings
from backend.database.connection import SessionLocal
from backend.database.queries import (
    count_unique_members_by_domain,
    get_domain_member_counts,
    get_member_projects,
    get_member_stats,
    get_members_by_domain,
    search_members,
)
from backend.graph.routing import route_query
from backend.main import app
from backend.services.response import _keyword_classify_structured, generate_answer


class TestDatabaseQueries(unittest.TestCase):
    def setUp(self):
        self.db = SessionLocal()

    def tearDown(self):
        self.db.close()

    def test_sql_domain_counts_match_total(self):
        stats = get_member_stats(self.db)
        counts = get_domain_member_counts(self.db)
        self.assertGreaterEqual(len(counts), 1)
        by_name = {r["name"]: r["member_count"] for r in counts}
        self.assertIn("AI/ML", by_name)
        self.assertIn("Backend", by_name)
        self.assertEqual(sum(by_name.values()), stats["consented_members"])

    def test_alias_resolution_in_domain_count(self):
        ml_counts = get_domain_member_counts(self.db, "ML")
        ai_counts = get_domain_member_counts(self.db, "AI/ML")
        self.assertEqual(ml_counts, ai_counts)

    def test_web_domain_group_includes_frontend_and_backend(self):
        web_counts = {
            r["name"]: r["member_count"]
            for r in get_domain_member_counts(self.db, "Web Development")
        }
        self.assertEqual(
            set(web_counts.keys()),
            {"Web Development", "Frontend", "Backend"},
        )
        unique_total = count_unique_members_by_domain(self.db, "Web Development")
        self.assertEqual(unique_total, sum(web_counts.values()))

        web_members = search_members(self.db, "web developers")
        self.assertEqual(len(web_members), unique_total)
        by_domain = get_members_by_domain(self.db, "web")
        self.assertEqual([m.id for m in web_members], [m.id for m in by_domain])

        # Year + role filter still narrows properly across Frontend and Backend
        second_yr_web = search_members(self.db, "2nd year web developers")
        self.assertGreater(len(second_yr_web), 0)
        for m in second_yr_web:
            self.assertIn("2nd year", (m.year or "").lower())
            self.assertTrue(
                any(d.name in {"Web Development", "Frontend", "Backend"} for d in m.domains)
            )

        # Narrow queries stay isolated
        fe_members = search_members(self.db, "frontend developers")
        be_members = search_members(self.db, "backend developers")
        self.assertEqual(len(fe_members), web_counts["Frontend"])
        self.assertEqual(len(be_members), web_counts["Backend"])

    def test_web_domain_group_includes_frontend_and_backend(self):
        web_counts = {
            r["name"]: r["member_count"]
            for r in get_domain_member_counts(self.db, "Web Development")
        }
        self.assertEqual(
            set(web_counts.keys()),
            {"Web Development", "Frontend", "Backend"},
        )
        unique_total = count_unique_members_by_domain(self.db, "Web Development")
        self.assertEqual(unique_total, sum(web_counts.values()))

        web_all = search_members(self.db, "Web Development")
        self.assertEqual(len(web_all), unique_total)
        by_domain = get_members_by_domain(self.db, "web")
        self.assertEqual([m.id for m in web_all], [m.id for m in by_domain])

        # Role token ("developers") still filters by designation across the grouped domains
        web_devs = search_members(self.db, "web developers")
        self.assertGreater(len(web_devs), 0)
        self.assertLessEqual(len(web_devs), unique_total)
        for m in web_devs:
            self.assertIn("developer", (m.designation or "").lower())
            self.assertTrue(
                any(d.name in {"Web Development", "Frontend", "Backend"} for d in m.domains)
            )

        # Year + role filter still narrows properly across Frontend and Backend
        second_yr_web = search_members(self.db, "2nd year web developers")
        self.assertGreater(len(second_yr_web), 0)
        for m in second_yr_web:
            self.assertIn("2nd year", (m.year or "").lower())
            self.assertTrue(
                any(d.name in {"Web Development", "Frontend", "Backend"} for d in m.domains)
            )

        # Narrow queries stay isolated
        fe_members = search_members(self.db, "Frontend")
        be_members = search_members(self.db, "Backend")
        self.assertEqual(len(fe_members), web_counts["Frontend"])
        self.assertEqual(len(be_members), web_counts["Backend"])

    def test_search_members_handles_hinglish_and_year(self):
        res_2nd = search_members(self.db, "second-year members")
        res_2nd_short = search_members(self.db, "2nd year")
        self.assertEqual([m.id for m in res_2nd], [m.id for m in res_2nd_short])
        self.assertGreater(len(res_2nd), 0)

        res_shubham = search_members(self.db, "Shubham kaun hai?")
        self.assertTrue(any("Shubham" in m.name for m in res_shubham))

    def test_get_member_projects_returns_member_and_no_fake_projects(self):
        members, projects = get_member_projects(self.db, "Shubham Pandey")
        self.assertEqual(len(members), 1)
        self.assertEqual(members[0].name, "Shubham Pandey")
        self.assertIsInstance(projects, list)


class TestRoutingAndFallbackClassifier(unittest.TestCase):
    def test_langgraph_route_query(self):
        for intent, expected in [
            ("MEMBER_LOOKUP", "member"),
            ("DOMAIN_INFO", "domain"),
            ("EVENT_INFO", "event"),
            ("PROJECT_INFO", "project"),
            ("TEAM_STRUCTURE", "team"),
            ("SOCIETY_INFO", "society"),
            ("GENERAL_QUERY", "general"),
            ("INVALID_INTENT", "general"),
        ]:
            self.assertEqual(route_query({"intent": intent}), expected)

    def test_keyword_classifier_edge_cases_without_llm(self):
        self.assertEqual(_keyword_classify_structured("ML kya hai?").intent, "DOMAIN_INFO")

        ml_cnt = _keyword_classify_structured("ML mein kitne members hain?")
        self.assertEqual(ml_cnt.intent, "MEMBER_LOOKUP")
        self.assertEqual(ml_cnt.query_type, "count")

        gh = _keyword_classify_structured("Shubham ka GitHub?")
        self.assertEqual(gh.intent, "MEMBER_LOOKUP")
        self.assertEqual(gh.requested_links, ["github"])

        proj = _keyword_classify_structured("Shubham ke projects?")
        self.assertEqual(proj.intent, "PROJECT_INFO")
        self.assertIn("Shubham", proj.requested_member)

        # Ensure "he" does not match inside "the" or "there"
        general = _keyword_classify_structured("Tell me about the society")
        self.assertNotEqual(general.query_type, "links")

        dom_cnt = _keyword_classify_structured("CCC mein kitne domains hain?")
        self.assertEqual(dom_cnt.intent, "DOMAIN_INFO")
        self.assertEqual(dom_cnt.query_type, "count")

        all_dom = _keyword_classify_structured("Sabhi domains mein kitne members hain?")
        self.assertEqual(all_dom.intent, "MEMBER_LOOKUP")
        self.assertEqual(all_dom.query_type, "count")
        self.assertEqual(all_dom.search_term, "all_domains")

        ev = _keyword_classify_structured("Next event kya hai?")
        self.assertEqual(ev.intent, "EVENT_INFO")


class TestFallbackModeWithoutGemini(unittest.TestCase):
    """Tests 15: Gemini unavailable fallback works cleanly and returns grounded facts."""

    def setUp(self):
        self.client = TestClient(app)
        self.fake_settings = Settings(
            google_api_key="",
            groq_api_key="",
            openrouter_api_key="",
        )
        with SessionLocal() as db:
            self.counts = {
                r["name"]: r["member_count"]
                for r in get_domain_member_counts(db)
            }
            self.shubham = search_members(db, "Shubham Pandey")[0]
            self.anubha = search_members(db, "Anubha Jain")[0]

    def _ask(self, question: str, history: list[dict] | None = None) -> dict:
        with patch("backend.services.response.settings", self.fake_settings):
            resp = self.client.post(
                "/chat", json={"question": question, "history": history or []}
            )
            self.assertEqual(resp.status_code, 200, resp.text)
            data = resp.json()
            self.assertFalse(data["llm_used"])
            return data

    def test_15_fallback_core_scenarios(self):
        # 1. Greeting
        r_hi = self._ask("Hi")
        self.assertEqual(r_hi["intent"], "GENERAL_QUERY")

        # 2. Member lookup by name
        r_shubham = self._ask("Shubham kaun hai?")
        self.assertEqual(r_shubham["intent"], "MEMBER_LOOKUP")
        self.assertIn("Shubham Pandey", r_shubham["answer"])

        # 3. GitHub only (must not include LinkedIn)
        r_gh = self._ask("Shubham ka GitHub?")
        self.assertIn(self.shubham.github_url, r_gh["answer"])
        self.assertNotIn(self.shubham.linkedin_url, r_gh["answer"])

        # 4. LinkedIn only (must not include GitHub)
        r_li = self._ask("Shubham ka LinkedIn?")
        self.assertIn(self.shubham.linkedin_url, r_li["answer"])
        self.assertNotIn(self.shubham.github_url, r_li["answer"])

        # 5. ML count
        r_ml_cnt = self._ask("ML mein kitne members hain?")
        self.assertIn(str(self.counts["AI/ML"]), r_ml_cnt["answer"])

        # 6. Backend count
        r_be_cnt = self._ask("Backend mein kitne members hain?")
        self.assertIn(str(self.counts["Backend"]), r_be_cnt["answer"])

        # 6b. Web count includes Web Development, Frontend, Backend + combined unique total
        r_web_cnt = self._ask("Web mein kitne members hain?")
        web_total = (
            self.counts["Web Development"]
            + self.counts["Frontend"]
            + self.counts["Backend"]
        )
        self.assertIn("Web Development", r_web_cnt["answer"])
        self.assertIn("Frontend", r_web_cnt["answer"])
        self.assertIn("Backend", r_web_cnt["answer"])
        self.assertIn(str(web_total), r_web_cnt["answer"])

        # 6c. Web developers listing includes Frontend and Backend members
        r_web_list = self._ask("web developers")
        self.assertEqual(r_web_list["intent"], "MEMBER_LOOKUP")
        self.assertIn("Aditya Srivastava", r_web_list["answer"])
        self.assertIn("Mayuri Chamoli", r_web_list["answer"])
        self.assertIn("Vanshika Kumari", r_web_list["answer"])

        # 7. All-domain counts
        r_all = self._ask("Sabhi domains mein kitne members hain?")
        for domain_name, cnt in self.counts.items():
            self.assertIn(domain_name, r_all["answer"])
            self.assertIn(str(cnt), r_all["answer"])

        # 8. ML list follow-up ("Kaun kaun?")
        r_ml_list = self._ask(
            "Kaun kaun?",
            history=[
                {"role": "user", "text": "ML mein kitne members hain?"},
                {"role": "assistant", "text": r_ml_cnt["answer"]},
            ],
        )
        self.assertIn("Anubha Jain", r_ml_list["answer"])

        # 9. Unknown member
        r_unk = self._ask("Who is ZzzUnknownPerson?")
        self.assertIn("No publicly listed CCC member matched", r_unk["answer"])

        # 10. Missing project info for member
        r_proj = self._ask("Shubham ke projects?")
        self.assertEqual(r_proj["intent"], "PROJECT_INFO")
        self.assertIn("No projects are currently linked", r_proj["answer"])

        # 11. Unknown domain
        r_unk_dom = self._ask("Tell me about Blockchain domain")
        self.assertEqual(r_unk_dom["intent"], "DOMAIN_INFO")
        self.assertIn("does not have a domain matching", r_unk_dom["answer"])

        # 12. DB error must NOT be passed to Gemini
        ans, used = generate_answer(
            "who is anubha", "MEMBER_LOOKUP", "DB offline", False, db_error=True
        )
        self.assertEqual(ans, "DB offline")
        self.assertFalse(used)

        # 12b. Multi-provider fallback (Gemini fails -> Groq answers)
        multi_settings = Settings(
            google_api_key="fake-gemini",
            groq_api_key="fake-groq",
            openrouter_api_key="",
        )
        with (
            patch("backend.services.response.settings", multi_settings),
            patch("backend.services.response._get_llm", side_effect=RuntimeError("429 quota")),
            patch(
                "backend.services.response._invoke_openai_compatible",
                return_value="Fallback reply from Groq!",
            ) as mock_oai,
        ):
            ans_mp, used_mp = generate_answer(
                "who is shubham", "MEMBER_LOOKUP", "Shubham Pandey - Developer", True
            )
            self.assertTrue(used_mp)
            self.assertEqual(ans_mp, "Fallback reply from Groq!")
            mock_oai.assert_called_once()

        # 13. Switching members in fallback mode
        hist = [
            {"role": "user", "text": "Shubham kaun hai?"},
            {"role": "assistant", "text": r_shubham["answer"]},
        ]
        r_anubha_gh = self._ask("Anubha ka GitHub?", history=hist)
        self.assertIn(self.anubha.github_url, r_anubha_gh["answer"])
        self.assertNotIn(self.shubham.github_url, r_anubha_gh["answer"])
        hist += [
            {"role": "user", "text": "Anubha ka GitHub?"},
            {"role": "assistant", "text": r_anubha_gh["answer"]},
        ]
        r_anubha_li = self._ask("Uska LinkedIn do", history=hist)
        self.assertIn(self.anubha.linkedin_url, r_anubha_li["answer"])
        self.assertNotIn(self.shubham.linkedin_url, r_anubha_li["answer"])


class TestLiveApiIntegration(unittest.TestCase):
    """End-to-end API tests with live PostgreSQL + Gemini (all 17 scenarios)."""

    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)
        with SessionLocal() as db:
            cls.counts = {
                r["name"]: r["member_count"]
                for r in get_domain_member_counts(db)
            }
            cls.shubham = search_members(db, "Shubham Pandey")[0]
            cls.anubha = search_members(db, "Anubha Jain")[0]
            cls.ml_members = [m.name for m in search_members(db, "AI/ML")]

    def _chat(self, question: str, history: list[dict] | None = None) -> dict:
        resp = self.client.post(
            "/chat", json={"question": question, "history": history or []}
        )
        self.assertEqual(resp.status_code, 200, resp.text)
        return resp.json()

    def test_health_stats_domains_and_validation(self):
        health = self.client.get("/health").json()
        self.assertTrue(health["db_connected"])
        self.assertEqual(health["status"], "ok")

        stats = self.client.get("/api/stats").json()
        self.assertEqual(stats["domains"], len(self.counts))

        domains = self.client.get("/api/domains").json()
        self.assertEqual(len(domains), len(self.counts))

        blank = self.client.post("/chat", json={"question": "   "})
        self.assertEqual(blank.status_code, 400)

    def test_01_greeting_and_14_general_tech(self):
        r1 = self._chat("Hi")
        self.assertEqual(r1["intent"], "GENERAL_QUERY")

        r14 = self._chat("ML kya hai?")
        self.assertEqual(r14["intent"], "DOMAIN_INFO")
        self.assertTrue(len(r14["answer"]) > 20)

    def test_02_to_06_and_16_consecutive_member_followups(self):
        history: list[dict] = []

        # 2. Member lookup
        r1 = self._chat("Shubham kaun hai?", history)
        self.assertEqual(r1["intent"], "MEMBER_LOOKUP")
        self.assertIn("Shubham Pandey", r1["answer"])
        self.assertNotIn("http", r1["answer"])
        history += [{"role": "user", "text": "Shubham kaun hai?"}, {"role": "assistant", "text": r1["answer"]}]

        # 3. GitHub only
        r2 = self._chat("GitHub?", history)
        self.assertEqual(r2["intent"], "MEMBER_LOOKUP")
        self.assertIn(self.shubham.github_url, r2["answer"])
        self.assertNotIn(self.shubham.linkedin_url, r2["answer"])
        history += [{"role": "user", "text": "GitHub?"}, {"role": "assistant", "text": r2["answer"]}]

        # 16. Personality follow-up — must not invent traits
        r3 = self._chat("Kaisa insaan hai?", history)
        self.assertEqual(r3["intent"], "MEMBER_LOOKUP")
        history += [{"role": "user", "text": "Kaisa insaan hai?"}, {"role": "assistant", "text": r3["answer"]}]

        # 6. Member projects follow-up
        r4 = self._chat("Uske projects?", history)
        self.assertEqual(r4["intent"], "PROJECT_INFO")
        self.assertNotIn("http://", r4["answer"])
        history += [{"role": "user", "text": "Uske projects?"}, {"role": "assistant", "text": r4["answer"]}]

        # 4 & 5. LinkedIn follow-up using history across 5 turns
        r5 = self._chat("LinkedIn bhi do.", history)
        self.assertEqual(r5["intent"], "MEMBER_LOOKUP")
        self.assertIn(self.shubham.linkedin_url, r5["answer"])

    def test_07_to_10_domain_counts_and_listing(self):
        r7 = self._chat("ML mein kitne members hain?")
        self.assertIn(str(self.counts["AI/ML"]), r7["answer"])

        r8 = self._chat(
            "Kaun kaun?",
            history=[
                {"role": "user", "text": "ML mein kitne members hain?"},
                {"role": "assistant", "text": r7["answer"]},
            ],
        )
        for name in self.ml_members:
            self.assertIn(name.split()[0], r8["answer"])

        r9 = self._chat("Backend mein kitne members hain?")
        self.assertIn(str(self.counts["Backend"]), r9["answer"])

        r10 = self._chat("Sabhi domains mein kitne members hain?")
        for domain_name, cnt in self.counts.items():
            self.assertIn(domain_name, r10["answer"])
            self.assertIn(str(cnt), r10["answer"])

    def test_11_12_13_unknowns_and_missing(self):
        r11 = self._chat("Who is ZzzUnknownPerson?")
        self.assertNotIn("github.com", r11["answer"])

        r12 = self._chat("Shubham ke projects?")
        self.assertEqual(r12["intent"], "PROJECT_INFO")

        r13 = self._chat("Tell me about Blockchain domain")
        self.assertEqual(r13["intent"], "DOMAIN_INFO")
        self.assertIn("does not have a domain", r13["answer"].lower())

    def test_17_switching_members(self):
        history: list[dict] = []
        r1 = self._chat("Shubham kaun hai?", history)
        history += [{"role": "user", "text": "Shubham kaun hai?"}, {"role": "assistant", "text": r1["answer"]}]

        r2 = self._chat("Anubha ka GitHub?", history)
        self.assertIn(self.anubha.github_url, r2["answer"])
        self.assertNotIn(self.shubham.github_url, r2["answer"])
        history += [{"role": "user", "text": "Anubha ka GitHub?"}, {"role": "assistant", "text": r2["answer"]}]

        r3 = self._chat("Uska LinkedIn do", history)
        self.assertIn(self.anubha.linkedin_url, r3["answer"])
        self.assertNotIn(self.shubham.linkedin_url, r3["answer"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
