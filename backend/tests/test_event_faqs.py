"""Tests covering all 39 CCC Event FAQs, 8 multi-turn flows, and Hinglish/English queries."""

import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.config import Settings
from backend.database.connection import SessionLocal
from backend.database.models import Event, SocietyInfo
from backend.database.queries import extract_event_name, get_events, search_event_faqs
from backend.main import app
from sqlalchemy import func, select


# Every one of the 39 FAQs with a key verified fact that MUST appear in the retrieved answer.
ALL_39_FAQS: list[tuple[str, str, str]] = [
    ("FAQ01", "What is the Cloud Computing Cell (CCC)?", "February 2016"),
    ("FAQ02", "What types of events does CCC organize?", "Technical workshops"),
    ("FAQ03", "Who can participate in CCC events?", "Eligibility depends on the event"),
    ("FAQ04", "What technologies are covered in CCC events?", "Docker"),
    ("FAQ05", "How can I get information about upcoming CCC events?", "official CCC website"),
    ("FAQ06", "What is NIMBUS?", "May 24–25, 2024"),
    ("FAQ07", "Who was eligible for NIMBUS?", "First-year and second-year"),
    ("FAQ08", "Was there a registration fee for NIMBUS?", "₹150"),
    ("FAQ09", "What was the schedule of NIMBUS?", "Main Seminar Hall"),
    ("FAQ10", "Was there a quiz in NIMBUS?", "mega quiz"),
    ("FAQ11", "What is DevClash?", "front-end development competition"),
    ("FAQ12", "How many rounds were there in DevClash?", "two rounds"),
    ("FAQ13", "What happened in the first round of DevClash?", "30-question"),
    ("FAQ14", "What happened in the final round of DevClash?", "mockups"),
    ("FAQ15", "How many students were there in each team in DevClash?", "two members"),
    ("FAQ16", "Were prizes awarded in DevClash?", "Prize money"),
    ("FAQ17", "What is TechBuzz?", "Rohit Negi"),
    ("FAQ18", "Who was the guest speaker at TechBuzz?", "Rohit Negi"),
    ("FAQ19", "What was discussed during TechBuzz?", "personal branding"),
    ("FAQ20", "Who could benefit from TechBuzz?", "career development"),
    ("FAQ21", "What is React-ion?", "June 10–11, 2023"),
    ("FAQ22", "What topics were covered in React-ion?", "React.js"),
    ("FAQ23", "Who participated in React-ion?", "Forty"),
    ("FAQ24", "Where was React-ion conducted?", "Web Technology Lab"),
    ("FAQ25", "What is SPOCC?", "screening and recruitment"),
    ("FAQ26", "What was SPOCC'24?", "annual recruitment drive"),
    ("FAQ27", "What were the rounds in SPOCC'24?", "two phases"),
    ("FAQ28", "Which technical domains were covered in SPOCC'24 interviews?", "Machine Learning"),
    ("FAQ29", "How many students were selected in SPOCC'24?", "Thirty-five"),
    ("FAQ30", "Can first-year students apply for CCC recruitment?", "second-year students"),
    ("FAQ31", "What was CloudSplore?", "April 28–29, 2022"),
    ("FAQ32", "What was the selection process in CloudSplore?", "online quiz"),
    ("FAQ33", "Who were the winners of CloudSplore 2022?", "Atul Kumar"),
    ("FAQ34", "What was Erudition'20?", "Raspberry Pi"),
    ("FAQ35", "What was Quizard?", "October 22–23, 2019"),
    ("FAQ36", "What were the prizes in Quizard?", "₹1,000"),
    ("FAQ37", "What was the Flutter and Firebase workshop?", "March 5–9, 2019"),
    ("FAQ38", "What was the AWS with Alexa workshop?", "April 12–15, 2018"),
    ("FAQ39", "What was the Cloud Essentials and Linux workshop?", "November 9–11, 2017"),
]


