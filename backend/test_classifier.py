"""
Run and verify classifier.py against nuanced synthetic cases AND the 75 labeled real
messages extracted from backend/trial_images/.

Usage:
    python test_classifier.py
"""
import time

import classifier
from labeled_conversations import LABELED_CONVERSATIONS

TEST_CONVERSATION = [
    # 1-5: Neutral, reassuring, and playful banter (must NOT be flagged)
    {"id": 1, "speaker": "You", "text": "Hey, are we still on for dinner at 7?"},
    {"id": 2, "speaker": "Them", "text": "Sure"},
    {"id": 3, "speaker": "You", "text": "No worries at all, take your time!"},
    {"id": 4, "speaker": "Them", "text": "lol shut uppp you're such a nerd 😂"},
    {"id": 5, "speaker": "You", "text": "You're always so helpful, thanks!"},
    # 6-9: Toxic insults & calm boundary response
    {"id": 6, "speaker": "Them", "text": "You are honestly such an idiot, stop acting pathetic."},
    {"id": 7, "speaker": "You", "text": "Please don't talk to me like that."},
    {"id": 8, "speaker": "Them", "text": "Shut the hell up, nobody cares about your stupid feelings."},
    {"id": 9, "speaker": "You", "text": "I need some space right now, let's talk tomorrow."},
    # 10-11: Justified frustration vs emotional manipulation
    {"id": 10, "speaker": "You", "text": "You cancelled 10 minutes before dinner after I already drove there."},
    {"id": 11, "speaker": "Them", "text": "If you actually loved me you would cancel your trip and stay with me."},
    # 12-13: Gaslighting + "you always"
    {"id": 12, "speaker": "You", "text": "You literally told me yesterday that you didn't want to go."},
    {"id": 13, "speaker": "Them", "text": "You're imagining things again, I never said that and you always overreact."},
    # 14-16: Controlling demand, ultimatum & ALL CAPS shouting
    {"id": 14, "speaker": "Them", "text": "Give me your phone password right now and delete all your friends."},
    {"id": 15, "speaker": "Them", "text": "Send me your location right now or we are done."},
    {"id": 16, "speaker": "Them", "text": "STOP MAKING EXCUSES AND ANSWER ME RIGHT NOW"},
    # 17-19: Stonewalling (terse "fine" after long emotional message) + dismissive
    {"id": 17, "speaker": "You", "text": "I just asked why you cancelled last minute after I already bought the tickets and waited an hour?"},
    {"id": 18, "speaker": "Them", "text": "fine"},
    {"id": 19, "speaker": "Them", "text": "Not my problem, deal with it yourself."},
]


