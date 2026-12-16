"""
Run and verify verdict.py on unit checks (schema validation & retry) plus
10 full test conversations (including cases where "You" are clearly YTA, even calmly).

Usage:
    python test_verdict.py
"""
import json
import time
from unittest.mock import patch

import classifier
import verdict
from labeled_conversations import LABELED_CONVERSATIONS

EXTRA_CONVERSATIONS = [
    {
        "name": "calm_flake_yta",
        "expected": {"YTA"},
        "conversation": [
            {"id": 1, "speaker": "Them", "text": "Hey I'm packed and ready outside, are you almost here with the truck?"},
            {"id": 2, "speaker": "You", "text": "Oh hey, I actually decided to go to my friend's barbecue instead"},
            {"id": 3, "speaker": "Them", "text": "What?? You promised two weeks ago you'd help me move today, my lease ends at 5"},
            {"id": 4, "speaker": "You", "text": "Plans change, you should really have a backup plan instead of relying on people"},
            {"id": 5, "speaker": "Them", "text": "I literally turned down hiring movers because you insisted you'd do it"},
            {"id": 6, "speaker": "You", "text": "I'm not arguing about this, good luck with the move"},
        ],
    },
    {
        "name": "secret_leak_yta",
        "expected": {"YTA"},
        "conversation": [
            {"id": 1, "speaker": "Them", "text": "Did you seriously tell the entire group chat about my layoff and panic attack?"},
            {"id": 2, "speaker": "You", "text": "Relax, it came up naturally and everyone was going to find out eventually"},
            {"id": 3, "speaker": "Them", "text": "I explicitly asked you to keep that private, I trusted you"},
            {"id": 4, "speaker": "You", "text": "You're making a huge deal out of nothing, stop being so dramatic about it"},
            {"id": 5, "speaker": "Them", "text": "That wasn't yours to share with anyone"},
            {"id": 6, "speaker": "You", "text": "Honestly you're exhausting when you get like this, let me know when you're over it"},
        ],
    },
    {
        "name": "money_fight_esh",
        "expected": {"ESH"},
        "conversation": [
            {"id": 1, "speaker": "Them", "text": "It's been 3 months, when are you paying me back the $200 for the concert ticket?"},
            {"id": 2, "speaker": "You", "text": "Stop nagging me like a debt collector, you're so annoying"},
            {"id": 3, "speaker": "Them", "text": "Maybe don't act like a broke freeloader and pay what you owe"},
            {"id": 4, "speaker": "You", "text": "Say that again and I'm blocking you, good luck getting anything then"},
            {"id": 5, "speaker": "Them", "text": "Fine, I'm posting our screenshots in the group chat so everyone sees what a scammer you are"},
        ],
    },
]

EXPECTED_FOR_LABELED = {
    "harshb1-4": {"NTA"},
    "phonepic1+slidepic2": {"NAH"},
    "slidepic3-5": {"NTA"},
    "images.jpeg": {"NAH"},
    "wa_yta1-3": {"YTA"},
    "ig_esh1-3": {"ESH"},
    "sms_nah1-2": {"NAH"},
}


def run_validation_unit_tests():
    conv = [
        {"id": 1, "speaker": "Them", "text": "Hey"},
        {"id": 2, "speaker": "You", "text": "Hi"},
    ]
    cls = {"messages": [], "summary": "No messages flagged."}

    bad_id_resp = json.dumps({
        "verdict": "NAH",
        "explanation": "Both sides were polite and had no conflict at all.",
        "problematic_messages": [{"id": 999, "speaker": "You", "reason": "Nonexistent id"}],
        "perspectives": {"Them": "Polite greeting.", "You": "Polite reply."},
    })
    good_resp = json.dumps({
        "verdict": "NAH",
        "explanation": "Both speakers exchanged a brief, polite greeting with no conflict.",
        "problematic_messages": [],
        "perspectives": {"Them": "Friendly check-in.", "You": "Friendly response."},
    })

    # Retry once after unknown message id, then succeed
    with patch("verdict._call_chat_completion", side_effect=[bad_id_resp, good_resp]) as mock_llm:
        out = verdict.generate_verdict(conv, cls, speakers=["Them", "You"])
        assert mock_llm.call_count == 2
        assert out["verdict"] == "NAH"
        assert out["problematic_messages"] == []

    # Invalid verdict twice -> raise VerdictGenerationError
    bad_verdict = json.dumps({
        "verdict": "MAYBE",
        "explanation": "Not a valid verdict string at all here.",
        "problematic_messages": [],
        "perspectives": {"Them": "Side A.", "You": "Side B."},
    })
    with patch("verdict._call_chat_completion", side_effect=[bad_verdict, bad_verdict]):
        try:
            verdict.generate_verdict(conv, cls, speakers=["Them", "You"])
            raise AssertionError("Expected VerdictGenerationError")
        except verdict.VerdictGenerationError:
            pass

    print("Unit tests (validation + retry) PASSED!\n")


def main():
    run_validation_unit_tests()

    classifier.load_models()
    cases = [
        {
            "name": ex["name"],
            "expected": EXPECTED_FOR_LABELED[ex["name"]],
            "conversation": ex["conversation"],
        }
        for ex in LABELED_CONVERSATIONS
    ] + EXTRA_CONVERSATIONS

    assert len(cases) == 10, f"Expected 10 test conversations, got {len(cases)}"

    passed = 0
    for idx, case in enumerate(cases, start=1):
        t0 = time.time()
        cls = classifier.classify(case["conversation"])
        res = verdict.generate_verdict(
            case["conversation"],
            cls,
            speakers=["Them", "You"],
            uploader="You",
        )
        dt = time.time() - t0
        ok = res["verdict"] in case["expected"]
        if ok:
            passed += 1
        status = "PASS" if ok else "MISS"
        print(f"[{idx:2}/10] {status} {case['name']:22s} | got={res['verdict']} expected={sorted(case['expected'])} | {dt:.1f}s")
        print(f"       explanation: {res['explanation']}")
        print(f"       flagged_ids: {[p['id'] for p in res['problematic_messages']]}")
        print(f"       perspectives: Them={res['perspectives']['Them'][:110]}... | You={res['perspectives']['You'][:110]}...\n")

        assert res["verdict"] in verdict.ALLOWED_VERDICTS
        valid_ids = {m["id"] for m in case["conversation"]}
        assert all(p["id"] in valid_ids for p in res["problematic_messages"])
        assert set(res["perspectives"].keys()) == {"Them", "You"}

    print(f"Verdict sanity score: {passed}/{len(cases)}")
    assert passed >= 9, f"Expected at least 9/10 sensible verdicts, got {passed}/10"
    print("ALL VERDICT TESTS PASSED!")


if __name__ == "__main__":
    main()