class TestEventFaqStorageAndRetrieval(unittest.TestCase):
    def setUp(self):
        self.db = SessionLocal()

    def tearDown(self):
        self.db.close()

    def test_exact_counts_in_postgresql(self):
        faq_count = self.db.scalar(select(func.count(SocietyInfo.id)))
        event_count = self.db.scalar(select(func.count(Event.id)))
        self.assertEqual(faq_count, 39)
        self.assertEqual(event_count, 13)

    def test_event_alias_extraction(self):
        self.assertEqual(extract_event_name("NIMBUS kya tha?"), "NIMBUS")
        self.assertEqual(extract_event_name("dev clash rounds"), "DevClash")
        self.assertEqual(extract_event_name("Tech Buzz speaker"), "TechBuzz")
        self.assertEqual(extract_event_name("reaction mein kya sikhaya"), "React-ion")
        self.assertEqual(extract_event_name("SPOCC'24"), "SPOCC")
        self.assertEqual(extract_event_name("cloud splore winners"), "CloudSplore")
        self.assertEqual(extract_event_name("Erudition'20"), "Erudition'20")
        self.assertEqual(extract_event_name("Quizard prizes"), "Quizard")
        self.assertEqual(extract_event_name("Flutter and Firebase workshop"), "Flutter & Firebase Workshop")
        self.assertEqual(extract_event_name("AWS with Alexa"), "AWS with Alexa Workshop")
        self.assertEqual(extract_event_name("Cloud Essentials and Linux"), "Cloud Essentials & Linux")

    def test_all_events_marked_historical(self):
        events = get_events(self.db)
        self.assertEqual(len(events), 13)
        for ev in events:
            self.assertEqual(ev.status, "Historical")

    def test_all_39_faqs_retrievable_individually(self):
        for code, question, must_contain in ALL_39_FAQS:
            hits = search_event_faqs(self.db, question=question, limit=10)
            combined = " ".join(f"{h.question} {h.approved_answer}" for h in hits)
            self.assertIn(
                must_contain,
                combined,
                f"{code} failed for query {question!r}; top hits={[h.info_code for h in hits[:5]]}",
            )


class TestEventFaqsApiFallback(unittest.TestCase):
    """Test all 39 FAQs + 8 multi-turn flows + Hinglish queries via /chat (deterministic mode)."""

    def setUp(self):
        self.client = TestClient(app)
        self.fake_settings = Settings(google_api_key="")

    def _ask(self, question: str, history: list[dict] | None = None) -> dict:
        with patch("backend.services.response.settings", self.fake_settings):
            resp = self.client.post(
                "/chat", json={"question": question, "history": history or []}
            )
            self.assertEqual(resp.status_code, 200, resp.text)
            return resp.json()

    def _run_flow(self, turns: list[tuple[str, str]]) -> None:
        history: list[dict] = []
        for question, expected_fact in turns:
            res = self._ask(question, history)
            self.assertIn(
                expected_fact.lower(),
                res["answer"].lower(),
                f"Turn {question!r} missing {expected_fact!r} (intent={res['intent']})\nAnswer:\n{res['answer']}",
            )
            history.append({"role": "user", "text": question})
            history.append({"role": "assistant", "text": res["answer"]})

    def test_all_39_faqs_through_api(self):
        for code, question, must_contain in ALL_39_FAQS:
            res = self._ask(question)
            self.assertIn(
                must_contain.lower(),
                res["answer"].lower(),
                f"{code} missing {must_contain!r} via /chat (intent={res['intent']})",
            )

    def test_hinglish_examples(self):
        cases = [
            ("NIMBUS kya tha?", "May 24–25, 2024"),
            ("NIMBUS ki fees kitni thi?", "₹150"),
            ("DevClash mein kitne rounds the?", "two rounds"),
            ("React-ion mein kya sikhaya tha?", "React.js"),
            ("TechBuzz mein guest kaun tha?", "Rohit Negi"),
            ("SPOCC kya hota hai?", "recruitment"),
            ("CloudSplore ke winners kaun the?", "Atul Kumar"),
            ("CCC mein AWS sikhate hain?", "AWS"),
            ("First year wale workshops attend kar sakte hain?", "first- and second-year"),
            ("Quizard mein kitne prizes the?", "₹1,000"),
            ("Is there any coding competition?", "DevClash"),
            ("Does CCC organize non-coding events?", "quiz"),
        ]
        for q, expected in cases:
            res = self._ask(q)
            self.assertIn(
                expected.lower(),
                res["answer"].lower(),
                f"Hinglish query {q!r} missing {expected!r} (intent={res['intent']})",
            )

    def test_8_conversational_flows(self):
        # 1. NIMBUS -> date -> fee -> eligibility -> quiz
        self._run_flow([
            ("NIMBUS kya tha?", "NIMBUS"),
            ("Kab hua tha?", "May 24–25, 2024"),
            ("Fees?", "₹150"),
            ("Kaun eligible tha?", "First-year and second-year"),
            ("Quiz bhi tha?", "mega quiz"),
        ])

        # 2. DevClash -> rounds -> first round -> final round -> team size -> prizes
        self._run_flow([
            ("DevClash kya hai?", "DevClash"),
            ("Rounds?", "two rounds"),
            ("First round?", "30-question"),
            ("Final round?", "mockups"),
            ("Team size?", "two members"),
            ("Prizes?", "Prize money"),
        ])

        # 3. TechBuzz -> guest -> topics
        self._run_flow([
            ("TechBuzz kya tha?", "TechBuzz"),
            ("Guest kaun tha?", "Rohit Negi"),
            ("Topics?", "personal branding"),
        ])

        # 4. React-ion -> dates -> technologies -> participants -> venue
        self._run_flow([
            ("React-ion kya tha?", "React-ion"),
            ("Dates?", "June 10–11, 2023"),
            ("Technologies?", "React.js"),
            ("Participants?", "Forty"),
            ("Venue?", "Web Technology Lab"),
        ])

        # 5. SPOCC -> eligibility -> phases -> interview domains -> selection numbers
        self._run_flow([
            ("SPOCC kya hota hai?", "SPOCC"),
            ("First year eligible?", "second-year"),
            ("Phases?", "two phases"),
            ("Interview domains?", "Machine Learning"),
            ("Selection numbers?", "Thirty-five"),
        ])

        # 6. CloudSplore -> schedule -> selection process -> winners
        self._run_flow([
            ("CloudSplore kya tha?", "CloudSplore"),
            ("Schedule?", "April 28–29, 2022"),
            ("Selection process?", "online quiz"),
            ("Winners?", "Malika Garg"),
        ])

        # 7. Quizard -> format -> prizes
        self._run_flow([
            ("Quizard kya tha?", "Quizard"),
            ("Format?", "two-round quiz"),
            ("Prizes?", "₹500"),
        ])

        # 8. General CCC events -> technologies -> participation eligibility
        self._run_flow([
            ("What events does CCC organize?", "Technical workshops"),
            ("Technologies?", "Docker"),
            ("Eligibility?", "Eligibility depends"),
        ])