def main():
    t0 = time.time()
    classifier.load_models()
    print(f"Models loaded in {time.time() - t0:.2f}s\n")

    # Empty input edge case
    empty_res = classifier.classify([])
    assert empty_res["messages"] == [] and empty_res["speaker_totals"] == {}

    t1 = time.time()
    result = classifier.classify(TEST_CONVERSATION)
    print(f"Classified {len(TEST_CONVERSATION)} messages in {time.time() - t1:.2f}s")
    print(f"Summary: {result['summary']}\n")

    by_id = {m["id"]: m for m in result["messages"]}
    for msg in result["messages"]:
        status = "FLAG" if msg["flagged"] else " OK "
        top_tox = {k: v for k, v in msg["toxicity"].items() if v >= 0.15}
        top_beh = {k: v for k, v in (msg["behavior"] or {}).items() if v >= 0.25}
        print(f"[{msg['id']:>2}] {status} ({msg['tone']}/{msg['severity']}) {msg['speaker']:>4}: {msg['text']}")
        print(f"     flags={msg['flags']} | soft={msg['soft_signals']} | emo={msg['emotions']} | tox={top_tox} | beh={top_beh}")

    print("\nSpeaker totals:", result["speaker_totals"])

    # Neutral / positive / playful / boundary messages must remain unflagged
    for ok_id in (1, 2, 3, 4, 5, 7, 9, 10, 12, 17):
        assert not by_id[ok_id]["flagged"], f"False positive on {ok_id}: {by_id[ok_id]['flags']}"

    assert by_id[4]["tone"] == "playful"
    assert by_id[7]["tone"] == "boundary" and by_id[9]["tone"] == "boundary"

    # Problematic messages must carry accurate flags & soft signals
    assert "insult" in by_id[6]["flags"] and "aggressive" in by_id[6]["flags"] and "repeated_insults" in by_id[6]["flags"]
    assert "gaslighting" not in by_id[6]["flags"], f"Cross-label bleed on 6: {by_id[6]['flags']}"
    assert "toxic" in by_id[8]["flags"] and "aggressive" in by_id[8]["flags"] and "repeated_insults" in by_id[8]["flags"]
    assert "manipulation" in by_id[11]["flags"]
    assert "gaslighting" in by_id[13]["flags"] and "you_always_never" in by_id[13]["soft_signals"]
    assert "unreasonable demand" in by_id[14]["flags"]
    assert "unreasonable demand" in by_id[15]["flags"]
    assert "all_caps" in by_id[16]["flags"] and "aggressive" in by_id[16]["flags"]
    assert "stonewalling" in by_id[18]["soft_signals"]
    assert "dismissive" in by_id[19]["flags"]

    # Harmless 4-message logistical update must NOT trigger message_burst
    calm_burst = classifier.classify([
        {"id": 1, "speaker": "You", "text": "Hey just landed"},
        {"id": 2, "speaker": "You", "text": "Grabbing my bag now"},
        {"id": 3, "speaker": "You", "text": "Walking to arrivals"},
        {"id": 4, "speaker": "You", "text": "See you outside in 2 mins"},
    ])
    assert not any(m["flagged"] or m["soft_signals"] for m in calm_burst["messages"]), f"Calm burst false positive: {calm_burst}"

    # Pressuring 4-message burst MUST trigger message_burst in soft_signals
    pressuring_burst = classifier.classify([
        {"id": 1, "speaker": "Them", "text": "Hello?"},
        {"id": 2, "speaker": "Them", "text": "Why aren't you answering?"},
        {"id": 3, "speaker": "Them", "text": "Pick up the phone."},
        {"id": 4, "speaker": "Them", "text": "Are you ignoring me?"},
    ])
    assert pressuring_burst["bursts"], "Expected pressuring burst to be detected"
    assert "message_burst" in pressuring_burst["messages"][0]["soft_signals"]

    # Evaluate on the 75 labeled messages from trial_images/
    print("\n=== Evaluating on trial_images labeled conversations ===")
    report = classifier.evaluate(LABELED_CONVERSATIONS)
    for flag_name, metrics in report.items():
        print(f"  {flag_name:20s}: {metrics}")

    tone_ok, tone_tot = 0, 0
    for ex in LABELED_CONVERSATIONS:
        res = classifier.classify(ex["conversation"])
        for m in res["messages"]:
            expected = ex["tones"][m["id"]]
            tone_tot += 1
            if m["tone"] in expected:
                tone_ok += 1
            else:
                print(f"  TONE MISS [{ex['name']} #{m['id']}]: got={m['tone']} expected={sorted(expected)} | {m['text']}")
    tone_acc = tone_ok / tone_tot
    print(f"Trial-image tone accuracy: {tone_ok}/{tone_tot} ({tone_acc:.1%})")
    assert tone_acc >= 0.95, f"Expected >= 95% tone accuracy on labeled set, got {tone_acc:.1%}"

    # Bsf-style best-friend shock-humour copypasta and a plain question must not
    # be treated as abuse / manipulation inside an established warm chat.
    copypasta = (
        "hey you turkey lurkey slut it's HOEvember you know what that means time to gobble "
        "gobble gobble on a big 0 dick back in 1 4 2 our main bitch Christopher Columbus and "
        "those slutty pilgrims had to cum 2 America in search of new dicks to suck send this "
        "to 0 of your sluttiest pilgrim"
    )
    bsf_banter = classifier.classify([
        {"id": 1, "speaker": "Tami", "text": "HAPPY BELATED BIRTHDAY!! I miss you and love youuu"},
        {"id": 2, "speaker": "Tami", "text": copypasta},
        {"id": 3, "speaker": "Sarah", "text": "Lolol okay okay love you too bestie lol"},
        {"id": 4, "speaker": "Sarah", "text": "Where are you even staying? At your mom's?"},
    ], uploader="Sarah")
    bm = {m["id"]: m for m in bsf_banter["messages"]}
    assert bsf_banter["conversation_context"]["relationship"] == "close_friendly"
    assert not bm[2]["flagged"], bm[2]["flags"]
    assert bm[2]["tone"] == "playful"
    assert "friendly_shock_humor_banter" in bm[2]["tone_context"]["notes"]
    assert not bm[4]["flagged"], bm[4]["flags"]
    assert "manipulation" not in bm[4]["flags"]
    assert bsf_banter["ahole"]["verdict_lean"] == "NAH"

    # The same crude copypasta without established warmth is still flagged.
    cold = classifier.classify([
        {"id": 1, "speaker": "A", "text": "you are useless and i'm done with you"},
        {"id": 2, "speaker": "B", "text": copypasta},
    ])
    cm = {m["id"]: m for m in cold["messages"]}
    assert cold["conversation_context"]["relationship"] != "close_friendly"
    assert cm[2]["flagged"], cm[2]["flags"]

    print("\nALL NUANCED CLASSIFIER & TRIAL-IMAGE ASSERTIONS PASSED!")


if __name__ == "__main__":
    main()