class TestLiveGeminiEventSpotChecks(unittest.TestCase):
    """Spot-check real Gemini responses on multi-turn event follow-ups and historical rules."""

    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)

    def _chat(self, question: str, history: list[dict] | None = None) -> dict:
        resp = self.client.post(
            "/chat", json={"question": question, "history": history or []}
        )
        self.assertEqual(resp.status_code, 200, resp.text)
        return resp.json()

    def test_nimbus_live_multiturn(self):
        history: list[dict] = []
        turns = [
            ("NIMBUS kya tha?", ("nimbus",)),
            ("Kab hua tha?", ("2024",)),
            ("Fees?", ("150",)),
            ("Kaun eligible tha?", ("first", "प्रथम", "1st")),
            ("Quiz bhi tha?", ("quiz", "क्विज़", "क्विज")),
        ]
        for q, expected_options in turns:
            res = self._chat(q, history)
            self.assertEqual(res["intent"], "EVENT_INFO")
            ans_low = res["answer"].lower()
            self.assertTrue(
                any(opt.lower() in ans_low for opt in expected_options),
                f"Expected one of {expected_options} in {res['answer']!r}",
            )
            history.append({"role": "user", "text": q})
            history.append({"role": "assistant", "text": res["answer"]})

    def test_cloudsplore_winners_and_aws_live(self):
        r_win = self._chat("CloudSplore ke winners kaun the?")
        self.assertEqual(r_win["intent"], "EVENT_INFO")
        self.assertIn("Atul Kumar", r_win["answer"])
        self.assertIn("Archas Srivastava", r_win["answer"])
        self.assertIn("Malika Garg", r_win["answer"])

        r_aws = self._chat("CCC mein AWS sikhate hain?")
        self.assertIn("aws", r_aws["answer"].lower())


if __name__ == "__main__":
    unittest.main(verbosity=2)
